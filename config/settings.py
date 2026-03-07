import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://user:pass@localhost:5432/fandom_radar"
)

YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")

REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID", "")
REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET", "")
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "audience-intelligence:v1.0")


OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

KEEPA_API_KEY = os.getenv("KEEPA_API_KEY", "")

TUMBLR_API_KEY = os.getenv("TUMBLR_API_KEY", "")

ENSEMBLEDATA_API_TOKEN = os.getenv("ENSEMBLEDATA_API_TOKEN", "")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

INSTAGRAM_DISCOVERY_ENABLED = os.getenv(
    "INSTAGRAM_DISCOVERY_ENABLED", "false"
).lower() in ("true", "1", "yes")

PYTRENDS_COOLDOWN_SECONDS = 60
PYTRENDS_BATCH_SIZE = 5
YOUTUBE_DAILY_QUOTA = 10000
