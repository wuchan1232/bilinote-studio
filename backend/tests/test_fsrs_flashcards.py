"""FSRS-5 and persisted flashcards; no real library or model service."""
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.learning.router import router
from app.services import fsrs, learning_state as learning, note_storage


class SchedulerTests(unittest.TestCase):
    def test_first_review_and_validation(self):
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        results = [fsrs.schedule_fsrs({}, r, now_dt=now) for r in range(1, 5)]
        self.assertEqual([r["interval_days"] for r in results], [1, 1, 3, 16])
        self.assertEqual([r["stability"] for r in results], list(fsrs.DEFAULT_W[:4]))
        for r in results:
            self.assertTrue(1 <= r["difficulty"] <= 10)
            self.assertEqual(r["scheduler"], "fsrs-v5")
            self.assertEqual(datetime.fromisoformat(r["next_review_at"]), now + timedelta(days=r["interval_days"]))
        for invalid in (True, 0, -1, 5, 1.0, None, "3"):
            with self.assertRaises(ValueError):
                fsrs.schedule_fsrs(None, invalid)

    def test_migration_and_lapse(self):
        old = {"interval_days": 9, "review_count": 3, "ease": 2.4}
        memory = fsrs.migrate_legacy_srs(old)
        self.assertEqual(memory, dict(stability=9.0, difficulty=4.3, fsrs_state="review", reps=3, lapses=0))
        self.assertEqual(fsrs.migrate_legacy_srs(None)["fsrs_state"], "new")
        self.assertEqual(fsrs.migrate_legacy_srs({"review_count": 2})["fsrs_state"], "learning")
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        result = fsrs.schedule_fsrs(old, 1, now_dt=now, immediate_due=True)
        self.assertEqual((result["lapses"], result["reps"], result["interval_days"]), (1, 4, 1))
        self.assertEqual(result["next_review_at"], now.isoformat())
        self.assertEqual(result["fsrs_state"], "relearning")
        self.assertEqual(set(fsrs.preview_ratings(result)), set("1234"))
        self.assertTrue(math.isfinite(fsrs.schedule_fsrs({"stability": math.inf}, 3)["stability"]))


class DeckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        active = patch.object(note_storage, "ROOT", root)
        active.start()
        self.addCleanup(active.stop)
        self.tid = "fsrs-note-001"
        self.folder = root / ("Demo__" + self.tid)
        (self.folder / "_meta").mkdir(parents=True)
        (self.folder / "versions").mkdir()
        section = {"id": "s", "title": "S", "quiz": {"full_question": "Q", "correct_key": "A",
                   "explanation": "why", "options": [{"key": "A", "text": "yes"}, {"key": "B", "text": "no"}]},
                   "annotations": [{"id": "a", "kind": "pit", "short_hint": "pit", "full_detail": "answer"},
                                   {"id": "b", "kind": "why", "short_hint": "pinned"}]}
        task = {"id": self.tid, "status": "SUCCESS", "audioMeta": {"title": "Demo"},
                "markdown": [{"ver_id": "v1", "structured": {"schema_version": 1, "sections": [section]}}]}
        (self.folder / "_meta" / "manifest.json").write_text(
            json.dumps({"task_id": self.tid, "task": task, "schema_version": 2}), encoding="utf-8")
        self.image = {"card_type": "image_occlusion", "image_url": "images/1.png",
                      "occlusions": [{"id": "m", "x": 0, "y": 0.2, "w": 0.4, "h": 0.5}]}

    def test_image_limits(self):
        for bad in ({"x": -0.1}, {"w": 1.1}, {"x": 0.9}, {"y": 0.95},
                    {"h": 0}, {"y": True}, {"w": float("nan")}):
            with self.assertRaises(ValueError):
                learning.create_flashcard(self.tid, {**self.image, "occlusions": [{**self.image["occlusions"][0], **bad}]})
        for url in ("../one.png", "images/%2e%2e/one.png", "file:///private", "javascript:alert(1)", ""):
            with self.assertRaises(ValueError):
                learning.create_flashcard(self.tid, {**self.image, "image_url": url})
        for invalid in ({"card_type": "qa", "back": "a"}, {**self.image, "occlusions": []},
                        {**self.image, "occlusions": self.image["occlusions"] * 21}):
            with self.assertRaises(ValueError):
                learning.create_flashcard(self.tid, invalid)
        self.assertEqual(learning.list_note_flashcards(self.tid), [])

    def test_deck_and_persistence(self):
        tid = self.tid
        learning.record_quiz_practice(tid, "s", selected_key="B")
        learning.update_learning_state(tid, {"pinned_annotations": {"s:b": True}})
        qa = learning.create_flashcard(tid, {"card_type": "qa", "front": "x", "back": "y"})
        img = learning.create_flashcard(tid, self.image)
        deck = learning.query_flashcard_deck(task_id=tid)
        self.assertEqual(len(deck["cards"]), 5)
        self.assertEqual(deck["counts"]["pit"], 2)
        self.assertEqual(deck["counts"]["due_total"], 5)
        self.assertEqual(learning.query_review_bank()["counts"]["due_flashcards"], 2)
        self.assertEqual(learning.query_review_bank()["counts"]["due_total"], 5)
        self.assertEqual(learning.query_flashcard_deck(limit=1)["counts"]["total"], 5)
        for kind, kwargs in (("wrong_quiz", {"section_id": "s", "selected_key": "A"}),
                             ("pit", {"section_id": "s", "annotation_id": "a"}),
                             ("qa", {"card_id": qa["id"]}), ("image_occlusion", {"card_id": img["id"]})):
            result = learning.rate_flashcard(task_id=tid, source_kind=kind, rating=3, **kwargs)
            self.assertFalse(result["is_due"])
            current = learning.query_flashcard_deck(status="all", source=kind)
            fresh = next(c for c in current["cards"] if c["card_key"] == result["card_key"])
            self.assertEqual(fresh["fsrs"]["reps"], result["fsrs"]["reps"])
            self.assertEqual(fresh["fsrs"]["last_rating"], 3)
            self.assertGreater(fresh["fsrs"]["stability"], 0)
        self.assertEqual(learning.query_review_bank()["counts"]["due_flashcards"], 0)
        lapse = learning.rate_flashcard(task_id=tid, source_kind="qa", rating=1, card_id=qa["id"])
        self.assertTrue(lapse["is_due"])
        self.assertEqual(lapse["fsrs"]["lapses"], 1)
        with self.assertRaises(FileNotFoundError):
            learning.rate_flashcard(task_id=tid, source_kind="pit", rating=4, section_id="s", annotation_id="absent")
        with self.assertRaises(ValueError):
            learning.rate_flashcard(task_id=tid, source_kind="qa", card_id=qa["id"], rating=5)

    def test_http_crud(self):
        app = FastAPI()
        app.include_router(router, prefix="/api")
        path = f"/api/learning/notes/{self.tid}/flashcards"
        with TestClient(app) as client:
            card = client.post(path, json=self.image).json()["data"]
            self.assertEqual(client.get(path).json()["data"]["items"][0]["id"], card["id"])
            url = path + "/" + card["id"]
            self.assertEqual(client.put(url, json={"back": "answer"}).json()["data"]["back"], "answer")
            self.assertEqual(client.get("/api/learning/flashcards/deck").json()["data"]["counts"]["total"], 2)
            body = {"task_id": self.tid, "source_kind": "image_occlusion", "card_id": card["id"], "rating": 4}
            self.assertEqual(client.post("/api/learning/flashcards/rate", json=body).json()["data"]["fsrs"]["reps"], 1)
            self.assertEqual(client.delete(url).json()["data"], {"deleted": True, "id": card["id"]})
            self.assertEqual(learning.list_note_flashcards(self.tid), [])
            with self.assertRaises(FileNotFoundError):
                learning.update_flashcard(self.tid, card["id"], {"back": "absent"})

    def test_unreadable_state_is_reported_and_never_overwritten(self):
        tid = self.tid
        card = learning.create_flashcard(tid, {"card_type": "qa", "front": "x", "back": "y"})
        learning.add_user_annotation(tid, {"detail": "mine"})
        path = self.folder / "_meta" / "learning_state.json"
        good = path.read_bytes()
        writes = (lambda: learning.update_learning_state(tid, {"checklist_states": {"c": True}}),
                  lambda: learning.add_user_annotation(tid, {"detail": "new"}),
                  lambda: learning.create_flashcard(tid, {"card_type": "qa", "front": "a", "back": "b"}),
                  lambda: learning.delete_flashcard(tid, card["id"]),
                  lambda: learning.record_quiz_practice(tid, "s", selected_key="A"),
                  lambda: learning.set_pit_mastered(tid, "s", "a", mastered=True),
                  lambda: learning.rate_flashcard(task_id=tid, source_kind="qa", card_id=card["id"], rating=3))
        app = FastAPI()
        app.include_router(router, prefix="/api")
        for damaged in (good[:-9], bytes(len(good)), b"[]", b""):
            path.write_bytes(damaged)
            for write in writes:
                with self.assertRaises(learning.LearningStateError):
                    write()
            self.assertEqual(path.read_bytes(), damaged)
            with TestClient(app) as client:
                for reply in (client.get(f"/api/learning/notes/{tid}/state"),
                              client.put(f"/api/notes/{tid}/learning-state", json={"checklist_states": {"c": True}}),
                              client.get(f"/api/learning/notes/{tid}/flashcards"),
                              client.get(f"/api/learning/flashcards/deck?task_id={tid}")):
                    self.assertEqual(reply.status_code, 200)
                    self.assertEqual((reply.json()["code"], reply.json()["msg"]), (500, "学习记录读取失败，原文件已保留"))
        path.write_bytes(good)
        self.assertEqual(len(learning.list_note_flashcards(tid)), 1)

    def test_library_deck_and_reminder_survive_one_unreadable_state(self):
        other = self.folder.parent / "Other__other"
        (other / "_meta").mkdir(parents=True)
        raw = (self.folder / "_meta" / "manifest.json").read_text(encoding="utf-8").replace(self.tid, "other")
        (other / "_meta" / "manifest.json").write_text(raw, encoding="utf-8")
        (other / "_meta" / "learning_state.json").write_text('{"flash', encoding="utf-8")
        learning.create_flashcard(self.tid, {"card_type": "qa", "front": "x", "back": "y"})
        self.assertEqual({c["task_id"] for c in learning.query_flashcard_deck(status="all")["cards"]}, {self.tid})
        self.assertEqual(learning.query_review_bank(status="due")["counts"]["due_total"], 2)

    def test_writes_reject_damaged_children_without_changing_original(self):
        path = self.folder / "_meta" / "learning_state.json"
        tid = self.tid
        writes = (lambda: learning.update_learning_state(tid, {}),
                  lambda: learning.add_user_annotation(tid, {"detail": "title"}),
                  lambda: learning.update_user_annotation(tid, "x", {"detail": "y"}),
                  lambda: learning.delete_user_annotation(tid, "x"),
                  lambda: learning.create_flashcard(tid, {"card_type": "qa", "front": "x", "back": "y"}),
                  lambda: learning.update_flashcard(tid, "x", {"back": "y"}),
                  lambda: learning.delete_flashcard(tid, "x"),
                  lambda: learning.record_quiz_practice(tid, "s", mastered=True),
                  lambda: learning.set_pit_mastered(tid, "s", "a", mastered=True),
                  lambda: learning.rate_flashcard(task_id=tid, source_kind="qa", card_id="x", mastered=True))
        samples = [{"flashcards": {}}, {"user_annotations": {}}, {"quiz_attempts": []},
                   {"pinned_annotations": []}, {"pit_statuses": []}, {"checklist_states": []},
                   {"quiz_attempts": {"s": 0}}, {"pit_statuses": {"p": []}},
                   {"pinned_annotations": {"p": []}}, {"checklist_states": {"c": "false"}},
                   {"updated_at": 1}, {"flashcards": ["broken"]}, {"flashcards": [{"id": "x"}]},
                   {"user_annotations": [{"id": "x", "detail": {"bad": True}}]}]
        for sample in samples:
            raw = (json.dumps(sample, indent=3) + "\n").encode()
            for i, write in enumerate(writes):
                with self.subTest(sample=sample, operation=i):
                    path.write_bytes(raw)
                    with self.assertRaisesRegex(learning.LearningStateError, "学习记录读取失败，原文件已保留"):
                        write()
                    self.assertEqual(path.read_bytes(), raw)

    def test_deck_and_reminders_keep_notes_with_shared_id_suffix(self):
        other = self.folder.parent / ("Second__group__" + self.tid)
        (other / "_meta").mkdir(parents=True)
        raw = json.loads((self.folder / "_meta" / "manifest.json").read_text(encoding="utf-8"))
        long_id = "group__" + self.tid
        raw.update(task_id=long_id)
        raw["task"]["id"] = long_id
        (other / "_meta" / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual({c["task_id"] for c in learning.query_flashcard_deck(status="all")["cards"]},
                         {self.tid, long_id})
        self.assertEqual(learning.query_review_bank(status="due")["counts"]["due_total"], 2)

    def test_one_sharing_violation_keeps_the_saved_state(self):
        learning.update_learning_state(self.tid, {"checklist_states": {"a": True}})
        real, failures = Path.read_text, [PermissionError(13, "in use")]

        def read(path, *args, **kwargs):
            if path.name == "learning_state.json" and failures:
                raise failures.pop()
            return real(path, *args, **kwargs)

        with patch.object(Path, "read_text", read), patch.object(note_storage.time, "sleep"):
            state = learning.update_learning_state(self.tid, {"checklist_states": {"b": True}})
        self.assertEqual(state["checklist_states"], {"a": True, "b": True})
