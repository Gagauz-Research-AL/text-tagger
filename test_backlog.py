import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backlog import (
    SqliteBacklogRepository,
    log_review_failure,
    make_source_key,
    review_text_preview,
    task_action_tag_count,
    task_tag_count,
    task_tags,
    task_text,
)


def make_task(file_name="doc.txt", page_nr=0, sentence_index=1, text="Hello world", **data_extra):
    data = {
        "original": text,
        "raw_text": text,
        "file_name": file_name,
        "page_nr": page_nr,
        "sentence_index": sentence_index,
        "total_sentences": 10,
        "file_line": f"{file_name} | page {page_nr}",
        "page_line": f"sentence {sentence_index}/10",
    }
    data.update(data_extra)
    return {
        "data": data,
        "predictions": [{
            "result": [],
            "score": 0.25,
            "model_version": "ranker_v1",
        }],
    }


class BacklogRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "backlog.sqlite3"
        self.repo = SqliteBacklogRepository(self.path)

    def tearDown(self):
        self.repo.close()
        self.tmp.cleanup()

    def test_import_preserves_full_data_and_assigns_numeric_id(self):
        task = make_task(extra_field={"nested": True})
        result = self.repo.add_tasks([task])

        self.assertEqual(result["task_count"], 1)
        self.assertEqual(result["predictions_count"], 1)
        self.assertEqual(result["task_ids"], [1])

        stored = self.repo.get_job(1)
        self.assertEqual(stored["id"], 1)
        self.assertEqual(stored["status"], "queued")
        self.assertEqual(stored["data"], task["data"])
        self.assertEqual(stored["source_key"], make_source_key(task["data"]))

    def test_import_logs_review_entry_with_capped_text(self):
        with self.assertLogs("backlog", level="INFO") as captured:
            self.repo.add_tasks([make_task(text="abcdefghijklmnopqrstuvwxyz")])

        reviews = [
            record.getMessage() for record in captured.records
            if "[status=" in record.getMessage()
        ]
        self.assertEqual(reviews, [
            "Importing... [status=imported; job_id=1; file='doc.txt'; "
            "relative_path=''; page=0; sentence=1; "
            "text='abcdefghijklmnopqrst...']"
        ])

    def test_duplicate_import_does_not_log_imported_again(self):
        self.repo.add_tasks([make_task()])

        with self.assertLogs("backlog", level="INFO") as captured:
            self.repo.add_tasks([make_task()])

        reviews = [
            record.getMessage() for record in captured.records
            if "[status=" in record.getMessage()
        ]
        self.assertEqual(reviews, [])

    def test_status_changes_log_descriptive_labels(self):
        self.repo.add_tasks([make_task()])

        with self.assertLogs("backlog", level="INFO") as captured:
            self.repo.update_status(1, "approved")
            self.repo.update_status(1, "queued")
            self.repo.update_status(1, "skipped")
            self.repo.update_status(1, "queued")

        lines = [
            record.getMessage() for record in captured.records
            if "[status=" in record.getMessage()
        ]
        labels = [
            line.split("status=", 1)[1].split(";", 1)[0] for line in lines
        ]
        actions = [line.split(" [", 1)[0] for line in lines]
        self.assertEqual(labels, ["approved", "unapproved", "skipped", "reopened"])
        self.assertEqual(
            actions,
            ["Submitting...", "Unapproving...", "Skipping...", "Reopening..."],
        )

    def test_reject_log_override_uses_rejected_status(self):
        self.repo.add_tasks([make_task()])

        with self.assertLogs("backlog", level="INFO") as captured:
            self.repo.update_status(1, "skipped", log_status="rejected")

        lines = [
            record.getMessage() for record in captured.records
            if "[status=" in record.getMessage()
        ]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Submitting... [status=rejected;"))
        self.assertEqual(self.repo.get_job(1)["status"], "skipped")

    def test_failure_log_includes_failed_status_and_reason(self):
        self.repo.add_tasks([make_task()])
        task = self.repo.get_job(1)

        with self.assertLogs("backlog", level="INFO") as captured:
            log_review_failure(
                "rejected", task=task, reason="ranker rejection webhook failed: 500",
            )

        lines = [
            record.getMessage() for record in captured.records
            if "[status=" in record.getMessage()
        ]
        self.assertEqual(lines, [
            "Submitting... [status=failed; job_id=1; file='doc.txt'; "
            "relative_path=''; page=0; sentence=1; text='Hello world'; "
            "reason='ranker rejection webhook failed: 500']"
        ])

    def test_review_text_preview_caps_only_above_limit(self):
        self.assertEqual(review_text_preview("abcdefghijklmnopqrst"), "abcdefghijklmnopqrst")
        self.assertEqual(review_text_preview("abcdefghijklmnopqrstu"), "abcdefghijklmnopqrst...")
        self.assertEqual(review_text_preview("short"), "short")

    def test_duplicate_coordinates_skip_and_preserve_existing_task(self):
        self.repo.add_tasks([make_task(text="first")])
        self.repo.update_status(1, "approved")

        result = self.repo.add_tasks([make_task(text="second")])

        self.assertEqual(result["task_count"], 0)
        self.assertEqual(result["duplicate_count"], 1)
        self.assertEqual(result["task_ids"], [1])
        stored = self.repo.get_job(1)
        self.assertEqual(task_text(stored), "first")
        self.assertEqual(stored["status"], "approved")
        self.assertEqual(stored["version"], 2)

    def test_coordinate_value_types_are_normalized(self):
        self.repo.add_tasks([make_task(page_nr=0, sentence_index=1, text="first")])
        result = self.repo.add_tasks([make_task(page_nr="0", sentence_index="1", text="second")])

        self.assertEqual(result["task_count"], 0)
        self.assertEqual(len(self.repo.get_jobs()), 1)

    def test_same_text_with_different_coordinates_is_stored(self):
        result = self.repo.add_tasks([
            make_task(sentence_index=1, text="same"),
            make_task(sentence_index=2, text="same"),
        ])

        self.assertEqual(result["task_count"], 2)
        self.assertEqual(len(self.repo.get_jobs()), 2)

    def test_missing_coordinates_are_accepted_without_deduplication(self):
        task = make_task()
        task["data"].pop("file_name")

        result = self.repo.add_tasks([task, task])

        self.assertEqual(result["task_count"], 2)
        self.assertIsNone(self.repo.get_job(1)["source_key"])
        self.assertIsNone(self.repo.get_job(2)["source_key"])

    def test_idempotency_survives_reload(self):
        self.repo.add_tasks([make_task()])

        reloaded = SqliteBacklogRepository(self.path)
        try:
            result = reloaded.add_tasks([make_task()])

            self.assertEqual(result["task_count"], 0)
            self.assertEqual(len(reloaded.get_jobs()), 1)
            self.assertEqual(
                reloaded.get_job(1)["source_key"],
                make_source_key(make_task()["data"]),
            )
        finally:
            reloaded.close()

    def test_separate_import_batches_append_in_fifo_order(self):
        self.repo.add_tasks([
            make_task(sentence_index=1, text="First"),
            make_task(sentence_index=2, text="Second"),
        ])
        self.repo.add_tasks([
            make_task(sentence_index=3, text="Third"),
            make_task(sentence_index=4, text="Fourth"),
        ])

        jobs = self.repo.get_jobs()

        self.assertEqual([job["id"] for job in jobs], [1, 2, 3, 4])
        self.assertEqual([job["text"] for job in jobs], ["First", "Second", "Third", "Fourth"])

    def test_get_tasks_reports_totals(self):
        self.repo.add_tasks([
            make_task(sentence_index=1),
            make_task(sentence_index=2),
        ])
        self.repo.update_status(1, "approved")

        tasks, total_annotations, total_predictions = self.repo.get_tasks()

        self.assertEqual(len(tasks), 2)
        self.assertEqual(total_annotations, 1)
        self.assertEqual(total_predictions, 2)
        self.assertTrue(tasks[0]["data"]["raw_text"])

    def test_fresh_database_initializes_schema_and_metadata(self):
        self.assertTrue(self.path.exists())

        with sqlite3.connect(self.path) as conn:
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            indexes = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            }
            meta = conn.execute(
                "SELECT schema_version, next_id FROM backlog_meta WHERE id = 1"
            ).fetchone()

        self.assertEqual(tables, {"backlog_meta", "tasks"})
        self.assertIn("idx_tasks_source_key", indexes)
        self.assertIn("idx_tasks_status", indexes)
        self.assertEqual(meta, (2, 1))
        self.assertEqual(self.repo.get_jobs(), [])

    def test_backlog_json_is_not_read_or_required(self):
        legacy_path = Path(self.tmp.name) / "backlog.json"
        legacy_path.write_text(json.dumps({
            "job-101": {"id": "job-101", "text": "Legacy text"},
        }), encoding="utf-8")
        db_path = Path(self.tmp.name) / "fresh.sqlite3"

        repo = SqliteBacklogRepository(db_path)
        try:
            self.assertEqual(repo.get_jobs(), [])
            result = repo.add_tasks([make_task()])
            self.assertEqual(result["task_ids"], [1])
        finally:
            repo.close()

    def test_task_rows_round_trip_to_task_dictionaries(self):
        task = make_task(extra_field={"nested": True})
        self.repo.add_tasks([task])

        with sqlite3.connect(self.path) as conn:
            row = conn.execute(
                """
                SELECT id, source_key, data, predictions, status, version,
                       created_at, updated_at
                FROM tasks
                WHERE id = 1
                """
            ).fetchone()

        self.assertEqual(row[0], 1)
        self.assertEqual(row[1], make_source_key(task["data"]))
        self.assertEqual(json.loads(row[2]), task["data"])
        self.assertEqual(json.loads(row[3]), task["predictions"])
        self.assertEqual(row[4:6], ("queued", 1))
        self.assertEqual(row[6], row[7])

        stored = self.repo.get_job(1)
        self.assertEqual(stored["data"], task["data"])
        self.assertEqual(stored["predictions"], task["predictions"])
        self.assertEqual(stored["source_key"], make_source_key(task["data"]))

    def test_ids_advance_from_metadata_next_id(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute("UPDATE backlog_meta SET next_id = 41 WHERE id = 1")

        result = self.repo.add_tasks([make_task(sentence_index=41)])

        self.assertEqual(result["task_ids"], [41])
        self.assertEqual(self.repo.get_job(41)["id"], 41)

    def test_reopen_persists_tasks_and_status(self):
        self.repo.add_tasks([make_task(text="Persisted")])
        self.repo.update_status(1, "approved")

        reloaded = SqliteBacklogRepository(self.path)
        try:
            self.assertEqual(reloaded.get_job(1)["status"], "approved")
            self.assertEqual(task_text(reloaded.get_job(1)), "Persisted")
        finally:
            reloaded.close()

    def test_concurrent_imports_are_serialized(self):
        errors = []

        def import_one(index):
            try:
                self.repo.add_tasks([
                    make_task(sentence_index=100 + index, text=f"Text {index}"),
                ])
            except Exception as error:
                errors.append(error)

        threads = [
            threading.Thread(target=import_one, args=(index,))
            for index in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        self.assertEqual(errors, [])
        self.assertEqual(len(self.repo.get_jobs()), 8)
        self.assertEqual(
            [job["id"] for job in self.repo.get_jobs()],
            list(range(1, 9)),
        )

    def test_known_tag_types_include_all_statuses_and_skip_malformed(self):
        self.repo.add_tasks([
            make_task(sentence_index=1, tags=[
                {"left_pos": 0, "right_pos": 5, "type": "queued-type"},
                {"left_pos": 0, "right_pos": 5, "type": 123},
                {"left_pos": 0, "right_pos": 99, "type": "out-of-range"},
            ]),
            make_task(sentence_index=2, tags=[
                {"left_pos": 0, "right_pos": 5, "type": "approved-type"},
            ]),
            make_task(sentence_index=3, tags=[
                {"left_pos": 0, "right_pos": 5, "type": "skipped-type"},
            ]),
        ])
        self.repo.update_status(2, "approved")
        self.repo.update_status(3, "skipped")

        self.assertEqual(
            self.repo.get_known_tag_types(),
            ["approved-type", "queued-type", "skipped-type"],
        )

    def test_explicit_tags_are_counted_and_normalized(self):
        task = make_task(text="Hello world", tags=[
            {"limit": {"left_pos": 6, "right_pos": 11}, "type": "spelling", "candidates": ["earth", "planet"]},
            {"left_pos": 0, "right_pos": 5, "type": "phrasing"},
        ])
        self.repo.add_tasks([task])

        stored = self.repo.get_job(1)
        tags = task_tags(stored)

        self.assertEqual([(tag["left_pos"], tag["right_pos"]) for tag in tags], [(0, 5), (6, 11)])
        self.assertEqual(tags[1]["original"], "world")
        self.assertEqual(tags[1]["candidates"], ["earth", "planet"])
        self.assertEqual(task_tag_count(stored), 2)

    def test_action_tag_count_filters_configured_types(self):
        task = make_task(text="Hello world today", tags=[
            {"left_pos": 0, "right_pos": 5, "type": "Hyphenised"},
            {"left_pos": 6, "right_pos": 11, "type": "romanism"},
            {"left_pos": 12, "right_pos": 17, "type": "proper-term"},
        ])
        self.repo.add_tasks([task])
        stored = self.repo.get_job(1)

        self.assertEqual(task_tag_count(stored), 3)
        self.assertEqual(
            task_action_tag_count(stored, {"hyphenised", "romanism"}),
            2,
        )
        self.assertEqual(
            task_action_tag_count(stored, {"hyphenated-multi-variant"}),
            0,
        )

    def test_action_tag_count_ignores_tags_covered_by_auto_ranker(self):
        task = make_task(text="premyerministrux", tags=[
            {
                "left_pos": 0,
                "right_pos": 15,
                "type": "hyphenised",
            },
            {
                "left_pos": 0,
                "right_pos": 15,
                "type": "dehyphenised-auto-ranker",
            },
            {
                "left_pos": 0,
                "right_pos": 15,
                "type": "unequal",
            },
            {
                "left_pos": 15,
                "right_pos": 16,
                "type": "hyphenised",
            },
        ])
        self.repo.add_tasks([task])
        stored = self.repo.get_job(1)

        self.assertEqual(
            task_action_tag_count(
                stored, {"hyphenised", "unequal"},
            ),
            1,
        )

    def test_action_tag_count_ignores_tags_covered_by_hyphenised_auto_ranker(self):
        task = make_task(text="Gagauz-Eli", tags=[
            {
                "left_pos": 0,
                "right_pos": 10,
                "type": "hyphenised",
            },
            {
                "left_pos": 0,
                "right_pos": 10,
                "type": "hyphenised-auto-ranker",
            },
        ])
        self.repo.add_tasks([task])
        stored = self.repo.get_job(1)

        self.assertEqual(
            task_action_tag_count(stored, {"hyphenised"}),
            0,
        )

    def test_job_summary_includes_total_and_action_tag_counts(self):
        task = make_task(text="Hello world today", tags=[
            {"left_pos": 0, "right_pos": 5, "type": "hyphenised"},
            {"left_pos": 6, "right_pos": 11, "type": "proper-term"},
        ])
        self.repo.add_tasks([task])

        jobs = self.repo.get_jobs({"hyphenised", "romanism"})

        self.assertEqual(jobs[0]["tag_count"], 2)
        self.assertEqual(jobs[0]["tag_types"], ["hyphenised", "proper-term"])
        self.assertEqual(jobs[0]["action_tag_count"], 1)

    def test_job_summary_includes_unique_sorted_tag_types(self):
        task = make_task(text="Hello world today", tags=[
            {"left_pos": 0, "right_pos": 5, "type": "romanism"},
            {"left_pos": 6, "right_pos": 11, "type": "hyphenised"},
            {"left_pos": 12, "right_pos": 17, "type": "romanism"},
            {"left_pos": 0, "right_pos": 5, "type": ""},
        ])
        self.repo.add_tasks([task])

        jobs = self.repo.get_jobs()

        self.assertEqual(jobs[0]["tag_types"], ["hyphenised", "romanism"])

    def test_task_tags_and_update_tags_preserve_source_word(self):
        task = make_task(text="Hello world", tags=[{
            "left_pos": 6,
            "right_pos": 11,
            "type": "hyphenised",
            "source_word": "wor-ld",
        }])
        self.repo.add_tasks([task])

        tags = task_tags(self.repo.get_job(1))
        self.assertEqual(tags[0]["source_word"], "wor-ld")

        stored = self.repo.update_tags(1, [{
            "left_pos": 6,
            "right_pos": 11,
            "type": "hyphenised",
            "source_word": "wor-ld",
        }], text="Hello there")
        self.assertEqual(stored[0]["source_word"], "wor-ld")

    def test_task_tags_and_updates_preserve_original_span(self):
        task = make_task(text="foo-baz", tags=[{
            "left_pos": 0,
            "right_pos": 7,
            "type": "hyphenised-auto-ranker",
            "source_word": "foo-bar",
            "original": "foo-bar",
        }])
        self.repo.add_tasks([task])

        tags = task_tags(self.repo.get_job(1))
        self.assertEqual(tags[0]["original"], "foo-bar")

        stored = self.repo.update_tags(1, tags, text="foo-baz")
        self.assertEqual(stored[0]["original"], "foo-bar")

        reviewed = self.repo.update_review(1, stored, "foo-baz")
        self.assertEqual(reviewed[0]["original"], "foo-bar")

    def test_update_review_persists_corrected_text_and_tags(self):
        raw_text = "premyer-ministru"
        corrected_text = "premyerministru"
        self.repo.add_tasks([make_task(text=raw_text)])
        tags = [{
            "left_pos": 0,
            "right_pos": len(corrected_text),
            "type": "hyphenised",
            "source_word": raw_text,
        }]

        self.repo.update_review(1, tags, corrected_text)
        job = self.repo.get_job(1)

        self.assertEqual(task_text(job), corrected_text)
        self.assertEqual(job["data"]["raw_text"], raw_text)
        self.assertEqual(job["data"]["corrected_text"], corrected_text)
        self.assertEqual(task_tags(job)[0]["left_pos"], 0)
        self.assertEqual(task_tags(job)[0]["right_pos"], len(corrected_text))
        self.assertEqual(task_tags(job)[0]["original"], corrected_text)

        reloaded = SqliteBacklogRepository(self.path)
        try:
            self.assertEqual(task_text(reloaded.get_job(1)), corrected_text)
        finally:
            reloaded.close()

    def test_task_tags_can_use_corrected_text_for_offsets(self):
        raw = "Bolivi-ya, Burkina-Faso, Gvine-ya, Nika-ragua, Şri-Lanka"
        corrected = "Boliviya, Burkina-Faso, Gvineya, Nikaragua, Şri-Lanka"
        tags = []
        for word in ("Burkina-Faso", "Şri-Lanka"):
            left = corrected.index(word)
            tags.append({
                "left_pos": left,
                "right_pos": left + len(word),
                "type": "proper-term",
            })

        normalized = task_tags({"data": {"raw_text": raw, "tags": tags}}, text=corrected)

        self.assertEqual(
            [tag["original"] for tag in normalized],
            ["Burkina-Faso", "Şri-Lanka"],
        )
        self.assertEqual(normalized[0]["left_pos"], corrected.index("Burkina-Faso"))
        self.assertEqual(normalized[1]["left_pos"], corrected.index("Şri-Lanka"))

        self.repo.add_tasks([make_task(text=raw)])
        stored = self.repo.update_tags(1, tags, text=corrected)
        self.assertEqual(
            [tag["original"] for tag in stored],
            ["Burkina-Faso", "Şri-Lanka"],
        )

    def test_invalid_tags_are_ignored_and_overlaps_are_preserved(self):
        task = make_task(text="Hello world", tags=[
            {"left_pos": 0, "right_pos": 5, "type": "b"},
            {"left_pos": 3, "right_pos": 8, "type": "a"},
            {"left_pos": -1, "right_pos": 2},
            {"left_pos": 0, "right_pos": 99},
            {"left_pos": "6", "right_pos": "11", "candidates": ["earth", 1], "type": "c"},
        ])
        self.repo.add_tasks([task])

        tags = task_tags(self.repo.get_job(1))

        self.assertEqual(
            [(tag["left_pos"], tag["right_pos"], tag["type"]) for tag in tags],
            [(0, 5, "b"), (3, 8, "a"), (6, 11, "c")],
        )
        self.assertEqual(tags[2]["candidates"], ["earth"])

    def test_tags_with_identical_offsets_are_sorted_by_type_and_kept(self):
        task = make_task(text="Hello world", tags=[
            {"left_pos": 0, "right_pos": 5, "type": "z"},
            {"left_pos": 0, "right_pos": 5, "type": "a"},
            {"left_pos": 0, "right_pos": 5, "type": "m"},
        ])
        self.repo.add_tasks([task])

        tags = task_tags(self.repo.get_job(1))

        self.assertEqual(
            [(tag["left_pos"], tag["right_pos"], tag["type"]) for tag in tags],
            [(0, 5, "a"), (0, 5, "m"), (0, 5, "z")],
        )
        self.assertEqual(task_tag_count(self.repo.get_job(1)), 3)

    def test_update_tags_preserves_overlapping_tags(self):
        self.repo.add_tasks([make_task(text="Hello world")])

        stored = self.repo.update_tags(1, [
            {"left_pos": 0, "right_pos": 5, "type": "a"},
            {"left_pos": 0, "right_pos": 5, "type": "b"},
            {"left_pos": 3, "right_pos": 8, "type": "c"},
        ])

        self.assertEqual(
            [(tag["left_pos"], tag["right_pos"], tag["type"]) for tag in stored],
            [(0, 5, "a"), (0, 5, "b"), (3, 8, "c")],
        )
        self.assertEqual(task_tag_count(self.repo.get_job(1)), 3)

    def test_update_score_persists_first_prediction_without_review_metadata(self):
        self.repo.add_tasks([make_task()])
        before = self.repo.get_job(1)

        self.assertTrue(self.repo.update_score(1, 0.91))

        stored = self.repo.get_job(1)
        prediction = stored["predictions"][0]
        self.assertEqual(prediction["score"], 0.91)
        self.assertEqual(prediction["result"], before["predictions"][0]["result"])
        self.assertEqual(
            prediction["model_version"],
            before["predictions"][0]["model_version"],
        )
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

    def test_update_score_ignores_missing_or_malformed_predictions(self):
        missing = make_task(sentence_index=1)
        missing.pop("predictions")
        empty = make_task(sentence_index=2)
        empty["predictions"] = []
        malformed = make_task(sentence_index=3)
        malformed["predictions"] = ["not a prediction"]
        self.repo.add_tasks([missing, empty, malformed])

        for job_id in (1, 2, 3):
            self.assertFalse(self.repo.update_score(job_id, 0.91))

        self.assertEqual(self.repo.get_job(1)["predictions"], [])
        self.assertEqual(self.repo.get_job(2)["predictions"], [])
        self.assertEqual(self.repo.get_job(3)["predictions"], ["not a prediction"])

    def test_update_score_saves_only_when_score_changes(self):
        self.repo.add_tasks([make_task()])

        with patch.object(
            self.repo,
            "_save_task_unlocked",
            wraps=self.repo._save_task_unlocked,
        ) as save:
            self.assertTrue(self.repo.update_score(1, 0.25))
            save.assert_not_called()

            self.assertTrue(self.repo.update_score(1, 0.91))
            save.assert_called_once()

    def test_update_score_rejects_invalid_and_non_finite_scores(self):
        self.repo.add_tasks([make_task()])

        for score in (None, True, "0.91", float("nan"), float("inf")):
            self.assertFalse(self.repo.update_score(1, score))

        self.assertEqual(self.repo.get_job(1)["predictions"][0]["score"], 0.25)

    def test_tags_are_not_inferred_from_prediction_score(self):
        task = make_task()
        task["predictions"][0]["score"] = 0.0
        self.repo.add_tasks([task])

        self.assertEqual(task_tag_count(self.repo.get_job(1)), 0)

    def test_non_list_import_is_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.add_tasks({"tasks": []})


if __name__ == "__main__":
    unittest.main()
