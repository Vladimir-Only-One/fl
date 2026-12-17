import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
DATA_DIR = Path("/data")
DEFAULT_DB = DATA_DIR / "fl.sqlite3" if os.name == "posix" and DATA_DIR.is_dir() else ROOT / ".local.sqlite3"
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{DEFAULT_DB}"
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
PRODUCTION = os.getenv("APP_ENV", "development") == "production"
COOKIE_SECURE = PRODUCTION or os.getenv("COOKIE_SECURE", "0") == "1"
if PRODUCTION and not os.getenv("DATABASE_URL", "").startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
    raise RuntimeError("PostgreSQL DATABASE_URL is required in production")
if PRODUCTION and len(os.getenv("SESSION_SECRET", "")) < 32:
    raise RuntimeError("SESSION_SECRET is required in production")
SESSION_SECRET = os.getenv("SESSION_SECRET", "local-development-only")
SESSION_SECONDS = 60 * 60 * 24 * 14
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")
RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "90"))
