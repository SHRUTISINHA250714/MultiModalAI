"""Every call to an AI provider goes through this file.

Providers (all have free tiers):
  Gemini      answers, translation, OCR, embeddings, text-to-speech
  Groq        speech-to-text (Whisper) and a backup chat model
  ElevenLabs  optional text-to-speech

Each failure becomes an AIError with a plain-English message and a hint, so the
screen can tell the user what went wrong and what to do. When one provider
fails, the other is tried, and a warning records that a fallback was used.
"""
import base64
import io
import json
import logging
import re
import threading
import time
import wave

import httpx

from . import config as C

log = logging.getLogger("ai")

# --------------------------------------------------------------------------
# Errors and warnings
# --------------------------------------------------------------------------

HINTS = {
    "missing_key": "Add {key_var} to the .env file, then restart the app.",
    "invalid_key": "The API key was rejected. Check {key_var} in the .env file "
                   "(no spaces or quotes), then restart the app.",
    "model_not_found": "The model '{model}' does not exist or is not available to your key. "
                       "Look up the current model name in the provider's console and update "
                       "{model_var} in the .env file.",
    "rate_limit": "The free-tier limit was reached. Wait a minute and press Retry. "
                  "If it keeps happening, the daily limit is used up: try again tomorrow.",
    "quota": "The free quota for this provider is used up. Wait for it to reset, "
             "or switch provider in the .env file.",
    "too_large": "The file or text is too large for this provider. Try a shorter file.",
    "timeout": "The provider took too long to answer. Press Retry.",
    "network": "Could not reach {provider}. Check your internet connection.",
    "server": "{provider} is having problems right now. Try again in a few minutes.",
    "blocked": "The provider's safety filter refused this content. Try rephrasing.",
    "empty": "The model returned an empty or unreadable reply. Press Retry.",
    "region": "{provider} is not available in your region for this key.",
    "bad_request": "The provider rejected the request. Check the model names in .env.",
    "daily_limit": "Today's AI request limit is used up, to protect the free quotas. It resets "
                   "at midnight UTC. The owner can raise DAILY_AI_LIMIT in the settings.",
    "user_limit": "You have used many AI actions in the last hour. Wait a little and try again. "
                  "The owner can raise HOURLY_LIMIT_PER_USER in the settings.",
}


class AIError(Exception):
    def __init__(self, provider: str, kind: str, message: str = "", *, model: str = "",
                 key_var: str = "", model_var: str = ""):
        self.provider, self.kind, self.model = provider, kind, model
        self.detail = message
        self.hint = HINTS.get(kind, "").format(provider=provider, model=model,
                                               key_var=key_var, model_var=model_var)
        super().__init__(f"{provider}: {kind}: {message}")

    @property
    def retryable(self) -> bool:
        return self.kind in ("rate_limit", "timeout", "network", "server")

    def to_dict(self) -> dict:
        titles = {
            "missing_key": "API key missing", "invalid_key": "API key not accepted",
            "model_not_found": "Model not found", "rate_limit": "Free-tier rate limit reached",
            "quota": "Free quota used up", "too_large": "Input too large",
            "timeout": "Request timed out", "network": "Network problem",
            "server": "Provider error", "blocked": "Blocked by safety filter",
            "empty": "Empty reply from model", "region": "Region not supported",
            "bad_request": "Request rejected", "daily_limit": "Daily usage limit reached",
            "user_limit": "Hourly limit reached",
        }
        return {"provider": self.provider, "kind": self.kind,
                "message": f"{self.provider}: {titles.get(self.kind, 'Error')}",
                "detail": (self.detail or "")[:400], "hint": self.hint}


_local = threading.local()


def start_warnings():
    _local.items = []
    _local.notes = []


def note(msg: str):
    """Good news for the user (for example: a saved result was reused)."""
    notes = getattr(_local, "notes", None)
    if notes is not None and msg not in notes:
        notes.append(msg)


def take_notes() -> list[str]:
    notes = getattr(_local, "notes", None) or []
    _local.notes = None
    return notes


def warn(msg: str):
    log.warning(msg)
    items = getattr(_local, "items", None)
    if items is not None and msg not in items:
        items.append(msg)


def take_warnings() -> list[str]:
    items = getattr(_local, "items", None) or []
    _local.items = None
    return items


def error_dict(e: Exception) -> dict:
    if hasattr(e, "to_dict"):
        return e.to_dict()
    log.exception("Unexpected error")
    return {"provider": "app", "kind": "internal", "message": "Something went wrong",
            "detail": str(e)[:400], "hint": "Press Retry. If it fails again, check the terminal "
                                             "window running the app for details."}


# --------------------------------------------------------------------------
# HTTP with retries and error classification
# --------------------------------------------------------------------------

def _error_text(r: httpx.Response) -> str:
    try:
        data = r.json()
    except ValueError:
        return r.text[:400]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err)
    if isinstance(err, str):
        return err
    det = data.get("detail") if isinstance(data, dict) else None
    if isinstance(det, dict):
        return f"{det.get('status', '')} {det.get('message', '')}".strip()
    return str(det or data)[:400]


def _classify(provider, r, **ctx) -> AIError:
    msg = _error_text(r)
    low = msg.lower()
    s = r.status_code
    if "api key not valid" in low or "api_key_invalid" in low or "invalid api key" in low \
            or "invalid_api_key" in low or s == 401:
        kind = "quota" if "quota" in low else "invalid_key"
    elif "location is not supported" in low or "not supported in your region" in low:
        kind = "region"
    elif s == 404 or "model_not_found" in low or ("model" in low and "not found" in low) \
            or "does not exist" in low or "decommissioned" in low:
        kind = "model_not_found"
    elif s == 429:
        kind = "quota" if ("per day" in low or "perday" in low or "quota_exceeded" in low) else "rate_limit"
    elif s == 413 or "too large" in low or "request entity" in low:
        kind = "too_large"
    elif s == 403:
        kind = "quota" if "quota" in low else "invalid_key"
    elif s >= 500:
        kind = "server"
    else:
        kind = "bad_request"
    return AIError(provider, kind, f"HTTP {s}: {msg}", **ctx)


_counter = None  # set by main: counts AI requests for the daily limit


def set_request_counter(fn):
    global _counter
    _counter = fn


def _request(provider, method, url, *, model="", key_var="", model_var="", retries=2,
             timeout=None, **kw) -> httpx.Response:
    ctx = dict(model=model, key_var=key_var, model_var=model_var)
    if method == "POST" and _counter:  # model lists and health checks (GET) are free
        _counter()
    timeout = timeout or C.REQUEST_TIMEOUT_SECONDS
    for attempt in range(retries + 1):
        try:
            r = httpx.request(method, url, timeout=timeout, **kw)
            if r.status_code < 400:
                return r
            err = _classify(provider, r, **ctx)
            wait = 2 * (attempt + 1)
            ra = r.headers.get("retry-after")
            if ra and ra.replace(".", "").isdigit():
                wait = float(ra)
        except httpx.TimeoutException as e:
            err, wait = AIError(provider, "timeout", str(e), **ctx), 2
        except httpx.HTTPError as e:
            err, wait = AIError(provider, "network", str(e), **ctx), 2
        if err.retryable and attempt < retries and wait <= 30:
            log.info("%s %s, retrying in %ss", provider, err.kind, wait)
            time.sleep(wait)
            continue
        raise err
    raise AssertionError("unreachable")


def _need(provider, key, key_var):
    if not key:
        raise AIError(provider, "missing_key", f"{key_var} is empty", key_var=key_var)


def _parse_json(text: str, provider: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                pass
    raise AIError(provider, "empty", "Reply was not valid JSON: " + text[:200])


# --------------------------------------------------------------------------
# Gemini
# --------------------------------------------------------------------------

GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:{method}"


def _gemini(model, method, body, model_var, timeout=None) -> dict:
    _need("Gemini", C.GEMINI_API_KEY, "GEMINI_API_KEY")
    r = _request("Gemini", "POST", GEMINI.format(model=model, method=method),
                 headers={"x-goog-api-key": C.GEMINI_API_KEY}, json=body, timeout=timeout,
                 model=model, key_var="GEMINI_API_KEY", model_var=model_var)
    return r.json()


def _gemini_parts(data, model):
    cands = data.get("candidates") or []
    if not cands:
        reason = (data.get("promptFeedback") or {}).get("blockReason")
        raise AIError("Gemini", "blocked" if reason else "empty", str(reason or data)[:300],
                      model=model)
    c = cands[0]
    parts = (c.get("content") or {}).get("parts") or []
    if not parts:
        reason = c.get("finishReason", "")
        kind = "blocked" if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST",
                                       "RECITATION", "SPII") else "empty"
        raise AIError("Gemini", kind, f"finishReason={reason}", model=model)
    return parts, c.get("finishReason", "")


# Google retires Gemini models for new users. When the configured one is gone, the app
# picks a current one (Google's own suggestion first, then the newest Flash model).
_gemini_active = {"main": "", "fast": ""}
_gemini_cache = {"at": 0.0, "names": []}
GEMINI_EXCLUDE = ("tts", "image", "live", "embedding", "audio", "exp", "learnlm", "gemma",
                  "robotics", "computer", "thinking", "native")


def gemini_model_names() -> list[str]:
    if time.time() - _gemini_cache["at"] < 600 and _gemini_cache["names"]:
        return _gemini_cache["names"]
    r = _request("Gemini", "GET",
                 "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
                 headers={"x-goog-api-key": C.GEMINI_API_KEY}, retries=0, timeout=20,
                 key_var="GEMINI_API_KEY")
    names = [m.get("name", "").split("/", 1)[-1] for m in r.json().get("models", [])
             if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    _gemini_cache.update(at=time.time(), names=names)
    return names


def _version(name: str) -> float:
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
    return float(m.group(1)) if m else 0.0


def pick_gemini_model(fast: bool, current: str, error_text: str = "") -> str:
    try:
        names = gemini_model_names()
    except AIError:
        names = []
    # 1. The replacement Google names in the error ("use models/gemini-x instead").
    for s in re.findall(r"models/([A-Za-z0-9.\-]+)", error_text or ""):
        s = s.rstrip(".")
        if s != current and (not names or s in names):
            return s
    flash = [n for n in names if "flash" in n and not any(x in n for x in GEMINI_EXCLUDE)]
    flash = [n for n in flash if ("lite" in n) == fast] or flash
    if not flash:
        return ""
    # 2. Google's always-current alias, 3. the newest stable model, 4. the newest preview.
    latest = [n for n in flash if n.endswith("-latest")]
    if latest:
        return latest[0]
    flash.sort(key=lambda n: (_version(n), "preview" not in n), reverse=True)
    return flash[0]


def gemini_generate(prompt, *, system="", json_mode=False, fast=False, media=None) -> str:
    slot = "fast" if fast else "main"
    configured = C.GEMINI_MODEL_FAST if fast else C.GEMINI_MODEL
    model = _gemini_active[slot] or configured
    var = "GEMINI_MODEL_FAST" if fast else "GEMINI_MODEL"
    parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}
             for mime, data in (media or [])]
    parts.append({"text": prompt})
    body = {"contents": [{"role": "user", "parts": parts}]}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    timeout = max(C.REQUEST_TIMEOUT_SECONDS, 180)
    try:
        data = _gemini(model, "generateContent", body, var, timeout=timeout)
    except AIError as e:
        if e.kind != "model_not_found":
            raise
        alt = pick_gemini_model(fast, model, e.detail)
        if not alt or alt == model:
            raise
        _gemini_active[slot] = alt
        warn(f"Gemini model '{model}' is no longer available; using '{alt}' instead. "
             f"To make this permanent, set {var}={alt} in your settings.")
        model = alt
        data = _gemini(model, "generateContent", body, var, timeout=timeout)
    parts, reason = _gemini_parts(data, model)
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        raise AIError("Gemini", "empty", f"finishReason={reason}", model=model)
    if reason == "MAX_TOKENS":
        warn("The AI reply was cut off because it hit the length limit.")
    return text


def gemini_embed(texts: list[str], task: str) -> list[list[float]]:
    model = C.GEMINI_EMBEDDING_MODEL
    out = []
    for i in range(0, len(texts), 100):
        body = {"requests": [{
            "model": f"models/{model}", "content": {"parts": [{"text": t[:8000]}]},
            "taskType": task, "outputDimensionality": C.EMBEDDING_DIMENSIONS,
        } for t in texts[i:i + 100]]}
        data = _gemini(model, "batchEmbedContents", body, "GEMINI_EMBEDDING_MODEL")
        embs = data.get("embeddings") or []
        if len(embs) != len(body["requests"]):
            raise AIError("Gemini", "empty", "Wrong number of embeddings returned", model=model)
        out += [e.get("values") or [] for e in embs]
    return out


def gemini_tts(text: str, voice: str = "") -> tuple[bytes, str]:
    model = C.GEMINI_TTS_MODEL
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {
                "voiceName": voice or C.GEMINI_TTS_VOICE}}},
        },
    }
    data = _gemini(model, "generateContent", body, "GEMINI_TTS_MODEL", timeout=180)
    parts, _ = _gemini_parts(data, model)
    inline = next((p.get("inlineData") or p.get("inline_data") for p in parts
                   if p.get("inlineData") or p.get("inline_data")), None)
    if not inline:
        raise AIError("Gemini", "empty", "No audio in reply", model=model)
    pcm = base64.b64decode(inline["data"])
    mime = inline.get("mimeType", "")
    if "wav" in mime:
        return pcm, "wav"
    m = re.search(r"rate=(\d+)", mime)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(m.group(1)) if m else 24000)
        w.writeframes(pcm)
    return buf.getvalue(), "wav"


GEMINI_VOICES = ["Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]

# --------------------------------------------------------------------------
# Groq
# --------------------------------------------------------------------------

GROQ = "https://api.groq.com/openai/v1"

# Providers retire models. If a configured Groq model is gone, pick a current one from the
# account's own model list instead of failing, and say so in a warning.
CHAT_PREFS = ["llama-3.3-70b", "gpt-oss-120b", "llama-4-maverick", "llama-4-scout", "70b",
              "gpt-oss", "llama", "qwen", "kimi"]
CHAT_EXCLUDE = ("guard", "whisper", "tts", "playai", "orpheus", "safeguard", "prompt", "distil")
STT_PREFS = ["whisper-large-v3-turbo", "whisper-large-v3", "whisper"]
_groq_cache = {"at": 0.0, "ids": []}
_groq_active = {"chat": "", "stt": ""}


def groq_model_ids() -> list[str]:
    if time.time() - _groq_cache["at"] < 600 and _groq_cache["ids"]:
        return _groq_cache["ids"]
    r = _request("Groq", "GET", f"{GROQ}/models", retries=0, timeout=15,
                 headers={"Authorization": f"Bearer {C.GROQ_API_KEY}"}, key_var="GROQ_API_KEY")
    ids = sorted(m.get("id", "") for m in r.json().get("data", []) if m.get("active", True))
    _groq_cache.update(at=time.time(), ids=ids)
    return ids


def pick_groq_model(kind: str, ids: list[str]) -> str:
    prefs = CHAT_PREFS if kind == "chat" else STT_PREFS
    for pref in prefs:
        for i in ids:
            if pref in i and (kind == "stt" or not any(x in i for x in CHAT_EXCLUDE)):
                return i
    return ""


def _groq_call(kind: str, call):
    """Run call(model); if the model is retired, switch to a current one and retry once."""
    configured = C.GROQ_CHAT_MODEL if kind == "chat" else C.GROQ_STT_MODEL
    model = _groq_active[kind] or configured
    try:
        return call(model)
    except AIError as e:
        if e.kind != "model_not_found":
            raise
        try:
            alt = pick_groq_model(kind, groq_model_ids())
        except AIError:
            raise e
        if not alt or alt == model:
            raise e
        _groq_active[kind] = alt
        var = "GROQ_CHAT_MODEL" if kind == "chat" else "GROQ_STT_MODEL"
        warn(f"Groq model '{model}' is no longer available; using '{alt}' instead. "
             f"To make this permanent, set {var}={alt} in your settings.")
        return call(alt)


def groq_transcribe(filename: str, data: bytes, language: str = "") -> dict:
    _need("Groq", C.GROQ_API_KEY, "GROQ_API_KEY")
    if len(data) > 25 * 1024 * 1024:
        raise AIError("Groq", "too_large", "Groq's free tier accepts audio up to 25 MB per request.")
    form = {"response_format": "verbose_json", "temperature": "0",
            # word times let long lines be split into sentences with exact start times
            "timestamp_granularities[]": ["segment", "word"]}
    if language:
        form["language"] = language  # skip Whisper's guess, which can be wrong after music
    return _groq_call("stt", lambda model: _request(
        "Groq", "POST", f"{GROQ}/audio/transcriptions",
        headers={"Authorization": f"Bearer {C.GROQ_API_KEY}"},
        files={"file": (filename, data)}, data={"model": model, **form},
        timeout=300, model=model, key_var="GROQ_API_KEY", model_var="GROQ_STT_MODEL").json())


def groq_chat(prompt, *, system="", json_mode=False) -> str:
    _need("Groq", C.GROQ_API_KEY, "GROQ_API_KEY")
    msgs = ([{"role": "system", "content": system}] if system else []) + \
           [{"role": "user", "content": prompt}]

    def call(model):
        body = {"model": model, "messages": msgs, "temperature": 0.2}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        return _request("Groq", "POST", f"{GROQ}/chat/completions",
                        headers={"Authorization": f"Bearer {C.GROQ_API_KEY}"}, json=body,
                        model=model, key_var="GROQ_API_KEY", model_var="GROQ_CHAT_MODEL")

    r = _groq_call("chat", call)
    try:
        text = r.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError):
        text = ""
    if not text.strip():
        raise AIError("Groq", "empty", "No text in reply", model=C.GROQ_CHAT_MODEL)
    return text


# --------------------------------------------------------------------------
# OpenRouter (optional third provider with free models)
# --------------------------------------------------------------------------

OPENROUTER = "https://openrouter.ai/api/v1"
OPENROUTER_PREFS = ["llama-3.3-70b", "deepseek-chat", "deepseek-v3", "qwen3", "qwen-2.5-72b",
                    "gemma-3-27b", "mistral-small", "llama"]
_or_cache = {"at": 0.0, "ids": []}


def openrouter_free_models() -> list[str]:
    if time.time() - _or_cache["at"] < 3600 and _or_cache["ids"]:
        return _or_cache["ids"]
    r = _request("OpenRouter", "GET", f"{OPENROUTER}/models", retries=0, timeout=20,
                 key_var="OPENROUTER_API_KEY")
    ids = [m.get("id", "") for m in r.json().get("data", []) if m.get("id", "").endswith(":free")]
    _or_cache.update(at=time.time(), ids=ids)
    return ids


def pick_openrouter_model() -> str:
    if C.OPENROUTER_MODEL:
        return C.OPENROUTER_MODEL
    ids = openrouter_free_models()
    for pref in OPENROUTER_PREFS:
        for i in ids:
            if pref in i:
                return i
    if not ids:
        raise AIError("OpenRouter", "model_not_found", "No free models are listed right now.",
                      model_var="OPENROUTER_MODEL")
    return ids[0]


def openrouter_chat(prompt, *, system="", json_mode=False) -> str:
    _need("OpenRouter", C.OPENROUTER_API_KEY, "OPENROUTER_API_KEY")
    model = pick_openrouter_model()
    msgs = ([{"role": "system", "content": system}] if system else []) + \
           [{"role": "user", "content": prompt + ("\n\nReply with JSON only." if json_mode else "")}]
    r = _request("OpenRouter", "POST", f"{OPENROUTER}/chat/completions",
                 headers={"Authorization": f"Bearer {C.OPENROUTER_API_KEY}"},
                 json={"model": model, "messages": msgs, "temperature": 0.2},
                 model=model, key_var="OPENROUTER_API_KEY", model_var="OPENROUTER_MODEL")
    try:
        text = r.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError, TypeError):
        text = ""
    if not text.strip():
        raise AIError("OpenRouter", "empty", "No text in reply", model=model)
    return text


# --------------------------------------------------------------------------
# ElevenLabs
# --------------------------------------------------------------------------

ELEVEN = "https://api.elevenlabs.io/v1"


def eleven_voices() -> list[dict]:
    _need("ElevenLabs", C.ELEVENLABS_API_KEY, "ELEVENLABS_API_KEY")
    r = _request("ElevenLabs", "GET", f"{ELEVEN}/voices",
                 headers={"xi-api-key": C.ELEVENLABS_API_KEY}, key_var="ELEVENLABS_API_KEY",
                 retries=1, timeout=20)
    return [{"id": v["voice_id"], "name": v.get("name", v["voice_id"])}
            for v in r.json().get("voices", [])]


def eleven_tts(text: str, voice: str = "") -> tuple[bytes, str]:
    _need("ElevenLabs", C.ELEVENLABS_API_KEY, "ELEVENLABS_API_KEY")
    voice = voice or C.ELEVENLABS_VOICE_ID
    if not voice:
        voices = eleven_voices()
        if not voices:
            raise AIError("ElevenLabs", "bad_request", "No voices available on this account.")
        voice = voices[0]["id"]
    r = _request("ElevenLabs", "POST",
                 f"{ELEVEN}/text-to-speech/{voice}?output_format=mp3_44100_128",
                 headers={"xi-api-key": C.ELEVENLABS_API_KEY},
                 json={"text": text, "model_id": C.ELEVENLABS_MODEL}, timeout=180,
                 model=C.ELEVENLABS_MODEL, key_var="ELEVENLABS_API_KEY",
                 model_var="ELEVENLABS_MODEL")
    return r.content, "mp3"


# --------------------------------------------------------------------------
# High-level functions used by the app (with fallbacks)
# --------------------------------------------------------------------------

def _fallback_ok(e: AIError) -> bool:
    return e.kind in ("rate_limit", "quota", "server", "timeout", "network", "missing_key",
                      "model_not_found", "invalid_key", "empty", "region", "bad_request")


def llm(prompt, *, system="", json_mode=False, fast=False):
    """Gemini first, then Groq, then OpenRouter (if set up). Returns text, or a dict in
    JSON mode."""
    try:
        text = gemini_generate(prompt, system=system, json_mode=json_mode, fast=fast)
        return _parse_json(text, "Gemini") if json_mode else text
    except AIError as e:
        if not _fallback_ok(e) or not (C.GROQ_API_KEY or C.OPENROUTER_API_KEY):
            raise
        first = e
    if C.GROQ_API_KEY:
        try:
            text = groq_chat(prompt, system=system, json_mode=json_mode)
            warn(f"Gemini failed ({first.to_dict()['message']}). Used Groq instead. "
                 f"Hint: {first.hint}")
            return _parse_json(text, "Groq") if json_mode else text
        except AIError as e:
            if not (_fallback_ok(e) and C.OPENROUTER_API_KEY):
                warn(f"Gemini failed ({first.to_dict()['message']}). Groq was tried as a backup "
                     f"but also failed. Hint: {first.hint}")
                raise
    text = openrouter_chat(prompt, system=system, json_mode=json_mode)
    warn(f"Gemini and Groq failed ({first.to_dict()['message']}). Used a free OpenRouter "
         f"model instead. Hint: {first.hint}")
    return _parse_json(text, "OpenRouter") if json_mode else text


def _made_up(s: dict) -> bool:
    """Whisper sometimes invents text over music or silence ("Thank you for watching").
    Same rule Whisper itself uses: probably no speech AND low confidence, or a
    repeating loop of text."""
    try:
        no_speech = float(s.get("no_speech_prob") or 0)
        logprob = float(s.get("avg_logprob") or 0)
        ratio = float(s.get("compression_ratio") or 0)
    except (TypeError, ValueError):
        return False
    toks = [t.strip(".,!?;:\u0964-").lower() for t in str(s.get("text") or "").split()]
    toks = [t for t in toks if t]
    looping = len(toks) >= 3 and len(set(toks)) <= max(1, len(toks) // 4)  # "word word word"
    return (no_speech > 0.6 and logprob < -1.0) or ratio > 2.6 or looping


_STRONG = re.compile(r"[.!?\u0964\u0965\u3002\uff01\uff1f\u2026\u061f]['\")\]]*$")  # . ! ? । ॥ 。！？… ؟
_WEAK = re.compile(r"[,;:\u060c\uff0c\u3001]['\")\]]*$")


def split_lines(segs: list[dict], words: list[dict] | None = None,
                max_s: float = 9.0) -> list[dict]:
    """Split long lines into sentence-sized ones, so a timestamp leads to the right moment.
    With word times, each line starts exactly when its first word is spoken (music or
    silence before it is skipped); without them, times are shared out by length."""
    words = [w for w in (words or []) if isinstance(w, dict) and w.get("start") is not None]
    out = []
    for s in segs:
        start, end, text = float(s["start"]), float(s["end"]), s["text"]
        sw = [w for w in words if start - 0.05 <= float(w["start"]) < end + 0.05]
        if sw:
            start = max(start, float(sw[0]["start"]))
            end = max(start, min(end, float(sw[-1].get("end") or end))) if end > start else end
        elif end - start > 6:
            # Whisper starts a line at 0:00 when music comes first. If the line is far too
            # long for its words (people say about 14 letters a second), start it closer
            # to where the speech must begin.
            need = max(1.0, len(text) / 14) * 1.4
            if end - start > 2.5 * need:
                start = round(end - need, 2)
        toks = text.split()
        if end - start <= max_s or len(toks) < 8:
            out.append({**s, "start": start, "end": end})
            continue
        # Cut at sentence ends; at commas once a line is long enough; force a cut if very long.
        pieces, cur = [], []
        for i, t in enumerate(toks):
            cur.append(i)
            n = len(cur)
            if (n >= 3 and _STRONG.search(t)) or (n >= 8 and _WEAK.search(t)) or n >= 18:
                pieces.append(cur)
                cur = []
        if cur:
            if pieces and len(cur) < 3:
                pieces[-1] += cur
            else:
                pieces.append(cur)
        if len(pieces) == 1:
            out.append({**s, "start": start, "end": end})
            continue
        nt = len(toks)
        if sw:
            nw = len(sw)
            def at(i, key):
                j = i if nw == nt else (round(i * nw / nt) if key == "start"
                                        else round((i + 1) * nw / nt) - 1)
                w = sw[max(0, min(nw - 1, j))]
                return float(w.get(key) or w["start"])
        else:
            total = sum(len(t) + 1 for t in toks)
            offs, acc = [], 0
            for t in toks:
                offs.append(acc)
                acc += len(t) + 1
            def at(i, key):
                pos = offs[i] + (len(toks[i]) + 1 if key == "end" else 0)
                return start + (end - start) * pos / total
        for k, idx in enumerate(pieces):
            a = start if k == 0 else max(start, at(idx[0], "start"))
            b = end if k == len(pieces) - 1 else max(a, at(idx[-1], "end"))
            out.append({**s, "start": round(a, 2), "end": round(b, 2),
                        "text": " ".join(toks[j] for j in idx)})
    return out


def transcribe(filename: str, data: bytes, mime: str, language: str = "") -> tuple[list[dict], str]:
    """Returns (segments, language). Groq Whisper first, Gemini as backup.
    language: an ISO code to force, or "" to let the AI detect it."""
    try:
        res = groq_transcribe(filename, data, language)
        raw = res.get("segments") or []
        kept = [s for s in raw if not _made_up(s)]
        if len(kept) < len(raw):
            warn(f"Left out {len(raw) - len(kept)} line(s) that looked like music or background "
                 "noise rather than speech.")
        segs = [{"start": float(s.get("start", 0)), "end": float(s.get("end", 0)),
                 "text": (s.get("text") or "").strip()} for s in kept]
        if not raw and (res.get("text") or "").strip():
            segs = [{"start": 0.0, "end": 0.0, "text": res["text"].strip()}]
        segs = split_lines([s for s in segs if s["text"]], res.get("words"))
        return segs, language or res.get("language") or ""
    except AIError as e:
        if not _fallback_ok(e) or not C.GEMINI_API_KEY or len(data) > 18 * 1024 * 1024:
            raise
        warn(f"Groq transcription failed ({e.to_dict()['message']}). Used Gemini instead; "
             f"timestamps may be approximate. Hint: {e.hint}")
    in_lang = f" The speech is in {C.lang_name(language)}; write it in that language's usual script." \
        if language else ""
    reply = gemini_generate(
        "Transcribe this audio word for word in its original language." + in_lang +
        " Leave out music, sound effects and silence. Return JSON: "
        '{"language": "<language name>", "segments": [{"start": <seconds>, "end": <seconds>, '
        '"text": "<sentence>"}]}. Split into sentence-sized segments.',
        json_mode=True, media=[(mime, data)])
    res = _parse_json(reply, "Gemini")
    segs = [{"start": float(s.get("start") or 0), "end": float(s.get("end") or 0),
             "text": str(s.get("text") or "").strip()} for s in res.get("segments") or []]
    return split_lines([s for s in segs if s["text"]]), language or res.get("language") or ""


def read_image(mime: str, data: bytes) -> dict:
    """OCR plus a short description, using Gemini's vision."""
    if len(data) > 18 * 1024 * 1024:
        raise AIError("Gemini", "too_large", "Images must be under 18 MB.")
    reply = gemini_generate(
        "1) Extract ALL text visible in this image exactly as written, keeping line breaks. "
        "2) Describe the important visual content in 1-3 sentences. "
        'Return JSON: {"text": "<extracted text, or empty>", "description": "<description>"}',
        json_mode=True, fast=True, media=[(mime, data)])
    return _parse_json(reply, "Gemini")


def read_pdf_with_vision(data: bytes) -> str:
    if len(data) > 18 * 1024 * 1024:
        raise AIError("Gemini", "too_large", "Scanned PDFs must be under 18 MB for OCR.")
    return gemini_generate("Extract all text from this document. Before each page write "
                           "'=== Page N ==='. Return only the text.",
                           media=[("application/pdf", data)])


def embed(texts: list[str], query: bool = False) -> list[list[float]] | None:
    """Returns vectors, or None (with a warning) so the app can fall back to keyword search."""
    if not texts:
        return []
    try:
        return gemini_embed(texts, "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT")
    except AIError as e:
        warn(f"Smart search is unavailable ({e.to_dict()['message']}); using keyword search. "
             f"Hint: {e.hint}")
        return None


def speak(text: str, provider: str = "", voice: str = "") -> tuple[bytes, str, str]:
    """Returns (audio bytes, extension, provider used)."""
    order = [provider or C.TTS_PROVIDER]
    order += [p for p in ("gemini", "elevenlabs") if p not in order]
    last = None
    for i, p in enumerate(order):
        if p == "elevenlabs" and not C.ELEVENLABS_API_KEY and i > 0:
            continue
        try:
            fn = eleven_tts if p == "elevenlabs" else gemini_tts
            audio, ext = fn(text, voice if i == 0 else "")
            if i > 0:
                warn(f"{order[0].title()} voice failed ({last.to_dict()['message']}). "
                     f"Used {p.title()} instead. Hint: {last.hint}")
            return audio, ext, p
        except AIError as e:
            last = e
            if not _fallback_ok(e):
                raise
    raise last


# --------------------------------------------------------------------------
# Health check (cheap: lists models, does not use generation quota)
# --------------------------------------------------------------------------

_health_cache = {"at": 0.0, "data": None}


def _check_gemini_model(model, var):
    try:
        _request("Gemini", "GET",
                 f"https://generativelanguage.googleapis.com/v1beta/models/{model}",
                 headers={"x-goog-api-key": C.GEMINI_API_KEY}, retries=0, timeout=15,
                 model=model, key_var="GEMINI_API_KEY", model_var=var)
        return None
    except AIError as e:
        return e.to_dict()


def health(force=False) -> dict:
    if not force and _health_cache["data"] and time.time() - _health_cache["at"] < 300:
        return _health_cache["data"]
    out = {}
    # Gemini
    if not C.GEMINI_API_KEY:
        out["gemini"] = {"ok": False, "problems": [AIError(
            "Gemini", "missing_key", key_var="GEMINI_API_KEY").to_dict()],
            "affects": "Answers, translation, image reading, search and voice will not work."}
    else:
        probs, notes = [], []
        for fast, var, configured in ((False, "GEMINI_MODEL", C.GEMINI_MODEL),
                                      (True, "GEMINI_MODEL_FAST", C.GEMINI_MODEL_FAST)):
            try:
                gemini_generate("Reply with the word OK.", fast=fast)
                used = _gemini_active["fast" if fast else "main"]
                if used and used != configured:
                    notes.append(f"'{configured}' is retired; the app uses '{used}'. "
                                 f"Set {var}={used} to make this permanent.")
            except AIError as e:
                probs.append(e.to_dict())
        probs += [p for p in (_check_gemini_model(m, v) for m, v in (
            (C.GEMINI_EMBEDDING_MODEL, "GEMINI_EMBEDDING_MODEL"),
            (C.GEMINI_TTS_MODEL, "GEMINI_TTS_MODEL"))) if p]
        # one bad key gives the same error several times; keep one
        if probs and probs[0]["kind"] in ("invalid_key", "network", "region"):
            probs = probs[:1]
        out["gemini"] = {"ok": not probs, "problems": probs, "notes": notes,
                         "affects": "Some features may fall back to Groq or keyword search."}
    # Groq
    if not C.GROQ_API_KEY:
        out["groq"] = {"ok": False, "problems": [AIError(
            "Groq", "missing_key", key_var="GROQ_API_KEY").to_dict()],
            "affects": "Audio will be transcribed by Gemini instead (slower, approximate "
                       "timestamps, files under 18 MB only)."}
    else:
        probs, notes = [], []
        try:
            _groq_cache["at"] = 0  # always fresh for the health check
            ids = groq_model_ids()
            for kind, m, v in (("stt", C.GROQ_STT_MODEL, "GROQ_STT_MODEL"),
                               ("chat", C.GROQ_CHAT_MODEL, "GROQ_CHAT_MODEL")):
                if m in ids:
                    continue
                alt = pick_groq_model(kind, ids)
                if alt:  # handled automatically: not a problem, just a note
                    _groq_active[kind] = alt
                    notes.append(f"'{m}' is retired; the app uses '{alt}'. Set {v}={alt} "
                                 "to make this permanent.")
                else:
                    probs.append(AIError("Groq", "model_not_found", f"{m} not in your model list",
                                         model=m, model_var=v).to_dict())
        except AIError as e:
            probs = [e.to_dict()]
        out["groq"] = {"ok": not probs, "problems": probs, "notes": notes,
                       "affects": "Transcription will try Gemini instead."}
    # ElevenLabs (optional)
    if C.ELEVENLABS_API_KEY:
        try:
            eleven_voices()
            out["elevenlabs"] = {"ok": True, "problems": []}
        except AIError as e:
            out["elevenlabs"] = {"ok": False, "problems": [e.to_dict()],
                                 "affects": "Voice will use Gemini instead."}
    else:
        out["elevenlabs"] = {"ok": None, "problems": [],
                             "affects": "Optional. Not set up; Gemini voices are used."}
    # OpenRouter (optional backup)
    if C.OPENROUTER_API_KEY:
        try:
            m = pick_openrouter_model()
            out["openrouter"] = {"ok": True, "problems": [], "notes": [f"Backup model: {m}"]}
        except AIError as e:
            out["openrouter"] = {"ok": False, "problems": [e.to_dict()],
                                 "affects": "No third backup if Gemini and Groq both fail."}
    else:
        out["openrouter"] = {"ok": None, "problems": [],
                             "affects": "Optional backup. Not set up."}
    # ffmpeg
    try:
        import imageio_ffmpeg
        imageio_ffmpeg.get_ffmpeg_exe()
        out["ffmpeg"] = {"ok": True, "problems": []}
    except Exception:
        out["ffmpeg"] = {"ok": False, "problems": [{
            "message": "ffmpeg not found",
            "hint": "Run: pip install imageio-ffmpeg. Without it, video files and audio "
                    "over 25 MB cannot be processed."}]}
    _health_cache.update(at=time.time(), data=out)
    return out
