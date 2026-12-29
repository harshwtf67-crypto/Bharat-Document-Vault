import os
import secrets
import tempfile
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
DATA_DIR = (
    os.path.join(tempfile.gettempdir(), "bharat-document-vault-public-demo")
    if VERCEL_DEPLOYMENT else BASE_DIR
)
DATABASE = os.path.join(DATA_DIR, "database", "vault.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
CATEGORIES = ["Identity", "Education", "Address", "Other"]
ALLOWED = {"pdf", "jpg", "jpeg", "png", "doc", "docx", "xls", "xlsx", "txt"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per file


def secret_key():
    key = os.environ.get("SECRET_KEY")
    if key is not None:
        return key

    if VERCEL_DEPLOYMENT:
        key = os.environ.get("BDV_SECRET_KEY", "")
        if len(key) < 32:
            raise RuntimeError("Set BDV_SECRET_KEY to a random value of at least 32 characters.")
        return key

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
