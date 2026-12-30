"""Bharat Document Vault: a personal document manager, not a government service."""
import io
import os
import secrets
import socket
import sqlite3
import threading
import uuid
import zipfile
from datetime import datetime
from functools import lru_cache, wraps
from urllib.parse import urlsplit

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for)
from markupsafe import Markup
import httpx
import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout
from storage3.exceptions import StorageException
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from supabase import create_client

import config

app = Flask(__name__)
app.config.from_object(config.Config)
app.secret_key = config.secret_key()


MIMES = {
    "pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "txt": "text/plain; charset=utf-8", "doc": "application/msword", "xls": "application/vnd.ms-excel",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  full_name TEXT, email TEXT, mobile TEXT, dob TEXT, gender TEXT, address TEXT, avatar TEXT);
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '', stored TEXT NOT NULL, ext TEXT NOT NULL,
  category TEXT NOT NULL, size INTEGER NOT NULL, uploaded_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS users_mobile_unique
  ON users(mobile) WHERE mobile IS NOT NULL AND mobile != '';
CREATE TABLE IF NOT EXISTS activity_logs(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  event_type TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS activity_logs_user_created
  ON activity_logs(user_id,created_at DESC,id DESC);
"""
POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id BIGSERIAL PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  full_name TEXT, email TEXT, mobile TEXT, dob TEXT, gender TEXT, address TEXT, avatar TEXT);
CREATE TABLE IF NOT EXISTS documents(
  id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id), name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '', stored TEXT NOT NULL, ext TEXT NOT NULL,
  category TEXT NOT NULL, size BIGINT NOT NULL, uploaded_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS users_mobile_unique
  ON users(mobile) WHERE mobile IS NOT NULL AND mobile != '';
CREATE TABLE IF NOT EXISTS activity_logs(
  id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id),
  event_type TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS activity_logs_user_created
  ON activity_logs(user_id,created_at DESC,id DESC);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
"""


class HybridRow(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def postgres_row(cursor):
    columns = [column.name for column in cursor.description]
    return lambda values: HybridRow(zip(columns, values))


class DatabaseConnection:
    def __init__(self, connection, postgres=False, release=None):
        self.connection = connection
        self.postgres = postgres
        self.release = release

    def execute(self, statement, params=()):
        if self.postgres:
            statement = statement.replace("?", "%s")
        return self.connection.execute(statement, params)

    def executescript(self, script):
        if self.postgres:
            for statement in script.split(";"):
                if statement.strip():
                    self.execute(statement)
            return None
        return self.connection.executescript(script)

    def close(self, close=False):
        if self.release:
            if close and not self.connection.closed:
                self.connection.close()
            self.release(self.connection)
        else:
            self.connection.close()

    def __getattr__(self, name):
        return getattr(self.connection, name)


class SingleUserAccountConflict(RuntimeError):
    pass


class StorageUnavailable(RuntimeError):
    pass


class StorageConfigurationError(RuntimeError):
    pass


_storage_init_lock = threading.Lock()
_postgres_pool = None


def postgres_pool():
    global _postgres_pool
    if _postgres_pool is None:
        _postgres_pool = ConnectionPool(
            conninfo=config.DATABASE_URL,
            min_size=0,
            max_size=1,
            timeout=10,
            kwargs={
                "sslmode": "require",
                "prepare_threshold": None,
                "connect_timeout": 10,
            },
            open=False,
        )
    if _postgres_pool.closed:
        _postgres_pool.open(wait=True, timeout=10)
    return _postgres_pool


def connect_database():
    if config.DATABASE_URL:
        pool = postgres_pool()
        connection = pool.getconn(timeout=10)
        connection.row_factory = postgres_row
        return DatabaseConnection(connection, postgres=True, release=pool.putconn)
    os.makedirs(os.path.dirname(config.DATABASE), exist_ok=True)
    connection = sqlite3.connect(config.DATABASE)
    connection.row_factory = sqlite3.Row
    return DatabaseConnection(connection)


def db():
    if "db" not in g:
        g.db = connect_database()
    return g.db


@app.teardown_appcontext
def close_db(_error):
    conn = g.pop("db", None)
    if conn:
        conn.close(close=_error is not None)


@lru_cache(maxsize=1)
def supabase_client():
    return create_client(config.SUPABASE_URL, config.SUPABASE_SERVICE_ROLE_KEY)


def uses_supabase_storage():
    return bool(
        config.SUPABASE_URL
        and config.SUPABASE_SERVICE_ROLE_KEY
        and config.SUPABASE_STORAGE_BUCKET
    )


def safe_stored_name(stored):
    return (
        isinstance(stored, str)
        and stored not in ("", ".", "..")
        and secure_filename(stored) == stored
        and "/" not in stored
        and "\\" not in stored
    )


def record_activity(user_id, event_type):
    db().execute(
        "INSERT INTO activity_logs(user_id,event_type,created_at) VALUES(?,?,?)",
        (user_id, event_type, datetime.now().isoformat(timespec="seconds")),
    )


def init_db():
    if config.DATABASE_URL:
        conn = connect_database()
        try:
            conn.executescript(POSTGRES_SCHEMA)
            conn.commit()
        finally:
            conn.close()
        return

    os.makedirs(os.path.dirname(config.DATABASE), exist_ok=True)
    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    conn = connect_database()
    try:
        conn.executescript(SCHEMA)
        document_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(documents)").fetchall()
        }
        if "description" not in document_columns:
            conn.execute("ALTER TABLE documents ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        conn.commit()
    finally:
        conn.close()


def init_single_user():
    if not config.SINGLE_USER_MODE:
        return
    if (not config.SINGLE_USER_USERNAME or not config.SINGLE_USER_FULL_NAME
            or not config.SINGLE_USER_PASSWORD or len(config.SINGLE_USER_PASSWORD) < 6):
        raise RuntimeError(
            "Set BDV_SINGLE_USER_USERNAME, BDV_SINGLE_USER_FULL_NAME, and "
            "BDV_SINGLE_USER_PASSWORD (6+ characters) for Vercel."
        )

    conn = connect_database()
    try:
        user = conn.execute(
            "SELECT id FROM users WHERE username=?", (config.SINGLE_USER_USERNAME,)
        ).fetchone()
        if user:
            return
        existing = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
        if existing:
            raise SingleUserAccountConflict(
                "The configured single-user username does not match the existing account. "
                "No existing account or document was changed."
            )
        inserted = conn.execute(
            "INSERT INTO users(username,password_hash,full_name) VALUES(?,?,?) "
            "ON CONFLICT(username) DO NOTHING",
            (
                config.SINGLE_USER_USERNAME,
                generate_password_hash(config.SINGLE_USER_PASSWORD),
                config.SINGLE_USER_FULL_NAME,
            ),
        )
        if inserted.rowcount:
            user_id = conn.execute(
                "SELECT id FROM users WHERE username=?", (config.SINGLE_USER_USERNAME,)
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO activity_logs(user_id,event_type,created_at) VALUES(?,?,?)",
                (user_id, "account_created", datetime.now().isoformat(timespec="seconds")),
            )
        conn.commit()
    except (sqlite3.Error, psycopg.Error):
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize_production_storage():
    missing = config.missing_production_config()
    if missing:
        return missing, None
    if app.config.get("BDV_STORAGE_INITIALIZED"):
        return [], None
    with _storage_init_lock:
        if app.config.get("BDV_STORAGE_INITIALIZED"):
            return [], None
        try:
            bucket = supabase_client().storage.get_bucket(config.SUPABASE_STORAGE_BUCKET)
            if bucket.public:
                raise StorageConfigurationError(
                    "The configured Supabase Storage bucket must be private."
                )
            init_db()
            init_single_user()
        except (
            psycopg.Error,
            PoolTimeout,
            StorageException,
            httpx.HTTPError,
            ValueError,
            SingleUserAccountConflict,
            StorageConfigurationError,
        ) as error:
            app.logger.exception("Persistent storage initialization failed")
            return [], error
        app.config["BDV_STORAGE_INITIALIZED"] = True
    return [], None


# ---------- security ----------
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(24)
    return session["csrf"]


@app.before_request
def ensure_production_storage():
    if not config.VERCEL_DEPLOYMENT or request.endpoint == "static":
        return
    missing, error = initialize_production_storage()
    if missing or error:
        return render_template(
            "setup.html",
            missing=missing,
            storage_error=(
                str(error)
                if isinstance(error, StorageConfigurationError)
                else (
                    "The database or private file store could not be initialized. "
                    "Check the Vercel function logs and verify the configured services."
                    if error else None
                )
            ),
        ), 503


@app.before_request
def protect():
    g.user = None
    if session.get("uid"):
        g.user = db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    if request.method == "POST":
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not secrets.compare_digest(sent.encode(), session.get("csrf", "").encode() or b"-"):
            abort(400, "Your session token expired. Reload the page and try again.")


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'self'")
    if request.endpoint != "static":
        resp.headers["Cache-Control"] = "no-store"
    return resp


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not g.user:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


def safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("dashboard")


def mobile_digits(value):
    return "".join(char for char in (value or "") if char.isdigit())


def local_mobile_digits(value):
    digits = mobile_digits(value)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10 or digits[0] not in "6789":
        return ""
    return digits


def valid_content(ext, data):
    """Check that the file's bytes match its extension."""
    if ext == "pdf":
        return data.startswith(b"%PDF-")
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext in ("doc", "xls"):
        return data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    if ext in ("docx", "xlsx"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return False
        folder = "word/" if ext == "docx" else "xl/"
        return any(n.startswith(folder) for n in names)
    return b"\x00" not in data  # txt


def read_upload(file, allowed):
    """Return (display_name, ext, bytes) or raise ValueError."""
    name = os.path.basename((file.filename or "").replace("\\", "/")).strip()
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in allowed:
        raise ValueError(f"{name or 'File'}: this file type is not supported.")
    data = file.read(config.MAX_FILE_BYTES + 1)
    if not data:
        raise ValueError(f"{name}: the file is empty.")
    if len(data) > config.MAX_FILE_BYTES:
        raise ValueError(f"{name}: larger than 10 MB.")
    if not valid_content(ext, data):
        raise ValueError(f"{name}: the content does not match the .{ext} extension.")
    return name[:180], ext, data


def save_bytes(data, ext):
    stored = secure_filename(f"{uuid.uuid4().hex}.{ext}")
    if uses_supabase_storage():
        try:
            supabase_client().storage.from_(config.SUPABASE_STORAGE_BUCKET).upload(
                path=stored,
                file=data,
                file_options={"content-type": MIMES[ext], "upsert": "false"},
            )
        except (StorageException, httpx.HTTPError) as error:
            raise StorageUnavailable("Private document storage is unavailable.") from error
        return stored
    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    with open(os.path.join(config.UPLOAD_DIR, stored), "wb") as f:
        f.write(data)
    return stored


def read_stored_bytes(stored):
    if not safe_stored_name(stored):
        abort(404)
    if uses_supabase_storage():
        try:
            return supabase_client().storage.from_(config.SUPABASE_STORAGE_BUCKET).download(stored)
        except (StorageException, httpx.HTTPError) as error:
            raise StorageUnavailable("Private document storage is unavailable.") from error
    try:
        with open(os.path.join(config.UPLOAD_DIR, stored), "rb") as f:
            return f.read()
    except FileNotFoundError:
        abort(404)


def remove_file(stored):
    if not safe_stored_name(stored):
        abort(404)
    if uses_supabase_storage():
        try:
            supabase_client().storage.from_(config.SUPABASE_STORAGE_BUCKET).remove([stored])
        except (StorageException, httpx.HTTPError) as error:
            raise StorageUnavailable("Private document storage is unavailable.") from error
        return
    try:
        os.remove(os.path.join(config.UPLOAD_DIR, stored))
    except FileNotFoundError:
        pass


def own_document(doc_id):
    doc = db().execute("SELECT * FROM documents WHERE id=? AND user_id=?",
                       (doc_id, g.user["id"])).fetchone()
    if not doc:
        abort(404)
    return doc


# ---------- helpers ----------
@app.template_filter("size")
def size_filter(n):
    if n < 1024:
        return f"{n} B"
    return f"{n / 1024:.1f} KB" if n < 1024 * 1024 else f"{n / 1048576:.1f} MB"


@app.template_filter("day")
def day_filter(value, fmt="%d %b %Y"):
    try:
        return datetime.fromisoformat(value).strftime(fmt)
    except (ValueError, TypeError):
        return value or ""


app.jinja_env.globals.update(
    csrf_token=csrf_token,
    CATEGORIES=config.CATEGORIES,
    MAX_FILE_BYTES=config.MAX_FILE_BYTES,
)


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def qr_svg(text):
    # QR support is optional; keep the rest of the locker usable if ReportLab's
    # QR encoder is unavailable in the active Python environment.
    try:
        from importlib import import_module
        qrencoder = import_module("reportlab.graphics.barcode.qrencoder")
    except ImportError:
        return Markup('<svg viewBox="0 0 1 1" role="img" aria-label="QR code unavailable"></svg>')
    qr = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
    qr.addData(text)
    qr.make()
    n = qr.getModuleCount()
    path = "".join(f"M{c + 4} {r + 4}h1v1h-1z"
                   for r in range(n) for c in range(n) if qr.isDark(r, c))
    return Markup(f'<svg viewBox="0 0 {n + 8} {n + 8}" shape-rendering="crispEdges" role="img" '
                  f'aria-label="QR code"><rect width="100%" height="100%" fill="#fff"/>'
                  f'<path d="{path}" fill="#111"/></svg>')


# ---------- auth ----------
@app.route("/", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("dashboard"))

    # Redirect the existing Create Account URL to the registration page.
    if request.method == "GET" and request.args.get("view") == "register":
        return redirect(url_for("register"))

    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        mobile_identifier = local_mobile_digits(identifier)
        user = None
        if len(identifier) <= 200 and len(password) <= 1024:
            user = db().execute(
                "SELECT * FROM users WHERE username=? OR mobile=?",
                (identifier, mobile_identifier),
            ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            target = safe_next(request.args.get("next"))
            record_activity(user["id"], "signed_in")
            db().commit()
            session.clear()
            session["uid"] = user["id"]
            session.permanent = bool(request.form.get("remember"))
            return redirect(target)
        flash("Incorrect username or password.", "error")
    return render_template("login.html")


@app.route("/register/")
@app.route("/register", methods=["GET", "POST"])
def register():
    if config.SINGLE_USER_MODE:
        abort(403, "Account registration is disabled in single-user mode.")
    if g.user:
        return redirect(url_for("dashboard"))
    form_data = request.form if request.method == "POST" else {}
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        mobile = request.form.get("mobile", "").strip()
        normalized_mobile = local_mobile_digits(mobile) if mobile else ""
        if not username or not full_name or not 6 <= len(password) <= 1024:
            flash("Enter a name, username and a password between 6 and 1,024 characters.", "error")
        elif any(len(value) > 200 for value in (username, full_name, email, mobile)):
            flash("Name, username, email and mobile fields must be 200 characters or fewer.", "error")
        elif password != request.form.get("confirm_password", ""):
            flash("The passwords do not match.", "error")
        elif mobile and not normalized_mobile:
            flash("Enter a valid Indian mobile number, such as +91 98765 43210.", "error")
        elif normalized_mobile and db().execute(
                "SELECT 1 FROM users WHERE mobile=?", (normalized_mobile,)
        ).fetchone():
            flash("That mobile number is already registered.", "error")
        else:
            try:
                db().execute(
                    "INSERT INTO users(username,password_hash,full_name,email,mobile,dob,gender,address)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (username, generate_password_hash(password), full_name, email,
                     normalized_mobile or None,
                     "", "", "")
                )
                user = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                record_activity(user["id"], "account_created")
                db().commit()
                session.clear()
                session["uid"] = user["id"]
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))
            except (sqlite3.IntegrityError, psycopg.IntegrityError):
                db().rollback()
                if normalized_mobile and db().execute("SELECT 1 FROM users WHERE mobile=?",
                                (normalized_mobile,)).fetchone():
                    flash("That mobile number is already registered.", "error")
                else:
                    flash("That username is already in use.", "error")
    return render_template("register.html", form_data=form_data)


@app.post("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# ---------- pages ----------
@app.route("/dashboard")
@login_required
def dashboard():
    uid = g.user["id"]
    recent = db().execute("SELECT * FROM documents WHERE user_id=? ORDER BY uploaded_at DESC,id DESC LIMIT 4",
                          (uid,)).fetchall()
    activity = db().execute(
        "SELECT event_type,created_at FROM activity_logs WHERE user_id=? "
        "ORDER BY created_at DESC,id DESC LIMIT 5",
        (uid,),
    ).fetchall()
    counts = dict.fromkeys(config.CATEGORIES, 0)
    for row in db().execute("SELECT category,COUNT(*) FROM documents WHERE user_id=? GROUP BY category", (uid,)):
        counts[row[0]] = row[1]
    month = datetime.now().strftime("%Y-%m")
    stats = db().execute("SELECT COALESCE(SUM(size),0), "
                         "COUNT(CASE WHEN uploaded_at LIKE ? THEN 1 END)"
                         " FROM documents WHERE user_id=?", (month + "%", uid)).fetchone()
    return render_template(
        "dashboard.html",
        recent=recent,
        counts=counts,
        total=sum(counts.values()),
        active_categories=sum(1 for count in counts.values() if count),
        used=stats[0],
        this_month=stats[1],
        activity=activity,
    )


@app.route("/activity")
@login_required
def activity():
    entries = db().execute(
        "SELECT event_type,created_at FROM activity_logs WHERE user_id=? "
        "ORDER BY created_at DESC,id DESC",
        (g.user["id"],),
    ).fetchall()
    return render_template("activity.html", activity=entries)


@app.route("/documents")
@app.route("/documents/<view>")
@login_required
def documents(view="all"):
    titles = {"all": "My Documents", "uploaded": "Uploaded Documents",
              **{c.lower(): f"{c} Documents" for c in config.CATEGORIES}}
    if view not in titles:
        abort(404)
    q = request.args.get("q", "").strip()
    category = view.title() if view.title() in config.CATEGORIES else request.args.get("category", "")
    if category not in config.CATEGORIES:
        category = ""
    sort = request.args.get("sort", "newest")
    if sort not in ("newest", "oldest", "az", "za"):
        sort = "newest"
    name_order = "LOWER(name)" if config.DATABASE_URL else "name COLLATE NOCASE"
    order = {
        "newest": "uploaded_at DESC, id DESC",
        "oldest": "uploaded_at, id",
        "az": name_order,
        "za": name_order + " DESC",
    }.get(sort, "uploaded_at DESC, id DESC")
    sql, args = "SELECT * FROM documents WHERE user_id=?", [g.user["id"]]
    if q:
        if config.DATABASE_URL:
            sql += " AND (strpos(lower(name), lower(?)) > 0 OR "
            sql += "strpos(lower(description), lower(?)) > 0)"
        else:
            sql += " AND (instr(lower(name), lower(?)) OR instr(lower(description), lower(?)))"
        args.extend((q, q))
    if category in config.CATEGORIES:
        sql += " AND category=?"
        args.append(category)
    docs = db().execute(f"{sql} ORDER BY {order}", args).fetchall()
    return render_template("documents.html", docs=docs, title=titles[view], view=view,
                           q=q, category=category, sort=sort)


@app.post("/upload")
@login_required
def upload():
    category = request.form.get("category")
    if category not in config.CATEGORIES:
        return jsonify(error="Choose a category."), 400
    file = request.files.get("file")
    if not file:
        return jsonify(error="No file received."), 400
    try:
        original_name, ext, data = read_upload(file, config.ALLOWED)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    raw_name = request.form.get("name", "").strip()
    raw_description = request.form.get("description", "").strip()
    if len(raw_name) > 180 or len(raw_description) > 1000:
        return jsonify(error="Document name must be at most 180 characters and description 1,000."), 400
    name = raw_name or original_name
    description = raw_description
    try:
        stored = save_bytes(data, ext)
    except StorageUnavailable:
        app.logger.exception("Could not save uploaded object")
        return jsonify(error="Private document storage is unavailable. Try again shortly."), 503
    try:
        db().execute(
            "INSERT INTO documents(user_id,name,description,stored,ext,category,size,uploaded_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                g.user["id"], name, description, stored, ext, category, len(data),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        record_activity(g.user["id"], "document_uploaded")
        db().commit()
    except (sqlite3.Error, psycopg.Error):
        db().rollback()
        try:
            remove_file(stored)
        except StorageUnavailable:
            app.logger.exception("Could not remove an unreferenced uploaded object")
        app.logger.exception("Could not save uploaded document metadata")
        return jsonify(error="The file could not be added to your document list."), 503
    flash(f"{name} uploaded.", "success")
    return jsonify(message=f"{name} uploaded.")


@app.route("/preview/<int:doc_id>")
@login_required
def preview(doc_id):
    doc = own_document(doc_id)
    text = None
    if doc["ext"] == "txt":
        text = read_stored_bytes(doc["stored"])[:200_000].decode("utf-8", errors="replace")
    record_activity(g.user["id"], "document_viewed")
    db().commit()
    link = request.url_root.rstrip("/") + url_for("preview", doc_id=doc_id)
    if urlsplit(link).hostname in ("localhost", "127.0.0.1"):
        link = link.replace(urlsplit(link).hostname, lan_ip(), 1)
    back = safe_next(request.args.get("back"))
    return render_template(
        "preview.html", doc=doc, text=text, link=link, qr=qr_svg(link), back=back
    )


@app.route("/file/<int:doc_id>")
@login_required
def view_file(doc_id):
    doc = own_document(doc_id)
    if doc["ext"] not in ("pdf", "jpg", "jpeg", "png"):
        abort(404)
    resp = send_file(
        io.BytesIO(read_stored_bytes(doc["stored"])),
        mimetype=MIMES[doc["ext"]],
        download_name=doc["name"],
        max_age=0,
    )
    return resp


@app.route("/download/<int:doc_id>")
@login_required
def download(doc_id):
    doc = own_document(doc_id)
    response = send_file(
        io.BytesIO(read_stored_bytes(doc["stored"])),
        mimetype=MIMES[doc["ext"]],
        as_attachment=True,
        download_name=doc["name"],
        max_age=0,
    )
    record_activity(g.user["id"], "document_downloaded")
    db().commit()
    return response


@app.post("/delete/<int:doc_id>")
@login_required
def delete(doc_id):
    doc = own_document(doc_id)
    try:
        remove_file(doc["stored"])
    except StorageUnavailable:
        app.logger.exception("Could not delete the private document object")
        flash("The document could not be deleted because storage is unavailable.", "error")
        return redirect(safe_next(request.form.get("back")))
    record_activity(g.user["id"], "document_deleted")
    db().execute("DELETE FROM documents WHERE id=?", (doc_id,))
    db().commit()
    flash(f"{doc['name']} deleted.", "success")
    back = safe_next(request.form.get("back"))
    return redirect(back)


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        f = {k: request.form.get(k, "").strip()[:200]
             for k in ("full_name", "username", "email", "mobile", "dob", "gender", "address")}
        if config.SINGLE_USER_MODE:
            f["username"] = g.user["username"]
        if not f["full_name"] or not f["username"]:
            flash("Full name and username are required.", "error")
            return redirect(url_for("profile"))
        raw_fields = ("full_name", "username", "email", "mobile", "dob", "gender", "address")
        if any(len(request.form.get(key, "").strip()) > 200 for key in raw_fields):
            flash("Profile fields must be 200 characters or fewer.", "error")
            return redirect(url_for("profile"))
        if f["dob"]:
            try:
                datetime.strptime(f["dob"], "%Y-%m-%d")
            except ValueError:
                flash("Enter a valid date of birth.", "error")
                return redirect(url_for("profile"))
        if f["gender"] not in ("", "Male", "Female", "Other"):
            flash("Choose a valid gender option.", "error")
            return redirect(url_for("profile"))
        if f["mobile"]:
            f["mobile"] = local_mobile_digits(f["mobile"])
            if not f["mobile"]:
                flash("Enter a valid Indian mobile number, such as +91 98765 43210.", "error")
                return redirect(url_for("profile"))
        avatar, new_avatar = g.user["avatar"], None
        photo = request.files.get("avatar")
        try:
            if photo and photo.filename:
                _, ext, data = read_upload(photo, {"jpg", "jpeg", "png"})
                avatar = new_avatar = save_bytes(data, ext)
            db().execute(
                "UPDATE users SET full_name=?,username=?,email=?,mobile=?,dob=?,gender=?,"
                "address=?,avatar=? WHERE id=?",
                (
                    f["full_name"], f["username"], f["email"], f["mobile"], f["dob"],
                    f["gender"], f["address"], avatar, g.user["id"],
                ),
            )
            record_activity(g.user["id"], "profile_updated")
            db().commit()
        except StorageUnavailable:
            db().rollback()
            if new_avatar:
                try:
                    remove_file(new_avatar)
                except StorageUnavailable:
                    app.logger.exception("Could not remove unreferenced profile image")
            app.logger.exception("Could not store profile image")
            flash("Profile storage is unavailable. Try again shortly.", "error")
        except ValueError as e:
            flash(str(e), "error")
        except (sqlite3.IntegrityError, psycopg.IntegrityError):
            if new_avatar:
                try:
                    remove_file(new_avatar)
                except StorageUnavailable:
                    app.logger.exception("Could not remove unreferenced profile image")
            if db().execute("SELECT 1 FROM users WHERE mobile=? AND id!=?",
                            (f["mobile"], g.user["id"])).fetchone():
                flash("That mobile number is already registered.", "error")
            else:
                flash("That username is already taken.", "error")
        else:
            if new_avatar and g.user["avatar"]:
                try:
                    remove_file(g.user["avatar"])
                except StorageUnavailable:
                    app.logger.exception("Could not remove old profile image")
                    flash("Profile saved, but the previous profile image could not be removed.", "error")
                    return redirect(url_for("profile"))
            flash("Profile saved.", "success")
        return redirect(url_for("profile"))
    return render_template("profile.html")


@app.route("/avatar")
@login_required
def avatar():
    if not g.user["avatar"]:
        return send_file(os.path.join(app.static_folder, "images", "avatar.svg"))
    ext = g.user["avatar"].rsplit(".", 1)[-1].lower()
    if ext not in ("jpg", "jpeg", "png"):
        abort(404)
    return send_file(
        io.BytesIO(read_stored_bytes(g.user["avatar"])),
        mimetype=MIMES[ext],
        max_age=0,
    )


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        current, new = request.form.get("current", ""), request.form.get("new", "")
        if len(current) > 1024 or not check_password_hash(g.user["password_hash"], current):
            flash("Current password is incorrect.", "error")
        elif not 6 <= len(new) <= 1024 or new != request.form.get("confirm"):
            flash("New password must be 6 to 1,024 characters and both entries must match.", "error")
        else:
            db().execute("UPDATE users SET password_hash=? WHERE id=?",
                         (generate_password_hash(new), g.user["id"]))
            db().commit()
            flash("Password changed.", "success")
        return redirect(url_for("settings"))
    return render_template("settings.html")


@app.get("/healthz")
def healthz():
    return jsonify(ready=True)


@app.errorhandler(StorageUnavailable)
def storage_unavailable(error):
    message = str(error)
    if request.endpoint == "upload":
        return jsonify(error=message), 503
    return render_template("error.html", code=503, message=message), 503


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(503)
def error_page(e):
    message = (
        "The upload is larger than 10 MB."
        if e.code == 413 else e.description
    )
    if request.path == "/upload":
        return jsonify(error=message), e.code
    return render_template("error.html", code=e.code, message=message), e.code


app.config["BDV_STORAGE_INITIALIZED"] = False
if not config.VERCEL_DEPLOYMENT:
    init_db()
app.jinja_env.globals["SINGLE_USER_MODE"] = config.SINGLE_USER_MODE

if __name__ == "__main__":
    print(f"\n  Laptop:  http://127.0.0.1:5000\n  Phone:   http://{lan_ip()}:5000  (same Wi-Fi)\n")
    app.run(host="0.0.0.0", port=5000, debug=False)
