"""整库备份应带上上传的原始文件、封面和助手会话，并能恢复到另一台电脑。"""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.services import (media_stream, note_refinement, note_storage, organizer, organizer_sessions as sessions,
                          system_maintenance)

VIDEO = "a" * 32 + ".mp4"


class Library:
    """一套独立的数据目录。"""

    def __init__(self, root: Path):
        self.root = root
        for name in ("data", "note_results", "static/cover", "uploads/_names", "config"):
            (root / name).mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(root / "bili_note.db")) as conn, conn:
            conn.execute("CREATE TABLE providers (id TEXT PRIMARY KEY, name TEXT, api_key TEXT)")

    @contextlib.contextmanager
    def active(self):
        root = self.root
        env = {"DATA_DIR": "data", "STATIC_DIR": "static", "UPLOAD_DIR": "uploads", "CONFIG_DIR": "config",
               "VECTOR_DB_DIR": "vector_db", "BACKUP_DIR": "backups"}
        with patch.dict(os.environ, {key: str(root / value) for key, value in env.items()}
                        | {"DATABASE_URL": f"sqlite:///{root / 'bili_note.db'}"}), \
                patch.object(note_storage, "ROOT", root / "note_results"), \
                patch.object(sessions, "SESSION_ROOT", root / "data" / "organizer_sessions"), \
                patch.object(organizer, "JOURNAL_ROOT", root / "data" / "organizer_plans"):
            yield self

    def backup(self, **options) -> bytes:
        path = system_maintenance.create_library_backup_zip(**options)
        try:
            return path.read_bytes()
        finally:
            path.unlink()

    def files(self) -> dict[str, bytes]:
        return {path.relative_to(self.root).as_posix(): path.read_bytes()
                for path in self.root.rglob("*") if path.is_file() and "backups" not in path.parts}


def save_session(text, *, updated_at=None, **fields):
    session = sessions.create()
    with sessions.LOCK, sessions._db() as db:
        stored = sessions._load(db, session["session_id"])
        sessions._history(stored, "user", text)
        stored.update(fields)
        sessions._save(db, stored)
        if updated_at is not None:
            set_time(db, stored, updated_at)
    return session["session_id"]


def set_time(db, session, updated_at):
    session["updated_at"] = updated_at
    db.execute("UPDATE sessions SET body=? WHERE id=?", (json.dumps(session), session["session_id"]))


def texts(session_id):
    return [message["text"] for message in sessions.get(session_id)["messages"]]


class BackupContentsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old = Library(Path(tmp.name) / "old")
        self.new = Library(Path(tmp.name) / "new")
        (self.old.root / "uploads" / VIDEO).write_bytes(b"\0" * 5000)
        (self.old.root / "uploads" / "_names" / f"{VIDEO}.json").write_text('{"filename":"课程.mp4"}', encoding="utf-8")
        (self.old.root / "static" / "cover" / "cover.jpg").write_bytes(b"JPEG")

    def restore(self, data):
        return system_maintenance.restore_library_backup_zip(io.BytesIO(data))

    def test_uploads_covers_and_sessions_move_to_another_computer(self):
        plan_id = "b" * 32
        with self.old.active():
            sid = save_session("帮我整理笔记", status="completed", plan={"plan_id": plan_id}, result={"status": "executed"})
            organizer._save({"schema_version": 1, "plan_id": plan_id, "status": "executed"})
            sessions.set_retention(30)
            data = self.old.backup()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertEqual(zf.getinfo(f"uploads/{VIDEO}").compress_type, zipfile.ZIP_STORED)
            self.assertNotIn(b"token_secret", b"".join(zf.read(name) for name in zf.namelist()))

        with self.new.active():
            self.restore(data)
            files = self.new.files()
            self.assertEqual(files[f"uploads/{VIDEO}"], b"\0" * 5000)
            self.assertEqual(json.loads(files[f"uploads/_names/{VIDEO}.json"])["filename"], "课程.mp4")
            self.assertEqual(files["static/cover/cover.jpg"], b"JPEG")
            self.assertEqual(texts(sid), ["帮我整理笔记"])
            self.assertEqual(sessions.get(sid)["status"], "completed")
            self.assertEqual(organizer._read(plan_id)["status"], "executed")
            self.assertEqual(sessions.retention()["limit"], 30)

    def test_uploaded_video_still_plays_after_moving(self):
        with self.old.active(), contextlib.chdir(self.old.root):
            original = self.old.root / "uploads" / VIDEO
            note_storage.save_task({
                "id": "lesson", "status": "SUCCESS", "markdown": [{"ver_id": "v1", "content": "正文"}],
                "audioMeta": {"title": "课程", "platform": "local", "video_path": str(original)},
                "formData": {"platform": "local", "video_url": f"/uploads/{VIDEO}"}})
            self.assertEqual(media_stream.resolve_note_media_path("lesson"), original.resolve())
            data = self.old.backup()
        original.unlink()
        with self.new.active(), contextlib.chdir(self.new.root):
            self.restore(data)
            moved = (self.new.root / "uploads" / VIDEO).resolve()
            self.assertEqual(media_stream.resolve_note_media_path("lesson"), moved)
            self.assertEqual(note_refinement.local_video(note_storage.get_task("lesson")), moved)

    def test_uploads_can_be_left_out_and_are_never_overwritten(self):
        with self.old.active():
            small, full = self.old.backup(include_uploads=False), self.old.backup()
        with zipfile.ZipFile(io.BytesIO(small)) as zf:
            self.assertFalse([name for name in zf.namelist() if name.startswith("uploads/")])
            self.assertIn("static/cover/cover.jpg", zf.namelist())
        with self.new.active():
            (self.new.root / "uploads" / VIDEO).write_bytes(b"already here")
            result = self.restore(full)
            self.assertEqual((self.new.root / "uploads" / VIDEO).read_bytes(), b"already here")
            with zipfile.ZipFile(result["pre_backup_path"]) as zf:
                self.assertFalse([name for name in zf.namelist() if name.startswith("uploads/")])

    def test_interrupted_upload_restore_changes_nothing_else_and_can_be_repeated(self):
        with self.old.active():
            save_session("会话")
            data = self.old.backup()
        with self.new.active():
            before = self.new.files()

            def full_disk(source, target):
                Path(target).write_bytes(b"half")
                raise OSError(28, "No space left on device")

            with patch.object(system_maintenance.shutil, "move", full_disk), self.assertRaises(OSError):
                self.restore(data)
            self.assertEqual(self.new.files(), before)
            self.restore(data)
            self.assertEqual((self.new.root / "uploads" / VIDEO).read_bytes(), b"\0" * 5000)

    def test_newer_local_session_is_kept_and_removed_session_comes_back(self):
        with self.old.active():
            kept = save_session("旧内容", updated_at=1000)
            older = save_session("备份里更新", updated_at=3000)
            removed = save_session("被覆盖的会话", updated_at=1000)
            data = self.old.backup()
            with sessions._db() as db:
                for sid, text, updated_at in ((kept, "之后继续聊的内容", 2000), (older, "本机较旧", 2000)):
                    session = sessions._load(db, sid)
                    session["history"][0]["content"] = text
                    set_time(db, session, updated_at)
                db.execute("DELETE FROM sessions WHERE id=?", (removed,))
                db.execute("INSERT INTO retired_sessions VALUES (?, 1)", (removed,))
            self.restore(data)
            self.assertEqual(texts(kept), ["之后继续聊的内容"])
            self.assertEqual(texts(older), ["备份里更新"])
            self.assertEqual(texts(removed), ["被覆盖的会话"])
            self.assertFalse(sessions.owner_retired(removed))

    def test_plan_waiting_for_approval_is_voided(self):
        with self.old.active():
            sid = save_session("归档这些笔记", status="awaiting_approval", plan={"plan_id": "c" * 32, "operations": []})
            data = self.old.backup()
        with self.new.active():
            self.restore(data)
            session = sessions.get(sid)
            self.assertEqual((session["status"], session["plan"]), ("cancelled", None))
            self.assertEqual(texts(sid), ["归档这些笔记", sessions.STOPPED_TEXT])

    def test_restore_waits_for_the_assistant_and_rejects_damaged_sessions(self):
        with self.old.active():
            sid = save_session("会话")
            data = self.old.backup()
        with self.new.active():
            before = self.new.files()
            with patch.dict(sessions.ACTIVE, {sid: "token"}), self.assertRaisesRegex(ValueError, "知识助手正在处理"):
                self.restore(data)
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                entries = {name: zf.read(name) for name in zf.namelist()}
            good = json.loads(entries["data/organizer_sessions.json"])
            for damage in (b"{", b"[]", json.dumps({**good, "sessions": [{"session_id": "../x"}]}).encode(),
                           json.dumps({**good, "sessions": [{**good["sessions"][0], "history": None}]}).encode()):
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w") as zf:
                    for name, content in {**entries, "data/organizer_sessions.json": damage}.items():
                        zf.writestr(name, content)
                with self.assertRaisesRegex(ValueError, "助手会话已损坏"):
                    self.restore(out.getvalue())
            self.assertEqual(self.new.files(), before)

    def test_backup_from_an_earlier_version_keeps_local_uploads_and_sessions(self):
        with self.new.active():
            data = self.new.backup(include_uploads=False)
        with self.old.active():
            sid = save_session("本机会话")
            self.restore(data)
            self.assertEqual(texts(sid), ["本机会话"])
            self.assertTrue((self.old.root / "uploads" / VIDEO).is_file())


if __name__ == "__main__":
    unittest.main()
