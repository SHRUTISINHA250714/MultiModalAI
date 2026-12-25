"""New features: saved-result reuse, auto-retry, per-visitor limit, ask across sessions,
hybrid search, speakers, study sets, share links, live captions, ping, OpenRouter backup."""
import hashlib, io, json, os, sys, time, wave
from pathlib import Path

TESTS = Path(__file__).resolve().parent
PROJECT = TESTS.parent
sys.path.insert(0, str(TESTS))
from _db import fresh_database
db_url, cleanup = fresh_database()

os.environ.update(DATABASE_URL=db_url, GEMINI_API_KEY="t", GROQ_API_KEY="t", ELEVENLABS_API_KEY="",
                  OPENROUTER_API_KEY="", APP_PASSWORD="pw", STORAGE_BACKEND="local", SERVERLESS="1",
                  DAILY_AI_LIMIT="0", HOURLY_LIMIT_PER_USER="0", AUTO_RETRY="2")
sys.path.insert(0, str(PROJECT)); os.chdir(PROJECT)

from fastapi.testclient import TestClient
from app import ai, config as C
from app.db import execute, fetch_one
import app.main as main

calls = []
fail = {"gemini": None}


def fake_generate(prompt, *, system="", json_mode=False, fast=False, media=None):
    if fail["gemini"]:
        raise ai.AIError("Gemini", fail["gemini"], "HTTP 503", model="g")
    calls.append(prompt[:30])
    if "Which language" in prompt:
        hindi = any("\u0900" <= ch <= "\u097f" for ch in prompt)
        return json.dumps({"code": "hi" if hindi else "en", "confidence": 0.99})
    if "Summarize" in prompt:
        return "## Summary\nRelease on Friday."
    if "List the questions" in prompt:
        return json.dumps({"questions": ["When is the release?"]})
    if "Decide who says each line" in prompt:
        n = prompt.split("\n")[-1].split(":")[0]
        return json.dumps({"speakers": [{"id": i, "speaker": "Priya" if i % 2 else "Speaker 1"}
                                        for i in range(int(n) + 1)]})
    if "Create study material" in prompt:
        return json.dumps({"flashcards": [{"front": "Regression testing?", "back": "Checks old features."}],
                           "quiz": [{"question": "When is the release?", "options": ["Mon", "Fri", "Sun", "Never"],
                                     "answer": 1, "explanation": "It moves to Friday."}]})
    if prompt.startswith("Question:"):
        return json.dumps({"grounded": True, "answer": "From the notes [1].", "citations": [1],
                           "general_answer": ""})
    return "{}"


def fake_embed(texts, task):
    return [[((hashlib.sha256(t.encode()).digest()[i % 32] / 255) - .5) for i in range(C.EMBEDDING_DIMENSIONS)]
            for t in texts]


def wav(seconds=2):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 16000 * seconds)
    return buf.getvalue()


stt = {"fail": None}


def fake_stt(name, data, language=""):
    if stt["fail"]:
        raise ai.AIError("Groq", stt["fail"], "HTTP 503")
    return {"language": "English", "segments": [
        {"start": 0, "end": 3, "text": "Hello Priya, when is the release?"},
        {"start": 3, "end": 6, "text": "The release is on Friday."},
        {"start": 6, "end": 9, "text": "Great, thanks."}]}


ai.gemini_generate = fake_generate
ai.gemini_embed = fake_embed
ai.groq_transcribe = fake_stt

ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or bool(c)
res = []

with TestClient(main.app) as c:
    tok = c.post("/api/login", json={"password": "pw"}).json()["token"]
    H = {"Authorization": f"Bearer {tok}"}

    def run_jobs(sid):
        for _ in range(20):
            s = c.get(f"/api/sessions/{sid}", headers=H).json()
            jobs = [i["job_id"] for i in s["items"] if i["job_status"] in ("queued", "processing")]
            jobs += [j["id"] for j in s["jobs"] if j["status"] in ("queued", "processing")]
            if not jobs:
                return s
            for j in jobs:
                c.post(f"/api/jobs/{j}/run", headers=H)
        return s

    # ping is public
    res.append(ok(c.get("/api/ping").json() == {"ok": True}, "ping works without login"))
    res.append(ok(c.head("/api/ping").status_code == 200, "ping answers HEAD (UptimeRobot)"))

    a = c.post("/api/sessions", json={"title": "Team meeting"}, headers=H).json()["id"]
    b = c.post("/api/sessions", json={"title": "Handbook"}, headers=H).json()["id"]
    c.post(f"/api/sessions/{a}/items", files={"files": ("meeting.wav", wav(), "audio/wav")}, headers=H)
    c.post(f"/api/sessions/{b}/items", data={"text": "The handbook says passwords rotate every 90 days."}, headers=H)
    sa, sb = run_jobs(a), run_jobs(b)
    res.append(ok(sa["items"][0]["status"] == "done" and sb["items"][0]["status"] == "done", "both sessions processed"))

    # --- reuse of saved results
    n0 = len(calls)
    r1 = c.post(f"/api/sessions/{a}/answers", json={"question": "When is the release?", "lang": "en"}, headers=H).json()
    n1 = len(calls)
    r2 = c.post(f"/api/sessions/{a}/answers", json={"question": "when is the release?", "lang": "en"}, headers=H).json()
    res.append(ok(n1 > n0 and len(calls) == n1 and r2["result"]["id"] == r1["result"]["id"] and r2["notes"],
                  "same question reuses the saved answer (no AI call)"))
    s1 = c.post(f"/api/sessions/{a}/summary", json={"lang": "en"}, headers=H).json()
    k = len(calls)
    s2 = c.post(f"/api/sessions/{a}/summary", json={"lang": "en"}, headers=H).json()
    res.append(ok(len(calls) == k and s2["notes"] and s2["result"] == s1["result"], "summary reused"))
    c.post(f"/api/sessions/{a}/summary", json={"lang": "hi"}, headers=H)
    res.append(ok(len(calls) == k + 1, "summary in another language is made fresh"))
    seg = c.get(f"/api/sessions/{a}/segments", headers=H).json()[0]
    c.patch(f"/api/segments/{seg['id']}", json={"text": "Hello Priya, when exactly is the release?"}, headers=H)
    r3 = c.post(f"/api/sessions/{a}/answers", json={"question": "When is the release?", "lang": "en"}, headers=H).json()
    res.append(ok(r3["result"]["id"] != r1["result"]["id"] and not r3["notes"], "edited content -> new answer"))
    q1 = c.post(f"/api/sessions/{a}/questions/extract", headers=H).json()
    k = len(calls)
    q2 = c.post(f"/api/sessions/{a}/questions/extract", headers=H).json()
    res.append(ok(len(calls) == k and q2["notes"], "question list reused"))
    aid = r3["result"]["id"]
    c.post(f"/api/answers/{aid}/translate", json={"lang": "hi"}, headers=H)
    k = len(calls)
    t2 = c.post(f"/api/answers/{aid}/translate", json={"lang": "hi"}, headers=H).json()
    res.append(ok(len(calls) == k and t2["notes"], "answer translation reused"))

    # --- hybrid search finds the keyword passage even with meaningless vectors
    hits = c.get(f"/api/sessions/{b}/search?q=rotate", headers=H).json()["result"]
    res.append(ok(hits and "rotate" in hits[0]["text"], "search finds keyword match"))

    # --- ask across all sessions
    g = c.post(f"/api/sessions/{a}/answers", json={"question": "How often do passwords rotate?",
                                                   "lang": "en", "scope": "all"}, headers=H).json()["result"]
    labels = [x["label"] for x in g["citations"]]
    res.append(ok(g["scope"] == "all" and any(l.startswith("Handbook ›") for l in labels) or
                  any("Handbook" in l for l in labels), f"all-sessions answer cites other session: {labels}"))

    # --- speakers
    item = sa["items"][0]["id"]
    sp = c.post(f"/api/items/{item}/speakers", headers=H).json()
    rows = c.get(f"/api/sessions/{a}/segments", headers=H).json()
    res.append(ok(sp["result"]["labelled"] == 3 and rows[1]["speaker"] == "Priya" and sp["warnings"],
                  f"speakers labelled: {sp['result']['speakers']}"))
    exp = c.post(f"/api/sessions/{a}/export", json={"format": "txt", "include": ["transcript"]}, headers=H).text
    res.append(ok("Priya: The release is on Friday." in exp, "export shows speakers"))
    tid = sb["items"][0]["id"]
    res.append(ok(c.post(f"/api/items/{tid}/speakers", headers=H).status_code == 400, "speakers refused for text items"))

    # --- study set
    st = c.post(f"/api/sessions/{a}/study", json={"lang": "en"}, headers=H).json()
    sess = c.get(f"/api/sessions/{a}", headers=H).json()
    res.append(ok(st["result"]["flashcards"] and st["result"]["quiz"][0]["answer"] == 1 and sess["study"],
                  "flashcards and quiz created and stored"))
    k = len(calls)
    st2 = c.post(f"/api/sessions/{a}/study", json={"lang": "en"}, headers=H).json()
    res.append(ok(len(calls) == k and st2["notes"], "study set reused"))

    # --- share links
    token = c.post(f"/api/sessions/{a}/share", headers=H).json()["token"]
    pub = c.get(f"/api/share/{token}")  # no login header
    pj = pub.json()
    res.append(ok(pub.status_code == 200 and pj["title"] == "Team meeting" and pj["segments"] and pj["answers"]
                  and "share_token" not in pj, "shared page readable without login"))
    res.append(ok(c.get(f"/api/sessions/{a}").status_code == 401, "private API still needs login"))
    c.delete(f"/api/sessions/{a}/share", headers=H)
    res.append(ok(c.get(f"/api/share/{token}").status_code == 404, "stopped sharing -> link dead"))

    # --- live captions
    cap = c.post("/api/captions", files={"file": ("c.webm", b"x" * 5000, "audio/webm")}, headers=H).json()
    res.append(ok("release" in cap["result"], "live caption text returned"))

    # --- auto retry after a temporary error
    stt["fail"] = fail["gemini"] = "server"  # both transcription services busy
    iid = c.post(f"/api/sessions/{b}/items", files={"files": ("call.wav", wav(), "audio/wav")}, headers=H).json()[0]
    out = c.post(f"/api/jobs/{iid['job_id']}/run", headers=H).json()
    res.append(ok(out["status"] == "queued" and out["retry_in"] == 60, f"temporary error -> retry in {out.get('retry_in')} s"))
    again = c.post(f"/api/jobs/{iid['job_id']}/run", headers=H).json()
    res.append(ok(again["status"] == "queued" and again["retry_in"] > 0, "not run again before the wait is over"))
    stt["fail"] = fail["gemini"] = None
    execute("UPDATE jobs SET not_before=%s WHERE id=%s", (time.time() - 1, iid["job_id"]))
    done = c.post(f"/api/jobs/{iid['job_id']}/run", headers=H).json()
    res.append(ok(done["status"] == "done" and any("automatically" in w for w in done["warnings"]),
                  "retried automatically and finished"))
    stt["fail"] = "invalid_key"
    iid = c.post(f"/api/sessions/{b}/items", files={"files": ("bad.wav", wav(), "audio/wav")}, headers=H).json()[0]
    bad = c.post(f"/api/jobs/{iid['job_id']}/run", headers=H).json()
    res.append(ok(bad["status"] == "failed", "permanent error (bad key) is not retried"))
    stt["fail"] = None

    # --- better transcripts: wrong language guess, long lines, invented lines, transcribe again
    seen = {}
    hindi = "अरे सर गलती लड़की की नहीं है, लड़की के बाप की है। आगे से कोई नुकसान नहीं, बस एक बार माफ कर दो सर, मा कसम आगे से सिर्फ कमाई।"
    def movie_stt(name, data, language=""):
        seen["language"] = language
        toks = hindi.split()
        return {"language": "Japanese",  # Whisper's guess after music at the start
                "segments": [{"start": 0.0, "end": 30.0, "text": hindi, "no_speech_prob": 0.1, "avg_logprob": -0.3},
                             {"start": 30.0, "end": 34.0, "text": "ご視聴ありがとうございました", "no_speech_prob": 0.9, "avg_logprob": -1.5},
                             {"start": 34.0, "end": 38.0, "text": "प्राप्त प्राप्त प्राप्त", "no_speech_prob": 0.2, "avg_logprob": -0.4}],
                "words": [{"word": w, "start": 12.0 + i * 0.6, "end": 12.5 + i * 0.6} for i, w in enumerate(toks)]}
    ai.groq_transcribe = movie_stt
    mv = c.post(f"/api/sessions/{b}/items", files={"files": ("movie.mp4", wav(40), "video/mp4")}, headers=H).json()[0]
    sm = run_jobs(b)
    it = [i for i in sm["items"] if i["id"] == mv["id"]][0]
    rows = [r for r in c.get(f"/api/sessions/{b}/segments", headers=H).json() if r["item_id"] == mv["id"]]
    res.append(ok(it["status"] == "done" and it["language"] == "hi", f"wrong 'Japanese' guess corrected to {it['language']}"))
    res.append(ok(len(rows) >= 3 and all(r["end_s"] - r["start_s"] <= 9.5 for r in rows),
                  f"30 s line split into {len(rows)} sentence-sized lines"))
    res.append(ok(abs(rows[0]["start_s"] - 12.0) < 0.01, f"first line starts at the first word ({rows[0]['start_s']} s), not at 0"))
    res.append(ok(not any("ご視聴" in r["text"] or "प्राप्त" in r["text"] for r in rows) and any("music" in w for w in it["warnings"]),
                  "invented line over music left out, with a note"))
    again = c.post(f"/api/items/{mv['id']}/transcribe", json={"language": "hi"}, headers=H)
    run_jobs(b)
    it2 = [i for i in c.get(f"/api/sessions/{b}", headers=H).json()["items"] if i["id"] == mv["id"]][0]
    res.append(ok(again.status_code == 200 and seen["language"] == "hi" and it2["status"] == "done"
                  and it2["language"] == "hi", "transcribe again with a chosen language"))
    res.append(ok(c.post(f"/api/items/{mv['id']}/transcribe", json={"language": "xx"}, headers=H).status_code == 400
                  and c.post(f"/api/items/{tid}/transcribe", json={}, headers=H).status_code == 400,
                  "transcribe again refuses bad language and text items"))
    ai.groq_transcribe = fake_stt

    # --- OpenRouter as a third backup
    C.OPENROUTER_API_KEY, C.OPENROUTER_MODEL = "or", "free/model:free"
    fail["gemini"] = "server"
    ai.groq_chat = lambda *a, **k: (_ for _ in ()).throw(ai.AIError("Groq", "rate_limit", "HTTP 429"))
    ai.openrouter_chat = lambda p, system="", json_mode=False: "## Summary\nBackup worked."
    s3 = c.post(f"/api/sessions/{b}/summary", json={"lang": "en", "fresh": True}, headers=H).json()
    res.append(ok("Backup worked" in s3["result"] and any("OpenRouter" in w for w in s3["warnings"]),
                  "Gemini and Groq down -> OpenRouter answers"))
    fail["gemini"] = None
    C.OPENROUTER_API_KEY = ""

    # --- per-visitor hourly limit
    C.HOURLY_LIMIT_PER_USER = 2
    codes = [c.post(f"/api/sessions/{b}/summary", json={"lang": "en"}, headers=H).status_code for _ in range(3)]
    last = c.post(f"/api/sessions/{b}/summary", json={"lang": "en"}, headers=H).json()
    res.append(ok(codes == [200, 200, 429] and last["error"]["kind"] == "user_limit", f"hourly limit per visitor: {codes}"))
    C.HOURLY_LIMIT_PER_USER = 0

print(f"\n{sum(res)}/{len(res)} passed")
cleanup()
sys.exit(0 if all(res) else 1)
