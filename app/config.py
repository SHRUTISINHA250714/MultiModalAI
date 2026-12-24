"""Settings, read once from the .env file."""
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _get(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip().strip('"').strip("'")


def _int(name: str, default: int) -> int:
    try:
        return int(_get(name, str(default)))
    except ValueError:
        return default


# ---- API keys (all have free tiers) ----
GEMINI_API_KEY = _get("GEMINI_API_KEY")
GROQ_API_KEY = _get("GROQ_API_KEY")
ELEVENLABS_API_KEY = _get("ELEVENLABS_API_KEY")

# ---- Models (change here when a provider renames a model) ----
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-3.5-flash")
GEMINI_MODEL_FAST = _get("GEMINI_MODEL_FAST", "gemini-3.5-flash-lite")
GEMINI_EMBEDDING_MODEL = _get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
EMBEDDING_DIMENSIONS = _int("EMBEDDING_DIMENSIONS", 768)
GEMINI_TTS_MODEL = _get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
GEMINI_TTS_VOICE = _get("GEMINI_TTS_VOICE", "Kore")

GROQ_STT_MODEL = _get("GROQ_STT_MODEL", "whisper-large-v3")
GROQ_CHAT_MODEL = _get("GROQ_CHAT_MODEL", "openai/gpt-oss-120b")

# Optional third AI provider (free models), used if Gemini and Groq both fail.
OPENROUTER_API_KEY = _get("OPENROUTER_API_KEY")
OPENROUTER_MODEL = _get("OPENROUTER_MODEL")  # empty = pick a current free model automatically

ELEVENLABS_MODEL = _get("ELEVENLABS_MODEL", "eleven_multilingual_v2")
ELEVENLABS_VOICE_ID = _get("ELEVENLABS_VOICE_ID")

TTS_PROVIDER = _get("TTS_PROVIDER", "gemini").lower()  # gemini | elevenlabs

# ---- Limits ----
MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 200)
AUDIO_CHUNK_MINUTES = _int("AUDIO_CHUNK_MINUTES", 10)
RAG_TOP_K = _int("RAG_TOP_K", 6)
REQUEST_TIMEOUT_SECONDS = _int("REQUEST_TIMEOUT_SECONDS", 120)
DAILY_AI_LIMIT = _int("DAILY_AI_LIMIT", 500)      # AI requests per day; 0 = no limit
RETENTION_DAYS = _int("RETENTION_DAYS", 30)       # delete sessions older than this; 0 = never
CRON_SECRET = _get("CRON_SECRET")                 # Vercel sends it to the daily job
HOURLY_LIMIT_PER_USER = _int("HOURLY_LIMIT_PER_USER", 60)  # AI actions per visitor per hour
AUTO_RETRY = _int("AUTO_RETRY", 2)                # automatic retries after temporary errors

# ---- Security ----
APP_PASSWORD = _get("APP_PASSWORD")          # empty = no login (only for local use)
SECRET_KEY = _get("SECRET_KEY", "dev-secret-change-me")
LOGIN_DAYS = _int("LOGIN_DAYS", 7)

# ---- Database (Neon, Supabase or any Postgres with pgvector) ----
def _clean_db_url(v: str) -> str:
    """Accept what people paste from Neon/Supabase: "psql 'postgresql://...'" or quotes."""
    v = v.strip()
    i = v.find("postgres")
    if i > 0:
        v = v[i:]
    return v.strip().strip("'\"").strip()


DATABASE_URL = _clean_db_url(_get("DATABASE_URL"))

# ---- File storage ----
# local    = files on this computer's disk (fine for local use; wiped on free hosts)
# supabase = Supabase Storage (free 1 GB), keeps files across restarts
STORAGE_BACKEND = _get("STORAGE_BACKEND", "local").lower()
SUPABASE_URL = _get("SUPABASE_URL").rstrip("/")
SUPABASE_SERVICE_KEY = _get("SUPABASE_SERVICE_KEY")
SUPABASE_BUCKET = _get("SUPABASE_BUCKET", "assistant-files")

# ---- Hosting ----
# Serverless hosts (Vercel) stop the code when a response is sent, so background
# jobs are run by the browser calling /api/jobs/{id}/run in steps instead.
ON_VERCEL = bool(os.getenv("VERCEL"))
ON_RENDER = bool(os.getenv("RENDER"))
SERVERLESS = ON_VERCEL or _get("SERVERLESS") == "1"
JOB_BUDGET_SECONDS = _int("JOB_BUDGET_SECONDS", 240)  # stay under Vercel's 300 s limit

# Serverless hosts only allow writing to the temp folder.
DATA_DIR = Path(tempfile.gettempdir()) / "mma-data" if SERVERLESS else BASE_DIR / "data"
FILES_DIR = DATA_DIR / "files"        # local storage backend
INCOMING_DIR = DATA_DIR / "incoming"  # uploads waiting to be processed
for _d in (FILES_DIR, INCOMING_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# With Supabase, the browser uploads straight to storage (no 4.5 MB function limit).
DIRECT_UPLOAD = STORAGE_BACKEND == "supabase"
if DIRECT_UPLOAD:
    MAX_UPLOAD_MB = min(MAX_UPLOAD_MB, _int("SUPABASE_MAX_FILE_MB", 50))  # free tier: 50 MB
elif SERVERLESS:
    MAX_UPLOAD_MB = min(MAX_UPLOAD_MB, 4)  # Vercel function body limit is 4.5 MB

FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

LANGUAGES = {
    "en": "English", "hi": "Hindi", "fr": "French", "es": "Spanish", "de": "German",
    "it": "Italian", "pt": "Portuguese", "ar": "Arabic", "zh": "Chinese", "ja": "Japanese",
    "ko": "Korean", "ru": "Russian", "bn": "Bengali", "ta": "Tamil", "te": "Telugu",
    "mr": "Marathi", "ur": "Urdu", "gu": "Gujarati",
}


def lang_name(code: str) -> str:
    return LANGUAGES.get((code or "").lower(), code or "Unknown")
