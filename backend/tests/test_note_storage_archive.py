import json
import shutil
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import note as note_router
from app.services.note import NoteGenerator, _cache_task_id
from app.enums.task_status_enums import TaskStatus
from app.services import learning_state, note_storage as storage, related_notes


class NoteStorageArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "notes"
        self.images = Path(self.temp.name) / "old_images"
        self.images.mkdir()
        (self.images / "shared.jpg").write_bytes(b"old image")
        root = patch.object(storage, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        out_dir = patch.dict("os.environ", {"OUT_DIR": str(self.images)})
        out_dir.start()
        self.addCleanup(out_dir.stop)

    def task(self, task_id, markdown=None):
        return {"id": task_id, "status": "SUCCESS", "createdAt": "2026-09-19T12:00:00Z",
                "audioMeta": {"title": "Guide:/?"}, "transcript": {"full_text": "Transcript"},
                "markdown": markdown or [{"ver_id": "v1", "created_at": "2026-09-19T12:00:00Z",
                                          "content": "![frame](/static/screenshots/shared.jpg)"}]}

    def test_archive_versions_and_scoped_delete(self):
        first = storage.save_task(self.task("one"))
        second = storage.save_task(self.task("two"))
        self.assertEqual(len(storage.list_tasks()), 2)
        self.assertIn("../images/", first["markdown"][0]["content"])
        self.assertTrue((self.root / "Guide_____one" / "笔记.md").exists())
        image_link = first["markdown"][0]["content"].split("(")[1].split(")")[0]
        self.assertTrue(storage.asset("one", image_link.removeprefix("../")).exists())
        with self.assertRaises(ValueError):
            storage.delete_task("one")
        storage.set_archived("one", True)
        with patch("app.services.vector_store.VectorStoreManager.delete_index"), patch("app.db.video_task_dao.delete_task_by_id"):
            storage.delete_task("one")
        self.assertIsNone(storage.get_task("one"))
        self.assertEqual(storage.get_task("two")["id"], second["id"])
        self.assertTrue((self.images / "shared.jpg").exists())
        with self.assertRaises(ValueError):
            storage.save_task(self.task("one"), import_legacy=True)

    def test_failure_preserves_retry_and_blocks_path_escape(self):
        task = storage.save_task(self.task("recover"))
        folder = storage._note_dir("recover")
        storage.set_archived("recover", True)
        with patch("app.services.vector_store.VectorStoreManager.delete_index", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                storage.delete_task("recover")
        self.assertTrue(storage.get_task("recover")["archived_at"])
        self.assertTrue(json.loads((folder / "_meta" / "manifest.json").read_text(encoding="utf-8"))["deletion_pending"])
        with self.assertRaises(ValueError):
            storage.asset("recover", "../_meta/manifest.json")
        with self.assertRaises(ValueError):
            storage.asset("recover", "../../outside.jpg")

    def test_partial_filesystem_failure_keeps_retry_journal(self):
        storage.save_task(self.task("partial"))
        storage.set_archived("partial", True)
        folder = storage._note_dir("partial")

        def interrupted_remove(path):
            (path / "_meta" / "manifest.json").unlink()
            raise PermissionError("file in use")

        with patch("app.services.vector_store.VectorStoreManager.delete_index"), patch("app.db.video_task_dao.delete_task_by_id"):
            with patch.object(storage.shutil, "rmtree", side_effect=interrupted_remove):
                with self.assertRaises(PermissionError):
                    storage.delete_task("partial")
            self.assertTrue(storage.get_task("partial")["archived_at"])
            self.assertIn("partial", [item["id"] for item in storage.list_tasks()])
            storage.delete_task("partial")
        self.assertFalse(folder.exists())
        self.assertFalse((self.root / "_pending_deletions" / "partial.json").exists())

    def test_cleanup_only_successful_isolated_runs(self):
        storage.save_task(self.task("complete"))
        storage.save_task(self.task("failed"))
        temp_root = Path(self.temp.name) / "Temp" / "note_jobs"
        for task_id in ("complete", "failed"):
            run = temp_root / task_id / "run1"
            run.mkdir(parents=True)
            (run / "frames.jpg").write_bytes(b"frame")
            (self.root / f"{task_id}.status.json").write_text(json.dumps({"status": "SUCCESS" if task_id == "complete" else "FAILED"}))
        self.assertEqual(storage.cleanup_completed_runs(temp_root), [])
        self.assertFalse((temp_root / "complete" / "run1").exists())
        self.assertTrue((temp_root / "failed" / "run1").exists())

    def test_pending_import_receives_final_title_and_failure_is_durable(self):
        pending = {"id": "pending", "status": "PENDING", "markdown": "",
                   "audioMeta": {"title": ""}, "createdAt": "2026-09-19T12:00:00Z"}
        storage.save_task(pending, import_legacy=True)
        self.assertEqual(storage._note_dir("pending").name, "pending__pending")
        storage.save_task(self.task("pending"))
        self.assertEqual(storage._note_dir("pending").name, "Guide_____pending")
        storage.set_status("pending", "FAILED")
        self.assertEqual(storage.get_task("pending")["status"], "FAILED")

    def test_draft_cache_and_status_live_with_tutorial(self):
        storage.create_draft("draft", {"video_url": "https://example.invalid", "platform": "bilibili"})
        self.assertEqual(storage.cache_path("draft", "transcript").parent.name, "_meta")
        self.assertEqual(storage.status_path("draft").parent.name, "_meta")
        self.assertEqual(storage.get_task("draft")["status"], "PENDING")
        self.assertEqual(_cache_task_id(storage.cache_path("draft", "audio"), "audio"), "draft")
        self.assertEqual(_cache_task_id(storage.cache_path("draft", "transcript"), "transcript"), "draft")
        self.assertEqual(_cache_task_id(storage.cache_path("draft", "markdown"), "markdown"), "draft")
        response = note_router.get_task_status("draft")
        self.assertEqual(json.loads(response.body)["data"]["status"], "UNKNOWN")
        self.assertEqual(storage.recover_interrupted_runs(), ["draft"])
        self.assertEqual(storage.get_task("draft")["status"], "FAILED")

    def test_result_commits_before_success_status(self):
        storage.create_draft("generated", {"platform": "bilibili"})

        @dataclass
        class FakeResult:
            markdown: str
            transcript: dict
            audio_meta: dict

        class FakeGenerator:
            def generate(self, **kwargs):
                return FakeResult("# Generated", {"full_text": "source"}, {"title": "Final title"})

            @staticmethod
            def _update_status(task_id, status, message=None):
                if status.value == "SUCCESS":
                    assert storage.result_path(task_id).exists()
                storage.status_path(task_id).write_text(json.dumps({"status": status.value}))

        with patch.object(note_router, "NoteGenerator", FakeGenerator), \
             patch.object(note_router.task_serial_executor, "run", side_effect=lambda action: action()), \
             patch("app.services.vector_store.VectorStoreManager"):
            note_router.run_note_task("generated", "url", "bilibili", "medium",
                                      model_name="fixture", provider_id="fixture")
        self.assertEqual(storage.get_task("generated")["status"], "SUCCESS")
        self.assertEqual(storage._note_dir("generated").name, "Final title__generated")
        self.assertEqual(json.loads(note_router.get_task_status("generated").body)["data"]["status"], "SUCCESS")

    def test_status_write_failure_does_not_publish_fake_success(self):
        storage.create_draft("io-failure", {"platform": "bilibili"})
        path = storage.status_path("io-failure")
        path.write_text('{"status":"SAVING"}', encoding="utf-8")
        with patch.object(storage, '_replace_note_file', side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                NoteGenerator.__new__(NoteGenerator)._update_status("io-failure", TaskStatus.SUCCESS)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "SAVING")

    def test_busy_folder_does_not_lose_the_generated_note(self):
        storage.create_draft("busy", {"platform": "bilibili"})
        finished = {"id": "busy", "status": "SUCCESS", "markdown": "付费生成的正文",
                    "audioMeta": {"title": "真实标题"}, "transcript": {}}
        with patch.object(Path, "rename", side_effect=PermissionError("in use")):
            storage.save_task(finished, recoverable=True)
        self.assertEqual(storage.get_task("busy")["markdown"][0]["content"], "付费生成的正文")
        storage.save_task({"id": "busy", "audioMeta": {"title": "真实标题"}})
        self.assertEqual(storage._note_dir("busy").name, "真实标题__busy")

    def test_api_archive_read_restore_and_delete_guard(self):
        app = FastAPI()
        app.include_router(note_router.router, prefix="/api")
        client = TestClient(app)
        task = self.task("api-one")
        imported = client.post("/api/notes/import", json={"tasks": [task]})
        self.assertEqual(imported.json()["code"], 0)
        self.assertEqual(client.get("/api/notes").json()["data"][0]["id"], "api-one")
        self.assertNotEqual(client.delete("/api/notes/api-one").json()["code"], 0)
        archived = client.post("/api/notes/api-one/archive").json()["data"]
        self.assertTrue(archived["archived_at"])
        self.assertIn("../images/", client.get("/api/notes/api-one").json()["data"]["markdown"][0]["content"])
        image = archived["markdown"][0]["content"].split("(")[1].split(")")[0].removeprefix("../")
        self.assertEqual(client.get(f"/api/notes/api-one/assets/{image}").status_code, 200)
        self.assertEqual(client.get("/api/notes/api-one/assets/../_meta/manifest.json").status_code, 404)
        client.post("/api/notes/api-one/restore")
        self.assertFalse(client.get("/api/notes/api-one").json()["data"]["archived_at"])
        client.post("/api/notes/api-one/archive")
        with patch("app.services.vector_store.VectorStoreManager.delete_index"), patch("app.db.video_task_dao.delete_task_by_id"):
            self.assertEqual(client.delete("/api/notes/api-one").json()["code"], 0)
        self.assertEqual(client.post("/api/notes/import", json={"tasks": [task]}).json()["data"], [])
        self.assertEqual(client.post("/api/delete_task", json={"video_id": "v", "platform": "bilibili"}).json()["code"], 410)

    def test_delete_task_and_startup_cleanup_remove_gpt_checkpoints(self):
        storage.save_task(self.task("ckpt-del"))
        storage.save_task(self.task("ckpt-keep"))
        ckpt_del = storage.checkpoint_path("ckpt-del")
        ckpt_del_tmp = ckpt_del.with_suffix(".tmp")
        ckpt_keep = storage.checkpoint_path("ckpt-keep")
        ckpt_del.write_text(json.dumps({"partials": ["secret partial"]}), encoding="utf-8")
        ckpt_del_tmp.write_text("tmp", encoding="utf-8")
        ckpt_keep.write_text(json.dumps({"partials": ["active partial"]}), encoding="utf-8")

        storage.set_archived("ckpt-del", True)
        with patch("app.services.vector_store.VectorStoreManager.delete_index"), patch("app.db.video_task_dao.delete_task_by_id"):
            storage.delete_task("ckpt-del")

        self.assertFalse(ckpt_del.exists())
        self.assertFalse(ckpt_del_tmp.exists())
        self.assertTrue(ckpt_keep.exists())

        # 模拟历史上已写入 tombstone 但残留检查点文件，启动清理应精准清掉
        orphan_id = "legacy-deleted"
        (self.root / "_tombstones" / f"{orphan_id}.json").write_text(
            json.dumps({"id": orphan_id, "deleted_at": "2026-10-01T00:00:00Z"}),
            encoding="utf-8",
        )
        orphan_ckpt = storage.checkpoint_path(orphan_id)
        orphan_ckpt.write_text(json.dumps({"partials": ["old leaked content"]}), encoding="utf-8")

        pending_id = "still-pending"
        (self.root / "_tombstones" / f"{pending_id}.json").write_text(
            json.dumps({"id": pending_id, "deletion_pending": True}),
            encoding="utf-8",
        )
        pending_ckpt = storage.checkpoint_path(pending_id)
        pending_ckpt.write_text(json.dumps({"partials": ["pending"]}), encoding="utf-8")

        cleaned = storage.cleanup_deleted_checkpoints()
        self.assertEqual(cleaned, [f"{orphan_id}.gpt.checkpoint.json"])
        self.assertFalse(orphan_ckpt.exists())
        self.assertTrue(pending_ckpt.exists())
        self.assertTrue(ckpt_keep.exists())

    def test_delete_task_retry_removes_checkpoint_after_partial_failure(self):
        storage.save_task(self.task("ckpt-retry"))
        storage.set_archived("ckpt-retry", True)
        ckpt = storage.checkpoint_path("ckpt-retry")
        ckpt.write_text(json.dumps({"partials": ["partial text"]}), encoding="utf-8")

        with patch("app.services.vector_store.VectorStoreManager.delete_index"), patch("app.db.video_task_dao.delete_task_by_id"):
            with patch.object(storage.shutil, "rmtree", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    storage.delete_task("ckpt-retry")
            self.assertTrue(ckpt.exists())
            storage.delete_task("ckpt-retry")
        self.assertFalse(ckpt.exists())

    def damaged_library(self, kind):
        """Two healthy notes around "bad", which is unreadable in one of the ways seen on real disks."""
        pit = {"title": "T", "sections": [{"id": "s", "title": "S", "blocks": [{"type": "paragraph", "text": "body"}], "annotations": [
            {"id": "a", "kind": "pit", "short_hint": "h", "full_detail": "d"}]}]}
        for task_id in ("one", "bad", "two"):
            storage.save_task(self.task(task_id, [{"ver_id": "v1", "content": "x", "structured": pit}]))
        folder = storage._note_dir("bad")
        manifest = folder / "_meta" / "manifest.json"
        if kind == "duplicate":
            shutil.copytree(folder, self.root / "Old title__bad")
        else:
            raw = manifest.read_bytes()
            manifest.write_bytes({"truncated": raw[:len(raw) // 2], "nul": bytes(len(raw)),
                                  "list": b"[]", "no_task": b'{"task": []}'}[kind])
        return {path: path.read_bytes() for path in self.root.rglob("*")
                if path.is_file() and "bad" in str(path.relative_to(self.root))}

    def test_library_reads_and_startup_skip_one_damaged_note(self):
        for kind in ("truncated", "nul", "list", "no_task", "duplicate"):
            with self.subTest(kind):
                shutil.rmtree(self.root, ignore_errors=True)
                before = self.damaged_library(kind)
                run = Path(self.temp.name) / "jobs" / "bad" / "run1"
                run.mkdir(parents=True, exist_ok=True)
                with self.assertLogs("app.services.note_storage", "WARNING") as logs:
                    storage._SKIP_LOGGED.clear()
                    self.assertEqual({t["id"] for t in storage.list_tasks()}, {"one", "two"})
                self.assertIn("task_id=bad", "".join(logs.output))
                self.assertEqual(storage.recover_interrupted_runs(), [])
                self.assertEqual(storage.cleanup_completed_runs(run.parent.parent), [])
                bank = learning_state.query_review_bank(status="all")
                self.assertEqual({row["task_id"] for row in bank["pit_annotations"]}, {"one", "two"})
                self.assertEqual({row["task_id"] for row in learning_state.query_flashcard_deck(status="all")["cards"]},
                                 {"one", "two"})
                related_notes.find_related_notes("one")
                with self.assertRaises(ValueError):
                    storage.get_task("bad")
                with self.assertRaises(ValueError):
                    storage.save_task(self.task("bad"))
                self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_import_skips_unreadable_note_and_keeps_its_files(self):
        app = FastAPI()
        app.include_router(note_router.router, prefix="/api")
        client = TestClient(app)
        for kind in ("truncated", "nul", "list", "duplicate"):
            with self.subTest(kind):
                shutil.rmtree(self.root, ignore_errors=True)
                before = self.damaged_library(kind)
                stale = dict(self.task("bad", [{"ver_id": "v1", "content": "stale browser copy"}]), status="PENDING")
                reply = client.post("/api/notes/import", json={"tasks": [stale, self.task("new"), self.task("one")]}).json()
                self.assertEqual(reply["code"], 0)
                self.assertEqual([t["id"] for t in reply["data"]], ["new", "one"])
                self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*")
                                  if path.is_file() and "bad" in str(path.relative_to(self.root))}, before)

    def test_import_rebuilds_a_note_whose_manifest_is_missing(self):
        # 客户端会丢掉服务端没有返回的笔记，跳过它会让浏览器里最后一份记录也消失。
        storage.save_task(self.task("lost"))
        (storage._note_dir("lost") / "_meta" / "manifest.json").unlink()
        reply = note_router.import_notes(note_router.ImportNotes(tasks=[self.task("lost")]))
        self.assertEqual([t["id"] for t in json.loads(reply.body)["data"]], ["lost"])
        self.assertEqual([t["id"] for t in storage.list_tasks()], ["lost"])

    def test_import_preserves_server_versions_and_metadata_without_manifest(self):
        task_id = "recover-history"
        folder = self.root / f"Server title__{task_id}"
        versions, meta = folder / "versions", folder / "_meta"
        versions.mkdir(parents=True)
        meta.mkdir()
        structured = {"schema_version": 1, "sections": [{"id": "server"}]}
        disk = {versions / "v1.md": "new server text", versions / "v1.json": json.dumps(structured),
                versions / "v0.md": "older server text", folder / "笔记.md": "new server text",
                meta / "transcript.json": '{"full_text":"server transcript"}',
                meta / "result.json": '{"audio_meta":{"title":"Server title","video_id":"server"}}',
                meta / "status.json": '{"status":"SUCCESS"}'}
        for path, value in disk.items():
            path.write_text(value, encoding="utf-8")
        before = {p: p.read_bytes() for p in disk}
        stale = dict(self.task(task_id), status="FAILED", markdown=[
            {"ver_id": "v1", "content": "stale client text"},
            {"ver_id": "v0", "content": "older server text"}])
        rebuilt = storage.save_task(stale, import_legacy=True)
        rows = rebuilt["markdown"]
        self.assertEqual([(v["ver_id"], v["content"]) for v in rows[:2]],
                         [("v1", "new server text"), ("v0", "older server text")])
        self.assertEqual(rows[0]["structured"], structured)
        self.assertEqual(len(rows), 3)
        self.assertNotIn(rows[2]["ver_id"], {"v1", "v0"})
        self.assertRegex(rows[2]["ver_id"], storage.TASK_ID)
        self.assertEqual((versions / (rows[2]["ver_id"] + ".md")).read_text(encoding="utf-8"), "stale client text")
        self.assertEqual({p: p.read_bytes() for p in disk}, before)
        stored = json.loads((meta / "manifest.json").read_text(encoding="utf-8"))["task"]
        self.assertEqual(stored["status"], "SUCCESS")
        self.assertEqual(stored["transcript"]["full_text"], "server transcript")
        self.assertEqual(stored["audioMeta"]["video_id"], "server")

    def test_rebuild_retains_unindexed_current_and_structured_only_conflict(self):
        task_id = "loose-body"
        folder = self.root / ("Course__" + task_id)
        directory = folder / "versions"
        directory.mkdir(parents=True)
        (directory / "history.md").write_text("same text", encoding="utf-8")
        original = b'{"sections":[],"title":"disk"}'
        (directory / "history.json").write_bytes(original)
        (folder / "笔记.md").write_text("current from disk", encoding="utf-8")
        stale = {"ver_id": "history", "content": "same text", "structured": {"sections": [], "title": "client"}}
        with patch.object(storage, "_structured_module", return_value=None):
            rebuilt = storage.save_task(self.task(task_id, [stale]), import_legacy=True)
        head, history, copy = rebuilt["markdown"]
        self.assertEqual(head["content"], "current from disk")
        self.assertEqual((directory / (head["ver_id"] + ".md")).read_text(encoding="utf-8"), head["content"])
        self.assertEqual((history["ver_id"], history["structured"]["title"]), ("history", "disk"))
        self.assertNotEqual(copy["ver_id"], "history")
        self.assertEqual(copy["structured"]["title"], "client")
        self.assertEqual((directory / "history.json").read_bytes(), original)
        self.assertEqual(json.loads((directory / (copy["ver_id"] + ".json")).read_text(encoding="utf-8"))["title"],
                         "client")

    def test_library_resolves_colliding_suffixes_from_manifests(self):
        for name, tid in (("Title__a__b", "a__b"), ("Other__b", "b")):
            meta = self.root / name / "_meta"
            meta.mkdir(parents=True)
            task = {"id": tid, "status": "SUCCESS", "audioMeta": {"title": "Shared course"},
                    "markdown": [{"ver_id": "v", "content": "## Shared lesson"}]}
            (meta / "manifest.json").write_text(json.dumps({"task": task}), encoding="utf-8")
            (meta / "learning_state.json").write_text(json.dumps({"quiz_attempts": {
                "s": {"selected_key": "B", "correct_key": "A", "is_correct": False, "ever_wrong": True}}}),
                encoding="utf-8")
        for tid in ("a__b", "b"):
            self.assertEqual(storage.get_task(tid)["id"], tid)
        rows, scans, parses = self.count_work(storage.list_tasks)
        self.assertEqual(({x["id"] for x in rows}, scans, parses), ({"a__b", "b"}, 1, 2))
        self.assertEqual(
            {k: v.resolve() for k, v, _ in storage.library_manifests()},
            {"a__b": (self.root / "Title__a__b").resolve(), "b": (self.root / "Other__b").resolve()},
        )
        self.assertEqual({x["task_id"] for x in learning_state.query_review_bank(status="all")["wrong_quizzes"]},
                         {"a__b", "b"})
        with patch.object(related_notes.note_library, "list_entries", return_value={"entries": {}}):
            self.assertEqual([x["task_id"] for x in related_notes.find_related_notes("a__b")], ["b"])
        (self.root / "_tombstones").mkdir()
        (self.root / "_tombstones" / "b.json").write_text("{}", encoding="utf-8")
        self.assertEqual([tid for tid, _, _ in storage.library_manifests()], ["a__b"])
        self.assertEqual([x["id"] for x in storage.list_tasks()], ["a__b"])

    def test_temporary_sharing_violation_does_not_hide_a_note(self):
        storage.save_task(self.task("busy"))
        real, failures = Path.read_text, [PermissionError(13, "in use"), PermissionError(13, "in use")]

        def read(path, *args, **kwargs):
            if path.name == "manifest.json" and failures:
                raise failures.pop()
            return real(path, *args, **kwargs)

        with patch.object(Path, "read_text", read), patch.object(storage.time, "sleep"):
            self.assertEqual([t["id"] for t in storage.list_tasks()], ["busy"])

    def count_work(self, action):
        """Root directory scans and manifest parses done by one operation."""
        scans, parses = [], []
        real_scan, real_list, real_read = storage.os.scandir, Path.iterdir, Path.read_text

        def scandir(path="."):
            if Path(path) == self.root:
                scans.append(path)
            return real_scan(path)

        def iterdir(path):
            if path == self.root:
                scans.append(path)
            return real_list(path)

        def read(path, *args, **kwargs):
            if path.name == "manifest.json":
                parses.append(path)
            return real_read(path, *args, **kwargs)

        with patch.object(storage.os, "scandir", scandir), patch.object(Path, "read_text", read), \
             patch.object(Path, "iterdir", iterdir):
            result = action()
        return result, len(scans), len(parses)

    def test_library_is_read_one_note_at_a_time(self):
        for task_id in ("one", "two", "three"):
            storage.save_task(self.task(task_id))
        notes = storage.library_manifests()
        _, scans, parses = self.count_work(lambda: next(notes))
        self.assertEqual((scans, parses), (1, 1))
        self.assertEqual(len(list(notes)), 2)

    def test_locating_a_note_does_not_read_its_manifest(self):
        def poll(task_id):
            return self.count_work(lambda: [storage.check_cancellation(task_id, "request") for _ in range(3)])[2]

        storage.save_task(dict(self.task("plain"), audioMeta={"title": "Plain title"}))
        storage.request_cancellation("plain", "other")
        self.assertEqual(poll("plain"), 0)
        # "x__a__b" can be split in two ways: its record says whose folder it is, and once is enough.
        storage.save_task(dict(self.task("b"), audioMeta={"title": "x__a"}))
        storage._FOLDER_OWNERS.clear()
        self.assertEqual(poll("b"), 1)
        self.assertTrue(storage._note_dir("b").name.endswith("x__a__b"))
        self.assertIsNone(storage._note_dir("a__b"))

    def test_each_operation_scans_the_library_once(self):
        for task_id in ("one", "two", "three"):
            storage.save_task(self.task(task_id))
            storage.write_status(task_id, "SUCCESS")
        listed, scans, parses = self.count_work(storage.list_tasks)
        self.assertEqual((len(listed), scans, parses), (3, 1, 3))
        for action in (lambda: storage.get_task("one"), lambda: note_router.get_task_status("one"),
                       lambda: storage.write_status("one", "SUCCESS"), lambda: storage.set_archived("one", True)):
            _, scans, parses = self.count_work(action)
            self.assertEqual((scans, parses), (1, 1))
        (self.root / "linked__one").symlink_to(self.root / "Guide_____two", target_is_directory=True)
        (self.root / "file__one").write_text("x")
        self.assertEqual(storage.get_task("one")["id"], "one")
        (self.root / "copy__one").mkdir()
        with self.assertRaises(ValueError):
            storage.get_task("one")

    def test_startup_recovery_parses_only_unfinished_notes(self):
        def add(task_id, manifest_status, status=None, legacy=None):
            storage.save_task(dict(self.task(task_id), status=manifest_status))
            if status is not None:
                (storage._note_dir(task_id) / "_meta" / "status.json").write_text(status)
            if legacy is not None:
                (self.root / f"{task_id}.status.json").write_text(legacy)

        for i in range(4):
            add(f"done{i}", "SUCCESS", '{"status": "SUCCESS"}')
        add("failed", "FAILED", '{"status": "FAILED"}')
        add("stale", "SUMMARIZING", '{"status": "SUCCESS"}')
        add("interrupted", "SUCCESS", '{"status": "TRANSCRIBING"}')
        add("no-file", "SUMMARIZING")
        add("no-file-done", "SUCCESS")
        add("torn", "DOWNLOADING", '{"sta')
        add("torn-done", "SUCCESS", "")
        add("no-key", "SAVING", "{}")
        add("a__b", "PARSING")
        add("legacy", "SUCCESS", legacy='{"status": "FORMATTING"}')
        add("deleting", "SUCCESS")
        storage.set_archived("deleting", True)
        with patch("app.services.vector_store.VectorStoreManager.delete_index", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                storage.delete_task("deleting")
        expected = {t["id"] for t in storage.list_tasks() if t["status"] not in ("SUCCESS", "FAILED")}
        self.assertEqual(expected, {"interrupted", "no-file", "torn", "no-key", "a__b", "legacy"})
        parsed, real = [], Path.read_text

        def read(path, *args, **kwargs):
            if path.name == "manifest.json":
                parsed.append(path.parent.parent.name.split("__", 1)[-1].lstrip("_"))
            return real(path, *args, **kwargs)

        with patch.object(Path, "read_text", read):
            self.assertEqual(set(storage.recover_interrupted_runs()), expected)
        self.assertFalse({"done0", "done1", "done2", "done3", "failed", "stale"} & set(parsed))
        self.assertEqual(storage.recover_interrupted_runs(), [])


if __name__ == "__main__":
    unittest.main()
