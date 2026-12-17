"""Offline unit tests for Native Messaging host framing, routing, and pairing bootstrap."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from app import native_host
from app.services import extension_pairing as pairing
from app.services import native_messaging


class _FakeResponse:
    def __init__(self, payload: dict, status: int = 200):
        self._raw = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class NativeMessagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data_dir = self.root / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.pairing_file = self.data_dir / "extension_pairing.json"
        env = patch.dict(
            os.environ,
            BILINOTE_STUDIO_DATA_ROOT=str(self.root),
            EXTENSION_PAIRING_FILE=str(self.pairing_file),
        )
        env.start()
        self.addCleanup(env.stop)

    def test_framing_roundtrip(self):
        buf = io.BytesIO()
        sample = {"op": "status", "note": "中文"}
        native_host.write_message(sample, stream=buf)
        buf.seek(0)
        raw_len = struct.unpack("<I", buf.read(4))[0]
        self.assertEqual(raw_len, len(buf.getvalue()) - 4)
        buf.seek(0)
        self.assertEqual(native_host.read_message(stream=buf), sample)
        self.assertIsNone(native_host.read_message(stream=io.BytesIO()))

    def test_bootstrap_respects_explicit_disable(self):
        cfg = pairing.ensure_native_pairing_ready()
        self.assertTrue(cfg["enabled"])
        self.assertIn(native_host.OFFICIAL_EXTENSION_ID, cfg["allowed_extension_ids"])
        # User manually turns off extension access; bootstrap must not re-enable it.
        pairing.update_pairing_config(enabled=False)
        again = pairing.ensure_native_pairing_ready()
        self.assertFalse(again["enabled"])

    def test_host_routing_and_security(self):
        # Offline when no live Studio runtime pointer exists
        res = native_host.handle_request({"op": "status"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "OFFLINE")

        # Reject non-allowlisted op even before transport
        bad = native_host.handle_request({"op": "delete_all"})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["code"], "BAD_OP")

        # Live runtime pointer without pairing file -> DISABLED
        native_messaging.write_native_runtime(38484)
        disabled = native_host.handle_request({"op": "status"})
        self.assertFalse(disabled["ok"])
        self.assertEqual(disabled["code"], "DISABLED")

        # Bootstrap pairing -> ready and routes cleanly
        cfg = pairing.ensure_native_pairing_ready()
        calls = []

        class FakeOpener:
            def open(self, req, timeout=15):
                calls.append((req.method, req.full_url, dict(req.header_items())))
                return _FakeResponse({"code": 200, "data": {"paired": True, "active_jobs_count": 0}})

        ok = native_host.handle_request({"op": "status"}, transport=FakeOpener())
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["data"]["paired"])
        self.assertEqual(len(calls), 1)
        method, url, headers = calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(url, "http://127.0.0.1:38484/api/extension/status")
        lowered = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(lowered["origin"], native_host.OFFICIAL_EXTENSION_ORIGIN)
        self.assertEqual(lowered["x-extension-token"], cfg["token"])

        native_messaging.clear_native_runtime()
        self.assertFalse((self.data_dir / "native_runtime.json").exists())

        # After Studio exits and runtime pointer is gone, bootstrap must return OFFLINE and never leak token
        offline_boot = native_host.handle_request({"op": "bootstrap"})
        self.assertFalse(offline_boot["ok"])
        self.assertEqual(offline_boot["code"], "OFFLINE")
        self.assertNotIn("token", offline_boot.get("data", {}))

    def test_bootstrap_rejects_dead_pid_and_revoked_official_id(self):
        self.assertTrue(native_host.should_run_native_host(["--native-host"]))
        self.assertTrue(native_host.should_run_native_host([f"{native_host.OFFICIAL_EXTENSION_ORIGIN}/"]))
        self.assertFalse(native_host.should_run_native_host([]))

        cfg = pairing.ensure_native_pairing_ready()
        # Dead PID runtime pointer must never leak token
        (self.data_dir / "native_runtime.json").write_text(
            json.dumps({"api_base": "http://127.0.0.1:38484", "pid": 99999999}),
            encoding="utf-8",
        )
        with patch.object(native_host, "_is_pid_alive", return_value=False):
            stale = native_host.handle_request({"op": "bootstrap"})
            self.assertFalse(stale["ok"])
            self.assertEqual(stale["code"], "OFFLINE")

        # Live PID + valid pairing -> bootstrap succeeds
        native_messaging.write_native_runtime(38484)
        boot = native_host.handle_request({"op": "bootstrap"})
        self.assertTrue(boot["ok"])
        self.assertEqual(boot["data"]["base"], "http://127.0.0.1:38484")
        self.assertEqual(boot["data"]["token"], cfg["token"])
        self.assertTrue(boot["data"]["enabled"])

        # Removing official extension ID from whitelist revokes bootstrap & proxy access
        other_id = "b" * 32
        pairing.update_pairing_config(enabled=True, allowed_extension_ids=[other_id])
        revoked_boot = native_host.handle_request({"op": "bootstrap"})
        self.assertFalse(revoked_boot["ok"])
        self.assertEqual(revoked_boot["code"], "UNAUTHORIZED")
        revoked_status = native_host.handle_request({"op": "status"})
        self.assertFalse(revoked_status["ok"])
        self.assertEqual(revoked_status["code"], "UNAUTHORIZED")

    def test_custom_pairing_filename_and_source_default_data_dir_alignment(self):
        custom_file = self.root / "custom_dir" / "my_pairing.json"
        with patch.dict(
            os.environ,
            {"EXTENSION_PAIRING_FILE": str(custom_file)},
            clear=False,
        ):
            cfg = pairing.ensure_native_pairing_ready()
            native_messaging.write_native_runtime(39123)
            boot = native_host.handle_request({"op": "bootstrap"})
            self.assertTrue(boot["ok"])
            self.assertEqual(boot["data"]["base"], "http://127.0.0.1:39123")
            self.assertEqual(boot["data"]["token"], cfg["token"])

        # Source-mode default data dir (without env vars) must match app.utils.path_helper.get_data_dir()
        from app.utils import path_helper
        clean_env = {
            k: v for k, v in os.environ.items()
            if k not in ("BILINOTE_DATA_ROOT", "BILINOTE_STUDIO_DATA_ROOT", "EXTENSION_PAIRING_FILE")
        }
        with patch.dict(os.environ, clean_env, clear=True):
            self.assertEqual(
                os.path.normcase(os.path.abspath(str(native_host.resolve_default_data_dir()))),
                os.path.normcase(os.path.abspath(path_helper.get_data_dir())),
            )

    def test_manifest_locks_official_extension_id(self):
        manifest = native_messaging.build_host_manifest(self.root / "BiliNoteBackend.exe")
        self.assertEqual(manifest["name"], "com.bilinote.studio")
        self.assertEqual(manifest["type"], "stdio")
        self.assertEqual(
            manifest["allowed_origins"],
            [f"chrome-extension://{native_host.OFFICIAL_EXTENSION_ID}/"],
        )

    def test_win_paths_ascii_safe_helper_roundtrip(self):
        from app.utils.win_paths import to_ascii_safe_path

        chinese_dir = self.root / "测试 目录" / "vector_db"
        chinese_dir.mkdir(parents=True, exist_ok=True)
        safe = to_ascii_safe_path(chinese_dir)
        self.assertTrue(Path(safe).exists())
        probe = Path(safe) / "probe.txt"
        probe.write_text("ok", encoding="utf-8")
        self.assertEqual((chinese_dir / "probe.txt").read_text(encoding="utf-8"), "ok")


if __name__ == "__main__":
    unittest.main()
