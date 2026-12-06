"""Persistent backlog storage for the Label Studio-compatible proxy."""

import json
import logging
import math
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("backlog")

SOURCE_FIELDS = ("file_name", "page_nr", "sentence_index")
VALID_STATUSES = {"queued", "approved", "skipped"}
AUTO_RANKER_TAG_TYPES = frozenset({
    "deromanised-auto-ranker",
    "dehyphenised-auto-ranker",
    "hyphenised-auto-ranker",
})


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def make_source_key(data):
    if not isinstance(data, dict):
        return None
    if any(field not in data or data[field] is None for field in SOURCE_FIELDS):
        return None
    values = [str(data[field]) for field in SOURCE_FIELDS]
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def task_text(task):
    data = task.get("data") or {}
    text = data.get("corrected_text")
    if not isinstance(text, str):
        text = data.get("raw_text")
    if not isinstance(text, str):
        text = data.get("original", "")
    return text if isinstance(text, str) else str(text)


def review_text_preview(text, limit=20):
    value = text if isinstance(text, str) else str(text)
    if len(value) > limit:
        return value[:limit] + "..."
    return value


REVIEW_ACTIONS = {
    "imported": "Importing...",
    "approved": "Submitting...",
    "rejected": "Submitting...",
    "turkism": "Submitting...",
    "unapproved": "Unapproving...",
    "skipped": "Skipping...",
    "reopened": "Reopening...",
}


def _log_review(status, task, action=None, reason=None):
    data = task.get("data") if isinstance(task.get("data"), dict) else {}
    action_key = action or status
    action_text = REVIEW_ACTIONS.get(action_key, f"{action_key.capitalize()}...")
    fields = [
        f"status={status}",
        f"job_id={task.get('id')}",
        f"file={data.get('file_name', '')!r}",
        f"relative_path={data.get('relative_path', '')!r}",
        f"page={data.get('page_nr')}",
        f"sentence={data.get('sentence_index')}",
        f"text={review_text_preview(task_text(task))!r}",
    ]
    if reason is not None:
        fields.append(f"reason={reason!r}")
    logger.info("%s [%s]", action_text, "; ".join(fields))


def log_review_failure(action, task=None, reason="", job_id=None):
    if not isinstance(task, dict):
        task = {"id": job_id}
    elif task.get("id") is None:
        task = {**task, "id": job_id}
    _log_review("failed", task, action=action, reason=reason)


def is_valid_score(score):
    if isinstance(score, bool):
        return False
    if isinstance(score, int):
        return True
    return isinstance(score, float) and math.isfinite(score)


def task_score(task):
    predictions = task.get("predictions") or []
    if not predictions or not isinstance(predictions[0], dict):
        return None
    score = predictions[0].get("score")
    if not is_valid_score(score):
        return None
    return score


def _tag_offset(value):
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, float):
            if not value.is_integer():
                return None
        return int(value)
    except (TypeError, ValueError):
        return None


def task_tags(task, text=None):
    data = task.get("data") or {}
    raw_tags = data.get("tags") if "tags" in data else data.get("underlines")
    if not isinstance(raw_tags, list):
        return []

    text = task_text(task) if text is None else text
    tags = []
    for raw in raw_tags:
        if not isinstance(raw, dict):
            continue
        bounds = raw.get("limit") if isinstance(raw.get("limit"), dict) else raw
        left = _tag_offset(bounds.get("left_pos"))
        right = _tag_offset(bounds.get("right_pos"))
        if left is None or right is None:
            continue
        if left < 0 or right <= left or right > len(text):
            continue
        candidates = raw.get("candidates")
        source_word = raw.get("source_word")
        if not isinstance(source_word, str) or not source_word:
            source_word = text[left:right]
        original = raw.get("original")
        if not isinstance(original, str):
            original = text[left:right]
        tags.append({
            "left_pos": left,
            "right_pos": right,
            "type": raw.get("type") if isinstance(raw.get("type"), str) else "",
            "candidates": [c for c in candidates if isinstance(c, str)] if isinstance(candidates, list) else [],
            "original": original,
            "source_word": source_word,
        })

    tags.sort(key=lambda tag: (tag["left_pos"], tag["right_pos"], tag["type"]))
    return tags


def task_tag_count(task):
    return len(task_tags(task))


def tag_types(tags):
    values = {
        tag["type"] for tag in (tags or [])
        if isinstance(tag, dict)
        and isinstance(tag.get("type"), str)
        and tag["type"]
    }
    return sorted(values, key=lambda value: (value.lower(), value))


def task_tag_types(task):
    return tag_types(task_tags(task))


def _tag_bounds(tag):
    if not isinstance(tag, dict):
        return None
    left = tag.get("left_pos")
    right = tag.get("right_pos")
    if isinstance(left, bool) or not isinstance(left, int):
        return None
    if isinstance(right, bool) or not isinstance(right, int):
        return None
    if left < 0 or right <= left:
        return None
    return left, right


def _covered_by_auto_ranker(tag, auto_spans):
    bounds = _tag_bounds(tag)
    if bounds is None:
        return False
    left, right = bounds
    return any(
        auto_left <= left and auto_right >= right
        for auto_left, auto_right in auto_spans
    )


def tags_action_count(tags, action_tags):
    wanted = {
        str(value).strip().lower()
        for value in (action_tags or [])
        if str(value).strip()
    }
    if not wanted:
        return 0
    tags = list(tags or [])
    auto_spans = []
    for tag in tags:
        tag_type = str(tag.get("type", "")).strip().lower()
        if tag_type not in AUTO_RANKER_TAG_TYPES:
            continue
        bounds = _tag_bounds(tag)
        if bounds is not None:
            auto_spans.append(bounds)
    return sum(
        1 for tag in tags
        if str(tag.get("type", "")).strip().lower() in wanted
        and not _covered_by_auto_ranker(tag, auto_spans)
    )


def task_action_tag_count(task, action_tags):
    return tags_action_count(task_tags(task), action_tags)


class SqliteBacklogRepository:
    SCHEMA_VERSION = 2

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(
            str(self.path),
            timeout=5,
            check_same_thread=False,
        )
        self.conn.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self):
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
            with self.conn:
                self.conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS backlog_meta (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        schema_version INTEGER NOT NULL,
                        next_id INTEGER NOT NULL
                    )
                    """
                )
                self.conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tasks (
                        id INTEGER PRIMARY KEY,
                        source_key TEXT,
                        data TEXT NOT NULL,
                        predictions TEXT NOT NULL,
                        status TEXT NOT NULL,
                        version INTEGER NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                self.conn.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_source_key
                        ON tasks(source_key)
                        WHERE source_key IS NOT NULL
                    """
                )
                self.conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_tasks_status
                        ON tasks(status)
                    """
                )
                self.conn.execute(
                    """
                    INSERT OR IGNORE INTO backlog_meta
                        (id, schema_version, next_id)
                    VALUES (1, ?, 1)
                    """,
                    (self.SCHEMA_VERSION,),
                )

    @staticmethod
    def _encode_json(value):
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def _decode_json(value, default):
        try:
            return json.loads(value)
        except (TypeError, ValueError) as e:
            logger.error("Failed to decode stored task JSON: %s", e)
            return default

    @classmethod
    def _row_to_task(cls, row):
        data = cls._decode_json(row["data"], {})
        if not isinstance(data, dict):
            data = {}
        predictions = cls._decode_json(row["predictions"], [])
        if not isinstance(predictions, list):
            predictions = []
        return {
            "id": int(row["id"]),
            "source_key": row["source_key"],
            "data": data,
            "predictions": predictions,
            "status": row["status"],
            "version": int(row["version"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _coerce_job_id(job_id):
        if isinstance(job_id, bool):
            return None
        if isinstance(job_id, int):
            return job_id
        if isinstance(job_id, str) and job_id.isdigit():
            return int(job_id)
        return None

    def _get_task_unlocked(self, job_id):
        tid = self._coerce_job_id(job_id)
        if tid is None:
            return None
        row = self.conn.execute(
            """
            SELECT id, source_key, data, predictions, status, version,
                   created_at, updated_at
            FROM tasks
            WHERE id = ?
            """,
            (tid,),
        ).fetchone()
        return self._row_to_task(row) if row else None

    def _save_task_unlocked(self, task):
        self.conn.execute(
            """
            UPDATE tasks
            SET source_key = ?, data = ?, predictions = ?, status = ?,
                version = ?, created_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                task.get("source_key"),
                self._encode_json(task.get("data")),
                self._encode_json(task.get("predictions")),
                task.get("status", "queued"),
                int(task.get("version", 1)),
                task.get("created_at"),
                task.get("updated_at"),
                int(task["id"]),
            ),
        )

    def close(self):
        with self.lock:
            conn = self.conn
            self.conn = None
        if conn is not None:
            conn.close()

    def add_tasks(self, tasks):
        if not isinstance(tasks, list):
            raise ValueError("tasks must be a list")

        created = 0
        predictions_added = 0
        duplicates = 0
        skipped = 0
        task_ids = []
        created_tasks = []
        now = utc_now()

        with self.lock:
            with self.conn:
                row = self.conn.execute(
                    "SELECT next_id FROM backlog_meta WHERE id = 1"
                ).fetchone()
                next_id = int(row["next_id"]) if row else 1

                for item in tasks:
                    if not isinstance(item, dict) or not isinstance(item.get("data"), dict):
                        skipped += 1
                        logger.warning("Skipping import item without a data object")
                        continue

                    data = item["data"]
                    predictions = item.get("predictions")
                    if not isinstance(predictions, list):
                        predictions = []

                    source_key = make_source_key(data)
                    if source_key is not None:
                        existing = self.conn.execute(
                            "SELECT id FROM tasks WHERE source_key = ?",
                            (source_key,),
                        ).fetchone()
                        if existing is not None:
                            duplicates += 1
                            task_ids.append(int(existing["id"]))
                            continue

                    tid = next_id
                    next_id += 1
                    task = {
                        "id": tid,
                        "source_key": source_key,
                        "data": data,
                        "predictions": predictions,
                        "status": "queued",
                        "version": 1,
                        "created_at": now,
                        "updated_at": now,
                    }
                    self.conn.execute(
                        """
                        INSERT INTO tasks
                            (id, source_key, data, predictions, status, version,
                             created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            task["id"],
                            task["source_key"],
                            self._encode_json(task["data"]),
                            self._encode_json(task["predictions"]),
                            task["status"],
                            task["version"],
                            task["created_at"],
                            task["updated_at"],
                        ),
                    )
                    created += 1
                    predictions_added += len(predictions)
                    task_ids.append(tid)
                    created_tasks.append(task)

                if created:
                    self.conn.execute(
                        "UPDATE backlog_meta SET next_id = ? WHERE id = 1",
                        (next_id,),
                    )

        for task in created_tasks:
            _log_review("imported", task)
        if skipped:
            logger.warning("Import skipped %d malformed item(s)", skipped)
        logger.info(
            "Import created=%d duplicates=%d skipped=%d predictions=%d",
            created,
            duplicates,
            skipped,
            predictions_added,
        )
        return {
            "task_count": created,
            "predictions_count": predictions_added,
            "task_ids": task_ids,
            "duplicate_count": duplicates,
            "skipped_count": skipped,
        }

    @staticmethod
    def _job_summary(task, action_required_tags=None):
        return {
            "id": task["id"],
            "status": task.get("status", "queued"),
            "text": task_text(task),
            "score": task_score(task),
            "tag_count": task_tag_count(task),
            "tag_types": task_tag_types(task),
            "action_tag_count": task_action_tag_count(task, action_required_tags),
        }

    def get_jobs(self, action_required_tags=None):
        return self.get_jobs_window(0, None, action_required_tags)[0]

    def get_jobs_window(self, offset, limit, action_required_tags=None):
        with self.lock:
            total = self.conn.execute(
                "SELECT COUNT(*) FROM tasks"
            ).fetchone()[0]
            start = max(0, offset)
            if limit is None:
                rows = self.conn.execute(
                    """
                    SELECT id, source_key, data, predictions, status, version,
                           created_at, updated_at
                    FROM tasks
                    ORDER BY id
                    LIMIT -1 OFFSET ?
                    """,
                    (start,),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    """
                    SELECT id, source_key, data, predictions, status, version,
                           created_at, updated_at
                    FROM tasks
                    ORDER BY id
                    LIMIT ? OFFSET ?
                    """,
                    (max(0, limit), start),
                ).fetchall()
            selected = [self._row_to_task(row) for row in rows]

            pending = self.conn.execute(
                """
                SELECT id FROM tasks
                WHERE status NOT IN ('approved', 'skipped')
                ORDER BY id
                LIMIT 1
                """
            ).fetchone()
            first_pending_offset = None
            if pending is not None:
                first_pending_offset = self.conn.execute(
                    "SELECT COUNT(*) FROM tasks WHERE id < ?",
                    (pending["id"],),
                ).fetchone()[0]

            latest = self.conn.execute(
                "SELECT MAX(id) FROM tasks"
            ).fetchone()[0]
            latest_id = int(latest) if latest is not None else 0

            return (
                [self._job_summary(task, action_required_tags) for task in selected],
                total,
                first_pending_offset,
                latest_id,
            )

    def get_job(self, job_id):
        with self.lock:
            return self._get_task_unlocked(job_id)

    def get_tasks(self):
        with self.lock:
            rows = self.conn.execute(
                """
                SELECT id, source_key, data, predictions, status, version,
                       created_at, updated_at
                FROM tasks
                ORDER BY id
                """
            ).fetchall()
            tasks = [self._row_to_task(row) for row in rows]
            total_annotations = sum(1 for task in tasks if task.get("status") == "approved")
            total_predictions = sum(len(task.get("predictions") or []) for task in tasks)
            return tasks, total_annotations, total_predictions

    def update_status(self, job_id, status, log_status=None):
        if status not in VALID_STATUSES:
            return False
        log_label = None
        with self.lock:
            task = self._get_task_unlocked(job_id)
            if not task:
                return False
            previous = task.get("status", "queued")
            task["status"] = status
            task["version"] = int(task.get("version", 1)) + 1
            task["updated_at"] = utc_now()
            with self.conn:
                self._save_task_unlocked(task)
            if previous != status:
                log_label = log_status or status
                if log_status is None and status == "queued":
                    if previous == "approved":
                        log_label = "unapproved"
                    elif previous == "skipped":
                        log_label = "reopened"
        if log_label:
            _log_review(log_label, task)
        return True

    def update_score(self, job_id, score):
        if not is_valid_score(score):
            return False
        with self.lock:
            task = self._get_task_unlocked(job_id)
            if not task:
                return False
            predictions = task.get("predictions")
            if not isinstance(predictions, list) or not predictions:
                return False
            prediction = predictions[0]
            if not isinstance(prediction, dict):
                return False
            previous = prediction.get("score")
            if previous == score and not isinstance(previous, bool):
                return True
            prediction["score"] = score
            with self.conn:
                self._save_task_unlocked(task)
            return True

    def get_known_tag_types(self):
        with self.lock:
            types = set()
            rows = self.conn.execute("SELECT data FROM tasks").fetchall()
            for row in rows:
                task = {"data": self._decode_json(row["data"], {})}
                for tag in task_tags(task):
                    tag_type = tag.get("type")
                    if tag_type:
                        types.add(tag_type)
            return sorted(types, key=str.lower)

    def update_tags(self, job_id, tags, text=None):
        if not isinstance(tags, list):
            return None
        with self.lock:
            task = self._get_task_unlocked(job_id)
            if not task:
                return None
            data = task.get("data")
            if not isinstance(data, dict):
                data = {}
                task["data"] = data
            normalized = task_tags({"data": {**data, "tags": tags}}, text=text)
            data["tags"] = normalized
            task["version"] = int(task.get("version", 1)) + 1
            task["updated_at"] = utc_now()
            with self.conn:
                self._save_task_unlocked(task)
            return normalized

    def update_review(self, job_id, tags, corrected_text):
        if not isinstance(corrected_text, str):
            return None
        with self.lock:
            task = self._get_task_unlocked(job_id)
            if not task:
                return None
            data = task.get("data")
            if not isinstance(data, dict):
                data = {}
                task["data"] = data
            if isinstance(tags, list):
                normalized = task_tags(
                    {"data": {**data, "tags": tags}},
                    text=corrected_text,
                )
                data["tags"] = normalized
            else:
                normalized = task_tags(
                    {"data": {**data, "corrected_text": corrected_text}},
                    text=corrected_text,
                )
                data["tags"] = normalized
            data["corrected_text"] = corrected_text
            task["version"] = int(task.get("version", 1)) + 1
            task["updated_at"] = utc_now()
            with self.conn:
                self._save_task_unlocked(task)
            return normalized
