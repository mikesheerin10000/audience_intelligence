import os

from dotenv import load_dotenv

load_dotenv()


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.lower() in ("1", "true", "yes")


def _default_auth_cookie_secure() -> bool:
    raw = os.getenv("AUTH_COOKIE_SECURE")
    if raw is not None:
        return _env_flag("AUTH_COOKIE_SECURE")
    return bool(os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PROJECT_ID"))


def _default_instagram_mode() -> str:
    return os.getenv("INSTAGRAM_MODE", "disabled")


DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://user:pass@localhost:5432/fandom_radar"
)

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")

REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID", "")
REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET", "")
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "audience-intelligence:v1.0")


OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
LLM_MODEL = "anthropic/claude-sonnet-4.6"

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

KEEPA_API_KEY = os.getenv("KEEPA_API_KEY", "")
KINDLE_BESTSELLER_LIMIT = int(os.getenv("KINDLE_BESTSELLER_LIMIT", "100"))

TUMBLR_API_KEY = os.getenv("TUMBLR_API_KEY", "")

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")

ENSEMBLEDATA_API_TOKEN = os.getenv("ENSEMBLEDATA_API_TOKEN", "")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

AUTH_SESSION_COOKIE_NAME = os.getenv("AUTH_SESSION_COOKIE_NAME", "audience_session")
AUTH_SESSION_TTL_HOURS = int(os.getenv("AUTH_SESSION_TTL_HOURS", "168"))
AUTH_COOKIE_SECURE = _default_auth_cookie_secure()


TIKTOK_HASHTAG_MAX_CURSOR = 150
TIKTOK_COMMENT_POSTS_PER_GROUP = 5
TIKTOK_COMMENT_MAX_PER_POST = 30
TIKTOK_STORED_POSTS_LIMIT = 100
INSTAGRAM_MODE = _default_instagram_mode()

PYTRENDS_COOLDOWN_SECONDS = 60
PYTRENDS_BATCH_SIZE = 5
YOUTUBE_DAILY_QUOTA = 10000
