"""Milestone 4D 后端测试：存储统计、临时缓存清理、低码率回看策略、整库 .zip 脱敏备份与预备份恢复、检查更新。"""
from __future__ import annotations

import contextlib
import inspect
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import create_app
from app.services import note_storage, system_maintenance


class Milestone4DMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.data_dir = root / "data"
        self.notes_dir = root / "note_results"
        self.static_dir = root / "static"
        self.shots_dir = self.static_dir / "screenshots"
        self.vector_dir = root / "vector_db"
        self.config_dir = root / "config"
        self.backups_dir = root / "backups"
        self.db_path = root / "bili_note.db"

        for d in (self.data_dir, self.notes_dir, self.shots_dir, self.vector_dir, self.config_dir, self.backups_dir):
            d.mkdir(parents=True, exist_ok=True)

        # 初始化测试 SQLite（含 providers 明文密钥以验证脱敏导出）
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("CREATE TABLE providers (id TEXT PRIMARY KEY, name TEXT, api_key TEXT)")
        conn.execute("INSERT INTO providers (id, name, api_key) VALUES ('p1', 'DeepSeek', 'sk-secret-key-demo')")
        conn.commit()
        conn.close()

        # 造测试数据：临时音视频、用户上传文档、笔记、截图、敏感与普通配置
        (self.data_dir / "temp_video.mp4").write_bytes(b"V" * 4096)
        (self.data_dir / "temp_audio.m4a").write_bytes(b"A" * 2048)
        (self.data_dir / "note_folders.json").write_text('{"schema_version":1,"folders":[],"assignments":{}}', encoding="utf-8")
        (self.data_dir / "uploads").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "uploads" / "doc.pdf").write_bytes(b"%PDF-1.4\n")
        (self.notes_dir / "Demo__n1" / "_meta").mkdir(parents=True, exist_ok=True)
        (self.notes_dir / "Demo__n1" / "_meta" / "manifest.json").write_text('{"task":{"id":"n1"}}', encoding="utf-8")
        (self.shots_dir / "shot_1.jpg").write_bytes(b"IMG" * 100)
        (self.config_dir / "cookies.json").write_text('{"bilibili":"SESSDATA=secret"}', encoding="utf-8")
        (self.config_dir / "proxy.json").write_text('{"proxy":"http://127.0.0.1:7890"}', encoding="utf-8")

        self.env_patch = patch.dict(
            os.environ,
            {
                "DATA_DIR": str(self.data_dir),
                "STATIC_DIR": str(self.static_dir),
                "VECTOR_DB_DIR": str(self.vector_dir),
                "CONFIG_DIR": str(self.config_dir),
                "BACKUP_DIR": str(self.backups_dir),
                "DATABASE_URL": f"sqlite:///{self.db_path}",
            },
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

        self.root_patch = patch.object(note_storage, "ROOT", self.notes_dir)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

        self.client = TestClient(create_app(None))

    def test_storage_summary_and_safe_cache_cleanup(self):
        res = self.client.get("/api/system/storage")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        cats = {c["id"]: c for c in data["categories"]}
        self.assertEqual(cats["temp_media"]["bytes"], 6144)
        self.assertEqual(cats["temp_media"]["files"], 2)
        self.assertGreater(cats["note_results"]["bytes"], 0)
        self.assertGreater(cats["screenshots"]["bytes"], 0)

        # 一键清理临时音视频：仅清 temp_media，严格保留 note_folders.json / uploads / note_results / screenshots / db
        cleared = self.client.post("/api/system/storage/clear-cache").json()["data"]
        self.assertEqual(cleared["deleted_files"], 2)
        self.assertEqual(cleared["freed_bytes"], 6144)
        self.assertFalse((self.data_dir / "temp_video.mp4").exists())
        self.assertTrue((self.data_dir / "note_folders.json").is_file())
        self.assertTrue((self.data_dir / "uploads" / "doc.pdf").is_file())
        self.assertTrue((self.notes_dir / "Demo__n1" / "_meta" / "manifest.json").is_file())
        self.assertTrue((self.shots_dir / "shot_1.jpg").is_file())
        self.assertTrue(self.db_path.is_file())

    def test_playback_cache_policy_crud(self):
        r0 = self.client.get("/api/system/playback-cache").json()["data"]
        self.assertFalse(r0["enabled"])
        self.assertEqual(r0["retention_days"], 7)

        r1 = self.client.put(
            "/api/system/playback-cache",
            json={"enabled": True, "retention_days": 30, "max_size_mb": 2048},
        ).json()["data"]
        self.assertTrue(r1["enabled"])
        self.assertEqual(r1["retention_days"], 30)
        self.assertEqual(r1["max_size_mb"], 2048)

        bad = self.client.put("/api/system/playback-cache", json={"retention_days": 999})
        self.assertEqual(bad.json()["code"], 400)

    def test_stripped_keys_do_not_linger_in_the_backup_file(self):
        from unittest.mock import patch
        from app.services import system_maintenance

        real_connect = sqlite3.connect

        def connect(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            conn.execute("PRAGMA secure_delete=OFF")  # Windows 版 Python 的默认值；部分 Linux 版默认开启会掩盖问题
            return conn

        source = Path(self.tmp.name) / "providers.db"
        with contextlib.closing(real_connect(source)) as conn, conn:
            conn.execute("CREATE TABLE providers(id TEXT, api_key TEXT)")
            conn.executemany("INSERT INTO providers VALUES(?, ?)", [(str(n), "sk-residue-" + "x" * 60) for n in range(6)])

        out = Path(self.tmp.name) / "stripped.db"
        with patch.object(system_maintenance.sqlite3, "connect", connect):
            system_maintenance._snapshot_sqlite(source, out, strip_secrets=True)
        self.assertNotIn(b"sk-residue", out.read_bytes())

    def test_default_backup_leaves_out_login_cookies_and_proxy_password(self):
        # 用应用自己的管理类写配置，避免文件名改动后测试仍检查旧名字
        from app.services.cookie_manager import CookieConfigManager
        from app.services.proxy_config_manager import ProxyConfigManager

        cookies = CookieConfigManager(str(self.config_dir / "downloader.json"))
        self.assertEqual(Path(inspect.signature(CookieConfigManager).parameters["filepath"].default).name, "downloader.json")
        cookies.set("bilibili", "SESSDATA=login-cookie")
        ProxyConfigManager(str(self.config_dir / "proxy.json")).update_config(True, "http://user:proxy-pass@127.0.0.1:7890")

        def packed(include_secrets):
            data = self.client.get(f"/api/system/backup?include_secrets={include_secrets}").content
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                return b"".join(zf.read(name) for name in zf.namelist() if name.startswith("config/"))

        default = packed("false")
        self.assertNotIn(b"login-cookie", default)
        self.assertNotIn(b"proxy-pass", default)
        full = packed("true")
        self.assertIn(b"login-cookie", full)
        self.assertIn(b"proxy-pass", full)

    def test_backup_excludes_secrets_by_default_and_restore_creates_pre_backup(self):
        # 1. 默认导出排除明文凭据（排除 cookies.json，且快照 DB 内 api_key 清空，原 DB 不受影响）
        resp = self.client.get("/api/system/backup?include_secrets=false")
        self.assertEqual(resp.status_code, 200)
        zip_bytes = resp.content
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("backup_manifest.json", names)
            self.assertIn("bili_note.db", names)
            self.assertIn("config/proxy.json", names)
            self.assertNotIn("config/cookies.json", names)
            # 检验打包副本内 api_key 已清空
            db_copy = Path(self.tmp.name) / "inspected.db"
            db_copy.write_bytes(zf.read("bili_note.db"))
            conn = sqlite3.connect(str(db_copy))
            key_in_zip = conn.execute("SELECT api_key FROM providers WHERE id='p1'").fetchone()[0]
            conn.close()
            self.assertEqual(key_in_zip, "")

        # 原库 api_key 完好无损
        conn_orig = sqlite3.connect(str(self.db_path))
        self.assertEqual(conn_orig.execute("SELECT api_key FROM providers WHERE id='p1'").fetchone()[0], "sk-secret-key-demo")
        conn_orig.close()

        # 2. 修改笔记后恢复：恢复成功、强制生成预备份、且原本地 api_key 自动保留
        (self.notes_dir / "Demo__n1" / "_meta" / "manifest.json").write_text('{"task":{"id":"modified"}}', encoding="utf-8")
        restore_resp = self.client.post(
            "/api/system/restore",
            files={"file": ("backup.zip", zip_bytes, "application/zip")},
        )
        self.assertEqual(restore_resp.status_code, 200)
        rdata = restore_resp.json()["data"]
        self.assertTrue(Path(rdata["pre_backup_path"]).is_file())
        self.assertEqual(
            json.loads((self.notes_dir / "Demo__n1" / "_meta" / "manifest.json").read_text(encoding="utf-8"))["task"]["id"],
            "n1",
        )
        conn_after = sqlite3.connect(str(self.db_path))
        self.assertEqual(conn_after.execute("SELECT api_key FROM providers WHERE id='p1'").fetchone()[0], "sk-secret-key-demo")
        conn_after.close()

        # 3. 路径穿越恶意 zip 必须被拒绝
        bad_buf = io.BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("backup_manifest.json", '{"schema_version":1}')
            zf.writestr("../evil.txt", "boom")
        bad_resp = self.client.post(
            "/api/system/restore",
            files={"file": ("bad.zip", bad_buf.getvalue(), "application/zip")},
        )
        self.assertEqual(bad_resp.json()["code"], 400)

    def test_semver_and_check_update(self):
        self.assertTrue(system_maintenance.is_newer_version("0.4.1", "0.4.0"))
        self.assertTrue(system_maintenance.is_newer_version("0.4.0", "0.4.0-preview.1"))
        self.assertFalse(system_maintenance.is_newer_version("0.4.0", "0.4.0"))
        self.assertFalse(system_maintenance.is_newer_version("0.3.9", "0.4.0"))

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "tag_name": "v0.5.0",
            "html_url": "https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.5.0",
            "body": "新增多源学习能力与桌面效率升级",
            "published_at": "2026-11-23T00:00:00Z",
        }
        mock_client = MagicMock()
        mock_client.__enter__.return_value.get.return_value = mock_resp

        with patch("httpx.Client", return_value=mock_client):
            res = self.client.get("/api/system/check-update?current_version=0.4.0").json()["data"]
        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "0.5.0")

    def test_sqlite_engine_enables_wal_and_busy_timeout(self):
        from sqlalchemy import create_engine, text
        from app.db.engine import SQLITE_BUSY_TIMEOUT_MS, configure_sqlite_engine

        wal_db = Path(self.tmp.name) / "wal_check.db"
        test_engine = create_engine(f"sqlite:///{wal_db.as_posix()}", connect_args={"check_same_thread": False})
        configure_sqlite_engine(test_engine)
        try:
            with test_engine.connect() as conn:
                journal_mode = str(conn.execute(text("PRAGMA journal_mode;")).scalar() or "").lower()
                busy_timeout = int(conn.execute(text("PRAGMA busy_timeout;")).scalar() or 0)
            self.assertEqual(journal_mode, "wal")
            self.assertGreaterEqual(busy_timeout, SQLITE_BUSY_TIMEOUT_MS)
        finally:
            test_engine.dispose()

    def test_restore_rejects_active_jobs_and_disposes_engine_pool(self):
        zip_bytes = self.client.get("/api/system/backup?include_secrets=false").content

        fake_manager = MagicMock()
        fake_manager.list_jobs.return_value = MagicMock(active_count=1)
        with patch("app.jobs.manager._manager_instance", fake_manager):
            blocked = self.client.post(
                "/api/system/restore",
                files={"file": ("backup.zip", zip_bytes, "application/zip")},
            )
        self.assertEqual(blocked.json()["code"], 400)
        self.assertIn("后台任务", blocked.json()["msg"])

        fake_engine = MagicMock()
        with patch("app.jobs.manager._manager_instance", None), patch("app.db.engine.get_engine", return_value=fake_engine):
            ok = self.client.post(
                "/api/system/restore",
                files={"file": ("backup.zip", zip_bytes, "application/zip")},
            )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["code"], 0)
        fake_engine.dispose.assert_called_once()

    def test_backup_restore_roundtrip_preserves_notes_history_archive_and_sqlite_integrity(self):
        # 经由真实 note_storage.save_task 写入含多版本（v2 当前 + v1 历史）与归档笔记的 records-v2 数据
        note_storage.save_task({
            "id": "note-active",
            "status": "SUCCESS",
            "markdown": [
                {"ver_id": "v2", "content": "# 最新版本\n当前正文内容"},
                {"ver_id": "v1", "content": "# 历史版本\n历史正文内容"},
            ],
            "audioMeta": {"title": "Python 指南", "platform": "bilibili"},
            "archived_at": None,
        })
        note_storage.save_task({
            "id": "note-archived",
            "status": "SUCCESS",
            "markdown": [{"ver_id": "v1", "content": "# 归档笔记\n归档内容保留"}],
            "audioMeta": {"title": "旧教程归档", "platform": "youtube"},
        })
        note_storage.set_archived("note-archived", True, archived_at="2026-12-01T00:00:00Z")

        zip_bytes = self.client.get("/api/system/backup?include_secrets=false").content

        # 破坏当前笔记目录并篡改 SQLite 非敏感业务字段，验证恢复真实还原磁盘笔记与 SQLite 数据
        active_dir = next(self.notes_dir.glob("*__note-active"))
        archived_dir = next(self.notes_dir.glob("*__note-archived"))
        (active_dir / "versions" / "v2.md").write_text("已被覆盖", encoding="utf-8")
        (archived_dir / "_meta" / "manifest.json").write_text('{"task":{"id":"broken"}}', encoding="utf-8")
        mut_conn = sqlite3.connect(str(self.db_path))
        try:
            mut_conn.execute("UPDATE providers SET name = 'MutatedAfterBackup' WHERE id = 'p1'")
            mut_conn.commit()
        finally:
            mut_conn.close()

        restored = self.client.post(
            "/api/system/restore",
            files={"file": ("backup.zip", zip_bytes, "application/zip")},
        )
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json()["code"], 0)

        # 验证主笔记、历史版本、归档笔记及磁盘版本文件均可完整读取
        loaded_active = note_storage.get_task("note-active")
        self.assertEqual(loaded_active["id"], "note-active")
        self.assertEqual([v["ver_id"] for v in loaded_active["markdown"]], ["v2", "v1"])
        self.assertIn("当前正文内容", loaded_active["markdown"][0]["content"])
        self.assertIn("历史正文内容", loaded_active["markdown"][1]["content"])
        self.assertIn("当前正文内容", (active_dir / "versions" / "v2.md").read_text(encoding="utf-8"))
        self.assertIn("历史正文内容", (active_dir / "versions" / "v1.md").read_text(encoding="utf-8"))

        loaded_archived = note_storage.get_task("note-archived")
        self.assertEqual(loaded_archived["archived_at"], "2026-12-01T00:00:00Z")
        self.assertIn("归档内容保留", loaded_archived["markdown"][0]["content"])

        # 验证 SQLite PRAGMA integrity_check == ok 且备份前业务字段真实回归
        conn = sqlite3.connect(str(self.db_path))
        try:
            integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            restored_provider_name = conn.execute("SELECT name FROM providers WHERE id = 'p1'").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(integrity, "ok")
        self.assertEqual(restored_provider_name, "DeepSeek")

    def _restore(self, data):
        return self.client.post("/api/system/restore", files={"file": ("backup.zip", data, "application/zip")}).json()

    def _note(self, task_id, title, status, markdown=""):
        note_storage.save_task({"id": task_id, "status": status, "markdown": markdown,
                                "audioMeta": {"title": title, "platform": "bilibili"}})
        note_storage.write_status(task_id, status)

    def test_backup_taken_while_generating_does_not_split_or_roll_back_the_note(self):
        for task_id in ("finished-later", "failed-later"):
            self._note(task_id, "正在解析视频标题", "SUMMARIZING")
        zip_bytes = self.client.get("/api/system/backup").content
        self._note("finished-later", "课程一", "SUCCESS", [{"ver_id": "v1", "content": "已生成的正文"}])
        self._note("failed-later", "课程二", "FAILED")
        self.assertTrue((self.notes_dir / "课程一__finished-later").is_dir())

        self.assertEqual(self._restore(zip_bytes)["code"], 0)

        self.assertEqual([p.name for p in self.notes_dir.glob("*__finished-later")], ["课程一__finished-later"])
        self.assertEqual(note_storage.get_task("finished-later")["markdown"][0]["content"], "已生成的正文")
        self.assertEqual([p.name for p in self.notes_dir.glob("*__failed-later")], ["课程二__failed-later"])
        self.assertEqual(note_storage.get_task("failed-later")["status"], "FAILED")

    def test_note_restored_after_permanent_deletion_can_be_generated_again(self):
        self._note("gone", "课程", "SUCCESS", [{"ver_id": "v1", "content": "正文"}])
        zip_bytes = self.client.get("/api/system/backup").content
        note_storage.set_archived("gone", True)
        with patch("app.services.vector_store.VectorStoreManager"), patch("app.db.video_task_dao.delete_task_by_id"):
            note_storage.delete_task("gone")
        with self.assertRaises(ValueError):
            self._note("gone", "课程", "PENDING")

        self.assertEqual(self._restore(zip_bytes)["code"], 0)

        self.assertFalse((self.notes_dir / "_tombstones" / "gone.json").exists())
        note_storage.create_draft("gone", {"platform": "bilibili"})
        self.assertEqual(note_storage.get_task("gone")["markdown"][0]["content"], "正文")

    def test_unusable_backup_content_leaves_current_data_untouched(self):
        self._note("one", "课程", "SUCCESS", [{"ver_id": "v1", "content": "备份中的正文"}])
        packed = self.client.get("/api/system/backup").content
        with zipfile.ZipFile(io.BytesIO(packed)) as zf:
            files = {name: zf.read(name) for name in zf.namelist()}
        note_storage.save_task({"id": "one", "markdown": [{"ver_id": "v2", "content": "当前正文"}]})
        before = {p: p.read_bytes() for p in self.notes_dir.rglob("*") if p.is_file()}
        db_before = self.db_path.read_bytes()

        for damaged in (files["bili_note.db"][:100] + b"\0" * 4000, b"not a database", b""):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as zf:
                for name, content in {**files, "bili_note.db": damaged}.items():
                    zf.writestr(name, content)
            result = self._restore(out.getvalue())
            self.assertEqual(result["code"], 400, result)
            self.assertIn("数据库已损坏", result["msg"])
        flipped = bytearray(packed)
        with zipfile.ZipFile(io.BytesIO(packed)) as zf:
            info = max(zf.infolist(), key=lambda item: item.compress_size)
        flipped[info.header_offset + 60 + len(info.filename.encode())] ^= 0xFF
        self.assertEqual(self._restore(bytes(flipped))["code"], 400)

        self.assertEqual(before, {p: p.read_bytes() for p in self.notes_dir.rglob("*") if p.is_file()})
        self.assertEqual(db_before, self.db_path.read_bytes())
        self.assertEqual(list(self.backups_dir.iterdir()), [])

    def test_restore_reads_large_backups_from_disk_and_checks_free_space(self):
        from app.services import system_maintenance

        big = self.shots_dir / "big.bin"
        big.write_bytes(os.urandom(3 * 1024 * 1024))
        path = system_maintenance.create_library_backup_zip()
        self.addCleanup(path.unlink)

        class Counted(io.FileIO):
            largest = 0

            def read(self, size=-1):
                data = super().read(size)
                Counted.largest = max(Counted.largest, len(data))
                return data

        with Counted(path) as stream:
            system_maintenance.restore_library_backup_zip(stream)
        self.assertLess(Counted.largest, 2 * 1024 * 1024)

        with path.open("rb") as stream, patch.object(system_maintenance.shutil, "disk_usage", return_value=MagicMock(free=1024)):
            with self.assertRaisesRegex(ValueError, "磁盘空间不足"):
                system_maintenance.restore_library_backup_zip(stream)


class LibraryBackupPackagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out = root / "exports"
        self.out.mkdir()
        self.config = root / "config"
        self.config.mkdir()
        self.db = root / "source.db"
        with contextlib.closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TABLE providers(api_key TEXT)")
            conn.execute("INSERT INTO providers VALUES (?)", ("sample-value",))
        for name, path in {
            "_db_file": self.db, "_config_dir": self.config,
            "_data_dir": root / "data", "_note_results_dir": root / "notes",
            "_screenshots_dir": root / "images",
        }.items():
            p = patch.object(system_maintenance, name, return_value=path)
            p.start()
            self.addCleanup(p.stop)

    def test_snapshot_failure_does_not_publish_an_archive(self):
        real_connect = sqlite3.connect

        for phase in ("PRAGMA", "UPDATE", "commit", "VACUUM"):
            with self.subTest(phase=phase):
                class Interrupted(sqlite3.Connection):
                    def execute(self, sql, *args, **kwargs):
                        if sql.split()[0] == phase:
                            raise sqlite3.OperationalError(phase)
                        return super().execute(sql, *args, **kwargs)

                    def commit(self):
                        if phase == "commit":
                            raise sqlite3.OperationalError(phase)
                        return super().commit()

                def connect(database, *args, **kwargs):
                    if Path(database) != self.db:
                        kwargs["factory"] = Interrupted
                    return real_connect(database, *args, **kwargs)

                target = self.out / (phase + ".zip")
                snapshot = self.out / (phase + ".db")
                with patch.object(sqlite3, "connect", connect):
                    with self.assertRaisesRegex(sqlite3.Error, phase):
                        system_maintenance.create_library_backup_zip(dest_path=target)
                    self.assertFalse(target.exists())
                    with self.assertRaisesRegex(sqlite3.Error, phase):
                        system_maintenance._snapshot_sqlite(self.db, snapshot, strip_secrets=True)
                    self.assertFalse(snapshot.exists())
                self.assertEqual(list(self.out.iterdir()), [])

    def test_unfinished_archive_does_not_replace_previous_export(self):
        target = self.out / "saved.zip"
        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr("earlier.txt", b"previous")
        before = target.read_bytes()
        original = zipfile.ZipFile.writestr

        def interrupt(zf, name, *args, **kwargs):
            if name == "backup_manifest.json":
                raise OSError("manifest")
            return original(zf, name, *args, **kwargs)

        with patch.object(zipfile.ZipFile, "writestr", interrupt), patch.object(tempfile, "tempdir", str(self.out)):
            for destination in (target, None):
                with self.subTest(destination=destination):
                    target.write_bytes(before)
                    with self.assertRaisesRegex(OSError, "manifest"):
                        system_maintenance.create_library_backup_zip(dest_path=destination)
                    self.assertEqual(target.read_bytes(), before)
                    self.assertEqual(list(self.out.iterdir()), [target])

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_temporary_archive_is_private(self):
        previous = os.umask(0o022)
        self.addCleanup(os.umask, previous)
        with patch.object(tempfile, "tempdir", str(self.out)):
            result = system_maintenance.create_library_backup_zip()
        self.assertEqual(result.stat().st_mode & 0o777, 0o600)

    def test_proxy_entry_uses_the_single_validated_read(self):
        import builtins

        proxy = self.config / "proxy.json"
        ordinary = b'{ "url": "http://localhost:7890" }\n'
        changed = b'{"url":"http://user:dummy@localhost:7890"}'
        proxy.write_bytes(ordinary)
        loads = json.loads
        reads = []

        def track(original):
            def open_file(file, mode="r", *args, **kwargs):
                if isinstance(file, (str, os.PathLike)) and Path(file) == proxy and "r" in mode:
                    reads.append(mode)
                return original(file, mode, *args, **kwargs)
            return open_file

        def read_config(value, *args, **kwargs):
            result = loads(value, *args, **kwargs)
            if result == {"url": "http://localhost:7890"}:
                proxy.write_bytes(changed)
            return result

        with patch.object(json, "loads", read_config), patch.object(io, "open", track(io.open)), \
                patch.object(builtins, "open", track(builtins.open)):
            result = system_maintenance.create_library_backup_zip(dest_path=self.out / "current.zip")
        self.assertEqual(proxy.read_bytes(), changed)
        with zipfile.ZipFile(result) as zf:
            self.assertEqual(zf.read("config/proxy.json"), ordinary)
        self.assertEqual(len(reads), 1)

    def test_invalid_proxy_entry_is_omitted(self):
        proxy = self.config / "proxy.json"
        target = self.out / "filtered.zip"
        for value in (b"{", b"null", b"[]", b'{"url":"a@b"}', b'{"url":"a@b","url":"b"}'):
            with self.subTest(value=value):
                proxy.write_bytes(value)
                system_maintenance.create_library_backup_zip(dest_path=target)
                with zipfile.ZipFile(target) as zf:
                    self.assertNotIn("config/proxy.json", zf.namelist())
                    self.assertIn("backup_manifest.json", zf.namelist())

    def test_docker_context_excludes_local_runtime_directories(self):
        root = Path(__file__).resolve().parents[2]
        rules = set((root / ".dockerignore").read_text(encoding="utf-8").splitlines())
        expected = {"config/", ".BiliNote-dev/", ".tmp/", "vector_db/",
                    "BillNote_frontend/.preview-settings-build/", "BillNote_frontend/.edition-check/"}
        self.assertFalse(expected - rules, expected - rules)


if __name__ == "__main__":
    unittest.main()
