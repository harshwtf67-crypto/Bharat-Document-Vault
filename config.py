import os
import secrets
from datetime import timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = BASE_DIR
DATABASE = os.path.join(DATA_DIR, "database", "vault.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
CATEGORIES = ["Identity", "Education", "Address", "Other"]
ALLOWED = {"pdf", "jpg", "jpeg", "png", "doc", "docx", "xls", "xlsx", "txt"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per file


def secret_key():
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
    SESSION_COOKIE_SECURE = False
