"""Daily limit on AI requests, so a busy day cannot use up the free quotas."""
import logging
from datetime import datetime, timezone

from . import ai
from . import config as C
from .db import DatabaseNotConfigured, db, fetch_one

log = logging.getLogger("usage")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def count_ai_request():
    """Called before every paid-for AI request. Raises when today's limit is used up."""
    if C.DAILY_AI_LIMIT <= 0:
        return
    try:
        with db() as con:
            n = con.execute(
                "INSERT INTO usage (day, count) VALUES (%s, 1) ON CONFLICT (day) "
                "DO UPDATE SET count = usage.count + 1 RETURNING count", (_today(),)
            ).fetchone()["count"]
    except DatabaseNotConfigured:
        return
    except Exception as e:  # counting must never break the app
        log.warning("Could not count AI request: %s", e)
        return
    if n > C.DAILY_AI_LIMIT:
        raise ai.AIError("App", "daily_limit", f"{n - 1} of {C.DAILY_AI_LIMIT} requests used today")


def today() -> dict:
    try:
        row = fetch_one("SELECT count FROM usage WHERE day=%s", (_today(),))
    except Exception:
        row = None
    used = row["count"] if row else 0
    return {"used": min(used, C.DAILY_AI_LIMIT) if C.DAILY_AI_LIMIT > 0 else used,
            "limit": C.DAILY_AI_LIMIT}


def count_client_action(client: str):
    """Per-visitor limit: at most HOURLY_LIMIT_PER_USER AI actions per hour."""
    if C.HOURLY_LIMIT_PER_USER <= 0 or not client:
        return
    import time
    hour = int(time.time() // 3600)
    try:
        with db() as con:
            n = con.execute(
                "INSERT INTO rate_hits (client, hour, count) VALUES (%s, %s, 1) "
                "ON CONFLICT (client, hour) DO UPDATE SET count = rate_hits.count + 1 "
                "RETURNING count", (client, hour)).fetchone()["count"]
            if n == 1:  # tidy old rows now and then
                con.execute("DELETE FROM rate_hits WHERE hour < %s", (hour - 48,))
    except DatabaseNotConfigured:
        return
    except Exception as e:
        log.warning("Could not count client action: %s", e)
        return
    if n > C.HOURLY_LIMIT_PER_USER:
        raise ai.AIError("App", "user_limit",
                         f"{C.HOURLY_LIMIT_PER_USER} AI actions per hour per visitor")
