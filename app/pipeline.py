"""What happens to content: processing, translation, search, answers and exports.

Slow work (processing a file, translating a transcript) runs as a job so the API can
answer at once. On a normal server a background thread runs it. On Vercel, where code
stops when a response is sent, the browser calls POST /api/jobs/{id}/run, which works
for up to JOB_BUDGET_SECONDS, saves progress, and continues on the next call.
"""
import io
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import ai, storage
from . import config as C
from .db import Jsonb, db, execute, fetch_all, fetch_one, new_id, now, vec

log = logging.getLogger("pipeline")
EXECUTOR = ThreadPoolExecutor(max_workers=2)


class UserError(Exception):
    """A problem the user can fix (wrong file type, empty text, and so on)."""

    def __init__(self, message: str, hint: str = "", status: int = 400):
        self.message, self.hint, self.status = message, hint, status
        super().__init__(message)

    def to_dict(self):
        return {"provider": "app", "kind": "user", "message": self.message, "detail": "",
                "hint": self.hint}


# --------------------------------------------------------------------------
# File types
# --------------------------------------------------------------------------

AUDIO = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".mpga", ".mpeg", ".weba"}
VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}
DOCS = {".pdf", ".docx", ".txt", ".md", ".csv"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".webp": "image/webp"}


def detect_kind(filename: str, mime: str = "") -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".webm":
        return "video" if (mime or "").startswith("video") else "audio"
    if ext in AUDIO:
        return "audio"
    if ext in VIDEO:
        return "video"
    if ext in IMAGES:
        return "image"
    if ext in DOCS:
        return "document"
    raise UserError(f"'{filename}' is not a supported file type.",
                    "Supported: audio (MP3, WAV, M4A, OGG, WEBM), video (MP4, MOV, MKV), "
                    "documents (PDF, DOCX, TXT, MD, CSV) and images (PNG, JPG, WEBP).")


# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------

class NeedsMoreTime(Exception):
    """Raised when a job's time budget runs out. It continues on the next run."""

    def __init__(self, params: dict):
        self.params = params
        super().__init__("needs more time")


_budget = threading.local()


def out_of_time() -> bool:
    deadline = getattr(_budget, "deadline", None)
    return deadline is not None and time.time() > deadline


TRANSIENT = ("rate_limit", "server", "timeout", "network")


def submit(job_type: str, session_id: str, params: dict, item_id: str | None = None) -> str:
    jid = new_id()
    with db() as con:
        con.execute("INSERT INTO jobs (id, session_id, item_id, type, params, status, created_at, "
                    "updated_at) VALUES (%s,%s,%s,%s,%s,'queued',%s,%s)",
                    (jid, session_id, item_id, job_type, Jsonb(params), now(), now()))
        if item_id:
            con.execute("UPDATE items SET status='queued', error=NULL, warnings='[]' WHERE id=%s",
                        (item_id,))
    if not C.SERVERLESS:  # a long-running server works in the background;
        EXECUTOR.submit(run_job, jid)  # on Vercel the browser calls /api/jobs/{id}/run
    return jid


STALE_SECONDS = 360  # "processing" but untouched this long = it was cut off; run it again


def run_job(jid: str, budget: float | None = None) -> dict:
    """Run a job, or its next part. Returns the job's status afterwards."""
    with db() as con:  # claim it, so two browser tabs never run the same job at once
        job = con.execute(
            "UPDATE jobs SET status='processing', updated_at=%s WHERE id=%s AND "
            "(not_before IS NULL OR not_before <= %s) AND "
            "(status='queued' OR (status='processing' AND updated_at < %s)) RETURNING *",
            (now(), jid, now(), now() - STALE_SECONDS)).fetchone()
        if job and job["item_id"]:
            con.execute("UPDATE items SET status='processing' WHERE id=%s", (job["item_id"],))
    if not job:
        j = fetch_one("SELECT id, status, error, warnings, not_before FROM jobs WHERE id=%s",
                      (jid,))
        if not j:
            return {"id": jid, "status": "missing", "error": None, "warnings": []}
        j["retry_in"] = max(0, int((j.pop("not_before") or 0) - now()))
        return j
    _budget.deadline = time.time() + budget if budget else None
    ai.start_warnings()
    status, err, params = "done", None, job["params"]
    try:
        HANDLERS[job["type"]](job["session_id"], **job["params"])
    except NeedsMoreTime as more:
        status, params = "queued", more.params
    except Exception as e:  # every failure is shown to the user, never swallowed
        status, err = "failed", ai.error_dict(e)
        log.warning("Job %s (%s) failed: %s", jid, job["type"], err)
    finally:
        _budget.deadline = None
    old = job["warnings"] or []
    warnings = old + [w for w in ai.take_warnings() if w not in old]
    attempts, not_before, retry_in = job.get("attempts") or 0, None, 0
    if status == "failed" and err and err.get("kind") in TRANSIENT and attempts < C.AUTO_RETRY:
        # A temporary problem (busy provider, timeout): try again by itself shortly.
        attempts += 1
        retry_in = 60 * attempts
        status, not_before, err = "queued", now() + retry_in, None
        msg = f"Paused after a temporary error; trying again automatically in {retry_in} seconds."
        if msg not in warnings:
            warnings.append(msg)
        if not C.SERVERLESS:
            threading.Timer(retry_in, lambda: EXECUTOR.submit(run_job, jid)).start()
    with db() as con:
        con.execute("UPDATE jobs SET status=%s, error=%s, warnings=%s, params=%s, updated_at=%s, "
                    "attempts=%s, not_before=%s WHERE id=%s",
                    (status, Jsonb(err) if err else None, Jsonb(warnings), Jsonb(params), now(),
                     attempts, not_before, jid))
        if job["item_id"]:
            con.execute("UPDATE items SET status=%s, error=%s, warnings=%s WHERE id=%s",
                        ("processing" if status == "queued" else status,
                         Jsonb(err) if err else None, Jsonb(warnings), job["item_id"]))
    return {"id": jid, "status": status, "error": err, "warnings": warnings, "retry_in": retry_in}


def retry(jid: str) -> str:
    job = fetch_one("SELECT * FROM jobs WHERE id=%s", (jid,))
    if not job:
        raise UserError("Job not found.", status=404)
    params = {k: v for k, v in job["params"].items() if k not in ("next_chunk", "lang_hint")}
    return submit(job["type"], job["session_id"], params, job["item_id"])


# --------------------------------------------------------------------------
# Processing one item
# --------------------------------------------------------------------------

def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise UserError("ffmpeg is not installed, so audio and video cannot be processed.",
                        "Run: pip install imageio-ffmpeg, then restart the app.")


def _run_ffmpeg(args: list[str]):
    p = subprocess.run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *args],
                       capture_output=True, text=True, timeout=1800)
    if p.returncode != 0:
        raise UserError("Could not read the audio in this file. It may be damaged, or it may "
                        "have no sound track.", (p.stderr or "")[-300:])


def chunk_text(text: str, size: int = 900) -> list[str]:
    """Split text into search-sized pieces on paragraph and sentence boundaries."""
    pieces, cur = [], ""
    for para in re.split(r"\n\s*\n", text.replace("\r", "")):
        para = para.strip()
        if not para:
            continue
        for sent in re.split(r"(?<=[.!?।])\s+", para) if len(para) > size else [para]:
            if len(cur) + len(sent) + 1 > size and cur:
                pieces.append(cur.strip())
                cur = ""
            while len(sent) > size:  # very long sentence with no breaks
                pieces.append(sent[:size])
                sent = sent[size:]
            cur += (" " if cur else "") + sent
        cur += "\n"
    if cur.strip():
        pieces.append(cur.strip())
    return pieces


def _insert_segments(session_id, item_id, segs, start_idx=0):
    with db() as con:
        with con.cursor() as cur:
            cur.executemany(
                "INSERT INTO segments (item_id, session_id, idx, text, start_s, end_s, page) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                [(item_id, session_id, start_idx + i, s["text"], s.get("start_s"),
                  s.get("end_s"), s.get("page")) for i, s in enumerate(segs)])


def _transcribe_audio(session_id, item_id, mp3: Path, tmp: Path, params: dict) -> str:
    """Transcribe chunk by chunk and save each chunk as it finishes. A long file can
    continue in the next run, and a failure keeps the parts that already worked."""
    chunk_s = max(60, C.AUDIO_CHUNK_MINUTES * 60)
    _run_ffmpeg(["-i", str(mp3), "-f", "segment", "-segment_time", str(chunk_s), "-c", "copy",
                 str(tmp / "chunk_%03d.mp3")])
    chunks = sorted(tmp.glob("chunk_*.mp3"))
    start = int(params.get("next_chunk") or 0)
    force = params.get("force_lang") or ""
    lang = force or params.get("lang_hint") or ""
    done = fetch_one("SELECT count(*) AS n FROM segments WHERE item_id=%s", (item_id,))["n"]
    for i in range(start, len(chunks)):
        if i > start and out_of_time():
            raise NeedsMoreTime({**params, "next_chunk": i, "lang_hint": lang})
        try:
            part, part_lang = ai.transcribe(chunks[i].name, chunks[i].read_bytes(), "audio/mpeg",
                                            force)
        except ai.AIError as e:
            # Keep what already worked; stop at once if the key or model is wrong.
            if not done or e.kind in ("missing_key", "invalid_key", "model_not_found"):
                raise
            ai.warn(f"Part {i + 1} of {len(chunks)} could not be transcribed "
                    f"({e.to_dict()['message']}). The rest of the transcript was saved. "
                    f"Press Retry on the file to try again.")
            continue
        lang = lang or part_lang
        segs = [{"text": s["text"], "start_s": s["start"] + i * chunk_s,
                 "end_s": s["end"] + i * chunk_s} for s in part]
        _insert_segments(session_id, item_id, segs, done)
        done += len(segs)
    if not done:
        raise UserError("No speech was found in this recording.",
                        "Check that the file has audible speech.")
    return lang


def _read_pdf(data: bytes) -> list[dict]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(n + 1, (p.extract_text() or "").strip()) for n, p in enumerate(reader.pages)]
    except Exception as e:
        raise UserError("This PDF could not be opened. It may be damaged or password-protected.",
                        str(e)[:200])
    if sum(len(t) for _, t in pages) < 30 * max(1, len(pages)):
        ai.warn("This PDF has little or no selectable text (it may be scanned). "
                "Used AI text recognition instead; check the result for mistakes.")
        text = ai.read_pdf_with_vision(data)
        found = re.split(r"===\s*Page\s*(\d+)\s*===", text)
        if len(found) > 1:
            pages = [(int(found[i]), found[i + 1].strip()) for i in range(1, len(found) - 1, 2)]
        else:
            pages = [(None, text)]
    return [{"text": piece, "page": page} for page, t in pages for piece in chunk_text(t)]


def _read_docx(data: bytes) -> str:
    import docx
    try:
        d = docx.Document(io.BytesIO(data))
    except Exception as e:
        raise UserError("This Word file could not be opened.", str(e)[:200])
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n\n".join(p for p in parts if p.strip())


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeError:
            continue
    return data.decode("utf-8", "replace")


def process_item(session_id: str, item_id: str, incoming: str = "", upload_key: str = "",
                 next_chunk: int = 0, lang_hint: str = "", force_lang: str = ""):
    params = {"item_id": item_id, "incoming": incoming, "upload_key": upload_key,
              "force_lang": force_lang}
    item = fetch_one("SELECT * FROM items WHERE id=%s", (item_id,))
    if not item:
        raise UserError("This item was deleted.")
    if not next_chunk:
        execute("DELETE FROM segments WHERE item_id=%s", (item_id,))
    kind = item["kind"]
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = tmp / f"original{Path(item['filename']).suffix.lower()}"  # never "source.mp3"
        # Step 1: keep one copy in storage. Audio and video are kept as small MP3s.
        if not item["file_key"]:
            if incoming and Path(incoming).exists():    # uploaded through the API
                shutil.move(incoming, src)
            elif upload_key:                            # uploaded straight to storage
                storage.download_to(upload_key, src)
            else:
                raise UserError("The uploaded file is no longer available.",
                                "Delete this item and upload the file again.")
            if kind in ("audio", "video"):
                mp3 = tmp / "source.mp3"
                _run_ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                             str(mp3)])
                key = f"{session_id}/{item_id}/source.mp3"
                storage.put(key, mp3.read_bytes(), "audio/mpeg")
                if upload_key:
                    storage.delete([upload_key])  # the original video can be large
            elif upload_key:
                key = upload_key                  # documents and images are kept as uploaded
            else:
                key = f"{session_id}/{item_id}/{_safe(item['filename'])}"
                storage.put(key, src.read_bytes(), item["mime"] or "application/octet-stream")
            execute("UPDATE items SET file_key=%s WHERE id=%s", (key, item_id))
            item["file_key"] = key
        # Step 2: extract the text as segments.
        if kind in ("audio", "video"):
            mp3 = tmp / "source.mp3"
            if not mp3.exists():
                storage.download_to(item["file_key"], mp3)
            lang_hint = _transcribe_audio(session_id, item_id, mp3, tmp,
                                          {**params, "next_chunk": next_chunk,
                                           "lang_hint": lang_hint})
        else:
            if not src.exists():
                storage.download_to(item["file_key"], src)
            data = src.read_bytes()
            ext = Path(item["filename"]).suffix.lower()
            if kind == "image":
                res = ai.read_image(IMAGE_MIME.get(ext, "image/png"), data)
                segs = [{"text": p} for p in chunk_text(str(res.get("text") or ""))]
                desc = str(res.get("description") or "").strip()
                if desc:
                    segs.append({"text": f"[Image description] {desc}"})
                if not segs:
                    raise UserError("No text or content could be read from this image.")
            elif ext == ".pdf":
                segs = _read_pdf(data)
            else:
                text = _read_docx(data) if ext == ".docx" else _decode(data)
                segs = [{"text": p} for p in chunk_text(text)]
            if not segs:
                raise UserError("This document has no readable text.")
            _insert_segments(session_id, item_id, segs)
    # Step 3: detect the language, then index for search (search fills any gaps later).
    _detect_language(item_id, lang_hint)
    if not out_of_time():
        embed_segments(session_id, item_id=item_id)


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[-80:] or "file"


NAME_TO_CODE = {v.lower(): k for k, v in C.LANGUAGES.items()}


# Which writing systems each language normally uses. Whisper guesses the language from
# the first 30 seconds, so music at the start can give e.g. "Japanese" for Hindi speech;
# if the guess does not match the script of the text, the text decides instead.
SCRIPT_RANGES = [("deva", 0x0900, 0x097F), ("beng", 0x0980, 0x09FF), ("gujr", 0x0A80, 0x0AFF),
                 ("taml", 0x0B80, 0x0BFF), ("telu", 0x0C00, 0x0C7F), ("arab", 0x0600, 0x06FF),
                 ("arab", 0x0750, 0x077F), ("arab", 0xFB50, 0xFEFF), ("cyrl", 0x0400, 0x04FF),
                 ("kana", 0x3040, 0x30FF), ("han", 0x4E00, 0x9FFF), ("hang", 0xAC00, 0xD7AF)]
LANG_SCRIPTS = {"hi": {"deva", "latn"}, "mr": {"deva", "latn"}, "bn": {"beng"},
                "gu": {"gujr"}, "ta": {"taml"}, "te": {"telu"}, "ar": {"arab"},
                "ur": {"arab", "latn"}, "ru": {"cyrl"}, "ja": {"kana", "han"}, "zh": {"han"},
                "ko": {"hang"}}


def main_script(text: str) -> str:
    counts: dict[str, int] = {}
    for ch in text:
        if not ch.isalpha():
            continue
        o = ord(ch)
        name = "latn" if o < 0x0250 else next(
            (n for n, a, b in SCRIPT_RANGES if a <= o <= b), "other")
        counts[name] = counts.get(name, 0) + 1
    return max(counts, key=counts.get) if counts else ""


def script_fits(code: str, text: str) -> bool:
    script = main_script(text)
    return not script or script == "other" or script in LANG_SCRIPTS.get(code, {"latn"})


def _detect_language(item_id: str, hint: str):
    code = NAME_TO_CODE.get((hint or "").lower()) or (hint if hint in C.LANGUAGES else "")
    segs = fetch_all("SELECT text FROM segments WHERE item_id=%s ORDER BY idx LIMIT 40",
                     (item_id,))
    sample = " ".join(s["text"] for s in segs)[:2500]
    if code and not script_fits(code, sample):
        log.info("Language guess %s does not match the text's script; detecting again", code)
        code = ""
    if not code:
        try:
            res = ai.llm('Which language is this text written in? Return JSON: {"code": '
                         '"<ISO 639-1 code>", "confidence": <0 to 1>}\n\nText:\n' + sample,
                         json_mode=True, fast=True)
            code = str(res.get("code") or "").lower()[:5]
            if float(res.get("confidence") or 0) < 0.6:
                ai.warn("The language detection is unsure. Check the language shown for this "
                        "item and correct it if needed.")
        except ai.AIError as e:
            ai.warn(f"The language could not be detected ({e.to_dict()['message']}). "
                    "Choose it manually.")
            code = ""
    execute("UPDATE items SET language=%s WHERE id=%s", (code or None, item_id))


def embed_segments(session_id: str, item_id: str | None = None, limit: int = 2000) -> bool:
    """Create search vectors for segments that have none. False if search is unavailable."""
    where, args = "session_id=%s AND embedding IS NULL", [session_id]
    if item_id:
        where += " AND item_id=%s"
        args.append(item_id)
    todo = fetch_all(f"SELECT id, text FROM segments WHERE {where} ORDER BY id LIMIT {limit}",
                     args)
    if not todo:
        return True
    vectors = ai.embed([s["text"] for s in todo])
    if vectors is None:
        return False
    rows = [(vec(v), s["id"]) for s, v in zip(todo, vectors) if len(v) == C.EMBEDDING_DIMENSIONS]
    if len(rows) < len(todo):
        ai.warn(f"The embedding model returned vectors of the wrong size. Set "
                f"EMBEDDING_DIMENSIONS={C.EMBEDDING_DIMENSIONS} to a size your model supports.")
    with db() as con:
        with con.cursor() as cur:
            cur.executemany("UPDATE segments SET embedding=%s::vector WHERE id=%s", rows)
    return len(rows) == len(todo)


# --------------------------------------------------------------------------
# Translation of the transcript
# --------------------------------------------------------------------------

def translate_session(session_id: str, lang: str):
    segs = fetch_all(
        "SELECT s.id, s.text, i.language FROM segments s JOIN items i ON i.id=s.item_id "
        "LEFT JOIN translations t ON t.segment_id=s.id AND t.lang=%s "
        "WHERE s.session_id=%s AND t.segment_id IS NULL ORDER BY i.created_at, s.idx",
        (lang, session_id))
    same = [s for s in segs if (s["language"] or "") == lang]
    todo = [s for s in segs if (s["language"] or "") != lang]
    _save_translations(lang, [(s["id"], s["text"]) for s in same])
    batch, size, missing, did_one = [], 0, 0, False
    for s in todo + [None]:
        if s and (size + len(s["text"]) < 5000 and len(batch) < 40):
            batch.append(s)
            size += len(s["text"])
            continue
        if batch:
            if did_one and out_of_time():  # always finish at least one batch per run
                raise NeedsMoreTime({"lang": lang})
            missing += _translate_batch(batch, lang)
            did_one = True
        batch, size = ([s], len(s["text"])) if s else ([], 0)
    if missing:
        ai.warn(f"{missing} piece(s) could not be translated and are shown in the original "
                "language. Press Translate again to retry them.")


def _translate_batch(batch: list[dict], lang: str) -> int:
    payload = [{"id": i, "text": s["text"]} for i, s in enumerate(batch)]
    res = ai.llm(
        f"Translate the 'text' of each item into {C.lang_name(lang)}. Keep names, numbers and "
        "technical terms accurate. Return JSON: {\"translations\": [{\"id\": <same id>, "
        "\"text\": \"<translation>\"}]}\n\n" + _json(payload), json_mode=True, fast=True)
    got = {}
    for t in res.get("translations") or []:
        try:
            got[int(t["id"])] = str(t["text"])
        except (KeyError, ValueError, TypeError):
            continue
    _save_translations(lang, [(batch[i]["id"], txt) for i, txt in got.items()
                              if 0 <= i < len(batch) and txt.strip()])
    return len(batch) - len(got)


def _save_translations(lang, pairs):
    if not pairs:
        return
    with db() as con:
        with con.cursor() as cur:
            cur.executemany("INSERT INTO translations (segment_id, lang, text) VALUES (%s,%s,%s) "
                            "ON CONFLICT (segment_id, lang) DO UPDATE SET text=EXCLUDED.text",
                            [(sid, lang, txt) for sid, txt in pairs])


def _json(obj) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False)


HANDLERS = {"process_item": process_item, "translate": translate_session}

# --------------------------------------------------------------------------
# Search and answers
# --------------------------------------------------------------------------

SEG_COLS = ("s.id, s.item_id, s.text, s.start_s, s.end_s, s.page, i.filename, i.kind")


def label(s: dict, current: str | None = None) -> str:
    if current and s.get("session_id") and s["session_id"] != current:
        return f"{s.get('session_title') or 'Other session'} › {label(s)}"
    if s.get("start_s") is not None:
        t = int(s["start_s"])
        return f"{s['filename']} @ {t // 3600:d}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 \
            else f"{s['filename']} @ {t // 60:d}:{t % 60:02d}"
    if s.get("page"):
        return f"{s['filename']}, page {s['page']}"
    return s["filename"]


GLOBAL_COLS = SEG_COLS + ", s.session_id, ss.title AS session_title"
GLOBAL_FROM = ("segments s JOIN items i ON i.id=s.item_id JOIN sessions ss ON ss.id=s.session_id")
STOP = {"the", "and", "for", "are", "was", "what", "who", "how", "why", "when", "where", "which",
        "this", "that", "with", "from", "about", "does", "did", "can", "you", "your", "have"}


def _keyword(session_id: str | None, query: str, k: int) -> list[dict]:
    """Word-match ranking. Rare words count more than common ones (like a search engine)."""
    import math
    words = [w for w in re.findall(r"\w{3,}", query.lower()) if w not in STOP] or \
        re.findall(r"\w{3,}", query.lower())
    if not words:
        return []
    rows = fetch_all(f"SELECT {GLOBAL_COLS} FROM {GLOBAL_FROM} "
                     "WHERE (%s::text IS NULL OR s.session_id=%s) LIMIT 8000",
                     (session_id, session_id))
    texts = [r["text"].lower() for r in rows]
    weight = {w: math.log(1 + len(rows) / (1 + sum(w in t for t in texts))) for w in set(words)}
    scored = []
    for r, low in zip(rows, texts):
        score = sum(weight[w] * min(low.count(w), 3) for w in set(words))
        if score:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:k]]


def retrieve(session_id: str | None, query: str, k: int, current: str | None = None) -> list[dict]:
    """Hybrid search: meaning (vectors) and words (keywords), merged by rank.
    session_id=None searches every session."""
    ready = embed_segments(current or session_id) if (current or session_id) else True
    qv = ai.embed([query], query=True) if ready else None
    by_vec = fetch_all(
        f"SELECT {GLOBAL_COLS} FROM {GLOBAL_FROM} WHERE (%s::text IS NULL OR s.session_id=%s) "
        "AND s.embedding IS NOT NULL ORDER BY s.embedding <=> %s::vector LIMIT %s",
        (session_id, session_id, vec(qv[0]), k * 3)) if qv else []
    by_word = _keyword(session_id, query, k * 3)
    # Reciprocal rank fusion: a passage ranked high by either method rises to the top.
    score, rows = {}, {}
    for ranked, w in ((by_vec, 1.0), (by_word, 0.8 if by_vec else 1.0)):
        for rank, r in enumerate(ranked):
            score[r["id"]] = score.get(r["id"], 0) + w / (60 + rank)
            rows[r["id"]] = r
    return [rows[i] for i in sorted(score, key=lambda i: -score[i])[:k]]


def search(session_id: str, q: str) -> list[dict]:
    exact = fetch_all(f"SELECT {SEG_COLS} FROM segments s JOIN items i ON i.id=s.item_id "
                      "WHERE s.session_id=%s AND s.text ILIKE %s ORDER BY i.created_at, s.idx "
                      "LIMIT 20", (session_id, f"%{q}%"))
    seen = {r["id"] for r in exact}
    related = [r for r in retrieve(session_id, q, 8) if r["id"] not in seen]
    out = []
    for r, match in [(r, "exact") for r in exact] + [(r, "related") for r in related]:
        out.append({"segment_id": r["id"], "item_id": r["item_id"], "text": r["text"],
                    "start": r["start_s"], "label": label(r), "match": match})
    return out


def content_hash(session_id: str) -> str:
    """Changes whenever the session's text changes (added, edited or deleted)."""
    row = fetch_one("SELECT md5(coalesce(string_agg(id::text || ':' || text, '|' ORDER BY id), "
                    "'')) AS h FROM segments WHERE session_id=%s", (session_id,))
    return row["h"] if row else ""


SAVED = "Nothing changed since last time, so the saved result is shown (no AI request used)."


def _all_text(session_id: str, limit: int) -> str:
    segs = fetch_all("SELECT s.text, i.filename FROM segments s JOIN items i ON i.id=s.item_id "
                     "WHERE s.session_id=%s ORDER BY i.created_at, s.idx", (session_id,))
    if not segs:
        raise UserError("There is no processed content in this session yet.",
                        "Add a file or text and wait until it shows 'done'.")
    text = "\n".join(s["text"] for s in segs)
    if len(text) > limit:
        ai.warn(f"The content is long, so only the first {limit:,} characters were used.")
        text = text[:limit]
    return text


def summarize(session_id: str, lang: str, fresh: bool = False) -> str:
    h = content_hash(session_id)
    s = fetch_one("SELECT summary, summary_lang, summary_hash FROM sessions WHERE id=%s",
                  (session_id,))
    if not fresh and s and s["summary"] and s["summary_lang"] == lang and s["summary_hash"] == h:
        ai.note(SAVED)
        return s["summary"]
    text = _all_text(session_id, 120_000)
    summary = ai.llm(
        f"Summarize the content below in {C.lang_name(lang)}. Use this format:\n"
        "## Summary\n(3-5 sentences)\n## Key points\n(bullet list)\n"
        "## Action items\n(bullet list, or 'None')\n\nContent:\n" + text)
    execute("UPDATE sessions SET summary=%s, summary_lang=%s, summary_hash=%s WHERE id=%s",
            (summary, lang, h, session_id))
    return summary


def extract_questions(session_id: str) -> list[dict]:
    h = content_hash(session_id)
    s = fetch_one("SELECT questions_hash FROM sessions WHERE id=%s", (session_id,))
    if s and s["questions_hash"] == h:
        ai.note(SAVED)
        return fetch_all("SELECT * FROM questions WHERE session_id=%s ORDER BY id", (session_id,))
    text = _all_text(session_id, 60_000)
    res = ai.llm("List the questions that are asked in this content (for example questions an "
                 "interviewer or speaker asks). Write each question in the language it was asked. "
                 'Return JSON: {"questions": ["...", "..."]} (empty list if none).\n\nContent:\n'
                 + text, json_mode=True, fast=True)
    qs = [str(q).strip() for q in res.get("questions") or [] if str(q).strip()]
    qs = list({q.lower().rstrip("?. "): q for q in reversed(qs)}.values())[::-1][:30]
    with db() as con:
        con.execute("DELETE FROM questions WHERE session_id=%s AND origin='extracted'",
                    (session_id,))
        with con.cursor() as cur:
            cur.executemany("INSERT INTO questions (session_id, text, origin) VALUES "
                            "(%s,%s,'extracted')", [(session_id, q) for q in qs])
        con.execute("UPDATE sessions SET questions_hash=%s WHERE id=%s", (h, session_id))
    if not qs:
        ai.warn("No questions were found in the content.")
    return fetch_all("SELECT * FROM questions WHERE session_id=%s ORDER BY id", (session_id,))


def answer(session_id: str, question: str, lang: str, mode: str, scope: str = "session") -> dict:
    question = question.strip()
    if not question:
        raise UserError("Type a question first.")
    scope = "all" if scope == "all" else "session"
    h = content_hash(session_id) if scope == "session" else ""
    if h:
        same = fetch_one("SELECT id FROM answers WHERE session_id=%s AND lower(question)=lower(%s) "
                         "AND lang=%s AND mode=%s AND content_hash=%s AND coalesce(scope, "
                         "'session')='session' ORDER BY id DESC LIMIT 1",
                         (session_id, question, lang, mode, h))
        if same:
            ai.note("This question was already answered for the same content, so the saved "
                    "answer is shown (no AI request used).")
            return get_answer(same["id"])
    if scope == "all":
        hits = retrieve(None, question, C.RAG_TOP_K + 2, current=session_id)
    else:
        hits = retrieve(session_id, question, C.RAG_TOP_K)
    general_rule = ('If grounded is false, or the passages only partly answer, write a helpful '
                    'general-knowledge answer in "general_answer".'
                    if mode == "source_plus_general" else 'Always set "general_answer" to "".')
    passages = "\n\n".join(f"[{n + 1}] ({label(x, session_id)}) {x['text']}"
                           for n, x in enumerate(hits)) \
        or "(no passages: the content does not mention this)"
    res = ai.llm(
        f"Question: {question}\n\nPassages from the user's content:\n{passages}\n\n"
        "Rules:\n"
        "- Answer ONLY from the passages and cite each passage you use, like [1] or [2].\n"
        '- If the passages do not contain enough information, set "grounded" to false and say '
        'briefly in "answer" that the content does not cover this.\n'
        f"- {general_rule}\n"
        f"- Write everything in {C.lang_name(lang)}.\n"
        'Return JSON: {"grounded": true or false, "answer": "...", "citations": [1, 2], '
        '"general_answer": "..."}',
        system="You answer questions about the user's own files and recordings. You never invent "
               "facts and you never present general knowledge as if it came from the content.",
        json_mode=True)
    cites = []
    for n in res.get("citations") or []:
        try:
            hit = hits[int(n) - 1]
        except (ValueError, TypeError, IndexError):
            continue
        if int(n) >= 1 and hit["id"] not in [c["segment_id"] for c in cites]:
            cites.append({"n": int(n), "segment_id": hit["id"], "item_id": hit["item_id"],
                          "label": label(hit, session_id), "start": hit["start_s"],
                          "text": hit["text"][:300]})
    grounded = bool(res.get("grounded")) and bool(hits)
    if grounded and not cites:
        ai.warn("The AI did not point to any source passage for this answer. "
                "Check it against your content before relying on it.")
    general = str(res.get("general_answer") or "").strip() if mode == "source_plus_general" else ""
    text = str(res.get("answer") or "").strip() or "The content does not cover this question."
    with db() as con:
        con.execute("INSERT INTO questions (session_id, text, origin) SELECT %s,%s,'custom' "
                    "WHERE NOT EXISTS (SELECT 1 FROM questions WHERE session_id=%s AND text=%s)",
                    (session_id, question, session_id, question))
        row = con.execute(
            "INSERT INTO answers (session_id, question, lang, mode, text, general_text, grounded, "
            "citations, warnings, created_at, content_hash, scope) VALUES "
            "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (session_id, question, lang, mode, text, general, grounded, Jsonb(cites), Jsonb([]),
             now(), h or None, scope)).fetchone()
    return get_answer(row["id"])


def get_answer(answer_id: int) -> dict:
    a = fetch_one("SELECT * FROM answers WHERE id=%s", (answer_id,))
    if not a:
        raise UserError("Answer not found.", status=404)
    a["translations"] = fetch_all("SELECT lang, text, general_text FROM answer_translations "
                                  "WHERE answer_id=%s", (answer_id,))
    a["audio"] = fetch_all("SELECT id, lang, provider, voice, ext, created_at FROM audio_files "
                           "WHERE answer_id=%s ORDER BY id", (answer_id,))
    return a


def translate_answer(answer_id: int, lang: str) -> dict:
    a = get_answer(answer_id)
    if any(t["lang"] == lang for t in a["translations"]):
        ai.note("This answer was already translated, so the saved translation is shown.")
        return a
    if lang != a["lang"]:
        res = ai.llm(f"Translate both fields into {C.lang_name(lang)}. Keep citation markers like "
                     "[1] unchanged. Return JSON: {\"answer\": \"...\", \"general_answer\": "
                     "\"...\"}\n\n" + _json({"answer": a["text"],
                                             "general_answer": a["general_text"] or ""}),
                     json_mode=True, fast=True)
        execute("INSERT INTO answer_translations (answer_id, lang, text, general_text) "
                "VALUES (%s,%s,%s,%s) ON CONFLICT (answer_id, lang) DO UPDATE SET "
                "text=EXCLUDED.text, general_text=EXCLUDED.general_text",
                (answer_id, lang, str(res.get("answer") or ""),
                 str(res.get("general_answer") or "")))
    return get_answer(answer_id)


def make_audio(answer_id: int, lang: str, provider: str, voice: str) -> dict:
    a = get_answer(answer_id)
    lang = lang or a["lang"]
    if lang != a["lang"] and not any(t["lang"] == lang for t in a["translations"]):
        a = translate_answer(answer_id, lang)
    if lang == a["lang"]:
        text, general = a["text"], a["general_text"]
    else:
        t = next(t for t in a["translations"] if t["lang"] == lang)
        text, general = t["text"], t["general_text"]
    same = next((f for f in a["audio"] if f["lang"] == lang and (f["voice"] or "") == (voice or "")
                 and (not provider or f["provider"] == provider)), None)
    if same:
        ai.note("This answer already has audio in this language and voice, so it was reused.")
        return a
    spoken = re.sub(r"\[\d+\]", "", text + (f"\n\n{general}" if general else "")).strip()
    if len(spoken) > 4000:
        ai.warn("The answer is long, so only the first 4,000 characters were spoken "
                "(free-tier voice limits).")
        spoken = spoken[:4000]
    audio, ext, used = ai.speak(spoken, provider, voice)
    if ext == "wav":  # store as MP3 to save free storage space
        try:
            with tempfile.TemporaryDirectory() as t:
                src, dst = Path(t) / "a.wav", Path(t) / "a.mp3"
                src.write_bytes(audio)
                _run_ffmpeg(["-i", str(src), "-b:a", "64k", str(dst)])
                audio, ext = dst.read_bytes(), "mp3"
        except UserError:
            pass
    with db() as con:
        row = con.execute("INSERT INTO audio_files (answer_id, lang, provider, voice, ext, "
                          "created_at) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                          (answer_id, lang, used, voice, ext, now())).fetchone()
    key = f"{a['session_id']}/audio/{row['id']}.{ext}"
    storage.put(key, audio, "audio/mpeg" if ext == "mp3" else "audio/wav")
    execute("UPDATE audio_files SET file_key=%s WHERE id=%s", (key, row["id"]))
    return get_answer(answer_id)


def delete_session(session_id: str):
    """Delete a session with its files, text, answers and audio."""
    keys = [r["file_key"] for r in fetch_all("SELECT file_key FROM items WHERE session_id=%s",
                                             (session_id,))]
    keys += [f"{session_id}/{r['id']}/upload_{_safe(r['filename'])}" for r in fetch_all(
        "SELECT id, filename FROM items WHERE session_id=%s AND file_key IS NULL", (session_id,))]
    keys += [r["file_key"] for r in fetch_all(
        "SELECT f.file_key FROM audio_files f JOIN answers a ON a.id=f.answer_id "
        "WHERE a.session_id=%s", (session_id,))]
    storage.delete(keys)
    execute("DELETE FROM sessions WHERE id=%s", (session_id,))


def delete_old_sessions() -> int:
    if C.RETENTION_DAYS <= 0:
        return 0
    old = fetch_all("SELECT id FROM sessions WHERE created_at < %s",
                    (time.time() - C.RETENTION_DAYS * 86400,))
    for s in old:
        delete_session(s["id"])
    return len(old)


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------

def export(session_id: str, fmt: str, lang: str, include: list[str]) -> tuple[bytes, str, str]:
    s = fetch_one("SELECT * FROM sessions WHERE id=%s", (session_id,))
    if not s:
        raise UserError("Session not found.", status=404)
    sections: list[tuple[str, list[str]]] = []
    segs = fetch_all("SELECT s.*, i.filename, t.text AS translated FROM segments s "
                     "JOIN items i ON i.id=s.item_id LEFT JOIN translations t ON "
                     "t.segment_id=s.id AND t.lang=%s WHERE s.session_id=%s "
                     "ORDER BY i.created_at, s.idx", (lang or "", session_id))
    if "transcript" in include:
        sections.append(("Transcript (original)", [
            f"[{label(x)}] {x['speaker'] + ': ' if x.get('speaker') else ''}{x['text']}"
            for x in segs]))
    if "translation" in include and lang:
        lines = [f"[{label(x)}] {x['translated']}" for x in segs if x["translated"]]
        if len(lines) < len(segs):
            lines.append(f"(Note: {len(segs) - len(lines)} piece(s) are not translated yet.)")
        sections.append((f"Transcript ({C.lang_name(lang)})", lines))
    if "summary" in include and s["summary"]:
        sections.append(("Summary", s["summary"].split("\n")))
    if "answers" in include:
        lines = []
        for a in fetch_all("SELECT id FROM answers WHERE session_id=%s ORDER BY id",
                           (session_id,)):
            a = get_answer(a["id"])
            tr = next((t for t in a["translations"] if t["lang"] == lang), None)
            lines.append(f"Q: {a['question']}")
            tag = "Answer (from your content)" if a["grounded"] else "Answer"
            lines.append(f"{tag}: {(tr or a)['text']}")
            if a["citations"]:
                lines.append("Sources: " + "; ".join(f"[{c['n']}] {c['label']}"
                                                     for c in a["citations"]))
            gen = tr["general_text"] if tr else a["general_text"]
            if gen:
                lines.append(f"General knowledge (not from your content): {gen}")
            lines.append("")
        sections.append(("Questions and answers", lines))
    if not any(lines for _, lines in sections):
        raise UserError("There is nothing to export yet.",
                        "Process some content or ask a question first.")
    title = s["title"] or "Session"
    name = _safe(title)
    if fmt == "docx":
        import docx
        d = docx.Document()
        d.add_heading(title, 0)
        d.add_paragraph().add_run("Generated by Multimodal AI Assistant. AI-generated content "
                                  "may contain mistakes.").italic = True
        for head, lines in sections:
            d.add_heading(head, 1)
            for ln in lines:
                if ln.startswith("## "):
                    d.add_heading(ln[3:], 2)
                elif ln.strip():
                    d.add_paragraph(ln.lstrip("-* ").strip(),
                                    style="List Bullet" if ln.lstrip().startswith(("- ", "* "))
                                    else None)
        buf = io.BytesIO()
        d.save(buf)
        return buf.getvalue(), f"{name}.docx", \
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    out = [title, "=" * len(title), ""]
    for head, lines in sections:
        out += [head, "-" * len(head), *lines, ""]
    return "\n".join(out).encode("utf-8"), f"{name}.txt", "text/plain; charset=utf-8"


# --------------------------------------------------------------------------
# Speaker labels (a best guess from the words, not from the voices)
# --------------------------------------------------------------------------

def label_speakers(item_id: str) -> dict:
    item = fetch_one("SELECT * FROM items WHERE id=%s", (item_id,))
    if not item:
        raise UserError("This item no longer exists.", status=404)
    if item["kind"] not in ("audio", "video"):
        raise UserError("Speaker labels are only for recordings.")
    segs = fetch_all("SELECT id, text FROM segments WHERE item_id=%s ORDER BY idx", (item_id,))
    if not segs:
        raise UserError("This recording has no transcript yet.")
    limit = 600
    if len(segs) > limit:
        ai.warn(f"Only the first {limit} lines were labelled, to save AI requests.")
        segs = segs[:limit]
    found: dict[int, str] = {}
    context: list[str] = []
    started = time.time()
    for b in range(0, len(segs), 120):
        if b and time.time() - started > 200:  # stay within the server's time limit
            ai.warn("The recording is long, so only part of it was labelled.")
            break
        batch = segs[b:b + 120]
        lines = "\n".join(f"{i}: {x['text']}" for i, x in enumerate(batch))
        prev = ("Lines just before these, already labelled:\n" + "\n".join(context[-8:]) + "\n\n"
                if context else "")
        res = ai.llm(
            "This is part of a transcript of a conversation, one numbered line per sentence. "
            "Decide who says each line from the content and the flow of the conversation "
            "(questions and answers, greetings, names used). Use a person's name if it is clearly "
            "stated, otherwise 'Speaker 1', 'Speaker 2' and so on, numbered in order of first "
            "appearance and consistent with earlier labels.\n\n" + prev +
            'Return JSON: {"speakers": [{"id": <line number>, "speaker": "<label>"}]}\n\n' + lines,
            json_mode=True, fast=True)
        for x in res.get("speakers") or []:
            try:
                i, who = int(x["id"]), str(x["speaker"]).strip()[:40]
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= i < len(batch) and who:
                found[batch[i]["id"]] = who
                context.append(f"{who}: {batch[i]['text'][:120]}")
    with db() as con:
        with con.cursor() as cur:
            cur.executemany("UPDATE segments SET speaker=%s WHERE id=%s",
                            [(who, sid) for sid, who in found.items()])
    ai.warn("Speaker labels are a best guess from the words, not from the voices. Check them.")
    return {"labelled": len(found), "speakers": sorted(set(found.values()))}


def clear_speakers(item_id: str):
    execute("UPDATE segments SET speaker=NULL WHERE item_id=%s", (item_id,))


# --------------------------------------------------------------------------
# Study: flashcards and a quiz
# --------------------------------------------------------------------------

def get_study(session_id: str) -> dict | None:
    row = fetch_one("SELECT lang, data, created_at FROM study_sets WHERE session_id=%s",
                    (session_id,))
    return {**row["data"], "lang": row["lang"], "created_at": row["created_at"]} if row else None


def make_study(session_id: str, lang: str, fresh: bool = False) -> dict:
    h = content_hash(session_id)
    row = fetch_one("SELECT lang, content_hash FROM study_sets WHERE session_id=%s", (session_id,))
    if not fresh and row and row["lang"] == lang and row["content_hash"] == h:
        ai.note(SAVED)
        return get_study(session_id)
    text = _all_text(session_id, 60_000)
    res = ai.llm(
        f"Create study material from the content below, in {C.lang_name(lang)}.\n"
        "- 10 flashcards: a short question or term on the front, a clear answer on the back.\n"
        "- 6 multiple-choice quiz questions, each with 4 options, the index (0-3) of the correct "
        "option, and a one-sentence explanation.\n"
        "Use only facts from the content.\n"
        'Return JSON: {"flashcards": [{"front": "...", "back": "..."}], "quiz": [{"question": '
        '"...", "options": ["...", "...", "...", "..."], "answer": 0, "explanation": "..."}]}'
        "\n\nContent:\n" + text, json_mode=True)
    cards = [{"front": str(c.get("front") or "").strip(), "back": str(c.get("back") or "").strip()}
             for c in res.get("flashcards") or [] if isinstance(c, dict)]
    cards = [c for c in cards if c["front"] and c["back"]][:20]
    quiz = []
    for q in res.get("quiz") or []:
        try:
            opts = [str(o).strip() for o in q["options"]][:4]
            ans = int(q["answer"])
        except (KeyError, TypeError, ValueError):
            continue
        if len(opts) >= 2 and 0 <= ans < len(opts) and str(q.get("question") or "").strip():
            quiz.append({"question": str(q["question"]).strip(), "options": opts, "answer": ans,
                         "explanation": str(q.get("explanation") or "").strip()})
    if not cards and not quiz:
        raise UserError("The AI could not create study material from this content.",
                        "Try again, or add more content.")
    data = {"flashcards": cards, "quiz": quiz[:10]}
    execute("INSERT INTO study_sets (session_id, lang, content_hash, data, created_at) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (session_id) DO UPDATE SET lang=EXCLUDED.lang, "
            "content_hash=EXCLUDED.content_hash, data=EXCLUDED.data, created_at=EXCLUDED.created_at",
            (session_id, lang, h, Jsonb(data), now()))
    return get_study(session_id)


# --------------------------------------------------------------------------
# Read-only share links
# --------------------------------------------------------------------------

def share_on(session_id: str) -> str:
    import secrets
    s = fetch_one("SELECT share_token FROM sessions WHERE id=%s", (session_id,))
    if not s:
        raise UserError("This session no longer exists.", status=404)
    if s["share_token"]:
        return s["share_token"]
    token = secrets.token_urlsafe(18)
    execute("UPDATE sessions SET share_token=%s WHERE id=%s", (token, session_id))
    return token


def share_off(session_id: str):
    execute("UPDATE sessions SET share_token=NULL WHERE id=%s", (session_id,))


def shared_session(token: str) -> dict:
    s = fetch_one("SELECT id, title, summary, created_at FROM sessions WHERE share_token=%s",
                  (token or "-",))
    if not s:
        raise UserError("This link is not valid any more.",
                        "The owner may have stopped sharing it.", status=404)
    sid = s.pop("id")
    s["items"] = fetch_all("SELECT id, kind, filename, language FROM items WHERE session_id=%s "
                           "AND status='done' ORDER BY created_at", (sid,))
    segs = fetch_all("SELECT s.id, s.item_id, s.text, s.start_s, s.page, s.speaker, i.filename "
                     "FROM segments s JOIN items i ON i.id=s.item_id WHERE s.session_id=%s "
                     "ORDER BY i.created_at, s.idx LIMIT 3000", (sid,))
    for x in segs:
        x["label"] = label(x)
    s["segments"] = segs
    s["answers"] = fetch_all("SELECT id, question, lang, text, general_text, grounded, citations, "
                             "created_at FROM answers WHERE session_id=%s ORDER BY id DESC", (sid,))
    s["study"] = get_study(sid)
    return s


def shared_item_url(token: str, item_id: str) -> str:
    it = fetch_one("SELECT i.id, i.file_key FROM items i JOIN sessions s ON s.id=i.session_id "
                   "WHERE s.share_token=%s AND i.id=%s", (token or "-", item_id))
    if not it or not it["file_key"]:
        raise UserError("This file is not available.", status=404)
    return storage.signed_url(it["file_key"]) or ""


# --------------------------------------------------------------------------
# Live captions: a short piece of a recording, transcribed right away
# --------------------------------------------------------------------------

def caption(filename: str, data: bytes, mime: str) -> str:
    if len(data) < 1500:
        return ""
    segs, _ = ai.transcribe(filename, data, mime or "audio/webm")
    return " ".join(x["text"] for x in segs).strip()
