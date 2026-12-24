"""Postgres storage (Neon, Supabase or any Postgres that has the pgvector extension)."""
import socket
import threading
import time
import uuid
from contextlib import contextmanager

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import config as C

pool: ConnectionPool | None = None


class DatabaseNotConfigured(Exception):
    def to_dict(self):
        return {"provider": "Database", "kind": "missing_key",
                "message": "Database: not configured",
                "detail": "DATABASE_URL is empty.",
                "hint": "Create a free Postgres database on Neon (neon.tech) or Supabase, copy its "
                        "connection string into DATABASE_URL in the .env file, and restart."}


def _schema() -> str:
    dim = C.EMBEDDING_DIMENSIONS
    return f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, title TEXT, summary TEXT, summary_lang TEXT,
    created_at DOUBLE PRECISION
);
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    kind TEXT, filename TEXT, mime TEXT, file_key TEXT, status TEXT, error JSONB,
    warnings JSONB DEFAULT '[]', language TEXT, created_at DOUBLE PRECISION
);
CREATE TABLE IF NOT EXISTS segments (
    id BIGSERIAL PRIMARY KEY, item_id TEXT REFERENCES items(id) ON DELETE CASCADE,
    session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE, idx INT, text TEXT,
    start_s DOUBLE PRECISION, end_s DOUBLE PRECISION, page INT, embedding vector({dim})
);
CREATE TABLE IF NOT EXISTS translations (
    segment_id BIGINT REFERENCES segments(id) ON DELETE CASCADE, lang TEXT, text TEXT,
    PRIMARY KEY (segment_id, lang)
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    item_id TEXT, type TEXT, params JSONB, status TEXT, error JSONB,
    warnings JSONB DEFAULT '[]', created_at DOUBLE PRECISION, updated_at DOUBLE PRECISION
);
CREATE TABLE IF NOT EXISTS questions (
    id BIGSERIAL PRIMARY KEY, session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    text TEXT, origin TEXT
);
CREATE TABLE IF NOT EXISTS answers (
    id BIGSERIAL PRIMARY KEY, session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    question TEXT, lang TEXT, mode TEXT, text TEXT, general_text TEXT, grounded BOOLEAN,
    citations JSONB, warnings JSONB DEFAULT '[]', created_at DOUBLE PRECISION
);
CREATE TABLE IF NOT EXISTS answer_translations (
    answer_id BIGINT REFERENCES answers(id) ON DELETE CASCADE, lang TEXT, text TEXT,
    general_text TEXT, PRIMARY KEY (answer_id, lang)
);
CREATE TABLE IF NOT EXISTS audio_files (
    id BIGSERIAL PRIMARY KEY, answer_id BIGINT REFERENCES answers(id) ON DELETE CASCADE,
    lang TEXT, provider TEXT, voice TEXT, file_key TEXT, ext TEXT,
    created_at DOUBLE PRECISION
);
CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, count INT NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS rate_hits (
    client TEXT, hour BIGINT, count INT NOT NULL DEFAULT 0, PRIMARY KEY (client, hour)
);
CREATE TABLE IF NOT EXISTS study_sets (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE, lang TEXT,
    content_hash TEXT, data JSONB, created_at DOUBLE PRECISION
);
ALTER TABLE segments ADD COLUMN IF NOT EXISTS speaker TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS share_token TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS summary_hash TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS questions_hash TEXT;
ALTER TABLE answers ADD COLUMN IF NOT EXISTS content_hash TEXT;
ALTER TABLE answers ADD COLUMN IF NOT EXISTS scope TEXT DEFAULT 'session';
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS not_before DOUBLE PRECISION;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS attempts INT DEFAULT 0;
CREATE UNIQUE INDEX IF NOT EXISTS ix_sessions_share ON sessions(share_token);
CREATE INDEX IF NOT EXISTS ix_segments_session ON segments(session_id);
CREATE INDEX IF NOT EXISTS ix_items_session ON items(session_id);
"""


_lock = threading.Lock()


def init():
    """Connect and create tables. Safe to call many times (serverless cold starts)."""
    global pool
    if not C.DATABASE_URL or pool is not None:
        return
    with _lock:
        if pool is not None:
            return
        # Connect once directly first: a pool hides the real error behind a timeout.
        dsn = _conninfo()
        psycopg.connect(dsn).close()
        p = ConnectionPool(dsn, min_size=1, max_size=6, open=True, timeout=30,
                           kwargs={"row_factory": dict_row, "autocommit": False,
                                   "prepare_threshold": None},  # safe with Neon's pooler
                           check=ConnectionPool.check_connection)
        try:
            _setup(p)
        except Exception:
            p.close()
            raise
        pool = p


def _conninfo() -> str:
    """Connection settings with the host resolved to IPv4 addresses.

    Some hosts (Vercel among them) cannot make IPv6 connections, but Neon's host name also
    has IPv6 addresses, and the Postgres client tries those first and fails. Giving it the
    IPv4 addresses directly avoids that. The host name is kept for SSL and Neon's routing.
    """
    params = conninfo_to_dict(C.DATABASE_URL)
    params.setdefault("connect_timeout", "15")
    # Neon's "options=endpoint=..." is only for old clients without SNI (libpq < 14).
    # Newer clients send SNI, and Neon rejects the pair when they differ (-pooler).
    opts = params.get("options") or ""
    if "endpoint=" in opts and psycopg.pq.version() >= 140000:
        rest = " ".join(o for o in opts.split() if not o.startswith("endpoint="))
        if rest:
            params["options"] = rest
        else:
            params.pop("options")
    host = params.get("host") or ""
    if host and "," not in host and not host.startswith("/") and "hostaddr" not in params:
        try:
            infos = socket.getaddrinfo(host, int(params.get("port") or 5432),
                                       socket.AF_INET, socket.SOCK_STREAM)
            ips = list(dict.fromkeys(i[4][0] for i in infos))[:3]
        except OSError:
            ips = []
        if ips:
            params["host"] = ",".join([host] * len(ips))
            params["hostaddr"] = ",".join(ips)
    return make_conninfo(**params)


def _setup(p):
    with p.connection() as con:
        con.execute(_schema())
        if not C.SERVERLESS:
            # With one long-running server, work that was running when it stopped can
            # never finish: mark it failed. (Serverless instances share the database,
            # so there stale jobs are picked up again by /run instead.)
            err = Jsonb({"provider": "app", "kind": "restart",
                         "message": "The app restarted while this was running.",
                         "hint": "Press Retry to run it again."})
            con.execute("UPDATE jobs SET status='failed', error=%s "
                        "WHERE status IN ('queued','processing')", (err,))
            con.execute("UPDATE items SET status='failed', error=%s "
                        "WHERE status IN ('queued','processing')", (err,))


DB_HINTS = [
    (("password authentication failed",),
     "The password in DATABASE_URL is wrong. Copy a fresh connection string from Neon "
     "(Dashboard -> Connect) and paste it again."),
    (("could not translate host", "name or service not known", "nodename", "getaddrinfo"),
     "The host name in DATABASE_URL is wrong. Copy the whole connection string from Neon again."),
    (("endpoint id is not specified",),
     "Add &options=endpoint%3D<endpoint-id> to the end of DATABASE_URL (the endpoint id is the "
     "first part of the host name, without -pooler)."),
    (("invalid connection option", "invalid uri", "invalid dsn", "missing \"=\""),
     "DATABASE_URL contains extra text. Paste only the part that starts with postgresql://"),
    (("timeout", "timed out"),
     "The database did not answer in time. Free Neon databases sleep when idle; press "
     "'Check again' in a few seconds."),
    (("does not exist",),
     "The database name in DATABASE_URL does not exist. Copy the connection string from Neon "
     "again."),
    (("extension \"vector\"",),
     "This database does not offer the pgvector extension. Use Neon or Supabase."),
]


def check() -> dict | None:
    """Live database check for the status banner. None when everything works."""
    if not C.DATABASE_URL:
        return DatabaseNotConfigured().to_dict()
    try:
        init()
        fetch_one("SELECT 1 AS ok")
        return None
    except Exception as e:
        msg = str(e)
        low = msg.lower()
        hint = next((h for keys, h in DB_HINTS if any(k in low for k in keys)),
                    "Check DATABASE_URL in your Vercel settings (Settings -> Environment "
                    "Variables), then redeploy.")
        return {"provider": "Database", "kind": "database", "message": "Database connection failed",
                "detail": msg[:1500], "hint": hint}


@contextmanager
def db():
    if pool is None:
        init()
    if pool is None:
        raise DatabaseNotConfigured()
    with pool.connection() as con:
        yield con  # the pool commits on success and rolls back on error


def fetch_all(sql, params=()) -> list[dict]:
    with db() as con:
        return con.execute(sql, params).fetchall()


def fetch_one(sql, params=()) -> dict | None:
    with db() as con:
        return con.execute(sql, params).fetchone()


def execute(sql, params=()):
    with db() as con:
        con.execute(sql, params)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now() -> float:
    return time.time()


def vec(values) -> str:
    return "[" + ",".join(f"{float(x):.6f}" for x in values) + "]"


__all__ = ["db", "fetch_all", "fetch_one", "execute", "new_id", "now", "vec", "Jsonb", "init"]
