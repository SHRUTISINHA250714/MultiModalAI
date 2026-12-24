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
            "(status='queued' OR (status='processing' AND updated_at < %s)) RETURNING *",
            (now(), jid, now() - STALE_SECONDS)).fetchone()
        if job and job["item_id"]:
            con.execute("UPDATE items SET status='processing' WHERE id=%s", (job["item_id"],))
    if not job:
        return fetch_one("SELECT id, status, error, warnings FROM jobs WHERE id=%s", (jid,)) \
            or {"id": jid, "status": "missing", "error": None, "warnings": []}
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
    with db() as con:
        con.execute("UPDATE jobs SET status=%s, error=%s, warnings=%s, params=%s, updated_at=%s "
                    "WHERE id=%s", (status, Jsonb(err) if err else None, Jsonb(warnings),
                                    Jsonb(params), now(), jid))
        if job["item_id"]:
            con.execute("UPDATE items SET status=%s, error=%s, warnings=%s WHERE id=%s",
                        ("processing" if status == "queued" else status,
                         Jsonb(err) if err else None, Jsonb(warnings), job["item_id"]))
    return {"id": jid, "status": status, "error": err, "warnings": warnings}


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
    lang = params.get("lang_hint") or ""
    done = fetch_one("SELECT count(*) AS n FROM segments WHERE item_id=%s", (item_id,))["n"]
    for i in range(start, len(chunks)):
        if i > start and out_of_time():
            raise NeedsMoreTime({**params, "next_chunk": i, "lang_hint": lang})
        try:
            part, part_lang = ai.transcribe(chunks[i].name, chunks[i].read_bytes(), "audio/mpeg")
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
                 next_chunk: int = 0, lang_hint: str = ""):
    params = {"item_id": item_id, "incoming": incoming, "upload_key": upload_key}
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


def _detect_language(item_id: str, hint: str):
    code = NAME_TO_CODE.get((hint or "").lower()) or (hint if hint in C.LANGUAGES else "")
    if not code:
        segs = fetch_all("SELECT text FROM segments WHERE item_id=%s ORDER BY idx LIMIT 40",
                         (item_id,))
        sample = " ".join(s["text"] for s in segs)[:2500]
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


def label(s: dict) -> str:
    if s.get("start_s") is not None:
        t = int(s["start_s"])
        return f"{s['filename']} @ {t // 3600:d}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 \
            else f"{s['filename']} @ {t // 60:d}:{t % 60:02d}"
    if s.get("page"):
        return f"{s['filename']}, page {s['page']}"
    return s["filename"]


def _keyword(session_id: str, query: str, k: int) -> list[dict]:
    words = [w for w in re.findall(r"\w{3,}", query.lower())]
    if not words:
        return []
    rows = fetch_all(f"SELECT {SEG_COLS} FROM segments s JOIN items i ON i.id=s.item_id "
                     "WHERE s.session_id=%s LIMIT 5000", (session_id,))
    scored = []
    for r in rows:
        low = r["text"].lower()
        score = sum(low.count(w) for w in words)
        if score:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:k]]


def retrieve(session_id: str, query: str, k: int) -> list[dict]:
    ready = embed_segments(session_id)  # fills in any missing vectors first
    qv = ai.embed([query], query=True) if ready else None
    if qv:
        return fetch_all(
            f"SELECT {SEG_COLS}, 1 - (s.embedding <=> %s::vector) AS score FROM segments s "
            "JOIN items i ON i.id=s.item_id WHERE s.session_id=%s AND s.embedding IS NOT NULL "
            "ORDER BY s.embedding <=> %s::vector LIMIT %s",
            (vec(qv[0]), session_id, vec(qv[0]), k))
    return _keyword(session_id, query, k)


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


def summarize(session_id: str, lang: str) -> str:
    text = _all_text(session_id, 120_000)
    summary = ai.llm(
        f"Summarize the content below in {C.lang_name(lang)}. Use this format:\n"
        "## Summary\n(3-5 sentences)\n## Key points\n(bullet list)\n"
        "## Action items\n(bullet list, or 'None')\n\nContent:\n" + text)
    execute("UPDATE sessions SET summary=%s, summary_lang=%s WHERE id=%s",
            (summary, lang, session_id))
    return summary


def extract_questions(session_id: str) -> list[dict]:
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
    if not qs:
        ai.warn("No questions were found in the content.")
    return fetch_all("SELECT * FROM questions WHERE session_id=%s ORDER BY id", (session_id,))


def answer(session_id: str, question: str, lang: str, mode: str) -> dict:
    question = question.strip()
    if not question:
        raise UserError("Type a question first.")
    hits = retrieve(session_id, question, C.RAG_TOP_K)
    general_rule = ('If grounded is false, or the passages only partly answer, write a helpful '
                    'general-knowledge answer in "general_answer".'
                    if mode == "source_plus_general" else 'Always set "general_answer" to "".')
    passages = "\n\n".join(f"[{n + 1}] ({label(h)}) {h['text']}" for n, h in enumerate(hits)) \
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
            h = hits[int(n) - 1]
        except (ValueError, TypeError, IndexError):
            continue
        if int(n) >= 1 and h["id"] not in [c["segment_id"] for c in cites]:
            cites.append({"n": int(n), "segment_id": h["id"], "item_id": h["item_id"],
                          "label": label(h), "start": h["start_s"], "text": h["text"][:300]})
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
            "citations, warnings, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "RETURNING id", (session_id, question, lang, mode, text, general, grounded,
                             Jsonb(cites), Jsonb([]), now())).fetchone()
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
        sections.append(("Transcript (original)", [f"[{label(x)}] {x['text']}" for x in segs]))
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
