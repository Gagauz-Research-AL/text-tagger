import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("RANKER_SERVER_URL", "http://ranker.test:8081")

import auth
import server
from auth import (
    ROLE_ADMIN,
    ROLE_NONE,
    ROLE_VERIFIER,
    AuthStore,
    CooldownLimiter,
)
from backlog import SqliteBacklogRepository


class AuthStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AuthStore(Path(self.tmp.name) / "auth.sqlite3")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_hashes_are_argon2id_and_never_plaintext(self):
        self.store.create_user(
            "alice", "correct-horse-battery", "correct recovery passphrase",
            ROLE_VERIFIER,
        )
        row = self.store.conn.execute(
            "SELECT * FROM users WHERE username = 'alice'"
        ).fetchone()
        self.assertTrue(row["password_hash"].startswith("$argon2id$"))
        self.assertTrue(row["recovery_passphrase_hash"].startswith("$argon2id$"))
        self.assertNotIn("correct-horse-battery", row["password_hash"])
        self.assertNotEqual(row["password_hash"], row["recovery_passphrase_hash"])
        self.assertIsNotNone(self.store.authenticate("alice", "correct-horse-battery"))
        self.assertIsNone(self.store.authenticate("alice", "wrong-password"))

    def test_session_revocation_and_role_change_invalidate(self):
        user = self.store.create_user(
            "alice", "correct-horse-battery", "correct recovery passphrase",
            ROLE_VERIFIER,
        )
        token, ttl = self.store.issue_session(user)
        self.assertEqual(ttl, self.store.session_ttl)
        self.assertEqual(self.store.validate_session(token)["role"], ROLE_VERIFIER)
        self.store.set_role("alice", ROLE_ADMIN)
        self.assertIsNone(self.store.validate_session(token))

        user = self.store.get_user(user["user_id"])
        token, _ = self.store.issue_session(user)
        self.assertIsNotNone(self.store.validate_session(token))
        self.store.revoke_token(token)
        self.assertIsNone(self.store.validate_session(token))

    def test_invite_registration_role_and_single_use(self):
        invite = self.store.create_invite(ROLE_VERIFIER)
        user = self.store.register_with_invite(
            invite["code"], "bob", "correct-horse-battery",
            "correct recovery passphrase",
        )
        self.assertEqual(user["role"], ROLE_VERIFIER)
        with self.assertRaisesRegex(ValueError, "already used"):
            self.store.register_with_invite(
                invite["code"], "carol", "correct-horse-battery",
                "correct recovery passphrase",
            )

    def test_invite_rejects_bad_expired_and_revoked_codes(self):
        with self.assertRaisesRegex(ValueError, "invalid"):
            self.store.register_with_invite(
                "txta_missing", "bob", "correct-horse-battery",
                "correct recovery passphrase",
            )
        expired = self.store.create_invite(ROLE_VERIFIER, expires_seconds=1)
        time.sleep(1.1)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.store.register_with_invite(
                expired["code"], "bob", "correct-horse-battery",
                "correct recovery passphrase",
            )
        revoked = self.store.create_invite(ROLE_VERIFIER)
        self.assertTrue(self.store.revoke_invite(revoked["code"]))
        with self.assertRaisesRegex(ValueError, "invalid"):
            self.store.register_with_invite(
                revoked["code"], "bob", "correct-horse-battery",
                "correct recovery passphrase",
            )

    def test_reset_rotates_optional_recovery_and_revokes_sessions(self):
        user = self.store.create_user(
            "alice", "correct-horse-battery", "correct recovery passphrase",
            ROLE_VERIFIER,
        )
        token, _ = self.store.issue_session(user)
        self.assertIsNotNone(self.store.reset_password_with_passphrase(
            "alice", "correct recovery passphrase", "new-correct-horse-battery",
        ))
        self.assertIsNone(self.store.validate_session(token))
        self.assertIsNone(self.store.authenticate("alice", "correct-horse-battery"))
        self.assertIsNotNone(self.store.authenticate("alice", "new-correct-horse-battery"))

        token, _ = self.store.issue_session(self.store.get_user(user["user_id"]))
        self.assertIsNotNone(self.store.reset_password_with_passphrase(
            "alice", "correct recovery passphrase", "third-correct-horse-battery",
            "new recovery passphrase",
        ))
        self.assertIsNone(self.store.validate_session(token))
        self.assertIsNone(self.store.reset_password_with_passphrase(
            "alice", "correct recovery passphrase", "fourth-correct-horse-battery",
        ))

    def test_reset_rejects_unchanged_password_and_recovery(self):
        user = self.store.create_user(
            "alice", "correct-horse-battery", "correct recovery passphrase",
            ROLE_VERIFIER,
        )
        token, _ = self.store.issue_session(user)
        with self.assertRaisesRegex(ValueError, "login password must differ"):
            self.store.reset_password_with_passphrase(
                "alice", "correct recovery passphrase", "correct-horse-battery",
            )
        self.assertIsNotNone(self.store.validate_session(token))
        self.assertIsNotNone(self.store.authenticate("alice", "correct-horse-battery"))

        with self.assertRaisesRegex(ValueError, "recovery passphrase must differ"):
            self.store.reset_password_with_passphrase(
                "alice", "correct recovery passphrase", "new-correct-horse-battery",
                "correct recovery passphrase",
            )
        self.assertIsNotNone(self.store.validate_session(token))
        self.assertIsNotNone(self.store.authenticate("alice", "correct-horse-battery"))
        self.assertIsNone(self.store.authenticate("alice", "new-correct-horse-battery"))


class FakeClock:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class CooldownLimiterTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.limiter = CooldownLimiter(2, 20, 60, clock=self.clock)

    def test_first_two_requests_pass_and_third_starts_cooldown(self):
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.assertEqual(self.limiter.allow(), (False, 60))
        self.assertEqual(self.limiter.allow(), (False, 60))

    def test_cooldown_expires_and_allows_a_fresh_window(self):
        self.assertTrue(self.limiter.allow()[0])
        self.assertTrue(self.limiter.allow()[0])
        self.assertEqual(self.limiter.allow(), (False, 60))

        self.clock.advance(59)
        self.assertEqual(self.limiter.allow(), (False, 1))

        self.clock.advance(1)
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.assertEqual(self.limiter.allow(), (False, 60))

    def test_rolling_window_expires_older_requests(self):
        self.clock.value = 0
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.clock.advance(19)
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.clock.advance(2)
        self.assertEqual(self.limiter.allow(), (True, 0))
        self.assertEqual(self.limiter.allow(), (False, 60))


class AuthServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.SERVICE_API_KEY = "test-service-key"
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.repo = SqliteBacklogRepository(Path(self.tmp.name) / "backlog.sqlite3")
        server.auth = AuthStore(Path(self.tmp.name) / "auth.sqlite3")
        server.login_limiter = server.RateLimiter(10, 300)
        server.register_limiter = server.RateLimiter(5, 3600)
        server.reset_limiter = server.RateLimiter(5, 3600)
        server.service_import_limiter = server.CooldownLimiter(2, 20, 60)
        self.user = server.auth.create_user(
            "alice", "correct-horse-battery", "correct recovery passphrase",
            ROLE_VERIFIER,
        )

    def tearDown(self):
        server.repo.close()
        server.auth.close()
        self.tmp.cleanup()

    def request(self, method, path, payload=None, cookie=None, headers=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", f"{server.COOKIE_NAME}={cookie}")
        for name, value in (headers or {}).items():
            req.add_header(name, value)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.getcode(), response.read(), response.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def login(self, username="alice", password="correct-horse-battery"):
        status, body, headers = self.request("POST", "/api/auth/login", {
            "username": username,
            "password": password,
        })
        cookie = headers.get("Set-Cookie", "").split(";", 1)[0].split("=", 1)[-1]
        return status, json.loads(body), headers, cookie

    def body(self, response):
        raw = response[1]
        return json.loads(raw) if raw else {}

    def test_default_deny_and_public_pages(self):
        status, body, headers = self.request("GET", "/api/ui-config")
        self.assertEqual(status, 401)
        self.assertEqual(self.body((status, body, headers))["error"], "authentication required")
        status, login_html, _ = self.request("GET", "/login")
        self.assertEqual(status, 200)
        self.assertNotIn(b"register-form", login_html)
        self.assertEqual(self.request("GET", "/register")[0], 200)
        self.assertEqual(self.request("GET", "/register?invite=example")[0], 200)
        self.assertEqual(self.request("GET", "/reset-password")[0], 200)
        self.assertEqual(self.request("GET", "/static/auth.css")[0], 200)

    def test_login_cookie_flags_and_me(self):
        status, body, headers, cookie = self.login()
        self.assertEqual(status, 200)
        set_cookie = headers.get("Set-Cookie")
        self.assertIn(f"{server.COOKIE_NAME}=", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        self.assertIn("Path=/", set_cookie)
        self.assertIn("Max-Age=43200", set_cookie)
        self.assertEqual(body["user"]["username"], "alice")

        status, raw, _ = self.request("GET", "/api/auth/me", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["user"]["role"], ROLE_VERIFIER)

    def test_prod_cookie_name_and_secure_flag(self):
        old_name, old_secure = server.COOKIE_NAME, server.COOKIE_SECURE
        try:
            server.COOKIE_NAME = "__Host-txta_session"
            server.COOKIE_SECURE = True
            status, _, headers, _ = self.login()
            self.assertEqual(status, 200)
            self.assertIn("__Host-txta_session=", headers.get("Set-Cookie"))
            self.assertIn("Secure", headers.get("Set-Cookie"))
        finally:
            server.COOKIE_NAME, server.COOKIE_SECURE = old_name, old_secure

    def test_none_user_authenticates_but_is_denied(self):
        server.auth.create_user(
            "pending", "correct-horse-battery", "correct recovery passphrase",
            ROLE_NONE,
        )
        status, _, _, cookie = self.login("pending", "correct-horse-battery")
        self.assertEqual(status, 200)
        status, raw, _ = self.request("GET", "/api/ui-config", cookie=cookie)
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["error"], "account awaiting verification")
        status, raw, _ = self.request("GET", "/api/auth/me", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["user"]["role"], ROLE_NONE)

    def test_invite_registration_and_reset(self):
        invite = server.auth.create_invite(ROLE_VERIFIER)
        status, raw, _ = self.request("POST", "/api/auth/register", {
            "invite_code": invite["code"],
            "username": "bob",
            "password": "correct-horse-battery",
            "recovery_passphrase": "correct recovery passphrase",
        })
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(raw)["user"]["role"], ROLE_VERIFIER)

        status, raw, _ = self.request("POST", "/api/auth/reset-password", {
            "username": "bob",
            "recovery_passphrase": "correct recovery passphrase",
            "new_password": "new-correct-horse-battery",
            "new_password_confirm": "new-correct-horse-battery",
            "new_recovery_passphrase": "new recovery passphrase",
            "new_recovery_passphrase_confirm": "new recovery passphrase",
        })
        self.assertEqual(status, 200)
        self.assertEqual(self.login("bob", "new-correct-horse-battery")[0], 200)
        self.assertEqual(self.login("bob", "correct-horse-battery")[0], 401)

    def test_reset_rejects_unchanged_password_and_recovery(self):
        status, raw, _ = self.request("POST", "/api/auth/reset-password", {
            "username": "alice",
            "recovery_passphrase": "correct recovery passphrase",
            "new_password": "correct-horse-battery",
            "new_password_confirm": "correct-horse-battery",
        })
        self.assertEqual(status, 400)
        self.assertIn("must differ", json.loads(raw)["error"])

        status, raw, _ = self.request("POST", "/api/auth/reset-password", {
            "username": "alice",
            "recovery_passphrase": "correct recovery passphrase",
            "new_password": "new-correct-horse-battery",
            "new_password_confirm": "new-correct-horse-battery",
            "new_recovery_passphrase": "correct recovery passphrase",
            "new_recovery_passphrase_confirm": "correct recovery passphrase",
        })
        self.assertEqual(status, 400)
        self.assertIn("must differ", json.loads(raw)["error"])
        self.assertEqual(self.login("alice", "correct-horse-battery")[0], 200)

    def test_reset_confirmation_mismatch_and_bad_passphrase(self):
        status, raw, _ = self.request("POST", "/api/auth/reset-password", {
            "username": "alice",
            "recovery_passphrase": "correct recovery passphrase",
            "new_password": "new-correct-horse-battery",
            "new_password_confirm": "different",
        })
        self.assertEqual(status, 400)
        status, raw, _ = self.request("POST", "/api/auth/reset-password", {
            "username": "alice",
            "recovery_passphrase": "wrong recovery passphrase",
            "new_password": "new-correct-horse-battery",
            "new_password_confirm": "new-correct-horse-battery",
        })
        self.assertEqual(status, 401)

    def test_logout_revokes_cookie(self):
        _, _, _, cookie = self.login()
        status, _, headers = self.request("POST", "/api/auth/logout", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers.get("Set-Cookie"))
        self.assertEqual(self.request("GET", "/api/auth/me", cookie=cookie)[0], 401)

    def test_cross_origin_post_rejected(self):
        status, raw, _ = self.request(
            "POST", "/api/auth/login",
            {"username": "alice", "password": "correct-horse-battery"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["error"], "cross-origin request rejected")

    def test_security_headers_and_strict_csp(self):
        status, _, headers = self.request("GET", "/login")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
        csp = headers.get("Content-Security-Policy")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)

    def test_health_and_service_import_on_public_8080(self):
        req = urllib.request.Request(self.base + "/health")
        with urllib.request.urlopen(req, timeout=5) as response:
            self.assertEqual(response.getcode(), 200)
            self.assertEqual(json.loads(response.read()), {"status": "ok"})

        task = {"data": {"raw_text": "Hello", "file_name": "a.txt"}}
        data = json.dumps([task]).encode()
        req = urllib.request.Request(
            self.base + "/api/projects/1/import", data=data, method="POST",
        )
        req.add_header("Content-Type", "application/json")
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("missing service key was accepted")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 401)

        req = urllib.request.Request(
            self.base + "/api/projects/1/import", data=data, method="POST",
        )
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Token {server.SERVICE_API_KEY}")
        with urllib.request.urlopen(req, timeout=5) as response:
            self.assertEqual(response.getcode(), 201)
            self.assertEqual(json.loads(response.read())["task_count"], 1)

    def test_service_key_rejected_on_normal_ui_endpoint(self):
        data = json.dumps({"id": 1, "text": "Edited"}).encode()
        req = urllib.request.Request(
            self.base + "/api/result", data=data, method="POST",
        )
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Token {server.SERVICE_API_KEY}")
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("service key authorized a normal UI endpoint")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 401)

    def test_service_import_limiter_counts_invalid_keys_and_starts_cooldown(self):
        data = json.dumps([{"data": {"raw_text": "Hello"}}]).encode()
        for _ in range(2):
            req = urllib.request.Request(
                self.base + "/api/projects/1/import", data=data, method="POST",
            )
            req.add_header("Content-Type", "application/json")
            req.add_header("Authorization", "Token wrong")
            try:
                urllib.request.urlopen(req, timeout=5)
                self.fail("invalid service key was accepted")
            except urllib.error.HTTPError as error:
                self.assertEqual(error.code, 401)

        req = urllib.request.Request(
            self.base + "/api/projects/1/import", data=data, method="POST",
        )
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Token {server.SERVICE_API_KEY}")
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("request during cooldown was accepted")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 429)
            self.assertEqual(error.headers.get("Retry-After"), "60")

    def test_auth_routes_require_json_content_type(self):
        data = b"username=alice&password=correct-horse-battery"
        req = urllib.request.Request(
            self.base + "/api/auth/login", data=data, method="POST",
        )
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("non-JSON auth request was accepted")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 415)


if __name__ == "__main__":
    unittest.main()
