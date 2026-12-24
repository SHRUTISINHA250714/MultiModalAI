"""File storage: the local disk, or Supabase Storage for deployed apps."""
import logging
from pathlib import Path

import httpx

from . import config as C

log = logging.getLogger("storage")


class StorageError(Exception):
    def __init__(self, detail: str, hint: str = ""):
        self.detail = detail
        self.hint = hint or ("If your Supabase project is paused (free projects pause after a "
                             "week without use), open supabase.com and click Restore. Otherwise "
                             "check SUPABASE_URL and SUPABASE_SERVICE_KEY (use the secret key, "
                             "sb_secret_..., not the publishable one). Files can be up to 50 MB.")
        super().__init__(detail)

    def to_dict(self):
        return {"provider": "Storage", "kind": "storage", "message": "File storage error",
                "detail": self.detail[:400], "hint": self.hint}


def _supabase() -> bool:
    return C.STORAGE_BACKEND == "supabase"


def _headers(extra=None):
    key = C.SUPABASE_SERVICE_KEY
    h = {"apikey": key}
    # New secret keys (sb_secret_...) are not JWTs and go only in the apikey header.
    # Legacy service_role keys (eyJ...) also need the Authorization header.
    if not key.startswith("sb_"):
        h["Authorization"] = f"Bearer {key}"
    h.update(extra or {})
    return h


def _url(key: str) -> str:
    return f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}/{key}"


def _local(key: str) -> Path:
    p = (C.FILES_DIR / key).resolve()
    if C.FILES_DIR.resolve() not in p.parents:
        raise StorageError("Invalid file path.")
    return p


def init():
    if not _supabase():
        return
    if not (C.SUPABASE_URL and C.SUPABASE_SERVICE_KEY):
        log.error("STORAGE_BACKEND=supabase but SUPABASE_URL or SUPABASE_SERVICE_KEY is empty")
        return
    try:  # create the private bucket on first run; "already exists" is fine
        httpx.post(f"{C.SUPABASE_URL}/storage/v1/bucket", headers=_headers(), timeout=20,
                   json={"id": C.SUPABASE_BUCKET, "name": C.SUPABASE_BUCKET, "public": False})
    except httpx.HTTPError as e:
        log.error("Could not reach Supabase Storage: %s", e)


def put(key: str, data: bytes, content_type: str = "application/octet-stream"):
    if not _supabase():
        p = _local(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return
    try:
        r = httpx.post(_url(key), content=data, timeout=300,
                       headers=_headers({"Content-Type": content_type, "x-upsert": "true"}))
    except httpx.HTTPError as e:
        raise StorageError(f"Could not reach Supabase Storage: {e}")
    if r.status_code >= 400:
        raise StorageError(f"Upload failed (HTTP {r.status_code}): {r.text[:300]}")


def get(key: str) -> bytes:
    if not _supabase():
        p = _local(key)
        if not p.exists():
            raise StorageError("The file is missing from local storage.",
                               "Files stored on a free host's disk are deleted when it restarts. "
                               "Use STORAGE_BACKEND=supabase when deployed.")
        return p.read_bytes()
    try:
        r = httpx.get(_url(key), headers=_headers(), timeout=300)
    except httpx.HTTPError as e:
        raise StorageError(f"Could not reach Supabase Storage: {e}")
    if r.status_code >= 400:
        raise StorageError(f"Download failed (HTTP {r.status_code}): {r.text[:300]}")
    return r.content


def download_to(key: str, path: Path):
    """Stream a (possibly large) file to disk without holding it all in memory."""
    if not _supabase():
        path.write_bytes(get(key))
        return
    try:
        with httpx.stream("GET", _url(key), headers=_headers(), timeout=600) as r:
            if r.status_code >= 400:
                r.read()
                raise StorageError(f"Download failed (HTTP {r.status_code}): {r.text[:300]}")
            with path.open("wb") as f:
                for chunk in r.iter_bytes(1024 * 1024):
                    f.write(chunk)
    except httpx.HTTPError as e:
        raise StorageError(f"Could not reach Supabase Storage: {e}")


def signed_upload_url(key: str) -> str:
    """A one-time link the browser can upload a file to directly."""
    try:
        r = httpx.post(f"{C.SUPABASE_URL}/storage/v1/object/upload/sign/{C.SUPABASE_BUCKET}/{key}",
                       headers=_headers(), json={}, timeout=30)
    except httpx.HTTPError as e:
        raise StorageError(f"Could not reach Supabase Storage: {e}")
    if r.status_code >= 400:
        raise StorageError(f"Could not create an upload link (HTTP {r.status_code}): "
                           f"{r.text[:300]}")
    return f"{C.SUPABASE_URL}/storage/v1{r.json()['url']}"


def signed_url(key: str, download_name: str = "") -> str | None:
    """A temporary link to play or download a file. None for local storage."""
    if not _supabase():
        return None
    try:
        r = httpx.post(f"{C.SUPABASE_URL}/storage/v1/object/sign/{C.SUPABASE_BUCKET}/{key}",
                       headers=_headers(), json={"expiresIn": 3600}, timeout=30)
    except httpx.HTTPError as e:
        raise StorageError(f"Could not reach Supabase Storage: {e}")
    if r.status_code >= 400:
        raise StorageError(f"Could not create a file link (HTTP {r.status_code}): {r.text[:300]}")
    data = r.json()
    url = f"{C.SUPABASE_URL}/storage/v1{data.get('signedURL') or data.get('signedUrl')}"
    if download_name:
        url += f"&download={download_name}"
    return url


def ping() -> str:
    """List one file: a cheap request that keeps a free Supabase project active."""
    if not _supabase():
        return "local storage"
    try:
        r = httpx.post(f"{C.SUPABASE_URL}/storage/v1/object/list/{C.SUPABASE_BUCKET}",
                       headers=_headers(), json={"prefix": "", "limit": 1}, timeout=30)
    except httpx.HTTPError as e:
        raise StorageError(f"Could not reach Supabase Storage: {e}")
    if r.status_code >= 400:
        raise StorageError(f"Supabase answered HTTP {r.status_code}: {r.text[:200]}")
    return "ok"


def delete(keys: list[str]):
    keys = [k for k in keys if k]
    if not keys:
        return
    if not _supabase():
        for k in keys:
            try:
                _local(k).unlink(missing_ok=True)
            except (OSError, StorageError):
                pass
        return
    try:
        httpx.request("DELETE", f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}",
                      headers=_headers(), json={"prefixes": keys}, timeout=60)
    except httpx.HTTPError as e:
        log.warning("Could not delete files from Supabase: %s", e)
