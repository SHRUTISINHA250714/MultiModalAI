"""Serverless (Vercel) mode: jobs run in steps via /run, direct uploads, resumable work."""
import hashlib, io, json, os, subprocess, sys, tempfile, time
from pathlib import Path

TESTS = Path(__file__).resolve().parent
PROJECT = TESTS.parent
sys.path.insert(0, str(TESTS))
from _db import fresh_database
db_url, cleanup = fresh_database()

os.environ.update(DATABASE_URL=db_url, GEMINI_API_KEY="t", GROQ_API_KEY="t", APP_PASSWORD="",
                  STORAGE_BACKEND="local", SERVERLESS="1", AUDIO_CHUNK_MINUTES="1",
                  JOB_BUDGET_SECONDS="1")
sys.path.insert(0, str(PROJECT)); os.chdir(PROJECT)

from fastapi.testclient import TestClient
from app import ai, config as C, storage
import app.main as main

calls = {"stt": 0, "tr": 0}


def slow_stt(name, data, language=""):
    calls["stt"] += 1
    time.sleep(0.6)  # with a 1 s budget, each /run does about 2 chunks
    return {"language": "English", "segments": [{"start": 0, "end": 5, "text": f"chunk {calls['stt']} a"},
                                                  {"start": 30, "end": 35, "text": f"chunk {calls['stt']} b"}]}


def gen(prompt, **k):
    if "Translate the 'text'" in prompt:
        calls["tr"] += 1
        time.sleep(1.1)
        items = json.loads(prompt.split("\n\n", 1)[1])
        return json.dumps({"translations": [{"id": i["id"], "text": "T:" + i["text"]} for i in items]})
    return json.dumps({"code": "en", "confidence": 1})


ai.groq_transcribe = slow_stt
ai.gemini_generate = gen
ai.gemini_embed = lambda texts, task: [[(hashlib.md5(t.encode()).digest()[i % 16] / 255) for i in range(768)] for t in texts]

ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or bool(c)
res = []
with TestClient(main.app) as c:
    cfg = c.get("/api/config").json()
    res.append(ok(cfg["serverless"] and cfg["max_upload_mb"] == 4 and not cfg["direct_upload"], f"config serverless, 4 MB API upload cap: {cfg['max_upload_mb']}"))
    sid = c.post("/api/sessions", json={}).json()["id"]

    tmp = Path(tempfile.mkdtemp())
    ff = __import__("imageio_ffmpeg").get_ffmpeg_exe()
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=290", "-ac", "1", "-b:a", "32k", str(tmp / "long.mp3")], check=True)

    # Direct-upload path (simulated: write to storage where the signed URL would put it)
    C.DIRECT_UPLOAD = True
    storage.signed_upload_url = lambda key: "https://example/upload/" + key
    r = c.post(f"/api/sessions/{sid}/uploads", json={"filename": "long.mp3", "mime": "audio/mpeg", "size": 1000})
    up = r.json()
    res.append(ok(r.status_code == 200 and up["upload_url"].endswith(up["key"]), "signed upload link issued"))
    r = c.post(f"/api/sessions/{sid}/uploads", json={"filename": "big.mp4", "mime": "video/mp4", "size": 999 * 1024 * 1024})
    res.append(ok(r.status_code == 413 and "50 MB" in r.json()["error"]["hint"], "oversize upload refused with storage hint"))
    s = c.get(f"/api/sessions/{sid}").json()
    res.append(ok(s["items"][0]["status"] == "uploading", "item shows 'uploading' until finished"))
    storage.put(up["key"], (tmp / "long.mp3").read_bytes())
    job = c.post(f"/api/items/{up['item_id']}/uploaded").json()["job_id"]

    time.sleep(1.0)
    j = c.get(f"/api/jobs/{job}").json()
    res.append(ok(j["status"] == "queued", "no background thread in serverless mode (job waits for /run)"))

    runs = 0
    while runs < 10:
        runs += 1
        j = c.post(f"/api/jobs/{job}/run").json()
        if j["status"] != "queued":
            break
    segs = c.get(f"/api/sessions/{sid}/segments").json()
    starts = sorted(x["start_s"] for x in segs)
    res.append(ok(j["status"] == "done" and runs >= 2, f"long audio finished over {runs} /run calls"))
    res.append(ok(calls["stt"] == 5 and len(segs) == 10, f"5 chunks transcribed once each, no duplicates ({calls['stt']} calls, {len(segs)} segments)"))
    res.append(ok(starts[:6] == [0, 30, 60, 90, 120, 150], f"timestamps offset per chunk: {starts[:6]}"))
    res.append(ok(not storage._local(up["key"]).exists(), "original upload deleted after compressing"))
    it = c.get(f"/api/sessions/{sid}").json()["items"][0]
    res.append(ok(it["status"] == "done" and it["language"] == "en", f"item done, lang {it['language']}"))
    u = c.get(f"/api/items/{it['id']}/url").json()["url"]
    res.append(ok(u == f"/api/items/{it['id']}/file", "local storage -> media URL via API"))

    # Claim: a second /run on a running job must not run it twice
    j2 = c.post(f"/api/jobs/{job}/run").json()
    res.append(ok(j2["status"] == "done" and calls["stt"] == 5, "finished job is not re-run"))

    # Translation in steps (40 segments per batch; force 3 batches)
    C_batch = [("x " * 10).strip()] * 0
    big = "\n\n".join(f"Paragraph {i} " + "word " * 140 for i in range(12))
    C.DIRECT_UPLOAD = False
    item = c.post(f"/api/sessions/{sid}/items", data={"text": big}).json()[0]
    while c.post(f"/api/jobs/{item['job_id']}/run").json()["status"] == "queued":
        pass
    tj = c.post(f"/api/sessions/{sid}/translate", json={"lang": "fr"}).json()["job_id"]
    runs = 0
    while True:
        runs += 1
        st = c.post(f"/api/jobs/{tj}/run").json()["status"]
        if st != "queued" or runs > 20:
            break
    segs = c.get(f"/api/sessions/{sid}/segments?lang=fr").json()
    res.append(ok(st == "done" and runs >= 2 and all(x["translated"] for x in segs), f"translation finished over {runs} runs, {calls['tr']} batches, all {len(segs)} translated"))

    # Stale "processing" job (function was killed) is picked up again
    from app.db import execute
    sj = c.post(f"/api/sessions/{sid}/translate", json={"lang": "de"}).json()["job_id"]
    execute("UPDATE jobs SET status='processing', updated_at=%s WHERE id=%s", (time.time(), sj))
    res.append(ok(c.post(f"/api/jobs/{sj}/run").json()["status"] == "processing", "recently-active job is not taken over"))
    execute("UPDATE jobs SET updated_at=%s WHERE id=%s", (time.time() - 400, sj))
    st = c.post(f"/api/jobs/{sj}/run").json()["status"]
    res.append(ok(st in ("queued", "done"), f"stale job resumed ({st})"))

    h = c.get("/api/health").json()
    res.append(ok(h["storage"]["ok"] is False and "Vercel" in h["storage"]["problems"][0]["message"], "health: local storage on serverless flagged"))

print(f"\n{sum(res)}/{len(res)} passed")
cleanup()
sys.exit(0 if all(res) else 1)
