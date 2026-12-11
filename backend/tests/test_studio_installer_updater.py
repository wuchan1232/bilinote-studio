"""tools/build_studio_installer.py 自动更新配置的隔离测试：公钥读取、插件配置与 latest.json。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "tools" / "build_studio_installer.py"


def _load_installer_module():
    spec = importlib.util.spec_from_file_location("build_studio_installer_under_test", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


installer = _load_installer_module()


def _base_config():
    return {"version": "0.6.3", "bundle": {"active": True, "targets": ["nsis"]}}


class ReadUpdaterPubkeyTest(unittest.TestCase):
    def test_missing_path_disables_updater(self):
        self.assertIsNone(installer.read_updater_pubkey(None))

    def test_reads_single_line_key_and_strips_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "updater.key.pub"
            path.write_text("dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk=\n", encoding="utf-8")
            self.assertEqual(installer.read_updater_pubkey(path), "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk=")

    def test_rejects_empty_or_multiline_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty.pub"
            empty.write_text("  \n", encoding="utf-8")
            multiline = Path(tmp) / "multi.pub"
            multiline.write_text("untrusted comment: minisign public key\nRWQ...\n", encoding="utf-8")
            for path in (empty, multiline):
                with self.assertRaises(RuntimeError):
                    installer.read_updater_pubkey(path)


class ApplyUpdaterConfigTest(unittest.TestCase):
    def test_adds_signed_artifacts_and_plugin_config(self):
        config = installer.apply_updater_config(_base_config(), "PUBKEY")
        self.assertTrue(config["bundle"]["createUpdaterArtifacts"])
        updater = config["plugins"]["updater"]
        self.assertEqual(updater["pubkey"], "PUBKEY")
        self.assertEqual(updater["endpoints"], [installer.UPDATER_ENDPOINT])
        self.assertEqual(updater["windows"], {"installMode": "passive"})
        self.assertTrue(installer.UPDATER_ENDPOINT.startswith("https://"))

    def test_custom_endpoint_must_be_https(self):
        config = installer.apply_updater_config(_base_config(), "PUBKEY", "https://example.com/latest.json")
        self.assertEqual(config["plugins"]["updater"]["endpoints"], ["https://example.com/latest.json"])
        with self.assertRaises(RuntimeError):
            installer.apply_updater_config(_base_config(), "PUBKEY", "http://example.com/latest.json")


class UpdaterManifestTest(unittest.TestCase):
    def test_manifest_matches_static_json_format(self):
        url = installer.UPDATER_DOWNLOAD_BASE.format(version="0.6.3") + "/BiliNote-Studio-0.6.3-windows-x64-setup.exe"
        manifest = installer.updater_manifest("0.6.3", "SIGNATURE\n", url, "修复若干问题", "2026-12-11T08:00:00Z")
        self.assertEqual(manifest, {
            "version": "0.6.3",
            "notes": "修复若干问题",
            "pub_date": "2026-12-11T08:00:00Z",
            "platforms": {"windows-x86_64": {"signature": "SIGNATURE", "url": url}},
        })
        self.assertIn("/releases/download/v0.6.3/", url)
        json.dumps(manifest, ensure_ascii=False)

    def test_pub_date_is_optional_and_signature_required(self):
        manifest = installer.updater_manifest("0.6.3", "SIG", "https://example.com/a.exe")
        self.assertNotIn("pub_date", manifest)
        with self.assertRaises(RuntimeError):
            installer.updater_manifest("0.6.3", "  ", "https://example.com/a.exe")


if __name__ == "__main__":
    unittest.main()
