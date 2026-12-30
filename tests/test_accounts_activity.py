import io
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import app as vault
import config
from werkzeug.security import check_password_hash


class AccountAndActivityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bdv-account-test-")
        self.original_database = config.DATABASE
        self.original_upload_dir = config.UPLOAD_DIR
        config.DATABASE = os.path.join(self.temp_dir.name, "database", "vault.db")
        config.UPLOAD_DIR = os.path.join(self.temp_dir.name, "uploads")
        vault.init_db()
        with vault.app.app_context():
            vault.db().execute("DELETE FROM activity_logs")
            vault.db().execute("DELETE FROM users")
            vault.db().commit()
        self.client = vault.app.test_client()

    def tearDown(self):
        config.DATABASE = self.original_database
        config.UPLOAD_DIR = self.original_upload_dir
        self.temp_dir.cleanup()

    def csrf(self, client, path):
        client.get(path)
        with client.session_transaction() as state:
            return state["csrf"]

    def register_payload(self, csrf, username="test-user", mobile=""):
        return {
            "csrf_token": csrf,
            "full_name": "Test User",
            "username": username,
            "email": "test@example.com",
            "mobile": mobile,
            "password": "securepass",
            "confirm_password": "securepass",
        }

    def create_account(self, client, username="test-user", mobile=""):
        csrf = self.csrf(client, "/register")
        return client.post(
            "/register",
            data=self.register_payload(csrf, username=username, mobile=mobile),
        )

    def sign_in(self, client, username="test-user", password="securepass"):
        csrf = self.csrf(client, "/")
        return client.post("/", data={
            "csrf_token": csrf,
            "username": username,
            "password": password,
        })

    def test_sign_in_page_has_no_password_recovery_link_or_route(self):
        login_page = self.client.get("/")
        self.assertNotIn(b"Forgot password", login_page.data)
        paths = {rule.rule for rule in vault.app.url_map.iter_rules()}
        self.assertFalse(any(path.startswith("/forgot-password") for path in paths))

    def test_registration_signs_in_and_opens_dashboard(self):
        created = self.create_account(self.client)
        self.assertEqual(created.status_code, 302)
        self.assertEqual(created.headers["Location"], "/dashboard")
        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"Account created successfully.", dashboard.data)
        self.assertIn(b"Total documents", dashboard.data)
        self.assertIn(b'href="/documents/identity"', dashboard.data)

        logout_csrf = self.csrf(self.client, "/dashboard")
        self.client.post("/logout", data={"csrf_token": logout_csrf})
        signed_in = self.sign_in(self.client)
        self.assertEqual(signed_in.status_code, 302)
        self.assertEqual(signed_in.headers["Location"], "/dashboard")

        with vault.app.app_context():
            user = vault.db().execute(
                "SELECT mobile,password_hash FROM users WHERE username='test-user'"
            ).fetchone()
            self.assertIsNone(user["mobile"])
            self.assertTrue(check_password_hash(user["password_hash"], "securepass"))

    def test_activity_page_records_creation_and_profile_updates_per_user(self):
        self.assertEqual(self.create_account(self.client).status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

        profile_csrf = self.csrf(self.client, "/profile")
        updated = self.client.post("/profile", data={
            "csrf_token": profile_csrf,
            "full_name": "Updated Name",
            "username": "test-user",
            "email": "updated@example.com",
            "mobile": "",
            "dob": "",
            "gender": "",
            "address": "",
        })
        self.assertEqual(updated.status_code, 302)
        dashboard = self.client.get("/dashboard")
        self.assertIn(b"Recent activity", dashboard.data)
        self.assertIn(b"Account created", dashboard.data)
        self.assertIn(b'<svg viewBox="0 0 24 24"', dashboard.data)

        activity_page = self.client.get("/activity")
        self.assertEqual(activity_page.status_code, 200)
        self.assertIn(b"Account created", activity_page.data)
        self.assertIn(b"Profile updated", activity_page.data)
        self.assertIn(b'<svg viewBox="0 0 24 24"', activity_page.data)

        with vault.app.app_context():
            vault.db().execute(
                "INSERT INTO users(username,password_hash,full_name) VALUES(?,?,?)",
                ("other-user", "unused", "Other User"),
            )
            other_user_id = vault.db().execute(
                "SELECT id FROM users WHERE username='other-user'"
            ).fetchone()["id"]
            vault.db().commit()
        other_client = vault.app.test_client()
        other_client.get("/")
        with other_client.session_transaction() as state:
            state["uid"] = other_user_id
        other_page = other_client.get("/activity")
        self.assertEqual(other_page.status_code, 200)
        self.assertNotIn(b"Account created", other_page.data)
        self.assertNotIn(b"Profile updated", other_page.data)

        anonymous_page = vault.app.test_client().get("/activity")
        self.assertEqual(anonymous_page.status_code, 302)

    def test_activity_page_records_sign_in_and_document_actions(self):
        self.assertEqual(self.create_account(self.client).status_code, 302)
        logout_csrf = self.csrf(self.client, "/dashboard")
        self.client.post("/logout", data={"csrf_token": logout_csrf})
        self.assertEqual(self.sign_in(self.client).status_code, 302)

        upload_csrf = self.csrf(self.client, "/dashboard")
        uploaded = self.client.post("/upload", data={
            "csrf_token": upload_csrf,
            "category": "Identity",
            "file": (io.BytesIO(b"sample document"), "notes.txt"),
        }, content_type="multipart/form-data")
        self.assertEqual(uploaded.status_code, 200)

        with vault.app.app_context():
            document_id = vault.db().execute(
                "SELECT id FROM documents WHERE user_id=(SELECT id FROM users WHERE username=?)",
                ("test-user",),
            ).fetchone()["id"]
        self.assertEqual(self.client.get(f"/preview/{document_id}").status_code, 200)
        downloaded = self.client.get(f"/download/{document_id}")
        self.assertEqual(downloaded.status_code, 200)
        downloaded.close()

        delete_csrf = self.csrf(self.client, "/activity")
        deleted = self.client.post(f"/delete/{document_id}", data={
            "csrf_token": delete_csrf,
            "back": "/activity",
        })
        self.assertEqual(deleted.status_code, 302)

        activity_page = self.client.get("/activity")
        self.assertIn(b"Signed in", activity_page.data)
        self.assertIn(b"Document uploaded", activity_page.data)
        self.assertIn(b"Document viewed", activity_page.data)
        self.assertIn(b"Document downloaded", activity_page.data)
        self.assertIn(b"Document deleted", activity_page.data)

    def test_document_metadata_search_categories_and_private_access(self):
        self.assertEqual(self.create_account(self.client).status_code, 302)
        csrf = self.csrf(self.client, "/documents")
        uploaded = self.client.post("/upload", data={
            "csrf_token": csrf,
            "category": "Identity",
            "name": "Travel ID",
            "description": "Passport for travel",
            "file": (io.BytesIO(b"private notes"), "notes.txt"),
        }, content_type="multipart/form-data")
        self.assertEqual(uploaded.status_code, 200)
        second = self.client.post("/upload", data={
            "csrf_token": csrf,
            "category": "Identity",
            "name": "Aadhaar copy",
            "file": (io.BytesIO(b"second document"), "aadhaar.txt"),
        }, content_type="multipart/form-data")
        self.assertEqual(second.status_code, 200)

        identity = self.client.get("/documents/identity?q=passport")
        self.assertEqual(identity.status_code, 200)
        self.assertIn(b"Travel ID", identity.data)
        self.assertIn(b"Passport for travel", identity.data)
        self.assertNotIn(b"Travel ID", self.client.get("/documents/education").data)
        sorted_docs = self.client.get("/documents/identity?sort=az")
        self.assertLess(sorted_docs.data.index(b"Aadhaar copy"), sorted_docs.data.index(b"Travel ID"))

        with vault.app.app_context():
            doc_id = vault.db().execute(
                "SELECT id FROM documents WHERE name=?", ("Travel ID",)
            ).fetchone()["id"]
            vault.db().execute(
                "INSERT INTO users(username,password_hash,full_name) VALUES(?,?,?)",
                ("other-user", "unused", "Other User"),
            )
            other_user_id = vault.db().execute(
                "SELECT id FROM users WHERE username=?", ("other-user",)
            ).fetchone()["id"]
            vault.db().commit()

        preview = self.client.get(f"/preview/{doc_id}?back=/documents/identity")
        self.assertEqual(preview.status_code, 200)
        self.assertIn(b'href="/documents/identity"', preview.data)
        self.assertIn(b"Passport for travel", preview.data)
        downloaded = self.client.get(f"/download/{doc_id}")
        self.assertEqual(downloaded.data, b"private notes")

        other_client = vault.app.test_client()
        other_client.get("/")
        with other_client.session_transaction() as state:
            state["uid"] = other_user_id
        self.assertEqual(other_client.get(f"/download/{doc_id}").status_code, 404)
        self.assertEqual(other_client.get(f"/file/{doc_id}").status_code, 404)
        self.assertEqual(vault.app.test_client().get(f"/preview/{doc_id}").status_code, 302)
        with vault.app.app_context():
            vault.db().execute(
                "UPDATE documents SET stored=? WHERE id=?", ("../../database/vault.db", doc_id)
            )
            vault.db().commit()
        self.assertEqual(self.client.get(f"/download/{doc_id}").status_code, 404)

    def test_upload_rejects_mismatched_content_and_missing_csrf(self):
        self.assertEqual(self.create_account(self.client).status_code, 302)
        csrf = self.csrf(self.client, "/documents")
        rejected = self.client.post("/upload", data={
            "csrf_token": csrf,
            "category": "Identity",
            "file": (io.BytesIO(b"not a pdf"), "forged.pdf"),
        }, content_type="multipart/form-data")
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(self.client.post("/logout").status_code, 400)

    def test_upload_enforces_exact_maximum_file_size(self):
        self.assertEqual(self.create_account(self.client).status_code, 302)
        csrf = self.csrf(self.client, "/documents")
        too_large = b"x" * (config.MAX_FILE_BYTES + 1)
        response = self.client.post("/upload", data={
            "csrf_token": csrf,
            "category": "Other",
            "file": (io.BytesIO(too_large), "large.txt"),
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"larger than 10 MB", response.data)

    def test_protected_routes_and_invalid_paths(self):
        anonymous = vault.app.test_client()
        for path in ("/dashboard", "/activity", "/documents", "/profile", "/settings"):
            with self.subTest(path=path):
                self.assertEqual(anonymous.get(path).status_code, 302)

        self.assertEqual(self.create_account(self.client).status_code, 302)
        for path in (
            "/dashboard",
            "/activity",
            "/documents",
            "/documents/identity",
            "/documents/education",
            "/documents/address",
            "/documents/other",
            "/profile",
            "/settings",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for path in ("/dashboard4", "/documents/not-a-category", "/preview/999", "/file/999"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/logout").status_code, 405)

    def test_single_user_mode_preserves_data_and_allows_document_account_updates(self):
        original_values = {
            "mode": config.SINGLE_USER_MODE,
            "username": config.SINGLE_USER_USERNAME,
            "full_name": config.SINGLE_USER_FULL_NAME,
            "password": config.SINGLE_USER_PASSWORD,
        }
        original_template_mode = vault.app.jinja_env.globals["SINGLE_USER_MODE"]
        try:
            config.SINGLE_USER_MODE = True
            config.SINGLE_USER_USERNAME = "single-user"
            config.SINGLE_USER_FULL_NAME = "Single User"
            config.SINGLE_USER_PASSWORD = "private-only-password"
            vault.app.jinja_env.globals["SINGLE_USER_MODE"] = True
            vault.init_single_user()

            csrf = self.csrf(self.client, "/")
            signed_in = self.client.post("/", data={
                "csrf_token": csrf,
                "username": "single-user",
                "password": "private-only-password",
            })
            self.assertEqual(signed_in.status_code, 302)
            self.assertEqual(signed_in.headers["Location"], "/dashboard")

            upload_csrf = self.csrf(self.client, "/dashboard")
            uploaded = self.client.post("/upload", data={
                "csrf_token": upload_csrf,
                "category": "Education",
                "file": (io.BytesIO(b"certificate"), "certificate.txt"),
            }, content_type="multipart/form-data")
            self.assertEqual(uploaded.status_code, 200)
            with vault.app.app_context():
                document_id = vault.db().execute(
                    "SELECT id FROM documents WHERE name='certificate.txt'"
                ).fetchone()["id"]

            vault.init_single_user()
            for path in ("/dashboard", "/activity", "/documents", "/profile", "/settings", "/avatar"):
                with self.subTest(path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    response.close()

            profile = self.client.get("/profile")
            self.assertIn(b"Single User", profile.data)
            self.assertIn(b"disabled", profile.data)
            self.assertIn(b"Save profile", profile.data)

            profile_csrf = self.csrf(self.client, "/profile")
            updated = self.client.post("/profile", data={
                "csrf_token": profile_csrf,
                "full_name": "Updated Single User",
                "email": "updated@example.com",
                "mobile": "",
                "dob": "",
                "gender": "",
                "address": "",
            })
            self.assertEqual(updated.status_code, 302)
            settings_csrf = self.csrf(self.client, "/settings")
            password_update = self.client.post("/settings", data={
                "csrf_token": settings_csrf,
                "current": "private-only-password",
                "new": "changed-single-password",
                "confirm": "changed-single-password",
            })
            self.assertEqual(password_update.status_code, 302)
            vault.init_single_user()
            with vault.app.app_context():
                self.assertEqual(
                    vault.db().execute("SELECT COUNT(*) FROM users").fetchone()[0], 1
                )
                self.assertEqual(
                    vault.db().execute("SELECT id FROM documents").fetchone()["id"],
                    document_id,
                )
            logout_csrf = self.csrf(self.client, "/dashboard")
            self.assertEqual(
                self.client.post("/logout", data={"csrf_token": logout_csrf}).status_code,
                302,
            )
            self.assertEqual(
                self.sign_in(self.client, "single-user", "private-only-password").status_code,
                200,
            )
            self.assertEqual(
                self.sign_in(self.client, "single-user", "changed-single-password").status_code,
                302,
            )
            self.assertEqual(self.client.get(f"/preview/{document_id}").status_code, 200)
            self.assertEqual(self.client.get("/register").status_code, 403)
        finally:
            config.SINGLE_USER_MODE = original_values["mode"]
            config.SINGLE_USER_USERNAME = original_values["username"]
            config.SINGLE_USER_FULL_NAME = original_values["full_name"]
            config.SINGLE_USER_PASSWORD = original_values["password"]
            vault.app.jinja_env.globals["SINGLE_USER_MODE"] = original_template_mode

    def test_single_user_seed_refuses_conflicting_account_without_deleting_data(self):
        with vault.app.app_context():
            vault.db().execute(
                "INSERT INTO users(username,password_hash,full_name) VALUES(?,?,?)",
                ("existing-user", "unused", "Existing User"),
            )
            vault.db().commit()
        original_values = (
            config.SINGLE_USER_MODE,
            config.SINGLE_USER_USERNAME,
            config.SINGLE_USER_FULL_NAME,
            config.SINGLE_USER_PASSWORD,
        )
        try:
            config.SINGLE_USER_MODE = True
            config.SINGLE_USER_USERNAME = "configured-user"
            config.SINGLE_USER_FULL_NAME = "Configured User"
            config.SINGLE_USER_PASSWORD = "temporary-password"
            with self.assertRaises(vault.SingleUserAccountConflict):
                vault.init_single_user()
            with vault.app.app_context():
                users = vault.db().execute("SELECT username FROM users").fetchall()
                self.assertEqual([row["username"] for row in users], ["existing-user"])
        finally:
            (
                config.SINGLE_USER_MODE,
                config.SINGLE_USER_USERNAME,
                config.SINGLE_USER_FULL_NAME,
                config.SINGLE_USER_PASSWORD,
            ) = original_values

    def test_password_can_be_changed_from_settings(self):
        self.assertEqual(self.create_account(self.client).status_code, 302)
        csrf = self.csrf(self.client, "/settings")
        response = self.client.post("/settings", data={
            "csrf_token": csrf,
            "current": "securepass",
            "new": "updatedpass",
            "confirm": "updatedpass",
        })
        self.assertEqual(response.status_code, 302)
        with vault.app.app_context():
            password_hash = vault.db().execute(
                "SELECT password_hash FROM users WHERE username='test-user'"
            ).fetchone()["password_hash"]
            self.assertTrue(check_password_hash(password_hash, "updatedpass"))

    def test_database_initialization_preserves_unrelated_table_data(self):
        with vault.app.app_context():
            vault.db().execute("CREATE TABLE otp_rate_limits(mobile TEXT)")
            vault.db().execute("INSERT INTO otp_rate_limits(mobile) VALUES(?)", ("1234567890",))
            vault.db().commit()
        vault.init_db()
        with vault.app.app_context():
            row = vault.db().execute("SELECT mobile FROM otp_rate_limits").fetchone()
            self.assertEqual(row["mobile"], "1234567890")

    def test_supabase_object_store_adapter_keeps_object_keys_private(self):
        original_values = (
            config.SUPABASE_URL,
            config.SUPABASE_SERVICE_ROLE_KEY,
            config.SUPABASE_STORAGE_BUCKET,
        )
        fake_client = Mock()
        bucket = fake_client.storage.from_.return_value
        bucket.download.return_value = b"private content"
        try:
            config.SUPABASE_URL = "https://example.supabase.co"
            config.SUPABASE_SERVICE_ROLE_KEY = "server-only-test-key"
            config.SUPABASE_STORAGE_BUCKET = "private-documents"
            with patch.object(vault, "supabase_client", return_value=fake_client):
                stored = vault.save_bytes(b"private content", "txt")
                self.assertEqual(vault.read_stored_bytes(stored), b"private content")
                bucket.download.assert_called_once_with(stored)
                vault.remove_file(stored)
            self.assertTrue(stored.endswith(".txt"))
            bucket.upload.assert_called_once()
            bucket.remove.assert_called_once_with([stored])
        finally:
            (
                config.SUPABASE_URL,
                config.SUPABASE_SERVICE_ROLE_KEY,
                config.SUPABASE_STORAGE_BUCKET,
            ) = original_values

    def test_production_without_persistence_configuration_shows_setup_page(self):
        original_mode = config.VERCEL_DEPLOYMENT
        original_initialized = vault.app.config["BDV_STORAGE_INITIALIZED"]
        try:
            config.VERCEL_DEPLOYMENT = True
            vault.app.config["BDV_STORAGE_INITIALIZED"] = False
            with patch.dict(os.environ, {}, clear=True):
                response = self.client.get("/")
            self.assertEqual(response.status_code, 503)
            self.assertIn(b"DATABASE_URL", response.data)
            self.assertIn(b"SUPABASE_STORAGE_BUCKET", response.data)
        finally:
            config.VERCEL_DEPLOYMENT = original_mode
            vault.app.config["BDV_STORAGE_INITIALIZED"] = original_initialized

    def test_postgres_adapter_translates_placeholders_and_preserves_row_access(self):
        connection = Mock()
        adapter = vault.DatabaseConnection(connection, postgres=True)
        adapter.execute("SELECT id FROM users WHERE username=?", ("test-user",))
        connection.execute.assert_called_once_with(
            "SELECT id FROM users WHERE username=%s", ("test-user",)
        )
        row = vault.HybridRow((("id", 4), ("username", "test-user")))
        self.assertEqual(row[0], 4)
        self.assertEqual(row["username"], "test-user")


if __name__ == "__main__":
    unittest.main()
