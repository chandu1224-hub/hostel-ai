"""Central configuration for the PG Manager bot.

All secrets live in the .env file next to this script.
"""
import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional
    pass


def _get(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


# Telegram bot token from @BotFather
BOT_TOKEN = _get("TELEGRAM_BOT_TOKEN")

# Optional: restrict the bot to a single Telegram chat id (the owner)
OWNER_CHAT_ID = _get("OWNER_CHAT_ID")

# Seed demo data only when explicitly enabled (SEED_DEMO=true)
SEED_DEMO = _get("SEED_DEMO").lower() == "true"

# Free LLM providers (either one is enough; using both gives a fallback)
GEMINI_API_KEY = _get("GEMINI_API_KEY")
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-2.0-flash")
GROQ_API_KEY = _get("GROQ_API_KEY")
GROQ_MODEL = _get("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_STT_MODEL = _get("GROQ_STT_MODEL", "whisper-large-v3-turbo")
GROQ_VISION_MODEL = _get("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")

# Database: leave DB_URL empty to use the local SQLite file (hostel.db).
# Set DB_URL to a Postgres connection string when running in the cloud,
# e.g. postgresql://user:pass@host/db?sslmode=require
DB_URL = _get("DB_URL")
DB_PATH = _get("DB_PATH", "hostel.db")

# Port for the tiny health endpoint. Cloud hosts set PORT automatically.
PORT = _get("PORT", "7860")

# Local whisper fallback (only used when GROQ_API_KEY is missing AND
# faster-whisper is installed)
WHISPER_MODEL = _get("WHISPER_MODEL", "small")

# Default voice transcription language (Whisper-compatible code).
VOICE_LANG = _get("VOICE_LANG", "ta")

# Default reply language when nothing can be detected
DEFAULT_LANG = "en"

# Optional Cloudflare AI-generated companion images
CLOUDFLARE_ACCOUNT_ID = _get("CLOUDFLARE_ACCOUNT_ID")
CLOUDFLARE_API_TOKEN = _get("CLOUDFLARE_API_TOKEN")
