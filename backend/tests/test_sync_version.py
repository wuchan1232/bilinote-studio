"""tools/sync_version.py 隔离单元测试：校验一致通过、漂移检测与全量写入同步（不改动第三方版本）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "tools" / "sync_version.py"


def _load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_version", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write_fixture_repo(root: Path, *, fallback_ver: str = "0.6.0") -> None:
    files = {
        "tools/build_editions.py": 'VERSION = "0.6.0"\n',
        "BillNote_frontend/package.json": (
            '{\n'
            '  "name": "bilinote-studio",\n'
            '  "private": true,\n'
            '  "version": "0.6.0",\n'
            '  "dependencies": { "react": "^19.0.0" }\n'
            '}\n'
        ),
        "BillNote_frontend/package-lock.json": (
            '{\n'
            '  "name": "bilinote-studio",\n'
            '  "version": "0.6.0",\n'
            '  "lockfileVersion": 3,\n'
            '  "packages": {\n'
            '    "": {\n'
            '      "name": "bilinote-studio",\n'
            '      "version": "0.6.0"\n'
            '    },\n'
            '    "node_modules/foo": {\n'
            '      "version": "0.6.0"\n'
            '    }\n'
            '  }\n'
            '}\n'
        ),
        "BillNote_frontend/src-tauri/Cargo.toml": (
            '[package]\n'
            'name = "app"\n'
            'version = "0.6.0"\n'
            '\n'
            '[dependencies]\n'
            'serde = "1.0"\n'
            'other = { version = "0.6.0" }\n'
        ),
        "BillNote_frontend/src-tauri/Cargo.lock": (
            '[[package]]\n'
            'name = "window-vibrancy"\n'
            'version = "0.6.0"\n'
            '\n'
            '[[package]]\n'
            'name = "app"\n'
            'version = "0.6.0"\n'
            'dependencies = ["log"]\n'
        ),
        "BillNote_frontend/src-tauri/tauri.conf.json": (
            '{\n'
            '  "productName": "BiliNote Studio",\n'
            '  "version": "0.6.0"\n'
            '}\n'
        ),
        "BillNote_frontend/src/pages/SettingPage/about.tsx": (
            "const CURRENT_VERSION = String(import.meta.env.VITE_APP_VERSION || '0.6.0')\n"
        ),
        "backend/app/services/system_maintenance.py": (
            'APP_VERSION = os.getenv("APP_VERSION", "0.6.0")\n'
            f'curr = (current_version or APP_VERSION).strip() or "{fallback_ver}"\n'
        ),
    }
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class SyncVersionTests(unittest.TestCase):
    def test_check_passes_when_all_targets_match(self) -> None:
        mod = _load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_fixture_repo(root, fallback_ver="0.6.0")
            self.assertEqual(mod.main(["--root", str(root), "--check"]), 0)

    def test_check_fails_on_drift_and_write_repairs_only_app_versions(self) -> None:
        mod = _load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_fixture_repo(root, fallback_ver="0.5.0")

            # 只读校验必须检出漂移
            self.assertEqual(mod.main(["--root", str(root), "--check"]), 1)

            # 升级全仓到 0.7.0-preview.1
            self.assertEqual(
                mod.main(["--root", str(root), "--version", "0.7.0-preview.1", "--write"]),
                0,
            )
            self.assertEqual(mod.main(["--root", str(root), "--check"]), 0)

            # 第三方依赖版本号绝不被误改
            pkg_lock = (root / "BillNote_frontend/package-lock.json").read_text(encoding="utf-8")
            self.assertIn('"node_modules/foo": {\n      "version": "0.6.0"', pkg_lock)

            cargo_toml = (root / "BillNote_frontend/src-tauri/Cargo.toml").read_text(encoding="utf-8")
            self.assertIn('other = { version = "0.6.0" }', cargo_toml)

            cargo_lock = (root / "BillNote_frontend/src-tauri/Cargo.lock").read_text(encoding="utf-8")
            self.assertIn('name = "window-vibrancy"\nversion = "0.6.0"', cargo_lock)
            self.assertIn('name = "app"\nversion = "0.7.0-preview.1"', cargo_lock)

    def test_rejects_invalid_semver(self) -> None:
        mod = _load_sync_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_fixture_repo(root)
            self.assertEqual(mod.main(["--root", str(root), "--version", "v0.7", "--check"]), 2)


if __name__ == "__main__":
    unittest.main()
