import io
import os
import tempfile
import unittest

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

    def test_single_user_mode_reinitializes_account_and_keeps_profile_accessible(self):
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

            vault.init_single_user()
            for path in ("/dashboard", "/activity", "/documents", "/profile", "/settings", "/avatar"):
                with self.subTest(path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    response.close()

            profile = self.client.get("/profile")
            self.assertIn(b"Single User", profile.data)
            self.assertIn(b"disabled", profile.data)
            self.assertNotIn(b"Save profile", profile.data)
            self.assertEqual(self.client.get("/register").status_code, 403)
        finally:
            config.SINGLE_USER_MODE = original_values["mode"]
            config.SINGLE_USER_USERNAME = original_values["username"]
            config.SINGLE_USER_FULL_NAME = original_values["full_name"]
            config.SINGLE_USER_PASSWORD = original_values["password"]
            vault.app.jinja_env.globals["SINGLE_USER_MODE"] = original_template_mode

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

    def test_database_startup_removes_old_rate_limit_table(self):
        with vault.app.app_context():
            vault.db().execute("CREATE TABLE otp_rate_limits(mobile TEXT)")
            vault.db().commit()
        vault.init_db()
        with vault.app.app_context():
            table = vault.db().execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='otp_rate_limits'"
            ).fetchone()
            self.assertIsNone(table)


if __name__ == "__main__":
    unittest.main()
