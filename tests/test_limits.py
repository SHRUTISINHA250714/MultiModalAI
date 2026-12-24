import json, os, sys, time
from pathlib import Path
TESTS = Path(__file__).resolve().parent
PROJECT = TESTS.parent
sys.path.insert(0, str(TESTS))
from _db import fresh_database
db_url, cleanup = fresh_database()
os.environ.update(DATABASE_URL=db_url, GEMINI_API_KEY="t", GROQ_API_KEY="", APP_PASSWORD="",
                  STORAGE_BACKEND="local", DAILY_AI_LIMIT="3", RETENTION_DAYS="30", CRON_SECRET="cs")
sys.path.insert(0, str(PROJECT)); os.chdir(PROJECT)
from fastapi.testclient import TestClient
from app import ai
import app.main as main
import httpx

posts = []
def fake_httpx_request(method, url, **kw):
    posts.append(url)
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "## Summary\nok"}]}, "finishReason": "STOP"}]},
                          request=httpx.Request(method, url))
ai.httpx.request = fake_httpx_request
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or bool(c)
res = []
with TestClient(main.app) as c:
    sid = c.post("/api/sessions", json={}).json()["id"]
    c.post(f"/api/sessions/{sid}/items", data={"text": "hello world text"})
    time.sleep(3)
    from app.db import execute, fetch_one
    execute("DELETE FROM usage")
    codes = [c.post(f"/api/sessions/{sid}/summary", json={"lang": "en", "fresh": True}).status_code for _ in range(4)]
    r = c.post(f"/api/sessions/{sid}/summary", json={"lang": "en", "fresh": True})
    res.append(ok(codes[:3] == [200, 200, 200] and codes[3] == 429, f"limit of 3 enforced: {codes}"))
    e = r.json()["error"]
    res.append(ok(e["message"] == "App: Daily usage limit reached" and "midnight UTC" in e["hint"], e["message"]))
    h = c.get("/api/health").json()["usage"]
    res.append(ok(h["used"] == 3 and h["limit"] == 3 and h["ok"] is False, f"health usage {h}"))
    # cron: secret required, deletes old sessions
    res.append(ok(c.get("/api/cron/daily").status_code == 401, "cron rejects missing secret"))
    old = c.post("/api/sessions", json={"title": "old"}).json()["id"]
    execute("UPDATE sessions SET created_at=%s WHERE id=%s", (time.time() - 40 * 86400, old))
    r = c.get("/api/cron/daily", headers={"Authorization": "Bearer cs"}).json()
    res.append(ok(r["database"] == "ok" and r["storage"] == "local storage" and r["deleted_old_sessions"] == 1, f"cron result {r}"))
    res.append(ok(fetch_one("SELECT 1 AS x FROM sessions WHERE id=%s", (old,)) is None and fetch_one("SELECT 1 AS x FROM sessions WHERE id=%s", (sid,)), "only the old session was deleted"))
print(f"{sum(res)}/{len(res)} passed")
cleanup()
sys.exit(0 if all(res) else 1)
