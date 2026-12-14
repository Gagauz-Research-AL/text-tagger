import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RANKER_SERVER_URL", "http://ranker.test:9090")

import server
from auth import ROLE_VERIFIER, AuthStore
from backlog import SqliteBacklogRepository


def make_task(file_name="doc.txt", page_nr=0, sentence_index=1, text="Hello world"):
    return {
        "data": {
            "original": text,
            "raw_text": text,
            "file_name": file_name,
            "page_nr": page_nr,
            "sentence_index": sentence_index,
            "total_sentences": 10,
            "file_line": f"{file_name} | page {page_nr + 1}",
            "page_line": f"sentence {sentence_index}/10",
        },
        "predictions": [{
            "result": [],
            "score": 0.25,
            "model_version": "ranker_v1",
        }],
    }


class ServerEndpointsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.SERVICE_API_KEY = "test-service-key"
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.internal_httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.InternalHandler)
        cls.internal_thread = threading.Thread(
            target=cls.internal_httpd.serve_forever, daemon=True,
        )
        cls.internal_thread.start()
        cls.internal_base = f"http://127.0.0.1:{cls.internal_httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        for httpd, thread in (
            (cls.httpd, cls.thread),
            (cls.internal_httpd, cls.internal_thread),
        ):
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "backlog.sqlite3"
        server.repo = SqliteBacklogRepository(self.path)
        server.auth = AuthStore(Path(self.tmp.name) / "auth.sqlite3")
        server.login_limiter = server.RateLimiter(10, 300)
        server.register_limiter = server.RateLimiter(5, 3600)
        server.reset_limiter = server.RateLimiter(5, 3600)
        self.user = server.auth.create_user(
            "tester",
            "correct-horse-battery",
            "correct recovery passphrase",
            ROLE_VERIFIER,
        )
        self.token, _ = server.auth.issue_session(self.user)

    def tearDown(self):
        server.repo.close()
        server.auth.close()
        self.tmp.cleanup()

    def request(self, method, path, payload=None, authenticated=True):
        status, body, _ = self.request_with_headers(
            method, path, payload, authenticated=authenticated,
        )
        return status, body

    def request_with_headers(self, method, path, payload=None, authenticated=True):
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
        base = self.base
        if method == "POST" and server.is_service_import_path(
            path.split("?", 1)[0].rstrip("/"),
        ):
            base = self.internal_base
        req = urllib.request.Request(base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if authenticated and base == self.base:
            req.add_header("Cookie", f"{server.COOKIE_NAME}={self.token}")
        if base == self.internal_base:
            req.add_header("Authorization", f"Token {server.SERVICE_API_KEY}")
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                raw = response.read().decode()
                try:
                    body = json.loads(raw) if raw else {}
                except json.JSONDecodeError:
                    body = raw
                return response.getcode(), body, response.headers
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            try:
                body = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                body = raw
            return e.code, body, e.headers

    def test_ui_config_endpoint_returns_pagination_settings(self):
        status, body = self.request("GET", "/api/ui-config")

        self.assertEqual(status, 200)
        self.assertEqual(body["page_size"], server.PAGE_SIZE)
        self.assertEqual(body["preload_pages"], server.PRELOAD_PAGES)
        self.assertEqual(body["window_size"], server.PAGE_SIZE * server.PRELOAD_PAGES)

    def test_ui_config_endpoint_exposes_ordered_tag_colors(self):
        status, body = self.request("GET", "/api/ui-config")

        self.assertEqual(status, 200)
        self.assertEqual(body["tag_colors"], server.TAG_COLORS)
        self.assertEqual(
            [entry["tag"] for entry in body["tag_colors"]],
            [
                "deromanised-auto-ranker",
                "dehyphenised-auto-ranker",
                "hyphenised-auto-ranker",
                "romanism",
                "hyphenised",
                "hyphenated-multi-variant",
                "hyphenised-reduplication",
                "proper-name",
                "proper-name-validated",
                "proper-term",
                "proper-term-validated",
                "url",
                "email",
                "phone",
                "dehyphenised-auto",
                "deromanised-auto",
                "new-word",
            ],
        )
        self.assertEqual(
            body["tag_colors"][0],
            {"tag": "deromanised-auto-ranker", "color": "#e83e8c"},
        )

    def test_ui_config_endpoint_exposes_action_required_tags(self):
        status, body = self.request("GET", "/api/ui-config")

        self.assertEqual(status, 200)
        self.assertEqual(
            body["action_required_tags"],
            sorted(server.ACTION_REQUIRED_TAGS),
        )

    def test_load_tag_colors_reads_ordered_list(self):
        path = Path(self.tmp.name) / "tag_color_config.json"
        expected = [
            {"tag": "first", "color": "#112233"},
            {"tag": "second", "color": "#AABBCC"},
        ]
        path.write_text(json.dumps(expected), encoding="utf-8")

        self.assertEqual(server.load_tag_colors(path), expected)

    def test_load_tag_colors_falls_back_on_missing_or_invalid_file(self):
        missing = Path(self.tmp.name) / "missing.json"
        with self.assertLogs("proxy", level="ERROR"):
            self.assertEqual(server.load_tag_colors(missing), server.DEFAULT_TAG_COLORS)

        invalid = Path(self.tmp.name) / "invalid.json"
        invalid.write_text(json.dumps([{"tag": "bad", "color": "red"}]), encoding="utf-8")
        with self.assertLogs("proxy", level="ERROR"):
            self.assertEqual(server.load_tag_colors(invalid), server.DEFAULT_TAG_COLORS)

    def test_positive_int_env_accepts_overrides_and_rejects_invalid_values(self):
        with patch.dict(os.environ, {"PAGE_SIZE": "7"}):
            self.assertEqual(server._positive_int_env("PAGE_SIZE", 5), 7)

        for invalid in ("0", "-1", "abc", ""):
            with self.subTest(value=invalid):
                with patch.dict(os.environ, {"PAGE_SIZE": invalid}):
                    with self.assertLogs("proxy", level="ERROR"):
                        self.assertEqual(server._positive_int_env("PAGE_SIZE", 5), 5)

    def test_import_batches_are_returned_in_fifo_order(self):
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1, text="First"),
            make_task(sentence_index=2, text="Second"),
        ])
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=3, text="Third"),
            make_task(sentence_index=4, text="Fourth"),
        ])

        status, body = self.request("GET", "/api/jobs?offset=0&limit=10")

        self.assertEqual(status, 200)
        self.assertEqual([job["id"] for job in body["jobs"]], [1, 2, 3, 4])
        self.assertEqual(
            [job["text"] for job in body["jobs"]],
            ["First", "Second", "Third", "Fourth"],
        )

    def test_import_preserves_incoming_order_not_score_order(self):
        first = make_task(sentence_index=1, text="First")
        first["predictions"][0]["score"] = 0.1
        second = make_task(sentence_index=2, text="Second")
        second["predictions"][0]["score"] = 0.9

        self.request("POST", "/api/projects/1/import", [first, second])

        status, body = self.request("GET", "/api/jobs?offset=0&limit=10")

        self.assertEqual(status, 200)
        self.assertEqual([job["text"] for job in body["jobs"]], ["First", "Second"])

    def test_jobs_window_supports_offset_limit_and_caps(self):
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1),
            make_task(sentence_index=2),
            make_task(sentence_index=3),
            make_task(sentence_index=4),
        ])

        status, body = self.request("GET", "/api/jobs?offset=1&limit=2")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 4)
        self.assertEqual(body["offset"], 1)
        self.assertEqual(body["limit"], 2)
        self.assertEqual([job["id"] for job in body["jobs"]], [2, 3])

        with patch.object(server, "WINDOW_SIZE", 2):
            status, body = self.request("GET", "/api/jobs?offset=0&limit=99")
        self.assertEqual(status, 200)
        self.assertEqual(body["limit"], 2)
        self.assertEqual(len(body["jobs"]), 2)

    def test_jobs_response_includes_backend_pagination_metadata(self):
        status, body = self.request("GET", "/api/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(body["jobs"], [])
        self.assertEqual(body["total"], 0)
        self.assertEqual(body["total_pages"], 1)
        self.assertIsNone(body["first_pending_offset"])
        self.assertIsNone(body["first_pending_page"])
        self.assertEqual(body["latest_id"], 0)

        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1),
            make_task(sentence_index=2),
            make_task(sentence_index=3),
        ])
        server.repo.update_status(1, "approved")
        server.repo.update_status(2, "skipped")

        with patch.object(server, "PAGE_SIZE", 2):
            status, body = self.request("GET", "/api/jobs?offset=0&limit=0")

        self.assertEqual(status, 200)
        self.assertEqual(body["jobs"], [])
        self.assertEqual(body["total"], 3)
        self.assertEqual(body["total_pages"], 2)
        self.assertEqual(body["first_pending_offset"], 2)
        self.assertEqual(body["first_pending_page"], 1)
        self.assertEqual(body["latest_id"], 3)
        self.assertEqual(body["limit"], 0)

        server.repo.update_status(3, "approved")
        status, body = self.request("GET", "/api/jobs?limit=0")
        self.assertEqual(status, 200)
        self.assertIsNone(body["first_pending_offset"])
        self.assertIsNone(body["first_pending_page"])

    def test_jobs_expose_score_and_explicit_tag_count(self):
        task = make_task(text="Hello world", sentence_index=1)
        task["data"]["tags"] = [{"left_pos": 0, "right_pos": 5, "type": "spelling"}]
        task["predictions"][0]["score"] = 0.75
        self.request("POST", "/api/projects/1/import", [task])

        status, body = self.request("GET", "/api/jobs")

        self.assertEqual(status, 200)
        self.assertEqual(body["jobs"][0]["score"], 0.75)
        self.assertEqual(body["jobs"][0]["tag_count"], 1)
        self.assertEqual(body["jobs"][0]["action_tag_count"], 0)

    def test_jobs_expose_action_required_tag_count(self):
        task = make_task(text="Hello world today", sentence_index=1)
        task["data"]["tags"] = [
            {"left_pos": 0, "right_pos": 5, "type": "hyphenised"},
            {"left_pos": 6, "right_pos": 11, "type": "proper-term"},
            {"left_pos": 12, "right_pos": 17, "type": "romanism"},
        ]
        self.request("POST", "/api/projects/1/import", [task])

        status, body = self.request("GET", "/api/jobs")

        self.assertEqual(status, 200)
        self.assertEqual(body["jobs"][0]["tag_count"], 3)
        self.assertEqual(
            body["jobs"][0]["tag_types"],
            ["hyphenised", "proper-term", "romanism"],
        )
        self.assertEqual(body["jobs"][0]["action_tag_count"], 2)

    def test_job_uses_only_explicit_tags(self):
        tagged = make_task(text="Hello world", sentence_index=1)
        tagged["data"]["tags"] = [{"left_pos": 0, "right_pos": 5, "type": "spelling"}]
        tagged["predictions"][0]["score"] = 0.99
        untagged = make_task(text="Second sentence", sentence_index=2)
        untagged["predictions"][0]["score"] = 0.01
        self.request("POST", "/api/projects/1/import", [tagged, untagged])

        with patch.object(server, "proxy_request", side_effect=AssertionError("predict must not be called")):
            status, tagged_body = self.request("GET", "/api/job/1")
            status_untagged, untagged_body = self.request("GET", "/api/job/2")

        self.assertEqual(status, 200)
        self.assertEqual(status_untagged, 200)
        self.assertEqual([(u["left_pos"], u["right_pos"]) for u in tagged_body["underlines"]], [(0, 5)])
        self.assertEqual(tagged_body["underlines"][0]["original"], "Hello")
        self.assertEqual(untagged_body["underlines"], [])

    def test_next_batch_makes_one_push_call_and_uses_count(self):
        response = {
            "result": "ok",
            "message": "Pushed 5 sentences",
            "count": 5,
            "indices": [0, 3, 7, 9, 12],
            "index": 0,
            "raw_text": "First.",
        }
        with patch.object(
            server, "proxy_request", return_value=(200, response),
        ) as proxy:
            status, body = self.request("POST", "/api/next-batch")

        self.assertEqual(status, 200)
        self.assertEqual(body["pushed"], 5)
        self.assertEqual(body["message"], "Pushed 5 sentences")
        self.assertEqual(proxy.call_count, 1)
        self.assertEqual(
            proxy.call_args.args,
            ("/push", "POST", {"project": "1"}),
        )

    def test_next_batch_reports_exhausted_queue(self):
        response = {
            "result": "ok",
            "message": "No undispatched sentences remaining",
        }
        with patch.object(
            server, "proxy_request", return_value=(200, response),
        ) as proxy:
            status, body = self.request("POST", "/api/next-batch")

        self.assertEqual(status, 200)
        self.assertEqual(body["pushed"], 0)
        self.assertEqual(
            body["message"], "No undispatched sentences remaining",
        )
        self.assertEqual(proxy.call_count, 1)

    def test_next_batch_reports_upstream_error(self):
        with patch.object(
            server,
            "proxy_request",
            return_value=(502, {"error": "ranker down"}),
        ) as proxy:
            status, body = self.request("POST", "/api/next-batch")

        self.assertEqual(status, 200)
        self.assertEqual(body["pushed"], 0)
        self.assertEqual(body["message"], "ranker push failed with status 502")
        self.assertEqual(proxy.call_count, 1)

    def test_export_proxies_raw_body_and_headers(self):
        payload = (
            '{"original":"First."}\n'
            '{"original":"Ședința."}\n'
        ).encode()
        upstream_headers = {
            "Content-Type": "application/x-future-export; charset=utf-8",
            "Content-Disposition": 'attachment; filename="future_export.ndjson"',
            "X-Export-Count": "2",
        }
        with patch.object(
            server, "proxy_raw_request",
            return_value=(200, payload, upstream_headers),
        ) as proxy:
            status, body, headers = self.request_with_headers(
                "POST", "/api/export",
            )

        self.assertEqual(status, 200)
        self.assertEqual(body, payload.decode())
        self.assertEqual(
            headers["Content-Type"],
            "application/x-future-export; charset=utf-8",
        )
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="future_export.ndjson"',
        )
        self.assertEqual(headers["X-Export-Count"], "2")
        self.assertEqual(
            proxy.call_args.args,
            ("/1/export", "POST", {}),
        )
        self.assertEqual(proxy.call_args.kwargs, {"timeout": 10})

    def test_export_non_json_upstream_error(self):
        with patch.object(
            server,
            "proxy_raw_request",
            return_value=(503, b"upstream unavailable", {}),
        ):
            status, body, _ = self.request_with_headers(
                "POST", "/api/export",
            )

        self.assertEqual(status, 503)
        self.assertEqual(body["status"], "error")
        self.assertEqual(body["ranker_status"], 503)
        self.assertEqual(body["detail"]["message"], "upstream unavailable")

    def test_export_reports_ranker_failure(self):
        with patch.object(
            server,
            "proxy_raw_request",
            return_value=(
                500, b'{"result": "error", "message": "disk full"}', {},
            ),
        ):
            status, body = self.request("POST", "/api/export")

        self.assertEqual(status, 500)
        self.assertEqual(body["status"], "error")
        self.assertEqual(body["ranker_status"], 500)
        self.assertEqual(body["detail"]["message"], "disk full")

    def test_startup_starts_serving_before_setup(self):
        events = []

        class FakeThread:
            def __init__(self, target, daemon=None, name=None):
                self.target = target
                self.daemon = daemon
                self.name = name

            def start(self):
                events.append("thread-start")
                self.target()

            def join(self, timeout=None):
                return None

        fake_httpd = type(
            "FakeHttpd",
            (),
            {"serve_forever": lambda self: events.append("serve")},
        )()

        def setup():
            events.append("setup")

        with patch.object(server.threading, "Thread", FakeThread):
            server.serve_then_setup(fake_httpd, setup=setup)

        self.assertEqual(events, ["thread-start", "serve", "setup"])

    def test_score_endpoint_refreshes_from_ranker(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Original text")])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["path"] = path
            captured["method"] = method
            captured["payload"] = data
            return 200, {"results": [{"score": 0.91}]}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, body = self.request("GET", "/api/score/1")

        self.assertEqual(status, 200)
        self.assertEqual(body, {"id": 1, "score": 0.91})
        self.assertEqual(captured["path"], "/predict")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["payload"]["tasks"][0]["data"]["raw_text"], "Original text")

        status, _ = self.request("GET", "/api/score/999")
        self.assertEqual(status, 404)

        self.assertEqual(
            server.repo.get_job(1)["predictions"][0]["score"],
            0.91,
        )

        with patch.object(server, "proxy_request", return_value=(502, {"error": "down"})):
            status, _ = self.request("GET", "/api/score/1")
        self.assertEqual(status, 502)
        self.assertEqual(
            server.repo.get_job(1)["predictions"][0]["score"],
            0.91,
        )

        for invalid_score in ("0.91", float("nan"), float("inf")):
            with patch.object(
                server,
                "proxy_request",
                return_value=(200, {"results": [{"score": invalid_score}]}),
            ):
                status, _ = self.request("GET", "/api/score/1")
            self.assertEqual(status, 502)
            self.assertEqual(
                server.repo.get_job(1)["predictions"][0]["score"],
                0.91,
            )

    def test_score_endpoint_persists_refreshed_score_without_review_metadata(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Original text")])
        before = server.repo.get_job(1)

        with patch.object(
            server,
            "proxy_request",
            return_value=(200, {"results": [{"score": 0.91}]}),
        ):
            status, body = self.request("GET", "/api/score/1")

        self.assertEqual(status, 200)
        self.assertEqual(body, {"id": 1, "score": 0.91})
        stored = server.repo.get_job(1)
        self.assertEqual(stored["predictions"][0]["score"], 0.91)
        self.assertEqual(stored["version"], before["version"])
        self.assertEqual(stored["updated_at"], before["updated_at"])

        reloaded = SqliteBacklogRepository(self.path)
        try:
            self.assertEqual(
                reloaded.get_job(1)["predictions"][0]["score"],
                0.91,
            )
        finally:
            reloaded.close()

    def test_import_is_idempotent_and_supports_task_ids(self):
        status, body = self.request("POST", "/api/projects/1/import", [make_task()])
        self.assertEqual(status, 201)
        self.assertEqual(body["task_count"], 1)
        self.assertEqual(body["predictions_count"], 1)

        status, body = self.request("POST", "/api/projects/1/import?return_task_ids=true", [make_task()])
        self.assertEqual(status, 201)
        self.assertEqual(body["task_count"], 0)
        self.assertEqual(body["task_ids"], [1])

    def test_legacy_tasks_route_uses_standard_response(self):
        status, body = self.request("POST", "/api/projects/1/tasks", [make_task()])
        self.assertEqual(status, 201)
        self.assertEqual(body["task_count"], 1)
        self.assertIn("predictions_count", body)
        self.assertNotIn("count", body)

    def test_task_list_includes_all_statuses_and_original_data(self):
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1, text="First"),
            make_task(sentence_index=2, text="Second"),
        ])
        server.repo.update_status(1, "approved")
        server.repo.update_status(2, "skipped")

        status, body = self.request("GET", "/api/tasks?project=1")

        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 2)
        self.assertEqual(body["total_annotations"], 1)
        self.assertEqual(body["total_predictions"], 2)
        self.assertEqual(body["tasks"][0]["data"]["raw_text"], "First")
        self.assertTrue(body["tasks"][0]["is_labeled"])
        self.assertEqual(body["tasks"][1]["data"]["raw_text"], "Second")

    def test_task_list_paginates_when_page_size_is_supplied(self):
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1),
            make_task(sentence_index=2),
        ])

        status, body = self.request("GET", "/api/tasks?project=1&page_size=1&page=2")

        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 2)
        self.assertEqual(len(body["tasks"]), 1)
        self.assertEqual(body["tasks"][0]["data"]["sentence_index"], 2)

    def test_task_list_returns_all_tasks_on_first_page_by_default(self):
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1),
            make_task(sentence_index=2),
        ])

        status, body = self.request("GET", "/api/tasks?project=1&page=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["tasks"]), 2)

        status, body = self.request("GET", "/api/tasks?project=1&page=2")
        self.assertEqual(status, 200)
        self.assertEqual(body["tasks"], [])
        self.assertEqual(body["total"], 2)

    def test_reopen_persists_queued_status(self):
        self.request("POST", "/api/projects/1/import", [make_task()])
        server.repo.update_status(1, "skipped")

        status, body = self.request("POST", "/api/reopen", {"id": 1})

        self.assertEqual(status, 200)
        self.assertEqual(body, {"status": "queued", "id": 1})
        self.assertEqual(server.repo.get_job(1)["status"], "queued")

    def test_unapprove_sends_deleted_webhook_and_queues(self):
        self.request("POST", "/api/projects/1/import", [make_task()])
        server.repo.update_status(1, "approved")
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["path"] = path
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, body = self.request("POST", "/api/unapprove", {"id": 1})

        self.assertEqual(status, 200)
        self.assertEqual(body, {"status": "queued", "id": 1})
        self.assertEqual(captured["path"], "/webhook")
        self.assertEqual(captured["payload"]["action"], "ANNOTATION_DELETED")
        self.assertEqual(
            captured["payload"]["task"]["data"]["sentence_index"], 1,
        )
        self.assertNotIn("tags", captured["payload"]["task"]["data"])
        self.assertEqual(server.repo.get_job(1)["status"], "queued")

    def test_jobs_use_persisted_statuses(self):
        self.request("POST", "/api/projects/1/import", [
            make_task(sentence_index=1, text="First"),
            make_task(sentence_index=2, text="Second"),
        ])
        server.repo.update_status(1, "approved")

        status, body = self.request("GET", "/api/jobs")

        self.assertEqual(status, 200)
        self.assertEqual(body["jobs"][0]["status"], "approved")
        self.assertEqual(body["jobs"][1]["status"], "queued")
        self.assertEqual(body["jobs"][1]["text"], "Second")

    def test_users_endpoint_resolves_current_user(self):
        status, body = self.request("GET", f"/api/users/{self.user['user_id']}/")

        self.assertEqual(status, 200)
        self.assertEqual(body["id"], self.user["user_id"])
        self.assertEqual(body["username"], "tester")

        status, _ = self.request("GET", "/api/users/other/")
        self.assertEqual(status, 404)

    def test_load_tag_rules_reads_both_lists_and_lowercases(self):
        path = Path(self.tmp.name) / "tag_rules.json"
        path.write_text(json.dumps({
            "action_required": ["Hyphenised", "romanism"],
            "drop_on_send": ["New-Word", "custom-drop"],
        }), encoding="utf-8")

        self.assertEqual(
            server.load_tag_rules(path),
            (
                {"hyphenised", "romanism"},
                {"new-word", "custom-drop"},
            ),
        )

    def test_load_tag_rules_accepts_empty_lists(self):
        path = Path(self.tmp.name) / "tag_rules.json"
        path.write_text(json.dumps({
            "action_required": [],
            "drop_on_send": [],
        }), encoding="utf-8")

        self.assertEqual(server.load_tag_rules(path), (set(), set()))

    def test_load_tag_rules_fails_fast_on_missing_or_invalid_config(self):
        missing = Path(self.tmp.name) / "missing.json"
        with self.assertRaises(RuntimeError):
            server.load_tag_rules(missing)

        cases = (
            ("invalid-json", "{", ValueError),
            ("non-object", json.dumps([]), ValueError),
            ("missing-action", json.dumps({"drop_on_send": []}), ValueError),
            ("missing-drop", json.dumps({"action_required": []}), ValueError),
            ("action-not-list", json.dumps({
                "action_required": "hyphenised",
                "drop_on_send": [],
            }), ValueError),
            ("drop-not-list", json.dumps({
                "action_required": [],
                "drop_on_send": "new-word",
            }), ValueError),
            ("action-non-string", json.dumps({
                "action_required": [1],
                "drop_on_send": [],
            }), ValueError),
            ("drop-empty-string", json.dumps({
                "action_required": [],
                "drop_on_send": [""],
            }), ValueError),
        )
        for name, payload, error in cases:
            with self.subTest(name=name):
                path = Path(self.tmp.name) / f"{name}.json"
                path.write_text(payload, encoding="utf-8")
                with self.assertRaises(error):
                    server.load_tag_rules(path)

    def test_tag_types_endpoint_includes_pending_and_approved_types(self):
        tagged = make_task(text="Hello world", sentence_index=1)
        tagged["data"]["tags"] = [{"left_pos": 0, "right_pos": 5, "type": "approved-type"}]
        pending = make_task(text="Second sentence", sentence_index=2)
        pending["data"]["tags"] = [{"left_pos": 0, "right_pos": 6, "type": "pending-type"}]
        self.request("POST", "/api/projects/1/import", [tagged, pending])
        server.repo.update_status(1, "approved")

        status, body = self.request("GET", "/api/tag-types")

        self.assertEqual(status, 200)
        self.assertEqual(body["tag_types"], ["approved-type", "pending-type"])

    def test_webhook_sends_all_tag_types(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        tags = [
            {
                "left_pos": 0,
                "right_pos": 5,
                "type": "hyphenised",
                "source_word": "Hel-lo",
            },
            {
                "left_pos": 6,
                "right_pos": 11,
                "type": "spelling",
                "source_word": "world",
            },
        ]
        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1, "text": "Hello world", "tags": tags,
            })

        self.assertEqual(status, 200)
        self.assertEqual(
            [tag["type"] for tag in captured["payload"]["annotation"]["tags"]],
            ["hyphenised", "spelling"],
        )
        self.assertEqual(
            [tag["type"] for tag in captured["payload"]["task"]["data"]["tags"]],
            ["hyphenised", "spelling"],
        )
        self.assertEqual(
            [tag["source_word"] for tag in captured["payload"]["annotation"]["tags"]],
            ["Hel-lo", "world"],
        )
        self.assertEqual(len(server.repo.get_job(1)["data"]["tags"]), 2)

    def test_skip_sends_rejected_webhook_without_tags(self):
        task = make_task(text="Hello world")
        task["data"]["tags"] = [{"left_pos": 0, "right_pos": 5, "type": "spelling"}]
        self.request("POST", "/api/projects/1/import", [task])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["path"] = path
            captured["payload"] = data
            captured["timeout"] = timeout
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, body = self.request("POST", "/api/skip", {"id": 1})

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "skipped")
        self.assertEqual(captured["path"], "/webhook")
        self.assertEqual(
            captured["payload"]["annotation"]["result"][0]["value"]["choices"],
            ["Rejected"],
        )
        self.assertNotIn("tags", captured["payload"]["annotation"])
        self.assertNotIn("tags", captured["payload"]["task"]["data"])
        self.assertEqual(server.repo.get_job(1)["status"], "skipped")

    def test_turkism_action_sends_full_span_tag_and_skips(self):
        text = "Hello world"
        self.request("POST", "/api/projects/1/import", [make_task(text=text)])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["path"] = path
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            with self.assertLogs("backlog", level="INFO") as logs:
                status, body = self.request(
                    "POST", "/api/skip", {"id": 1, "action": "turkism"},
                )

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "skipped")
        expected_tag = {
            "left_pos": 0,
            "right_pos": len(text),
            "type": "turkism",
            "source_word": text,
        }
        self.assertEqual(
            captured["payload"]["annotation"]["result"][0]["value"]["choices"],
            ["Turkism"],
        )
        self.assertEqual(captured["payload"]["annotation"]["tags"], [expected_tag])
        self.assertEqual(captured["payload"]["task"]["data"]["tags"], [expected_tag])
        self.assertNotIn(
            "curated",
            [
                item["from_name"]
                for item in captured["payload"]["annotation"]["result"]
            ],
        )
        self.assertEqual(server.repo.get_job(1)["status"], "skipped")
        lines = [
            record.getMessage() for record in logs.records
            if "[status=turkism;" in record.getMessage()
        ]
        self.assertEqual(len(lines), 1)

    def test_turkism_webhook_failure_leaves_status_unchanged(self):
        self.request("POST", "/api/projects/1/import", [make_task()])

        with patch.object(server, "proxy_request", return_value=(500, {"error": "down"})):
            status, body = self.request(
                "POST", "/api/skip", {"id": 1, "action": "turkism"},
            )

        self.assertEqual(status, 500)
        self.assertEqual(body["status"], "error")
        self.assertEqual(server.repo.get_job(1)["status"], "queued")

    def test_reject_action_logs_submitting_with_rejected_status(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])

        with patch.object(server, "proxy_request", return_value=(200, {"result": "ok"})):
            with self.assertLogs("backlog", level="INFO") as captured:
                status, body = self.request(
                    "POST", "/api/skip", {"id": 1, "action": "reject"},
                )

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "skipped")
        lines = [
            record.getMessage() for record in captured.records
            if "[status=" in record.getMessage()
        ]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Submitting... [status=rejected;"))
        self.assertEqual(server.repo.get_job(1)["status"], "skipped")

    def test_job_tags_endpoint_persists_normalized_tags(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])

        status, body = self.request("POST", "/api/job/1/tags", {
            "tags": [{"left_pos": 0, "right_pos": 5, "type": "manual"}],
        })

        self.assertEqual(status, 200)
        self.assertEqual(body["tag_count"], 1)
        self.assertEqual(body["tags"][0]["type"], "manual")
        self.assertEqual(body["tags"][0]["original"], "Hello")

        status, job = self.request("GET", "/api/job/1")
        self.assertEqual(status, 200)
        self.assertEqual(len(job["underlines"]), 1)
        self.assertEqual(job["underlines"][0]["type"], "manual")

        status, jobs = self.request("GET", "/api/jobs?offset=0&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(jobs["jobs"][0]["tag_count"], 1)

    def test_new_word_is_displayed_and_not_action_required(self):
        task = make_task(text="Hello world", sentence_index=1)
        task["data"]["tags"] = [
            {"left_pos": 0, "right_pos": 5, "type": "new-word"},
            {"left_pos": 6, "right_pos": 11, "type": "hyphenised"},
        ]
        self.request("POST", "/api/projects/1/import", [task])

        status, job = self.request("GET", "/api/job/1")
        self.assertEqual(status, 200)
        self.assertEqual(
            [tag["type"] for tag in job["underlines"]],
            ["new-word", "hyphenised"],
        )

        status, jobs_body = self.request("GET", "/api/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(jobs_body["jobs"][0]["tag_count"], 2)
        self.assertEqual(
            jobs_body["jobs"][0]["tag_types"],
            ["hyphenised", "new-word"],
        )
        self.assertEqual(jobs_body["jobs"][0]["action_tag_count"], 1)

    def test_webhook_excludes_drop_on_send_new_word(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        tags = [
            {"left_pos": 0, "right_pos": 5, "type": "new-word"},
            {"left_pos": 6, "right_pos": 11, "type": "spelling"},
        ]
        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1, "text": "Hello world", "tags": tags,
            })

        self.assertEqual(status, 200)
        self.assertEqual(
            [tag["type"] for tag in captured["payload"]["annotation"]["tags"]],
            ["spelling"],
        )
        self.assertEqual(
            [tag["type"] for tag in captured["payload"]["task"]["data"]["tags"]],
            ["spelling"],
        )
        self.assertEqual(
            [tag["type"] for tag in server.repo.get_job(1)["data"]["tags"]],
            ["new-word", "spelling"],
        )

    def test_job_tags_endpoint_returns_action_tag_count(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])

        status, body = self.request("POST", "/api/job/1/tags", {
            "tags": [
                {"left_pos": 0, "right_pos": 5, "type": "hyphenised"},
                {"left_pos": 6, "right_pos": 11, "type": "manual"},
            ],
        })

        self.assertEqual(status, 200)
        self.assertEqual(body["tag_count"], 2)
        self.assertEqual(body["tag_types"], ["hyphenised", "manual"])
        self.assertEqual(body["action_tag_count"], 1)

    def test_result_webhook_includes_explicit_tags(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1,
                "text": "Hello world",
                "tags": [{"left_pos": 0, "right_pos": 5, "type": "manual"}],
            })

        self.assertEqual(status, 200)
        self.assertEqual(captured["payload"]["annotation"]["tags"][0]["type"], "manual")
        self.assertEqual(server.repo.get_job(1)["data"]["tags"][0]["type"], "manual")

    def test_result_persists_corrected_text_for_reopen_alignment(self):
        raw_text = "premyer-ministru"
        corrected_text = "premyerministru"
        self.request("POST", "/api/projects/1/import", [
            make_task(text=raw_text),
        ])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        tags = [{
            "left_pos": 0,
            "right_pos": len(corrected_text),
            "type": "hyphenised",
            "source_word": raw_text,
        }]
        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1,
                "text": corrected_text,
                "tags": tags,
            })

        self.assertEqual(status, 200)
        status, job = self.request("GET", "/api/job/1")
        self.assertEqual(status, 200)
        self.assertEqual(job["text"], corrected_text)
        self.assertEqual(job["underlines"][0]["left_pos"], 0)
        self.assertEqual(
            job["underlines"][0]["right_pos"], len(corrected_text),
        )
        self.assertEqual(job["underlines"][0]["original"], corrected_text)
        self.assertEqual(job["underlines"][0]["source_word"], raw_text)

        self.assertEqual(
            captured["payload"]["task"]["data"]["raw_text"], raw_text,
        )
        self.assertEqual(
            captured["payload"]["annotation"]["result"][0]["value"]["text"],
            [corrected_text],
        )
        self.assertEqual(
            captured["payload"]["annotation"]["tags"][0]["right_pos"],
            len(corrected_text),
        )

    def test_result_uses_final_text_for_tag_normalization(self):
        raw = "Bolivi-ya, Burkina-Faso, Gvine-ya, Nika-ragua, Şri-Lanka"
        corrected = "Boliviya, Burkina-Faso, Gvineya, Nikaragua, Şri-Lanka"
        tags = []
        for word in ("Burkina-Faso", "Şri-Lanka"):
            left = corrected.index(word)
            tags.append({
                "left_pos": left,
                "right_pos": left + len(word),
                "type": "proper-term",
                "candidates": [],
            })
        self.request("POST", "/api/projects/1/import", [make_task(text=raw)])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1,
                "text": corrected,
                "tags": tags,
            })

        self.assertEqual(status, 200)
        payload = captured["payload"]
        self.assertEqual(payload["task"]["data"]["raw_text"], raw)
        self.assertEqual(
            payload["annotation"]["result"][0]["value"]["text"],
            [corrected],
        )
        for tags_value in (
            payload["task"]["data"]["tags"],
            payload["annotation"]["tags"],
            server.repo.get_job(1)["data"]["tags"],
        ):
            self.assertEqual(
                [tag["original"] for tag in tags_value],
                ["Burkina-Faso", "Şri-Lanka"],
            )

    def test_result_keeps_tag_when_final_text_is_longer_than_raw(self):
        raw = "AAA BBB"
        corrected = "AAA long insertion BBB"
        left = corrected.index("BBB")
        tags = [{
            "left_pos": left,
            "right_pos": left + 3,
            "type": "manual",
            "candidates": [],
        }]
        self.request("POST", "/api/projects/1/import", [make_task(text=raw)])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1,
                "text": corrected,
                "tags": tags,
            })

        self.assertEqual(status, 200)
        self.assertEqual(
            [tag["original"] for tag in captured["payload"]["annotation"]["tags"]],
            ["BBB"],
        )

    def test_result_preserves_overlapping_tags_in_storage_and_webhook(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Hello world")])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["payload"] = data
            return 200, {"result": "ok"}

        tags = [
            {"left_pos": 0, "right_pos": 5, "type": "spelling"},
            {"left_pos": 0, "right_pos": 5, "type": "phrasing"},
            {"left_pos": 3, "right_pos": 8, "type": "spelling"},
        ]
        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, _ = self.request("POST", "/api/result", {
                "id": 1, "text": "Hello world", "tags": tags,
            })

        self.assertEqual(status, 200)
        expected = [(0, 5, "phrasing"), (0, 5, "spelling"), (3, 8, "spelling")]
        self.assertEqual(
            [(t["left_pos"], t["right_pos"], t["type"])
             for t in captured["payload"]["annotation"]["tags"]],
            expected,
        )
        self.assertEqual(
            [(t["left_pos"], t["right_pos"], t["type"])
             for t in server.repo.get_job(1)["data"]["tags"]],
            expected,
        )

    def test_result_webhook_echoes_original_metadata(self):
        self.request("POST", "/api/projects/1/import", [make_task(text="Original text")])
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["path"] = path
            captured["method"] = method
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, body = self.request("POST", "/api/result", {"id": 1, "text": "Edited text"})

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "saved")
        self.assertEqual(captured["path"], "/webhook")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["payload"]["task"]["data"]["raw_text"], "Original text")
        self.assertEqual(captured["payload"]["annotation"]["result"][0]["value"]["text"], ["Edited text"])
        self.assertEqual(
            captured["payload"]["annotation"]["author"],
            {
                "author_id": self.user["user_id"],
                "author_username": "tester",
            },
        )
        self.assertEqual(captured["payload"]["project"]["id"], 1)
        self.assertEqual(server.repo.get_job(1)["status"], "approved")

    def test_result_keeps_status_when_ranker_rejects(self):
        self.request("POST", "/api/projects/1/import", [make_task()])

        with patch.object(server, "proxy_request", return_value=(500, {"error": "down"})):
            with self.assertLogs("backlog", level="INFO") as captured:
                status, _ = self.request("POST", "/api/result", {"id": 1, "text": "Edited"})

        self.assertEqual(status, 500)
        self.assertEqual(server.repo.get_job(1)["status"], "queued")
        lines = [
            record.getMessage() for record in captured.records
            if "status=failed" in record.getMessage()
        ]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Submitting... [status=failed;"))
        self.assertIn("reason='ranker webhook failed: 500'", lines[0])

    def test_skip_webhook_failure_leaves_status_unchanged(self):
        self.request("POST", "/api/projects/1/import", [make_task()])

        with patch.object(server, "proxy_request", return_value=(500, {"error": "down"})):
            with self.assertLogs("backlog", level="INFO") as captured:
                status, body = self.request(
                    "POST", "/api/skip", {"id": 1, "action": "reject"},
                )

        self.assertEqual(status, 500)
        self.assertEqual(body["status"], "error")
        self.assertEqual(body["ranker_status"], 500)
        self.assertEqual(body["detail"], {"error": "down"})
        self.assertEqual(server.repo.get_job(1)["status"], "queued")
        lines = [
            record.getMessage() for record in captured.records
            if "status=failed" in record.getMessage()
        ]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Submitting... [status=failed;"))
        self.assertIn("reason='ranker rejection webhook failed: 500'", lines[0])

    def test_reject_approved_item_updates_status_after_webhook_succeeds(self):
        self.request("POST", "/api/projects/1/import", [make_task()])
        server.repo.update_status(1, "approved")
        captured = {}

        def fake_proxy(path, method="GET", data=None, timeout=5):
            captured["path"] = path
            captured["payload"] = data
            return 200, {"result": "ok"}

        with patch.object(server, "proxy_request", side_effect=fake_proxy):
            status, body = self.request(
                "POST", "/api/skip", {"id": 1, "action": "reject"},
            )

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "skipped")
        self.assertEqual(captured["path"], "/webhook")
        self.assertEqual(
            captured["payload"]["annotation"]["result"][0]["value"]["choices"],
            ["Rejected"],
        )
        self.assertEqual(server.repo.get_job(1)["status"], "skipped")

    def test_reject_approved_webhook_failure_keeps_approved_status(self):
        self.request("POST", "/api/projects/1/import", [make_task()])
        server.repo.update_status(1, "approved")

        with patch.object(server, "proxy_request", return_value=(500, {"error": "down"})):
            status, body = self.request(
                "POST", "/api/skip", {"id": 1, "action": "reject"},
            )

        self.assertEqual(status, 500)
        self.assertEqual(body["status"], "error")
        self.assertEqual(server.repo.get_job(1)["status"], "approved")

    def test_reopen_missing_job_logs_failure(self):
        with self.assertLogs("backlog", level="INFO") as captured:
            status, body = self.request("POST", "/api/reopen", {"id": 99})

        self.assertEqual(status, 404)
        self.assertEqual(body, {"error": "job not found"})
        lines = [
            record.getMessage() for record in captured.records
            if "status=failed" in record.getMessage()
        ]
        self.assertEqual(lines, [
            "Reopening... [status=failed; job_id=99; file=''; relative_path=''; "
            "page=None; sentence=None; text=''; reason='job not found']"
        ])


if __name__ == "__main__":
    unittest.main()
