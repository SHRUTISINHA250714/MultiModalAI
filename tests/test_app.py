"""End-to-end test with a real Postgres+pgvector and mocked AI providers."""
import hashlib, io, json, math, os, struct, subprocess, sys, tempfile, time, wave
from pathlib import Path

TESTS = Path(__file__).resolve().parent
PROJECT = TESTS.parent
sys.path.insert(0, str(TESTS))
from _db import fresh_database
db_url, cleanup = fresh_database()

os.environ.update(DATABASE_URL=db_url, GEMINI_API_KEY="test", GROQ_API_KEY="test",
                  ELEVENLABS_API_KEY="", APP_PASSWORD="pw123", STORAGE_BACKEND="local")
sys.path.insert(0, str(PROJECT))
os.chdir(PROJECT)

from fastapi.testclient import TestClient
from app import ai, config as C
import app.main as main

ORIG = {k: getattr(ai, k) for k in ("groq_transcribe", "gemini_generate", "gemini_embed",
                                    "gemini_tts", "groq_chat")}
calls = []


def fake_generate(prompt, *, system="", json_mode=False, fast=False, media=None):
    calls.append(prompt[:40])
    if "Which language" in prompt:
        return json.dumps({"code": "fr", "confidence": 0.95})
    if "Translate the 'text'" in prompt:
        items = json.loads(prompt.split("\n\n", 1)[1])
        return json.dumps({"translations": [{"id": i["id"], "text": "[EN] " + i["text"]} for i in items]})
    if "Extract ALL text visible" in prompt:
        return json.dumps({"text": "Hello from the screenshot", "description": "A slide"})
    if "Extract all text from this document" in prompt:
        return "=== Page 1 ===\nScanned page text about testing."
    if "Summarize" in prompt:
        return "## Summary\nA test.\n## Key points\n- one\n## Action items\n- None"
    if "List the questions" in prompt:
        return json.dumps({"questions": ["Pouvez-vous vous présenter ?"]})
    if prompt.startswith("Question:"):
        return json.dumps({"grounded": True, "answer": "Regression testing checks old features [1].",
                           "citations": [1, 9], "general_answer": ""})
    if "Translate both fields" in prompt:
        return json.dumps({"answer": "HINDI [1]", "general_answer": ""})
    return "{}"


def fake_embed(texts, task):
    out = []
    for t in texts:
        h = hashlib.sha256(t.encode()).digest()
        out.append([((h[i % 32] / 255) - .5) for i in range(C.EMBEDDING_DIMENSIONS)])
    return out


def silent_wav(seconds=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b"\0\0" * 24000 * seconds)
    return buf.getvalue()


ai.gemini_generate = fake_generate
ai.gemini_embed = fake_embed
ai.gemini_tts = lambda text, voice="": (silent_wav(), "wav")
ai.groq_transcribe = lambda name, data, language="": {"language": "French", "segments": [
    {"start": 0.0, "end": 1.5, "text": "Bonjour, pouvez-vous vous présenter ?"},
    {"start": 1.5, "end": 3.0, "text": "Le test de régression vérifie les anciennes fonctions."}]}

ok = lambda cond, msg: print(("PASS " if cond else "FAIL ") + msg) or bool(cond)
results = []

with TestClient(main.app) as client:
    r = client.get("/api/sessions")
    results.append(ok(r.status_code == 401, "login required without token"))
    r = client.post("/api/login", json={"password": "wrong"})
    results.append(ok(r.status_code == 401 and r.json()["error"]["message"] == "Wrong password.", "wrong password rejected"))
    tok = client.post("/api/login", json={"password": "pw123"}).json()["token"]
    client.headers["Authorization"] = f"Bearer {tok}"

    sid = client.post("/api/sessions", json={"title": "Test"}).json()["id"]

    # files: audio, docx, scanned pdf, image, typed text
    tmp = Path(tempfile.mkdtemp())
    ff = __import__("imageio_ffmpeg").get_ffmpeg_exe()
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    str(tmp / "talk.wav")], check=True)
    import docx
    d = docx.Document(); d.add_paragraph("Regression testing makes sure new changes do not break existing functionality."); d.save(tmp / "notes.docx")
    from pypdf import PdfWriter
    w = PdfWriter(); w.add_blank_page(200, 200); w.write(tmp / "scan.pdf")
    from PIL import Image
    Image.new("RGB", (50, 50), "white").save(tmp / "shot.png")

    files = [("files", (n, open(tmp / n, "rb").read(), m)) for n, m in
             [("talk.wav", "audio/wav"), ("notes.docx", "application/octet-stream"),
              ("scan.pdf", "application/pdf"), ("shot.png", "image/png")]]
    r = client.post(f"/api/sessions/{sid}/items", files=files, data={"text": "Typed note about testing."})
    results.append(ok(r.status_code == 200 and len(r.json()) == 5, f"5 items created ({r.status_code})"))
    r = client.post(f"/api/sessions/{sid}/items", files=[("files", ("virus.exe", b"x", "application/octet-stream"))])
    results.append(ok(r.status_code == 400 and "not a supported" in r.json()["error"]["message"], "unsupported type rejected with hint"))

    for _ in range(60):
        s = client.get(f"/api/sessions/{sid}").json()
        if all(i["status"] in ("done", "failed") for i in s["items"]):
            break
        time.sleep(0.5)
    for i in s["items"]:
        results.append(ok(i["status"] == "done", f"item {i['filename']} -> {i['status']} lang={i['language']} segs={i['segments']} warn={i['warnings']} err={i['error']}"))
    pdf = next(i for i in s["items"] if i["filename"] == "scan.pdf")
    results.append(ok(any("scanned" in w for w in pdf["warnings"]), "scanned-PDF warning shown"))

    segs = client.get(f"/api/sessions/{sid}/segments").json()
    audio_seg = next(x for x in segs if x["start_s"] is not None)
    results.append(ok(audio_seg["label"] == "talk.wav @ 0:00", f"audio label {audio_seg['label']}"))
    r = client.get(f"/api/items/{audio_seg['item_id']}/file")
    results.append(ok(r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and len(r.content) > 1000, "source audio served as mp3"))

    job = client.post(f"/api/sessions/{sid}/translate", json={"lang": "en"}).json()["job_id"]
    for _ in range(40):
        j = client.get(f"/api/jobs/{job}").json()
        if j["status"] in ("done", "failed"): break
        time.sleep(0.3)
    results.append(ok(j["status"] == "done", f"translate job {j['status']} {j['error']}"))
    segs = client.get(f"/api/sessions/{sid}/segments?lang=en").json()
    results.append(ok(all(x["translated"] for x in segs), "every segment translated"))
    results.append(ok(all(x["translated"].startswith("[EN]") for x in segs), "originals preserved, translations separate"))

    r = client.patch(f"/api/segments/{segs[0]['id']}", json={"text": "Edited text"})
    seg0 = next(x for x in client.get(f"/api/sessions/{sid}/segments?lang=en").json() if x["id"] == segs[0]["id"])
    results.append(ok(seg0["text"] == "Edited text" and seg0["translated"] is None, "edit clears stale translation"))

    r = client.get(f"/api/sessions/{sid}/search", params={"q": "régression"}).json()
    results.append(ok(any(x["match"] == "exact" for x in r["result"]), f"search exact hits={len(r['result'])}"))

    r = client.post(f"/api/sessions/{sid}/summary", json={"lang": "en"}).json()
    results.append(ok(r["result"].startswith("## Summary"), "summary"))
    r = client.post(f"/api/sessions/{sid}/questions/extract").json()
    results.append(ok(len(r["result"]) == 1, "questions extracted"))

    r = client.post(f"/api/sessions/{sid}/answers", json={"question": "What is regression testing?", "lang": "en", "mode": "source_only"})
    a = r.json()["result"]
    results.append(ok(r.status_code == 200 and a["grounded"] and len(a["citations"]) == 1, f"grounded answer, bad citation [9] dropped: {a['citations']}"))
    aid = a["id"]
    r = client.post(f"/api/answers/{aid}/translate", json={"lang": "hi"}).json()
    results.append(ok(r["result"]["translations"][0]["text"] == "HINDI [1]", "answer translated"))
    r = client.post(f"/api/answers/{aid}/audio", json={"lang": "hi", "provider": "gemini"})
    au = r.json()["result"]["audio"]
    results.append(ok(r.status_code == 200 and au and au[0]["ext"] == "mp3", f"audio generated and stored as mp3 ({r.status_code})"))
    r = client.get(f"/api/audio/{au[0]['id']}?download=true")
    results.append(ok(r.status_code == 200 and "attachment" in r.headers.get("content-disposition", ""), "audio download"))

    for fmt in ("docx", "txt"):
        r = client.post(f"/api/sessions/{sid}/export", json={"format": fmt, "lang": "en"})
        results.append(ok(r.status_code == 200 and len(r.content) > 200, f"export {fmt} ({len(r.content)} bytes)"))

    # ---------- failure handling ----------
    def raise_(kind):
        def f(*a, **k):
            raise ai.AIError("Gemini", kind, "HTTP 429: quota", model="gemini-x", model_var="GEMINI_MODEL", key_var="GEMINI_API_KEY")
        return f

    # Gemini rate-limited -> falls back to Groq, with a warning
    ai.gemini_generate = raise_("rate_limit")
    ai.groq_chat = lambda p, system="", json_mode=False: json.dumps({"grounded": False, "answer": "Not covered.", "citations": [], "general_answer": ""})
    r = client.post(f"/api/sessions/{sid}/answers", json={"question": "Weather?", "lang": "en", "mode": "source_only"})
    j = r.json()
    results.append(ok(r.status_code == 200 and any("Used Groq" in w for w in j["warnings"]) and not j["result"]["grounded"], f"Gemini->Groq fallback warns: {j['warnings'][:1]}"))

    # Both fail -> clear error with hint
    ai.groq_chat = lambda *a, **k: (_ for _ in ()).throw(ai.AIError("Groq", "invalid_key", "HTTP 401", key_var="GROQ_API_KEY"))
    r = client.post(f"/api/sessions/{sid}/summary", json={"lang": "en", "fresh": True})
    e = r.json()
    results.append(ok(r.status_code == 502 and e["error"]["message"] == "Groq: API key not accepted" and "GROQ_API_KEY" in e["error"]["hint"] and e["warnings"], f"double failure -> {e['error']['message']} | warnings kept"))

    # Model renamed -> model_not_found with the .env variable to change
    ai.gemini_generate = raise_("model_not_found")
    C.GROQ_API_KEY = ""
    r = client.post(f"/api/sessions/{sid}/summary", json={"lang": "en", "fresh": True})
    e = r.json()["error"]
    results.append(ok(r.status_code == 502 and "GEMINI_MODEL" in e["hint"] and "gemini-x" in e["hint"], f"model not found hint: {e['hint'][:80]}"))

    # Rate limit -> 429 with wait hint
    ai.gemini_generate = raise_("rate_limit")
    r = client.post(f"/api/sessions/{sid}/summary", json={"lang": "en", "fresh": True})
    results.append(ok(r.status_code == 429 and "Wait a minute" in r.json()["error"]["hint"], "rate limit -> 429 + wait hint"))

    # Embeddings down -> keyword search still works, with warning
    ai.gemini_embed = lambda *a, **k: (_ for _ in ()).throw(ai.AIError("Gemini", "server", "HTTP 503"))
    client.patch(f"/api/segments/{segs[1]['id']}", json={"text": "regression edited"})
    r = client.get(f"/api/sessions/{sid}/search", params={"q": "regression"}).json()
    results.append(ok(r["result"] and any("keyword search" in w for w in r["warnings"]), "embedding outage -> keyword search + warning"))

    # Transcription fails on a job -> item failed with hint, retry works after fix
    C.GROQ_API_KEY = "test"
    ai.gemini_generate = raise_("model_not_found")
    ai.groq_transcribe = lambda *a: (_ for _ in ()).throw(ai.AIError("Groq", "invalid_key", "HTTP 401", key_var="GROQ_API_KEY"))
    item = client.post(f"/api/sessions/{sid}/items", files=[("files", ("b.wav", open(tmp / "talk.wav", "rb").read(), "audio/wav"))]).json()[0]
    for _ in range(40):
        it = next(i for i in client.get(f"/api/sessions/{sid}").json()["items"] if i["id"] == item["id"])
        if it["status"] in ("done", "failed"): break
        time.sleep(0.3)
    results.append(ok(it["status"] == "failed" and any("GROQ_API_KEY" in w for w in it["warnings"]), f"failed transcription shows hint: {it['error']['message']}"))
    ai.groq_transcribe = lambda name, data, language="": {"language": "English", "segments": [{"start": 0, "end": 1, "text": "Fixed now"}]}
    ai.gemini_embed = fake_embed; ai.gemini_generate = fake_generate
    client.post(f"/api/jobs/{it['job_id']}/retry")
    for _ in range(40):
        it = next(i for i in client.get(f"/api/sessions/{sid}").json()["items"] if i["id"] == item["id"])
        if it["status"] in ("done", "failed"): break
        time.sleep(0.3)
    results.append(ok(it["status"] == "done" and it["language"] == "en", f"retry after fix -> {it['status']} (reused stored audio)"))

    # Real HTTP layer: missing key, and error classification
    for k, v in ORIG.items(): setattr(ai, k, v)
    C.GEMINI_API_KEY = ""
    try:
        ai.gemini_generate("hi"); results.append(ok(False, "missing key"))
    except ai.AIError as e:
        results.append(ok(e.kind == "missing_key" and "GEMINI_API_KEY" in e.hint, "missing Gemini key detected before calling"))
    import httpx
    cases = [(400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, "invalid_key"),
             (404, {"error": {"message": "models/gemini-9 is not found"}}, "model_not_found"),
             (429, {"error": {"message": "Rate limit reached for model"}}, "rate_limit"),
             (429, {"error": {"message": "You exceeded your current quota ... PerDay"}}, "quota"),
             (400, {"error": {"message": "The model `whisper-x` has been decommissioned"}}, "model_not_found"),
             (400, {"error": {"message": "User location is not supported for the API use."}}, "region"),
             (503, {"error": {"message": "overloaded"}}, "server"),
             (401, {"detail": {"status": "quota_exceeded", "message": "quota"}}, "quota")]
    for code, body, want in cases:
        got = ai._classify("X", httpx.Response(code, json=body)).kind
        results.append(ok(got == want, f"classify {code} {str(body)[:45]} -> {got}"))

    C.GEMINI_API_KEY = ""; C.GROQ_API_KEY = ""
    h = client.get("/api/health?force=true").json()
    results.append(ok(h["gemini"]["ok"] is False and h["groq"]["ok"] is False and h["database"]["ok"], "health reports missing keys, DB ok"))

    r = client.delete(f"/api/sessions/{sid}")
    results.append(ok(r.status_code == 200 and client.get(f"/api/sessions/{sid}").status_code == 404, "session delete"))
    if (Path(__file__).resolve().parent.parent / "frontend" / "dist" / "index.html").exists():
        r = client.get("/")
        results.append(ok(r.status_code == 200 and "<div id=\"root\">" in r.text, "React app served at /"))
    else:  # a fresh checkout (CI) has no built frontend; the frontend job builds it
        print("SKIP React app served at / (run npm run build in frontend/ first)")
    r = client.get("/api/nope")
    results.append(ok(r.status_code in (404, 405), "unknown API path is 404"))

print(f"\n{sum(results)}/{len(results)} passed")
cleanup()
sys.exit(0 if all(results) else 1)
