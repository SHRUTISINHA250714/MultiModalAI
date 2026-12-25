"""The web API. It also serves the built React app, so one URL runs everything."""
import hashlib
import hmac
import logging
import shutil
import time
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, db, pipeline, storage, usage
from . import config as C
from .db import Jsonb, execute, fetch_all, fetch_one, new_id, now
from .pipeline import UserError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")

app = FastAPI(title="EchoLens")
ai.set_request_counter(usage.count_ai_request)

if C.ON_VERCEL:
    # Vercel's rewrite may hand the function a path without the /api prefix; add it back.
    @app.middleware("http")
    async def _api_prefix(request: Request, call_next):
        path = request.scope["path"]
        if not path.startswith("/api/"):
            request.scope["path"] = "/api" + (path if path.startswith("/") else "/" + path)
        return await call_next(request)


@app.on_event("startup")
def startup():
    try:
        db.init()
    except Exception as e:  # keep the app up so the screen can show the problem
        log.error("Database connection failed: %s", e)  # retried on the next request
    storage.init()


# --------------------------------------------------------------------------
# Errors: every failure returns {"error": {...}, "warnings": [...]}
# --------------------------------------------------------------------------

def _err(status, err, warnings=None):
    return JSONResponse(status_code=status, content={"error": err, "warnings": warnings or []})


@app.exception_handler(ai.AIError)
async def _ai_error(_, e: ai.AIError):
    return _err(429 if e.kind in ("rate_limit", "quota", "daily_limit", "user_limit") else 502, e.to_dict(),
                getattr(e, "warnings", []))


@app.exception_handler(UserError)
async def _user_error(_, e: UserError):
    return _err(e.status, e.to_dict(), getattr(e, "warnings", []))


@app.exception_handler(storage.StorageError)
async def _storage_error(_, e):
    return _err(502, e.to_dict())


@app.exception_handler(db.DatabaseNotConfigured)
async def _no_db(_, e):
    return _err(503, e.to_dict())


@app.exception_handler(Exception)
async def _other(_, e: Exception):
    log.exception("Unhandled error")
    msg = str(e)
    if "connection" in msg.lower() or "pool" in msg.lower() or "ssl" in msg.lower():
        return _err(503, {"provider": "Database", "kind": "database",
                          "message": "Database connection problem", "detail": msg[:300],
                          "hint": "Check DATABASE_URL. Free databases (Neon) sleep when idle; "
                                  "wait a few seconds and press Retry."})
    return _err(500, ai.error_dict(e))


def with_warnings(fn, *args, **kw):
    """Run an AI action and attach any fallback warnings (and good-news notes) to the reply."""
    ai.start_warnings()
    try:
        result = fn(*args, **kw)
    except Exception as e:
        e.warnings = ai.take_warnings()  # error handlers run on another thread
        ai.take_notes()
        raise
    return {"result": result, "warnings": ai.take_warnings(), "notes": ai.take_notes()}


def _client(request: Request) -> str:
    """An anonymous id for the visitor (a hash of the IP address), for the hourly limit."""
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or \
        (request.client.host if request.client else "")
    return hashlib.sha256(f"{C.SECRET_KEY}|{ip}".encode()).hexdigest()[:24]


def ai_action(request: Request):
    """Dependency for routes that use AI: applies the per-visitor hourly limit."""
    usage.count_client_action(_client(request))


# --------------------------------------------------------------------------
# Login (one shared password, set in APP_PASSWORD)
# --------------------------------------------------------------------------

def _sign(exp: int) -> str:
    return hmac.new(C.SECRET_KEY.encode(), f"{exp}".encode(), hashlib.sha256).hexdigest()


def require_login(request: Request):
    if not C.APP_PASSWORD:
        return
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.query_params.get("t", "")
    try:
        exp, sig = token.split(".", 1)
        if int(exp) > time.time() and hmac.compare_digest(sig, _sign(int(exp))):
            return
    except ValueError:
        pass
    raise HTTPException(401, "Please log in again.")


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
def login(body: LoginIn):
    if not C.APP_PASSWORD:
        return {"token": ""}
    if not hmac.compare_digest(body.password.encode(), C.APP_PASSWORD.encode()):
        time.sleep(1)
        raise UserError("Wrong password.", status=401)
    exp = int(time.time()) + C.LOGIN_DAYS * 86400
    return {"token": f"{exp}.{_sign(exp)}"}


@app.get("/api/config")
def public_config():
    return {"auth_required": bool(C.APP_PASSWORD), "languages": C.LANGUAGES,
            "tts_provider": C.TTS_PROVIDER, "gemini_voices": ai.GEMINI_VOICES,
            "elevenlabs": bool(C.ELEVENLABS_API_KEY), "max_upload_mb": C.MAX_UPLOAD_MB,
            "serverless": C.SERVERLESS, "direct_upload": C.DIRECT_UPLOAD}


auth = [Depends(require_login)]
limited = [Depends(require_login), Depends(ai_action)]


@app.get("/api/health", dependencies=auth)
def health(force: bool = False):
    out = ai.health(force)
    problem = db.check()
    out["database"] = {"ok": problem is None, "problems": [problem] if problem else []}
    probs = []
    if C.STORAGE_BACKEND == "supabase" and not (C.SUPABASE_URL and C.SUPABASE_SERVICE_KEY):
        probs.append({"message": "Supabase Storage is not configured",
                      "hint": "Set SUPABASE_URL and SUPABASE_SERVICE_KEY, or use "
                              "STORAGE_BACKEND=local."})
    if C.STORAGE_BACKEND == "local" and C.SERVERLESS:
        probs.append({"message": "Supabase Storage is required on Vercel",
                      "hint": "Vercel cannot keep files and limits uploads to 4 MB. Set "
                              "STORAGE_BACKEND=supabase, SUPABASE_URL and SUPABASE_SERVICE_KEY "
                              "in the Vercel project settings, then redeploy."})
    elif C.STORAGE_BACKEND == "local" and C.ON_RENDER:
        probs.append({"message": "Files are stored on the server's temporary disk",
                      "hint": "They are deleted when the free server restarts. Set "
                              "STORAGE_BACKEND=supabase to keep them."})
    out["storage"] = {"ok": not probs, "problems": probs}
    u = usage.today()
    out["usage"] = {"ok": not (u["limit"] and u["used"] >= u["limit"]), "used": u["used"],
                    "limit": u["limit"], "problems": [] if not (u["limit"] and u["used"] >= u["limit"])
                    else [{"message": "Today's AI request limit is used up",
                           "hint": ai.HINTS["daily_limit"]}]}
    if not C.APP_PASSWORD and (C.ON_RENDER or C.ON_VERCEL):
        out["security"] = {"ok": False, "problems": [{
            "message": "No password is set",
            "hint": "Anyone with the link can use your API keys. Set APP_PASSWORD."}]}
    return out


@app.get("/api/usage", dependencies=auth)
def usage_today():
    return usage.today()


@app.api_route("/api/ping", methods=["GET", "HEAD"])  # UptimeRobot checks with HEAD
def ping():
    """Public uptime check (for UptimeRobot and similar). Reveals nothing private."""
    try:
        fetch_one("SELECT 1 AS ok")
    except Exception:
        return JSONResponse(status_code=503, content={"ok": False, "database": "down"})
    return {"ok": True}


# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------

class SessionIn(BaseModel):
    title: str = ""


@app.get("/api/sessions", dependencies=auth)
def list_sessions():
    return fetch_all("SELECT s.id, s.title, s.created_at, "
                     "(SELECT count(*) FROM items i WHERE i.session_id=s.id) AS items "
                     "FROM sessions s ORDER BY created_at DESC LIMIT 200")


@app.post("/api/sessions", dependencies=auth)
def create_session(body: SessionIn):
    sid = new_id()
    title = body.title.strip() or time.strftime("Session %d %b %Y, %H:%M")
    execute("INSERT INTO sessions (id, title, created_at) VALUES (%s,%s,%s)", (sid, title, now()))
    return fetch_one("SELECT * FROM sessions WHERE id=%s", (sid,))


def _session(sid: str) -> dict:
    s = fetch_one("SELECT * FROM sessions WHERE id=%s", (sid,))
    if not s:
        raise UserError("This session no longer exists.", status=404)
    return s


@app.get("/api/sessions/{sid}", dependencies=auth)
def get_session(sid: str):
    s = _session(sid)
    s["items"] = fetch_all(
        "SELECT i.id, i.kind, i.filename, i.status, i.error, i.warnings, i.language, "
        "i.created_at, (i.file_key IS NOT NULL) AS has_file, "
        "(SELECT count(*) FROM segments g WHERE g.item_id=i.id) AS segments, "
        "j.id AS job_id, j.status AS job_status FROM items i LEFT JOIN LATERAL ("
        "SELECT id, status FROM jobs WHERE item_id=i.id ORDER BY created_at DESC LIMIT 1) j "
        "ON true WHERE i.session_id=%s ORDER BY i.created_at", (sid,))
    s["jobs"] = fetch_all("SELECT id, type, params, status, error, warnings FROM jobs "
                          "WHERE session_id=%s AND item_id IS NULL ORDER BY created_at DESC "
                          "LIMIT 5", (sid,))
    s["questions"] = fetch_all("SELECT * FROM questions WHERE session_id=%s ORDER BY id", (sid,))
    s["answers"] = [pipeline.get_answer(a["id"]) for a in fetch_all(
        "SELECT id FROM answers WHERE session_id=%s ORDER BY id DESC", (sid,))]
    s["translated_langs"] = [r["lang"] for r in fetch_all(
        "SELECT DISTINCT t.lang FROM translations t JOIN segments g ON g.id=t.segment_id "
        "WHERE g.session_id=%s", (sid,))]
    s["study"] = pipeline.get_study(sid)
    for k in ("summary_hash", "questions_hash"):
        s.pop(k, None)
    return s


@app.patch("/api/sessions/{sid}", dependencies=auth)
def rename_session(sid: str, body: SessionIn):
    _session(sid)
    execute("UPDATE sessions SET title=%s WHERE id=%s", (body.title.strip() or "Untitled", sid))
    return {"ok": True}


@app.delete("/api/sessions/{sid}", dependencies=auth)
def delete_session(sid: str):
    pipeline.delete_session(sid)
    return {"ok": True}


@app.get("/api/cron/daily")
def daily_job(request: Request):
    """Run once a day by Vercel Cron (see vercel.json): keeps the free database and
    storage active, and deletes sessions older than RETENTION_DAYS."""
    if C.CRON_SECRET and not hmac.compare_digest(
            request.headers.get("authorization", ""), f"Bearer {C.CRON_SECRET}"):
        raise HTTPException(401, "Not allowed")
    out = {}
    try:
        fetch_one("SELECT 1 AS ok")
        out["database"] = "ok"
    except Exception as e:
        out["database"] = f"failed: {str(e)[:200]}"
    try:
        out["storage"] = storage.ping()
    except storage.StorageError as e:
        out["storage"] = f"failed: {e.detail[:200]}"
    try:
        out["deleted_old_sessions"] = pipeline.delete_old_sessions()
    except Exception as e:
        out["deleted_old_sessions"] = f"failed: {str(e)[:200]}"
    log.info("Daily job: %s", out)
    return out


# --------------------------------------------------------------------------
# Items (uploads, recordings, screenshots, typed text)
# --------------------------------------------------------------------------

def _add_item(sid, kind, filename, mime, path: Path) -> dict:
    iid = new_id()
    execute("INSERT INTO items (id, session_id, kind, filename, mime, status, created_at) "
            "VALUES (%s,%s,%s,%s,%s,'queued',%s)", (iid, sid, kind, filename, mime, now()))
    final = C.INCOMING_DIR / f"{iid}{path.suffix}"
    shutil.move(str(path), final)
    job = pipeline.submit("process_item", sid, {"item_id": iid, "incoming": str(final)}, iid)
    return {"id": iid, "job_id": job}


@app.post("/api/sessions/{sid}/items", dependencies=limited)
async def add_items(sid: str, files: list[UploadFile] = File(default=[]), text: str = Form("")):
    _session(sid)
    created, limit = [], C.MAX_UPLOAD_MB * 1024 * 1024
    for f in files:
        name = Path(f.filename or "upload").name
        kind = pipeline.detect_kind(name, f.content_type or "")
        tmp = C.INCOMING_DIR / f"tmp_{new_id()}{Path(name).suffix.lower()}"
        size = 0
        with tmp.open("wb") as out:
            while chunk := await f.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    out.close()
                    tmp.unlink(missing_ok=True)
                    raise UserError(f"'{name}' is larger than {C.MAX_UPLOAD_MB} MB.",
                                    "Upload a shorter file, or raise MAX_UPLOAD_MB in .env.", 413)
                out.write(chunk)
        if size == 0:
            tmp.unlink(missing_ok=True)
            raise UserError(f"'{name}' is empty.")
        created.append(_add_item(sid, kind, name, f.content_type or "", tmp))
    if text.strip():
        tmp = C.INCOMING_DIR / f"tmp_{new_id()}.txt"
        tmp.write_text(text, encoding="utf-8")
        title = (text.strip().split("\n")[0][:40] or "Typed text") + ".txt"
        created.append(_add_item(sid, "text", title, "text/plain", tmp))
    if not created:
        raise UserError("Nothing was submitted.", "Choose a file or type some text.")
    return created


class UploadIn(BaseModel):
    filename: str
    mime: str = ""
    size: int = 0


@app.post("/api/sessions/{sid}/uploads", dependencies=limited)
def start_upload(sid: str, body: UploadIn):
    """Step 1 of a direct upload: returns a link the browser uploads the file to."""
    _session(sid)
    if not C.DIRECT_UPLOAD:
        raise UserError("Direct upload needs STORAGE_BACKEND=supabase.")
    name = Path(body.filename).name or "upload"
    kind = pipeline.detect_kind(name, body.mime)
    if body.size > C.MAX_UPLOAD_MB * 1024 * 1024:
        raise UserError(f"'{name}' is larger than {C.MAX_UPLOAD_MB} MB.",
                        "Supabase's free tier stores files up to 50 MB. Upload a shorter file, "
                        "or compress it first.", 413)
    iid = new_id()
    key = f"{sid}/{iid}/upload_{pipeline._safe(name)}"
    url = storage.signed_upload_url(key)
    execute("INSERT INTO items (id, session_id, kind, filename, mime, status, created_at) "
            "VALUES (%s,%s,%s,%s,%s,'uploading',%s)", (iid, sid, kind, name, body.mime, now()))
    return {"item_id": iid, "upload_url": url, "key": key}


@app.post("/api/items/{iid}/uploaded", dependencies=auth)
def finish_upload(iid: str):
    """Step 2 of a direct upload: the file is in storage, so start processing it."""
    it = fetch_one("SELECT * FROM items WHERE id=%s", (iid,))
    if not it:
        raise UserError("This item no longer exists.", status=404)
    key = f"{it['session_id']}/{iid}/upload_{pipeline._safe(it['filename'])}"
    job = pipeline.submit("process_item", it["session_id"], {"item_id": iid, "upload_key": key},
                          iid)
    return {"id": iid, "job_id": job}


class ItemPatch(BaseModel):
    language: str


@app.patch("/api/items/{iid}", dependencies=auth)
def set_item_language(iid: str, body: ItemPatch):
    execute("UPDATE items SET language=%s WHERE id=%s", (body.language or None, iid))
    return {"ok": True}


@app.delete("/api/items/{iid}", dependencies=auth)
def delete_item(iid: str):
    it = fetch_one("SELECT file_key FROM items WHERE id=%s", (iid,))
    if it:
        storage.delete([it["file_key"]])
        execute("DELETE FROM items WHERE id=%s", (iid,))
    return {"ok": True}


@app.get("/api/items/{iid}/file", dependencies=auth)
def item_file(iid: str):
    it = fetch_one("SELECT * FROM items WHERE id=%s", (iid,))
    if not it or not it["file_key"]:
        raise UserError("The source file is not available.", status=404)
    data = storage.get(it["file_key"])
    mime = "audio/mpeg" if it["kind"] in ("audio", "video") else (it["mime"] or
                                                                   "application/octet-stream")
    return Response(data, media_type=mime)


@app.get("/api/items/{iid}/url", dependencies=auth)
def item_url(iid: str):
    """A link to play the source. Supabase gives a signed link (supports seeking)."""
    it = fetch_one("SELECT file_key FROM items WHERE id=%s", (iid,))
    if not it or not it["file_key"]:
        raise UserError("The source file is not available.", status=404)
    return {"url": storage.signed_url(it["file_key"]) or f"/api/items/{iid}/file"}


@app.post("/api/jobs/{jid}/run", dependencies=auth)
def run_job(jid: str):
    """Serverless hosts: the browser calls this to run (the next part of) a job."""
    return pipeline.run_job(jid, budget=C.JOB_BUDGET_SECONDS)


@app.get("/api/jobs/{jid}", dependencies=auth)
def get_job(jid: str):
    j = fetch_one("SELECT id, type, status, error, warnings, item_id FROM jobs WHERE id=%s",
                  (jid,))
    if not j:
        raise UserError("Job not found.", status=404)
    return j


@app.post("/api/jobs/{jid}/retry", dependencies=auth)
def retry_job(jid: str):
    return {"job_id": pipeline.retry(jid)}


# --------------------------------------------------------------------------
# Transcript and translation
# --------------------------------------------------------------------------

@app.get("/api/sessions/{sid}/segments", dependencies=auth)
def segments(sid: str, lang: str = ""):
    rows = fetch_all(
        "SELECT s.id, s.item_id, s.idx, s.text, s.start_s, s.end_s, s.page, s.speaker, i.filename, "
        "i.kind, "
        "i.language, t.text AS translated FROM segments s JOIN items i ON i.id=s.item_id "
        "LEFT JOIN translations t ON t.segment_id=s.id AND t.lang=%s "
        "WHERE s.session_id=%s ORDER BY i.created_at, s.idx", (lang, sid))
    for r in rows:
        r["label"] = pipeline.label(r)
    return rows


class SegmentPatch(BaseModel):
    text: str


@app.patch("/api/segments/{seg_id}", dependencies=auth)
def edit_segment(seg_id: int, body: SegmentPatch):
    if not body.text.strip():
        raise UserError("The text cannot be empty.")
    with db.db() as con:
        con.execute("UPDATE segments SET text=%s, embedding=NULL WHERE id=%s",
                    (body.text.strip(), seg_id))
        # Old translations no longer match the edited text.
        con.execute("DELETE FROM translations WHERE segment_id=%s", (seg_id,))
    return {"ok": True, "note": "Translations of this line were cleared. Translate again to update."}


class LangIn(BaseModel):
    lang: str


@app.post("/api/sessions/{sid}/translate", dependencies=limited)
def translate(sid: str, body: LangIn):
    _session(sid)
    if body.lang not in C.LANGUAGES:
        raise UserError("Unsupported language.")
    return {"job_id": pipeline.submit("translate", sid, {"lang": body.lang})}


# --------------------------------------------------------------------------
# Search, summary, questions, answers
# --------------------------------------------------------------------------

@app.get("/api/sessions/{sid}/search", dependencies=auth)
def search(sid: str, q: str):
    if not q.strip():
        raise UserError("Type something to search for.")
    return with_warnings(pipeline.search, sid, q.strip())


class FreshLangIn(BaseModel):
    lang: str = "en"
    fresh: bool = False


@app.post("/api/sessions/{sid}/summary", dependencies=limited)
def summary(sid: str, body: FreshLangIn):
    return with_warnings(pipeline.summarize, sid, body.lang, body.fresh)


@app.post("/api/sessions/{sid}/questions/extract", dependencies=limited)
def extract(sid: str):
    return with_warnings(pipeline.extract_questions, sid)


class AskIn(BaseModel):
    question: str
    lang: str = "en"
    mode: str = "source_only"
    scope: str = "session"  # session | all


@app.post("/api/sessions/{sid}/answers", dependencies=limited)
def ask(sid: str, body: AskIn):
    _session(sid)
    out = with_warnings(pipeline.answer, sid, body.question, body.lang, body.mode, body.scope)
    if not out["notes"]:  # a reused answer keeps its own warnings
        execute("UPDATE answers SET warnings=%s WHERE id=%s",
                (Jsonb(out["warnings"]), out["result"]["id"]))
        out["result"]["warnings"] = out["warnings"]
    return out


@app.delete("/api/answers/{aid}", dependencies=auth)
def delete_answer(aid: int):
    storage.delete([r["file_key"] for r in fetch_all(
        "SELECT file_key FROM audio_files WHERE answer_id=%s", (aid,))])
    execute("DELETE FROM answers WHERE id=%s", (aid,))
    return {"ok": True}


@app.post("/api/answers/{aid}/translate", dependencies=limited)
def translate_answer(aid: int, body: LangIn):
    return with_warnings(pipeline.translate_answer, aid, body.lang)


class AudioIn(BaseModel):
    lang: str = ""
    provider: str = ""
    voice: str = ""


@app.post("/api/answers/{aid}/audio", dependencies=limited)
def answer_audio(aid: int, body: AudioIn):
    return with_warnings(pipeline.make_audio, aid, body.lang, body.provider, body.voice)


@app.get("/api/audio/{audio_id}", dependencies=auth)
def get_audio(audio_id: int, download: bool = False):
    f = fetch_one("SELECT * FROM audio_files WHERE id=%s", (audio_id,))
    if not f or not f["file_key"]:
        raise UserError("Audio not found.", status=404)
    data = storage.get(f["file_key"])
    headers = {"Content-Disposition": f'attachment; filename="answer_{audio_id}.{f["ext"]}"'} \
        if download else {}
    return Response(data, media_type="audio/mpeg" if f["ext"] == "mp3" else "audio/wav",
                    headers=headers)


@app.get("/api/audio/{audio_id}/url", dependencies=auth)
def audio_url(audio_id: int, download: bool = False):
    f = fetch_one("SELECT * FROM audio_files WHERE id=%s", (audio_id,))
    if not f or not f["file_key"]:
        raise UserError("Audio not found.", status=404)
    name = f"answer_{audio_id}.{f['ext']}" if download else ""
    return {"url": storage.signed_url(f["file_key"], name)
            or f"/api/audio/{audio_id}{'?download=true' if download else ''}"}


@app.get("/api/voices", dependencies=auth)
def voices(provider: str = "gemini"):
    if provider == "elevenlabs":
        return with_warnings(ai.eleven_voices)
    return {"result": [{"id": v, "name": v} for v in ai.GEMINI_VOICES], "warnings": []}


# --------------------------------------------------------------------------
# Speakers, study, sharing, live captions
# --------------------------------------------------------------------------

@app.post("/api/items/{iid}/speakers", dependencies=limited)
def speakers(iid: str):
    return with_warnings(pipeline.label_speakers, iid)


@app.delete("/api/items/{iid}/speakers", dependencies=auth)
def clear_speakers(iid: str):
    pipeline.clear_speakers(iid)
    return {"ok": True}


class TranscribeIn(BaseModel):
    language: str = ""  # "" = detect automatically


@app.post("/api/items/{iid}/transcribe", dependencies=limited)
def transcribe_again(iid: str, body: TranscribeIn):
    """Transcribe a recording again, optionally forcing its language (fixes a wrong guess
    or the wrong script, e.g. Hindi written in Urdu letters)."""
    it = fetch_one("SELECT * FROM items WHERE id=%s", (iid,))
    if not it:
        raise UserError("This item no longer exists.", status=404)
    if it["kind"] not in ("audio", "video"):
        raise UserError("Only recordings (audio or video) can be transcribed again.")
    if not it["file_key"]:
        raise UserError("The recording's file is no longer stored.",
                        "Delete this item and upload the file again.")
    lang = (body.language or "").lower()
    if lang and lang not in C.LANGUAGES:
        raise UserError(f"Unknown language '{body.language}'.")
    job = pipeline.submit("process_item", it["session_id"], {"item_id": iid, "force_lang": lang},
                          iid)
    return {"id": iid, "job_id": job}


@app.post("/api/sessions/{sid}/study", dependencies=limited)
def study(sid: str, body: FreshLangIn):
    _session(sid)
    return with_warnings(pipeline.make_study, sid, body.lang, body.fresh)


@app.post("/api/sessions/{sid}/share", dependencies=auth)
def share_on(sid: str):
    return {"token": pipeline.share_on(sid)}


@app.delete("/api/sessions/{sid}/share", dependencies=auth)
def share_off(sid: str):
    pipeline.share_off(sid)
    return {"ok": True}


@app.get("/api/share/{token}")
def shared(token: str):
    """Public, read-only view of a shared session (no login)."""
    return pipeline.shared_session(token)


@app.get("/api/share/{token}/items/{iid}/url")
def shared_item_url(token: str, iid: str):
    url = pipeline.shared_item_url(token, iid)
    if not url:
        raise UserError("Playback of shared files needs cloud storage (Supabase).", status=404)
    return {"url": url}


@app.post("/api/captions", dependencies=auth)
async def captions(file: UploadFile = File(...)):
    """Live captions: transcribe a short piece of a recording (a few seconds)."""
    data = await file.read()
    if len(data) > 4 * 1024 * 1024:
        raise UserError("This caption piece is too large.")
    return with_warnings(pipeline.caption, file.filename or "caption.webm", data,
                         file.content_type or "audio/webm")


class ExportIn(BaseModel):
    format: str = "docx"
    lang: str = ""
    include: list[str] = ["transcript", "translation", "summary", "answers"]


@app.post("/api/sessions/{sid}/export", dependencies=auth)
def export(sid: str, body: ExportIn):
    data, name, mime = pipeline.export(sid, body.format, body.lang, body.include)
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --------------------------------------------------------------------------
# The React app (built into frontend/dist)
# --------------------------------------------------------------------------

if C.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=C.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        f = (C.FRONTEND_DIST / path).resolve()
        if path and f.is_file() and C.FRONTEND_DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(C.FRONTEND_DIST / "index.html")
