import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import package_extension  # noqa: E402


class PackageExtensionTest(unittest.TestCase):
    def test_every_referenced_file_is_shipped(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = package_extension.package(folder)
            with mock.patch("sys.platform", "win32"):  # zipfile 会按系统写入不同的头部
                again = package_extension.package(Path(folder) / "again")
            self.assertEqual(archive.read_bytes(), again.read_bytes())
            with zipfile.ZipFile(archive) as bundle:
                names = set(bundle.namelist())
                manifest = json.loads(bundle.read("manifest.json"))
                background = bundle.read("background.js").decode("utf-8")
                popup = bundle.read("popup.html").decode("utf-8")
                scripts = {name: bundle.read(name).decode("utf-8") for name in names if name.endswith(".js")}
        needed = {manifest["action"]["default_popup"], manifest["background"]["service_worker"]}
        for injected in re.findall(r"files:\s*\[([^\]]*)\]", background):
            needed.update(re.findall(r"['\"]([^'\"]+)['\"]", injected))
        needed.update(re.findall(r"(?:src|href)=\"([^\":#]+)\"", popup))
        for text in scripts.values():
            needed.update(re.findall(r"from '\./([^']+)'", text))
        self.assertIn("content.js", needed)
        self.assertEqual(set(), needed - names)
        self.assertFalse([name for name in names if name.startswith("test/")])


if __name__ == "__main__":
    unittest.main()
