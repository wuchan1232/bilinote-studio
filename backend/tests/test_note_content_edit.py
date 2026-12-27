"""Storage isolation and public API regression tests for note content editing."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import note
from app.services import note_storage as storage


class NoteContentEditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj, key, value in ((storage, "ROOT", Path(tmp.name)), (note, "_active_tasks", set()),
                                (note, "_refresh_after_edit", lambda: None)):
            change = patch.object(obj, key, value)
            change.start()
            self.addCleanup(change.stop)
        app = FastAPI()
        app.include_router(note.router, prefix="/api")
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.original = self.seed("one", "bilibili", "BV1xx411c7mD",
                                  "https://www.bilibili.com/video/BV1xx411c7mD/")
        self.folder = storage._note_dir("one")
        self.content = "/api/notes/one/content"
        self.revert = "/api/notes/one/revert-ai"

    def seed(self, task_id, platform, video_id, url):
        return storage.save_task({
            "id": task_id, "status": "SUCCESS",
            "audioMeta": {"title": "原版", "video_id": video_id, "platform": platform},
            "formData": {"video_url": url, "provider_id": "p"},
            "markdown": [{"ver_id": "ai", "content": "原文", "style": "tutorial", "model_name": "m"}],
        })

    def test_structured_freeze_and_replace(self):
        # Exercise persistence independent of changes in the structured schema.
        doc = {"title": "初稿", "annotations": [{"text": "批注"}],
               "quiz": [{"question": "问题"}], "time_ranges": [[1, 5]]}
        with patch.object(storage, "_structured_module") as factory:
            helper = factory.return_value
            helper.normalize_structured_note.side_effect = lambda value, **kw: dict(copy.deepcopy(value), normalized=True)
            helper.serialize_structured_note_to_markdown.side_effect = lambda value: value["title"]
            original = storage.save_task({"id": "one", "markdown": [{"ver_id": "ai2", "structured": doc}]})
            directory = self.folder / "versions"
            snapshots = {p: p.read_bytes() for p in directory.glob("ai*")}
            doc["title"] = "修订"
            first = storage.save_user_edit("one", structured=doc, expected_version_id="ai2",
                                           expected_updated_at=original["updated_at"])
            head = first["markdown"][0]
            self.assertRegex(head["ver_id"], r"^edit-[0-9a-f]{12}$")
            self.assertEqual(first["markdown"][1:], original["markdown"])
            self.assertEqual(head["structured"], dict(doc, normalized=True))
            old = directory / head["ver_id"]
            self.assertEqual(json.loads(old.with_suffix(".json").read_text("utf-8")), head["structured"])
            self.assertEqual(old.with_suffix(".md").read_text("utf-8"), "修订")
            second = storage.save_user_edit("one", markdown="再改", expected_version_id=head["ver_id"])
            new = second["markdown"][0]
            self.assertNotEqual(new["ver_id"], head["ver_id"])
            self.assertEqual(new["base_ver_id"], "ai2")
            self.assertNotIn("structured", new)
            self.assertEqual(second["markdown"][1:], original["markdown"])
            for suffix in (".md", ".json"):
                self.assertFalse(old.with_suffix(suffix).exists())
            self.assertEqual(snapshots, {p: p.read_bytes() for p in directory.glob("ai*")})

    def test_markdown_and_revert(self):
        text = "![图](../images/example.png)"
        updated = self.client.put(self.content, json={"markdown": text}).json()["data"]
        head = updated["markdown"][0]
        self.assertEqual((head["style"], head["model_name"], head["provider_id"]), ("tutorial", "m", "p"))
        self.assertEqual(head["content"], text)
        published = self.folder / "笔记.md"
        self.assertEqual(published.read_text("utf-8"), "![图](images/example.png)")
        restored = self.client.post(self.revert, json={"expected_version_id": head["ver_id"]}).json()["data"]
        self.assertEqual(restored["markdown"], self.original["markdown"])
        self.assertEqual(published.read_text("utf-8"), "原文")
        self.assertFalse((self.folder / "versions" / (head["ver_id"] + ".md")).exists())
        self.assertEqual(storage.get_task("one")["updated_at"], restored["updated_at"])
        self.assertEqual(self.client.post(self.revert, json={}).json()["code"], 400)

    def test_conflicts_and_preconditions(self):
        for field in ("expected_version_id", "expected_updated_at"):
            response = self.client.put(self.content, json={"markdown": "改", field: "stale"})
            self.assertEqual(response.json()["code"], 409)
        self.assertEqual(self.client.post(self.revert, json={"expected_version_id": "old"}).json()["code"], 409)
        self.assertEqual(self.client.put(self.content, json={}).json()["code"], 400)
        self.assertEqual(self.client.put("/api/notes/missing/content", json={"markdown": "a"}).json()["code"], 404)
        note._active_tasks.add("one")
        self.assertEqual(self.client.put(self.content, json={"markdown": "改"}).json()["code"], 409)
        self.assertEqual(self.client.post(self.revert, json={}).json()["code"], 409)
        note._active_tasks.clear()
        storage.set_archived("one", True)
        self.assertEqual(self.client.put(self.content, json={"markdown": "改"}).json()["code"], 400)
        self.assertEqual(storage.get_task("one")["markdown"], self.original["markdown"])

    def test_rename_and_caption_translation_do_not_conflict_with_an_open_editor(self):
        opened = storage.get_task("one")
        renamed = storage.set_note_title("one", {"text": "新名称", "source": "manual", "updated_at": "now"})
        self.assertEqual(renamed["updated_at"], storage.get_task("one")["updated_at"])
        storage.update_transcript("one", lambda _old: {"segments": [{"text": "hi", "translated_text": "你好"}]})
        self.assertEqual(renamed["updated_at"], storage.get_task("one")["updated_at"])
        response = self.client.put(self.content, json={
            "markdown": "改", "expected_version_id": "ai", "expected_updated_at": opened["updated_at"]})
        self.assertEqual(response.json()["code"], 0)
        saved = storage.get_task("one")
        self.assertEqual(saved["markdown"][0]["content"], "改")
        self.assertEqual(saved["note_title"]["text"], "新名称")
        self.assertEqual(saved["transcript"]["segments"][0]["translated_text"], "你好")

    def test_manifest_failure_rolls_back(self):
        storage.save_user_edit("one", markdown="已提交")
        before = {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
        real = storage._atomic_json

        def fail_commit(path, data):
            if path.name == "manifest.json":
                raise OSError("commit failed")
            real(path, data)

        with patch.object(storage, "_atomic_json", fail_commit), self.assertRaises(OSError):
            storage.save_user_edit("one", markdown="未提交")
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()})

    def test_lookup(self):
        youtube = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        self.seed("two", "youtube", "dQw4w9WgXcQ", youtube)

        def lookup(url):
            return self.client.get("/api/notes/lookup-by-url", params={"url": url}).json()["data"]

        bili = "https://www.bilibili.com/video/BV1xx411c7mD/?spm_id_from=333.999"
        for url, task_id in ((bili, "one"), (youtube + "&utm_source=test", "two")):
            result = lookup(url)
            self.assertTrue(result["found"])
            self.assertEqual(result["note"]["id"], task_id)
            self.assertEqual(set(result["note"]), {"id", "title", "status", "updated_at", "platform", "video_id", "url"})
        self.assertFalse(lookup("https://www.youtube.com/watch?v=abcdefghijk")["found"])
        storage.set_archived("one", True)
        self.assertFalse(lookup(bili)["found"])
