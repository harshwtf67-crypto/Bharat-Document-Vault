import os
import secrets
from datetime import timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VERCEL_DEPLOYMENT = (
    os.environ.get("VERCEL") == "1"
    or os.environ.get("BDV_SINGLE_USER_MODE") == "1"
)
SINGLE_USER_MODE = VERCEL_DEPLOYMENT
SINGLE_USER_USERNAME = os.environ.get("BDV_SINGLE_USER_USERNAME")
SINGLE_USER_FULL_NAME = os.environ.get("BDV_SINGLE_USER_FULL_NAME")
SINGLE_USER_PASSWORD = os.environ.get("BDV_SINGLE_USER_PASSWORD")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET")
DATA_DIR = BASE_DIR
DATABASE = os.path.join(DATA_DIR, "database", "vault.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
CATEGORIES = ["Identity", "Education", "Address", "Other"]
ALLOWED = {"pdf", "jpg", "jpeg", "png", "doc", "docx", "xls", "xlsx", "txt"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per file


def missing_production_config():
    if not VERCEL_DEPLOYMENT:
        return []

    missing = []
    key = os.environ.get("SECRET_KEY") or os.environ.get("BDV_SECRET_KEY", "")
    if len(key) < 32:
        missing.append("SECRET_KEY (or BDV_SECRET_KEY, at least 32 characters)")
    if not DATABASE_URL.startswith(("postgres://", "postgresql://")):
        missing.append("DATABASE_URL (PostgreSQL connection string)")
    if not SUPABASE_URL.startswith("https://"):
        missing.append("SUPABASE_URL (HTTPS project URL)")
    if not SUPABASE_SERVICE_ROLE_KEY:
        missing.append("SUPABASE_SERVICE_ROLE_KEY")
    if not SUPABASE_STORAGE_BUCKET:
        missing.append("SUPABASE_STORAGE_BUCKET")
    if not SINGLE_USER_USERNAME or len(SINGLE_USER_USERNAME) > 200:
        missing.append("BDV_SINGLE_USER_USERNAME")
    if not SINGLE_USER_FULL_NAME or len(SINGLE_USER_FULL_NAME) > 200:
        missing.append("BDV_SINGLE_USER_FULL_NAME")
    if not SINGLE_USER_PASSWORD or not 6 <= len(SINGLE_USER_PASSWORD) <= 1024:
        missing.append("BDV_SINGLE_USER_PASSWORD (6 to 1,024 characters)")
    return missing


def secret_key():
    key = os.environ.get("SECRET_KEY") or os.environ.get("BDV_SECRET_KEY")
    if key:
        return key

    if VERCEL_DEPLOYMENT:
        return secrets.token_hex(32)

    path = os.path.join(DATA_DIR, "database", "secret.key")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


class Config:
    MAX_CONTENT_LENGTH = MAX_FILE_BYTES + 1024 * 1024
    PERMANENT_SESSION_LIFETIME = timedelta(days=14)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = VERCEL_DEPLOYMENT
