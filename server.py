import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backlog import SqliteBacklogRepository, is_valid_score, log_review_failure, tag_types, tags_action_count, task_tags, task_text, utc_now

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("proxy")

ROOT = Path(__file__).parent / "static"
RANKER_SERVER_URL = os.environ.get(
    "RANKER_SERVER_URL",
    "http://host.docker.internal:9090",
).rstrip("/")
PROJECT_ID = "1"
PROJECT_ID_INT = int(PROJECT_ID)
ANNOTATOR_ID = 1
BACKLOG_DB = Path(os.environ.get("BACKLOG_DB", "/app/backlog.sqlite3"))
TAG_RULES_FILE = Path(os.environ.get(
    "TAG_RULES_FILE",
    str(Path(__file__).parent / "tag_rules.json"),
))
TAG_COLOR_CONFIG_FILE = Path(os.environ.get(
    "TAG_COLOR_CONFIG_FILE",
    str(Path(__file__).parent / "tag_color_config.json"),
))

DEFAULT_TAG_COLORS = [
    {"tag": "deromanised-auto-ranker", "color": "#e83e8c"},
    {"tag": "dehyphenised-auto-ranker", "color": "#20c997"},
    {"tag": "hyphenised-auto-ranker", "color": "#0d9488"},
    {"tag": "romanism", "color": "#dc3545"},
    {"tag": "hyphenised", "color": "#f0ad4e"},
    {"tag": "hyphenated-multi-variant", "color": "#6f42c1"},
    {"tag": "hyphenised-reduplication", "color": "#20c997"},
    {"tag": "proper-name", "color": "#28a745"},
    {"tag": "proper-name-validated", "color": "#8fbf9f"},
    {"tag": "proper-term", "color": "#007bff"},
    {"tag": "proper-term-validated", "color": "#7fb1e3"},
    {"tag": "url", "color": "#fd7e14"},
    {"tag": "email", "color": "#e83e8c"},
    {"tag": "phone", "color": "#6610f2"},
    {"tag": "dehyphenised-auto", "color": "#17a2b8"},
    {"tag": "deromanised-auto", "color": "#8a7fb0"},
    {"tag": "new-word", "color": "#8c7a5b"},
]

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _tag_rule_set(rules, key, path):
    values = rules.get(key)
    if not isinstance(values, list):
        raise ValueError(f"{path}: {key} must be a list")
    result = set()
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"{path}: {key} entries must be strings")
        tag = value.strip().lower()
        if not tag:
            raise ValueError(f"{path}: {key} entries must not be empty")
        result.add(tag)
    return result


def load_tag_rules(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            rules = json.load(f)
    except OSError as error:
        raise RuntimeError(f"Could not read tag rules file {path}: {error}") from error
    except ValueError as error:
        raise ValueError(f"Invalid JSON in tag rules file {path}: {error}") from error
    if not isinstance(rules, dict):
        raise ValueError(f"{path}: tag rules must be an object")
    return (
        _tag_rule_set(rules, "action_required", path),
        _tag_rule_set(rules, "drop_on_send", path),
    )


def load_tag_colors(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            raw = raw.get("tag_colors")
        if not isinstance(raw, list) or not raw:
            raise ValueError("tag_colors must be a non-empty list")
        colors = []
        for entry in raw:
            if not isinstance(entry, dict):
                raise ValueError("tag color entries must be objects")
            tag = entry.get("tag")
            color = entry.get("color")
            if not isinstance(tag, str) or not tag.strip():
                raise ValueError("tag color entry requires a non-empty tag")
            if not isinstance(color, str) or not _HEX_COLOR_RE.match(color):
                raise ValueError(f"invalid color for tag {tag!r}")
            colors.append({"tag": tag.strip(), "color": color})
        return colors
    except FileNotFoundError:
        logger.warning("Tag color config not found: %s; using defaults", path)
    except Exception as e:
        logger.warning("Invalid tag color config %s: %s; using defaults", path, e)
    return [dict(entry) for entry in DEFAULT_TAG_COLORS]


ACTION_REQUIRED_TAGS, DROP_ON_SEND_TAGS = load_tag_rules(TAG_RULES_FILE)
logger.info("Action-required tags: %s", ", ".join(sorted(ACTION_REQUIRED_TAGS)))
logger.info("Drop-on-send tags: %s", ", ".join(sorted(DROP_ON_SEND_TAGS)))

TAG_COLORS = load_tag_colors(TAG_COLOR_CONFIG_FILE)
logger.info("Tag colors: %s", ", ".join(f"{entry['tag']}={entry['color']}" for entry in TAG_COLORS))


def _positive_int_env(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        logger.warning("Invalid %s=%r; using default %d", name, raw, default)
        return default
    if value < 1:
        logger.warning("Invalid %s=%r; using default %d", name, raw, default)
        return default
    return value


PAGE_SIZE = _positive_int_env("PAGE_SIZE", 5)
PRELOAD_PAGES = _positive_int_env("PRELOAD_PAGES", 2)
WINDOW_SIZE = PAGE_SIZE * PRELOAD_PAGES
logger.info(
    "UI pagination: page_size=%d, preload_pages=%d, window_size=%d",
    PAGE_SIZE,
    PRELOAD_PAGES,
    WINDOW_SIZE,
)

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
}

repo = SqliteBacklogRepository(BACKLOG_DB)
logger.info("Backlog database: %s", BACKLOG_DB)


def proxy_request(path, method="GET", data=None, timeout=5):
    url = f"{RANKER_SERVER_URL}{path}"
    try:
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None, method=method)
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.getcode(), json.loads(resp.read().decode())
    except Exception as e:
        logger.error(f"Proxy request failed for {url}: {e}")
        return 500, {"error": str(e)}


def proxy_raw_request(path, method="GET", data=None, timeout=5):
    url = f"{RANKER_SERVER_URL}{path}"
    body = json.dumps(data).encode() if data else None
    try:
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.getcode(), resp.read(), resp.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers
    except Exception as e:
        logger.error(f"Raw proxy request failed for {url}: {e}")
        return 500, json.dumps({"error": str(e)}).encode(), {}


def tags_for_ranker(job, text=None):
    return [
        tag for tag in task_tags(job, text=text)
        if str(tag.get("type", "")).strip().lower()
        not in DROP_ON_SEND_TAGS
    ]


def build_webhook_payload(job, final_text):
    try:
        task_id = int(job["id"])
    except (TypeError, ValueError):
        task_id = job["id"]

    tags = tags_for_ranker(job, text=final_text)
    data = dict(job.get("data") or {})
    data["tags"] = tags
    if "underlines" in data:
        data["underlines"] = tags

    now = utc_now()
    return {
        "project": {"id": PROJECT_ID_INT, "title": "text-tagger"},
        "action": "ANNOTATION_CREATED",
        "task": {
            "id": task_id,
            "data": data,
            "project": PROJECT_ID_INT,
            "created_at": job.get("created_at"),
            "updated_at": job.get("updated_at"),
        },
        "annotation": {
            "id": task_id,
            "task": task_id,
            "project": PROJECT_ID_INT,
            "completed_by": ANNOTATOR_ID,
            "tags": tags,
            "result": [{
                "from_name": "curated",
                "to_name": "original",
                "type": "textarea",
                "value": {"text": [final_text]},
            }],
            "was_cancelled": False,
            "ground_truth": False,
            "created_at": now,
            "updated_at": now,
        },
    }


def build_rejection_payload(job):
    try:
        task_id = int(job["id"])
    except (TypeError, ValueError):
        task_id = job["id"]

    data = dict(job.get("data") or {})
    data.pop("tags", None)
    data.pop("underlines", None)
    now = utc_now()
    return {
        "project": {"id": PROJECT_ID_INT, "title": "text-tagger"},
        "action": "ANNOTATION_CREATED",
        "task": {
            "id": task_id,
            "data": data,
            "project": PROJECT_ID_INT,
            "created_at": job.get("created_at"),
            "updated_at": job.get("updated_at"),
        },
        "annotation": {
            "id": task_id,
            "task": task_id,
            "project": PROJECT_ID_INT,
            "completed_by": ANNOTATOR_ID,
            "result": [{
                "from_name": "status",
                "to_name": "original",
                "type": "choices",
                "value": {"choices": ["Rejected"]},
            }],
            "was_cancelled": False,
            "ground_truth": False,
            "created_at": now,
            "updated_at": now,
        },
    }


def build_turkism_payload(job):
    try:
        task_id = int(job["id"])
    except (TypeError, ValueError):
        task_id = job["id"]

    data = dict(job.get("data") or {})
    raw_text = data.get("raw_text")
    if not isinstance(raw_text, str):
        raw_text = task_text(job)
    tag = {
        "left_pos": 0,
        "right_pos": len(raw_text),
        "type": "turkism",
        "source_word": raw_text,
    }
    data["tags"] = [tag]
    if "underlines" in data:
        data["underlines"] = [tag]

    now = utc_now()
    return {
        "project": {"id": PROJECT_ID_INT, "title": "text-tagger"},
        "action": "ANNOTATION_CREATED",
        "task": {
            "id": task_id,
            "data": data,
            "project": PROJECT_ID_INT,
            "created_at": job.get("created_at"),
            "updated_at": job.get("updated_at"),
        },
        "annotation": {
            "id": task_id,
            "task": task_id,
            "project": PROJECT_ID_INT,
            "completed_by": ANNOTATOR_ID,
            "tags": [tag],
            "result": [{
                "from_name": "status",
                "to_name": "original",
                "type": "choices",
                "value": {"choices": ["Turkism"]},
            }],
            "was_cancelled": False,
            "ground_truth": False,
            "created_at": now,
            "updated_at": now,
        },
    }


def build_unapprove_payload(job):
    try:
        task_id = int(job["id"])
    except (TypeError, ValueError):
        task_id = job["id"]

    data = dict(job.get("data") or {})
    data.pop("tags", None)
    data.pop("underlines", None)
    now = utc_now()
    return {
        "project": {"id": PROJECT_ID_INT, "title": "text-tagger"},
        "action": "ANNOTATION_DELETED",
        "task": {
            "id": task_id,
            "data": data,
            "project": PROJECT_ID_INT,
            "created_at": job.get("created_at"),
            "updated_at": job.get("updated_at"),
        },
        "annotation": {
            "id": task_id,
            "task": task_id,
            "project": PROJECT_ID_INT,
            "completed_by": ANNOTATOR_ID,
            "result": [],
            "was_cancelled": False,
            "ground_truth": False,
            "created_at": now,
            "updated_at": now,
        },
    }


def ls_task(task):
    predictions = task.get("predictions") or []
    approved = task.get("status") == "approved"
    return {
        "id": task.get("id"),
        "data": task.get("data") or {},
        "predictions": predictions,
        "project": PROJECT_ID_INT,
        "is_labeled": approved,
        "created_at": task.get("created_at"),
        "updated_at": task.get("updated_at"),
        "total_annotations": 1 if approved else 0,
        "total_predictions": len(predictions),
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, ctype="text/plain; charset=utf-8", headers=None):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, obj, headers=None):
        self._send(
            status,
            json.dumps(obj),
            "application/json; charset=utf-8",
            headers=headers,
        )

    def _query(self):
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/" or path == "/index.html":
            self._serve_file("index.html")
        elif path == "/api/ui-config":
            self._json(200, {
                "page_size": PAGE_SIZE,
                "preload_pages": PRELOAD_PAGES,
                "window_size": WINDOW_SIZE,
                "tag_colors": TAG_COLORS,
                "action_required_tags": sorted(ACTION_REQUIRED_TAGS),
            })
        elif path == "/api/tag-types":
            self._json(200, {"tag_types": repo.get_known_tag_types()})
        elif path == "/api/jobs":
            params = self._query()
            if "offset" in params or "limit" in params:
                try:
                    offset = max(0, int(params.get("offset", ["0"])[0]))
                except (TypeError, ValueError):
                    offset = 0
                try:
                    limit = int(params.get("limit", [str(WINDOW_SIZE)])[0])
                except (TypeError, ValueError):
                    limit = WINDOW_SIZE
                if limit < 0:
                    limit = WINDOW_SIZE
                limit = min(limit, WINDOW_SIZE)
            else:
                offset = 0
                limit = None

            jobs, total, first_pending_offset, latest_id = repo.get_jobs_window(
                offset, limit, ACTION_REQUIRED_TAGS,
            )
            total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            first_pending_page = (
                None if first_pending_offset is None
                else first_pending_offset // PAGE_SIZE
            )
            self._json(200, {
                "jobs": jobs,
                "total": total,
                "offset": offset,
                "limit": total if limit is None else limit,
                "total_pages": total_pages,
                "first_pending_offset": first_pending_offset,
                "first_pending_page": first_pending_page,
                "latest_id": latest_id,
            })
        elif path.startswith("/api/score/"):
            job_id = path.split("/")[-1]
            job_data = repo.get_job(job_id)
            if not job_data:
                self._json(404, {"error": "job not found"})
                return

            payload = {"tasks": [{"data": {"raw_text": task_text(job_data)}}]}
            code, predict_data = proxy_request("/predict", "POST", payload)
            if code != 200 or not isinstance(predict_data, dict):
                self._json(502, {"error": "ranker prediction failed", "ranker_status": code})
                return

            results = predict_data.get("results")
            score = results[0].get("score") if isinstance(results, list) and results else None
            if not is_valid_score(score):
                self._json(502, {"error": "ranker returned no score"})
                return

            repo.update_score(job_data["id"], score)
            self._json(200, {"id": job_data["id"], "score": score})
        elif path.startswith("/api/job/"):
            job_id = path.split("/")[-1]
            job_data = repo.get_job(job_id)
            if not job_data:
                self._json(404, {"error": "job not found"})
                return

            self._json(200, {
                "id": job_data["id"],
                "text": task_text(job_data),
                "underlines": task_tags(job_data),
            })
        elif path == "/api/tasks":
            params = self._query()
            project = params.get("project", [None])[0]
            if project not in (None, "", PROJECT_ID):
                self._json(200, {
                    "tasks": [],
                    "total": 0,
                    "total_annotations": 0,
                    "total_predictions": 0,
                })
                return

            tasks, total_annotations, total_predictions = repo.get_tasks()
            total = len(tasks)
            try:
                page = max(1, int(params.get("page", ["1"])[0]))
            except (TypeError, ValueError):
                page = 1

            page_size = None
            if "page_size" in params:
                try:
                    page_size = max(0, int(params["page_size"][0]))
                except (TypeError, ValueError):
                    page_size = None

            if page_size is not None:
                start = (page - 1) * page_size
                page_tasks = tasks[start:start + page_size]
            else:
                page_tasks = tasks if page == 1 else []

            self._json(200, {
                "tasks": [ls_task(task) for task in page_tasks],
                "total": total,
                "total_annotations": total_annotations,
                "total_predictions": total_predictions,
            })
        elif path.startswith("/api/users/"):
            user_id = path.split("/")[-1]
            if str(user_id) != str(ANNOTATOR_ID):
                self._json(404, {"error": "user not found"})
                return
            self._json(200, {
                "id": ANNOTATOR_ID,
                "username": "annotator",
                "first_name": "Annotator",
                "last_name": "",
                "email": "annotator@example.com",
                "initials": "A",
                "avatar": None,
                "phone": "",
                "active_organization": 1,
                "last_activity": "2026-01-01T00:00:00Z",
                "date_joined": "2026-01-01T00:00:00Z",
            })
        elif path.startswith("/static/"):
            self._serve_file(path.removeprefix("/static/"))
        else:
            self._send(404, "not found")

    def do_POST(self):
        try:
            path = self.path.split("?", 1)[0].rstrip("/")
            length = int(self.headers.get("Content-Length", 0) or 0)
            raw_data = self.rfile.read(length) if length else b""
            try:
                raw = json.loads(raw_data) if raw_data else {}
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return

            logger.info(f"POST {path} received")

            if path == "/api/token/refresh":
                logger.info("Intercepted token refresh request")
                self._json(200, {"access": "your-personal-access-token-or-refresh-string"})
                return

            if path == "/api/next-batch":
                pushed = 0
                message = ""
                code, response = proxy_request(
                    "/push", "POST", {"project": PROJECT_ID},
                )
                if code != 200 or not isinstance(response, dict):
                    message = f"ranker push failed with status {code}"
                elif response.get("result") != "ok":
                    message = response.get("message") or "ranker push failed"
                else:
                    count = response.get("count", 0)
                    if isinstance(count, bool) or not isinstance(count, int):
                        count = 0
                    pushed = max(0, count)
                    message = str(response.get("message", ""))

                _, total, _, _ = repo.get_jobs_window(0, 0)
                logger.info("Requested next batch: pushed=%d total=%d message=%s", pushed, total, message)
                self._json(200, {
                    "pushed": pushed,
                    "total": total,
                    "message": message or f"pushed {pushed} sentences",
                })
                return

            if path == "/api/export":
                code, payload, upstream_headers = proxy_raw_request(
                    f"/{PROJECT_ID}/export", "POST", {}, timeout=10,
                )
                if 200 <= code < 300:
                    ctype = upstream_headers.get(
                        "Content-Type", "application/octet-stream",
                    )
                    passthrough = {
                        name: value
                        for name, value in upstream_headers.items()
                        if name.lower() not in {
                            "content-type", "content-length", "connection",
                            "keep-alive", "proxy-authenticate",
                            "proxy-authorization", "te", "trailer",
                            "transfer-encoding", "upgrade", "server", "date",
                        }
                    }
                    self._send(200, payload, ctype, headers=passthrough)
                else:
                    try:
                        detail = json.loads(payload.decode())
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        detail = {
                            "result": "error",
                            "message": payload.decode(errors="replace"),
                        }
                    self._json(
                        code if code >= 400 else 502,
                        {
                            "status": "error",
                            "ranker_status": code,
                            "detail": detail,
                        },
                    )
                return

            if path in ("/api/result", "/api/unapprove", "/api/reopen", "/api/skip") and not isinstance(raw, dict):
                self._json(400, {"error": "expected a JSON object"})
                return

            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects" and parts[3] in ("import", "tasks"):
                started = time.perf_counter()
                tasks = raw if isinstance(raw, list) else raw.get("tasks") if isinstance(raw, dict) else None
                if not isinstance(tasks, list):
                    self._json(400, {"error": "expected a task list"})
                    return

                result = repo.add_tasks(tasks)
                body = {
                    "task_count": result["task_count"],
                    "annotation_count": 0,
                    "predictions_count": result["predictions_count"],
                    "duration": round(time.perf_counter() - started, 6),
                }
                return_ids = self._query().get("return_task_ids", ["false"])[0].lower() == "true"
                if return_ids:
                    body["task_ids"] = result["task_ids"]
                self._json(201, body)
                return

            if len(parts) == 4 and parts[0] == "api" and parts[1] == "job" and parts[3] == "tags":
                tags = raw.get("tags") if isinstance(raw, dict) else None
                if not isinstance(tags, list):
                    self._json(400, {"error": "tags must be a list"})
                    return
                normalized = repo.update_tags(parts[2], tags)
                if normalized is None:
                    self._json(404, {"error": "job not found"})
                    return
                self._json(200, {
                    "id": int(parts[2]) if parts[2].isdigit() else parts[2],
                    "tags": normalized,
                    "tag_count": len(normalized),
                    "tag_types": tag_types(normalized),
                    "action_tag_count": tags_action_count(
                        normalized, ACTION_REQUIRED_TAGS,
                    ),
                })
                return

            if path == "/api/result":
                job_id = raw.get("id")
                final_text = raw.get("text")
                if job_id is None or not isinstance(final_text, str):
                    log_review_failure(
                        "approved",
                        job_id=job_id,
                        reason="invalid request: id and text are required",
                    )
                    self._json(400, {"error": "id and text are required"})
                    return

                job = repo.get_job(job_id)
                if not job:
                    log_review_failure(
                        "approved", job_id=job_id, reason="job not found",
                    )
                    self._json(404, {"error": "job not found"})
                    return

                tags = raw.get("tags")
                repo.update_review(
                    job_id,
                    tags if isinstance(tags, list) else None,
                    final_text,
                )
                job = repo.get_job(job_id)

                code, resp = proxy_request("/webhook", "POST", build_webhook_payload(job, final_text), timeout=10)
                if 200 <= code < 300:
                    repo.update_status(job_id, "approved")
                    self._json(200, {"status": "saved", "id": job["id"]})
                else:
                    log_review_failure(
                        "approved",
                        task=job,
                        reason=f"ranker webhook failed: {code}",
                    )
                    self._json(code if code >= 400 else 502, {
                        "status": "error",
                        "id": job["id"],
                        "ranker_status": code,
                        "detail": resp,
                    })
                return

            if path in ("/api/unapprove", "/api/reopen", "/api/skip"):
                job_id = raw.get("id")
                if path == "/api/skip":
                    requested_action = raw.get("action")
                    if requested_action == "reject":
                        action = "rejected"
                        payload_builder = build_rejection_payload
                    elif requested_action == "turkism":
                        action = "turkism"
                        payload_builder = build_turkism_payload
                    else:
                        action = "skipped"
                        payload_builder = build_rejection_payload
                    job = repo.get_job(job_id)
                    if not job:
                        log_review_failure(
                            action, job_id=job_id, reason="job not found",
                        )
                        self._json(404, {"error": "job not found"})
                        return

                    code, response = proxy_request(
                        "/webhook", "POST", payload_builder(job), timeout=7,
                    )
                    if not (200 <= code < 300):
                        logger.warning(
                            "Ranker rejection webhook failed for job %s: %s %s",
                            job_id, code, response,
                        )
                        log_review_failure(
                            action,
                            task=job,
                            reason=f"ranker rejection webhook failed: {code}",
                        )
                        self._json(code if code >= 400 else 502, {
                            "status": "error",
                            "id": job_id,
                            "ranker_status": code,
                            "detail": response,
                        })
                        return

                    repo.update_status(
                        job_id,
                        "skipped",
                        log_status=None if action == "skipped" else action,
                    )
                    self._json(200, {"status": "skipped", "id": job_id})
                    return

                if path == "/api/unapprove":
                    job = repo.get_job(job_id)
                    if not job:
                        log_review_failure(
                            "unapproved", job_id=job_id, reason="job not found",
                        )
                        self._json(404, {"error": "job not found"})
                        return

                    code, response = proxy_request(
                        "/webhook", "POST", build_unapprove_payload(job),
                        timeout=7,
                    )
                    if not (200 <= code < 300):
                        logger.warning(
                            "Ranker unapprove webhook failed for job %s: %s %s",
                            job_id, code, response,
                        )
                        log_review_failure(
                            "unapproved",
                            task=job,
                            reason=f"ranker unapprove webhook failed: {code}",
                        )
                        self._json(code if code >= 400 else 502, {
                            "status": "error",
                            "id": job_id,
                            "ranker_status": code,
                            "detail": response,
                        })
                        return

                    repo.update_status(job_id, "queued")
                    self._json(200, {"status": "queued", "id": job_id})
                    return

                if not repo.update_status(job_id, "queued"):
                    log_review_failure(
                        "reopened", job_id=job_id, reason="job not found",
                    )
                    self._json(404, {"error": "job not found"})
                    return
                self._json(200, {"status": "queued", "id": job_id})
                return

            logger.warning(f"Unhandled POST path: {path}")
            self._json(404, {"error": "not found", "path": path})
        except Exception as e:
            logger.error(f"Error in do_POST: {e}")
            self._json(500, {"error": str(e)})

    def _serve_file(self, name):
        f = (ROOT / name).resolve()
        if not str(f).startswith(str(ROOT.resolve())) or not f.is_file():
            self._send(404, "not found")
            return
        ctype = TYPES.get(f.suffix, "application/octet-stream")
        self._send(200, f.read_bytes(), ctype)

    def log_message(self, fmt, *args):
        pass


def trigger_setup():
    try:
        logger.info(f"Triggering ranker_server setup for project {PROJECT_ID}...")
        code, response = proxy_request("/setup", "POST", {"project": PROJECT_ID}, timeout=30)
        if 200 <= code < 300:
            logger.info("Ranker server setup triggered successfully")
        else:
            logger.error(f"Ranker server setup failed with status {code}: {response}")
    except Exception as e:
        logger.error(f"Failed to trigger ranker_server setup: {e}")


def serve_then_setup(httpd, setup=trigger_setup):
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    setup()
    return thread


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1", help="bind address")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)

    print(f"text-tagger UI on http://{args.host}:{args.port} (Proxying to {RANKER_SERVER_URL})", flush=True)
    thread = serve_then_setup(server)
    try:
        thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
