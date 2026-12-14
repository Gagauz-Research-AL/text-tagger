import hmac
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from auth import (
    AUDIENCE,
    ISSUER,
    ROLE_ADMIN,
    ROLE_NONE,
    ROLE_VERIFIER,
    AuthStore,
    RateLimiter,
)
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


def _load_dotenv():
    path = Path(__file__).with_name(".env")
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip("'\"")
        if name and name not in os.environ:
            os.environ[name] = value


_load_dotenv()

ROOT = Path(__file__).parent / "static"
RANKER_SERVER_URL = os.environ.get("RANKER_SERVER_URL", "").strip().rstrip("/")
if not RANKER_SERVER_URL:
    raise RuntimeError("RANKER_SERVER_URL must be set in .env")
PROJECT_ID = "1"
PROJECT_ID_INT = int(PROJECT_ID)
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
        logger.error("Tag color config not found: %s; using defaults", path)
    except Exception as e:
        logger.error("Invalid tag color config %s: %s; using defaults", path, e)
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
        logger.error("Invalid %s=%r; using default %d", name, raw, default)
        return default
    if value < 1:
        logger.error("Invalid %s=%r; using default %d", name, raw, default)
        return default
    return value


def _bool_env(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


TEXT_TAGGER_ENV = os.environ.get("TEXT_TAGGER_ENV", "dev").strip().lower()
COOKIE_SECURE = TEXT_TAGGER_ENV == "prod" or _bool_env("TEXT_TAGGER_COOKIE_SECURE")
COOKIE_NAME = "__Host-txta_session" if COOKIE_SECURE else "txta_session"
SESSION_TTL_SECONDS = _positive_int_env("TEXT_TAGGER_SESSION_TTL_SECONDS", 12 * 60 * 60)
INTERNAL_PORT = _positive_int_env("TEXT_TAGGER_INTERNAL_PORT", 8081)
SERVICE_API_KEY = os.environ.get("TEXT_TAGGER_SERVICE_API_KEY", "")
AUTH_DB = Path(os.environ.get("AUTH_DB", "/app/auth.sqlite3"))
MAX_BODY_BYTES = _positive_int_env("MAX_BODY_BYTES", 10 * 1024 * 1024)
AUTH_BODY_BYTES = _positive_int_env("AUTH_BODY_BYTES", 16 * 1024)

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
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
    ".woff2": "font/woff2",
}

repo = SqliteBacklogRepository(BACKLOG_DB)
logger.info("Backlog database: %s", BACKLOG_DB)
auth = AuthStore(AUTH_DB, SESSION_TTL_SECONDS)
logger.info("Auth database: %s", AUTH_DB)
login_limiter = RateLimiter(10, 300)
register_limiter = RateLimiter(5, 3600)
reset_limiter = RateLimiter(5, 3600)

PUBLIC_GET_EXACT = frozenset({"/login", "/register", "/reset-password"})
PUBLIC_GET_PREFIXES = ("/static/",)
PUBLIC_POST_EXACT = frozenset({
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/register",
    "/api/auth/reset-password",
})
AUTHENTICATED_ONLY = frozenset({"/api/auth/me"})
ROLE_VERIFIER_OR_ADMIN = frozenset({ROLE_VERIFIER, ROLE_ADMIN})
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'none'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'none'; "
        "form-action 'self'; "
        "object-src 'none'"
    ),
}
if COOKIE_SECURE:
    SECURITY_HEADERS["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


def author_object(user):
    return {
        "author_id": user["user_id"],
        "author_username": user["username"],
    }


def cookie_header(token, ttl):
    parts = [
        f"{COOKIE_NAME}={token}",
        "Path=/",
        f"Max-Age={int(ttl)}",
        "HttpOnly",
        "SameSite=Strict",
    ]
    if COOKIE_SECURE:
        parts.append("Secure")
    return "; ".join(parts)


def clear_cookie_header():
    parts = [
        f"{COOKIE_NAME}=",
        "Path=/",
        "Max-Age=0",
        "HttpOnly",
        "SameSite=Strict",
    ]
    if COOKIE_SECURE:
        parts.append("Secure")
    return "; ".join(parts)


def session_token(handler):
    raw = handler.headers.get("Cookie", "")
    if not raw:
        return None
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except Exception:
        return None
    morsel = jar.get(COOKIE_NAME)
    return morsel.value if morsel else None


def current_user(handler):
    token = session_token(handler)
    if not token:
        return None
    return auth.validate_session(token)


def request_ip(handler):
    return str(handler.client_address[0]) if handler.client_address else "unknown"


def origin_ok(handler):
    origin = handler.headers.get("Origin")
    if not origin:
        return True
    parsed = urllib.parse.urlsplit(origin)
    if parsed.scheme not in ("http", "https"):
        return False
    host = handler.headers.get("Host", "")
    return bool(host) and parsed.netloc == host


def service_auth_ok(handler):
    if not SERVICE_API_KEY:
        return False
    provided = handler.headers.get("Authorization", "")
    expected = f"Token {SERVICE_API_KEY}"
    return hmac.compare_digest(provided, expected)


def is_service_import_path(path):
    parts = path.strip("/").split("/")
    return (
        len(parts) == 4
        and parts[0] == "api"
        and parts[1] == "projects"
        and parts[2].isdigit()
        and parts[3] in ("import", "tasks")
    )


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


def build_webhook_payload(job, final_text, user):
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
            "author": author_object(user),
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


def build_rejection_payload(job, user):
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
            "author": author_object(user),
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


def build_turkism_payload(job, user):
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
            "author": author_object(user),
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


def build_unapprove_payload(job, user):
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
            "author": author_object(user),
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
        merged = dict(SECURITY_HEADERS)
        merged["Cache-Control"] = "no-store"
        for name, value in (headers or {}).items():
            merged[name] = value
        for name, value in merged.items():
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

    def _redirect(self, location):
        self._send(302, "", "text/plain; charset=utf-8", {"Location": location})

    def _query(self):
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

    @staticmethod
    def _is_public(method, path):
        if method == "GET":
            return path in PUBLIC_GET_EXACT or path.startswith(PUBLIC_GET_PREFIXES)
        if method == "POST":
            return path in PUBLIC_POST_EXACT
        return False

    def _authorize(self, method, path):
        if method == "POST":
            if not origin_ok(self):
                self._json(403, {"error": "cross-origin request rejected"})
                return False
            if self.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
                self._json(403, {"error": "cross-site request rejected"})
                return False
        if self._is_public(method, path):
            return True
        user = current_user(self)
        if not user:
            if method == "GET" and not path.startswith("/api/"):
                self._redirect("/login")
            else:
                self._json(401, {"error": "authentication required"})
            return False
        self.user = user
        if path in AUTHENTICATED_ONLY:
            return True
        if user["role"] not in ROLE_VERIFIER_OR_ADMIN:
            if method == "GET" and not path.startswith("/api/"):
                self._redirect("/login?pending=1")
            else:
                self._json(403, {"error": "account awaiting verification"})
            return False
        return True

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/health":
            self._send(404, "not found")
            return
        if not self._authorize("GET", path):
            return
        if path == "/login":
            self._serve_file("login.html")
        elif path == "/register":
            self._serve_file("register.html")
        elif path == "/reset-password":
            self._serve_file("reset-password.html")
        elif path == "/api/auth/me":
            self._json(200, {"user": self.user})
        elif path == "/" or path == "/index.html":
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
            if str(user_id) != str(self.user["user_id"]):
                self._json(404, {"error": "user not found"})
                return
            self._json(200, {
                "id": self.user["user_id"],
                "username": self.user["username"],
                "first_name": "",
                "last_name": "",
                "initials": self.user["username"][:1].upper(),
                "avatar": None,
                "phone": "",
                "active_organization": 1,
                "last_activity": None,
                "date_joined": None,
            })
        elif path.startswith("/static/"):
            self._serve_file(path.removeprefix("/static/"))
        else:
            self._send(404, "not found")

    def do_POST(self):
        try:
            path = self.path.split("?", 1)[0].rstrip("/")
            if not self._authorize("POST", path):
                return
            length = int(self.headers.get("Content-Length", 0) or 0)
            if path.startswith("/api/auth/") and length:
                ctype = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._json(415, {"error": "Content-Type must be application/json"})
                    return
            limit = AUTH_BODY_BYTES if path.startswith("/api/auth/") else MAX_BODY_BYTES
            if length > limit:
                self._json(413, {"error": "request body too large"})
                return
            raw_data = self.rfile.read(length) if length else b""
            try:
                raw = json.loads(raw_data) if raw_data else {}
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return
            if not isinstance(raw, dict):
                self._json(400, {"error": "JSON body must be an object"})
                return

            logger.info(f"POST {path} received")

            if path == "/api/auth/login":
                username = str(raw.get("username", "")).strip()
                password = str(raw.get("password", ""))
                key = f"{request_ip(self)}|{username.lower()}"
                if not login_limiter.allow(key):
                    self._json(429, {"error": "too many login attempts"})
                    return
                user = auth.authenticate(username, password)
                if not user:
                    self._json(401, {"error": "invalid username or password"})
                    return
                token, ttl = auth.issue_session(user)
                self._json(
                    200,
                    {"user": user},
                    headers={"Set-Cookie": cookie_header(token, ttl)},
                )
                return

            if path == "/api/auth/logout":
                token = session_token(self)
                if token:
                    auth.revoke_token(token)
                self._json(
                    200,
                    {"status": "logged out"},
                    headers={"Set-Cookie": clear_cookie_header()},
                )
                return

            if path == "/api/auth/register":
                if not register_limiter.allow(request_ip(self)):
                    self._json(429, {"error": "too many registration attempts"})
                    return
                invite = str(raw.get("invite_code", "")).strip()
                username = str(raw.get("username", "")).strip()
                password = str(raw.get("password", ""))
                recovery = str(raw.get("recovery_passphrase", ""))
                try:
                    user = auth.register_with_invite(invite, username, password, recovery)
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                    return
                self._json(201, {"user": user})
                return

            if path == "/api/auth/reset-password":
                if not reset_limiter.allow(request_ip(self)):
                    self._json(429, {"error": "too many reset attempts"})
                    return
                username = str(raw.get("username", "")).strip()
                recovery = str(raw.get("recovery_passphrase", ""))
                new_password = str(raw.get("new_password", ""))
                new_password_confirm = str(raw.get("new_password_confirm", ""))
                new_recovery = str(raw.get("new_recovery_passphrase", ""))
                new_recovery_confirm = str(raw.get("new_recovery_passphrase_confirm", ""))
                if new_password_confirm != new_password:
                    self._json(400, {"error": "new passwords do not match"})
                    return
                if new_recovery and new_recovery_confirm != new_recovery:
                    self._json(400, {"error": "new recovery passphrases do not match"})
                    return
                try:
                    changed = auth.reset_password_with_passphrase(
                        username,
                        recovery,
                        new_password,
                        new_recovery or None,
                    )
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                    return
                if not changed:
                    self._json(401, {"error": "invalid username or recovery passphrase"})
                    return
                self._json(200, {"status": "password reset"})
                return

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
            if is_service_import_path(path):
                self._json(404, {"error": "not found"})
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

                code, resp = proxy_request(
                    "/webhook", "POST",
                    build_webhook_payload(job, final_text, self.user),
                    timeout=10,
                )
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
                        "/webhook", "POST",
                        payload_builder(job, self.user), timeout=7,
                    )
                    if not (200 <= code < 300):
                        logger.error(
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
                        "/webhook", "POST",
                        build_unapprove_payload(job, self.user),
                        timeout=7,
                    )
                    if not (200 <= code < 300):
                        logger.error(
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

            logger.error(f"Unhandled POST path: {path}")
            self._json(404, {"error": "not found", "path": path})
        except Exception as e:
            logger.error(f"Error in do_POST: {e}")
            self._json(500, {"error": str(e)})

    def _handle_task_import(self, path, raw):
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

    def _serve_file(self, name):
        root = ROOT.resolve()
        f = (ROOT / name).resolve()
        if not f.is_relative_to(root) or not f.is_file():
            self._send(404, "not found")
            return
        ctype = TYPES.get(f.suffix, "application/octet-stream")
        self._send(200, f.read_bytes(), ctype)

    def log_message(self, fmt, *args):
        pass


class InternalHandler(Handler):
    def _require_service(self):
        if not service_auth_ok(self):
            self._json(401, {"error": "service authentication required"})
            return False
        return True

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/health":
            self._json(200, {"status": "ok"})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        try:
            path = self.path.split("?", 1)[0].rstrip("/")
            if not self._require_service():
                return
            if not is_service_import_path(path):
                self._json(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", 0) or 0)
            if length > MAX_BODY_BYTES:
                self._json(413, {"error": "request body too large"})
                return
            raw_data = self.rfile.read(length) if length else b""
            try:
                raw = json.loads(raw_data) if raw_data else {}
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return
            self._handle_task_import(path, raw)
        except Exception as e:
            logger.error(f"Error in internal do_POST: {e}")
            self._json(500, {"error": str(e)})


def trigger_setup():
    try:
        logger.info(f"Triggering ranker_server setup for project {PROJECT_ID}...")
        code, response = proxy_request("/setup", "POST", {"project": PROJECT_ID}, timeout=30)
        if 200 <= code < 300:
            logger.info("Ranker server setup triggered successfully")
        else:
            logger.error(
                "Ranker server setup unavailable (status %s); "
                "continuing with local data: %s",
                code, response,
            )
    except Exception as e:
        logger.error(
            "Ranker server setup unavailable; continuing with local data: %s", e,
        )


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
    parser.add_argument("--internal-port", type=int, default=INTERNAL_PORT)
    args = parser.parse_args()
    public_server = ThreadingHTTPServer((args.host, args.port), Handler)
    internal_server = ThreadingHTTPServer((args.host, args.internal_port), InternalHandler)

    print(
        f"text-tagger UI on http://{args.host}:{args.port} "
        f"(internal {args.host}:{args.internal_port}, proxying to {RANKER_SERVER_URL})",
        flush=True,
    )
    internal_thread = threading.Thread(
        target=internal_server.serve_forever, daemon=True,
    )
    internal_thread.start()
    thread = serve_then_setup(public_server)
    try:
        thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        public_server.shutdown()
        public_server.server_close()
        internal_server.shutdown()
        internal_server.server_close()


if __name__ == "__main__":
    main()
