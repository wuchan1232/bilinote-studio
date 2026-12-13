import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import requests

from app.services import ffmpeg_installer
from app.services.ffmpeg_installer import FfmpegInstaller, FfmpegInstallError, choose_asset


def make_zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    return buffer.getvalue()


GOOD_ZIP = make_zip({
    "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffmpeg.exe": b"FFMPEG",
    "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffprobe.exe": b"FFPROBE",
    "ffmpeg-n9.1-latest-win64-gpl-9.1/bin/ffplay.exe": b"FFPLAY",
    "ffmpeg-n9.1-latest-win64-gpl-9.1/LICENSE.txt": b"GPL",
})


def checksums(asset_name, data, extra=""):
    return (
        f"{'a' * 64}  ffmpeg-master-latest-win64-gpl.zip\n"
        f"{'b' * 64}  ffmpeg-n9.1-latest-win64-gpl-shared-9.1.zip\n"
        f"{'c' * 64}  ffmpeg-n8.1-latest-win64-gpl-8.1.zip\n"
        f"{hashlib.sha256(data).hexdigest()}  {asset_name}\n"
        f"{extra}"
    )


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None):
        self.body = body
        self.status_code = status
        self.headers = headers or {}

    @property
    def text(self):
        return self.body.decode("utf-8")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def iter_content(self, size):
        for start in range(0, len(self.body), max(1, size)):
            yield self.body[start:start + size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.requested = []

    def get(self, url, stream=False, timeout=None):
        self.requested.append(url)
        route = self.routes.get(url)
        if route is None:
            return FakeResponse(b"", 404)
        if isinstance(route, Exception):
            raise route
        return route

    def close(self):
        pass


BASE = ffmpeg_installer.DEFAULT_DOWNLOAD_BASE
ASSET = "ffmpeg-n9.1-latest-win64-gpl-9.1.zip"


class ChooseAssetTests(unittest.TestCase):
    def test_picks_newest_static_release(self):
        text = checksums(ASSET, GOOD_ZIP)
        name, digest = choose_asset(text)
        self.assertEqual(name, ASSET)
        self.assertEqual(digest, hashlib.sha256(GOOD_ZIP).hexdigest())

    def test_falls_back_to_master_and_respects_arch(self):
        text = f"{'a' * 64}  ffmpeg-master-latest-win64-gpl.zip\n{'d' * 64}  ffmpeg-n9.1-latest-winarm64-gpl-9.1.zip\n"
        self.assertEqual(choose_asset(text)[0], "ffmpeg-master-latest-win64-gpl.zip")
        self.assertEqual(choose_asset(text, "winarm64")[0], "ffmpeg-n9.1-latest-winarm64-gpl-9.1.zip")

    def test_ignores_lgpl_shared_and_garbage(self):
        text = f"{'e' * 64}  ffmpeg-n9.1-latest-win64-lgpl-9.1.zip\nnot a line\nzz  ffmpeg-master-latest-win64-gpl.zip\n"
        with self.assertRaises(FfmpegInstallError):
            choose_asset(text)

    def test_numeric_version_ordering(self):
        text = f"{'1' * 64}  ffmpeg-n10.0-latest-win64-gpl-10.0.zip\n{'2' * 64}  ffmpeg-n9.1-latest-win64-gpl-9.1.zip\n"
        self.assertEqual(choose_asset(text)[0], "ffmpeg-n10.0-latest-win64-gpl-10.0.zip")


class InstallerRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "bin"
        self.env = patch.dict(os.environ, {"FFMPEG_BIN_PATH": str(self.target), "FFMPEG_DOWNLOAD_BASE": ""})
        self.env.start()
        self.windows = patch.object(ffmpeg_installer, "platform_key", return_value="windows")
        self.windows.start()
        self.arch = patch.object(ffmpeg_installer, "_arch_token", return_value="win64")
        self.arch.start()

    def tearDown(self):
        self.arch.stop()
        self.windows.stop()
        self.env.stop()
        self.tmp.cleanup()

    def installer(self, routes, checker=lambda: True):
        session = FakeSession(routes)
        return FfmpegInstaller(session_factory=lambda: session, checker=checker), session

    def good_routes(self, data=GOOD_ZIP, digest_data=None):
        return {
            f"{BASE}/checksums.sha256": FakeResponse(checksums(ASSET, digest_data or data).encode()),
            f"{BASE}/{ASSET}": FakeResponse(data, headers={"Content-Length": str(len(data))}),
        }

    def test_installs_only_ffmpeg_and_ffprobe_and_activates(self):
        installer, session = self.installer(self.good_routes())
        installer.start()
        installer.wait(10)
        state = installer.state()
        self.assertEqual(state["status"], "done", state)
        self.assertEqual(state["downloaded"], len(GOOD_ZIP))
        self.assertEqual(state["total"], len(GOOD_ZIP))
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), ["ffmpeg.exe", "ffprobe.exe"])
        self.assertEqual((self.target / "ffmpeg.exe").read_bytes(), b"FFMPEG")
        self.assertTrue(os.environ["PATH"].startswith(str(self.target)))
        self.assertEqual(session.requested, [f"{BASE}/checksums.sha256", f"{BASE}/{ASSET}"])
        self.assertEqual(state["install_dir"], str(self.target))
        self.assertTrue(state["installable"])

    def test_checksum_mismatch_discards_file(self):
        installer, _ = self.installer(self.good_routes(digest_data=b"something else"))
        installer.start()
        installer.wait(10)
        state = installer.state()
        self.assertEqual(state["status"], "error")
        self.assertIn("校验不通过", state["message"])
        self.assertFalse(self.target.exists() and any(self.target.iterdir()))

    def test_archive_missing_ffprobe(self):
        bad = make_zip({"x/bin/ffmpeg.exe": b"F"})
        installer, _ = self.installer(self.good_routes(data=bad))
        installer.start()
        installer.wait(10)
        self.assertIn("ffprobe.exe", installer.state()["message"])

    def test_oversized_download_is_rejected(self):
        routes = self.good_routes()
        routes[f"{BASE}/{ASSET}"].headers["Content-Length"] = str(ffmpeg_installer.MAX_ARCHIVE_BYTES + 1)
        installer, _ = self.installer(routes)
        installer.start()
        installer.wait(10)
        self.assertIn("大小异常", installer.state()["message"])

    def test_network_error_is_friendly(self):
        installer, _ = self.installer({f"{BASE}/checksums.sha256": requests.ConnectionError("down")})
        installer.start()
        installer.wait(10)
        state = installer.state()
        self.assertEqual(state["status"], "error")
        self.assertIn("连不上 GitHub", state["message"])

    def test_binary_that_does_not_run_is_reported_and_preserves_existing(self):
        self.target.mkdir(parents=True, exist_ok=True)
        (self.target / "ffmpeg.exe").write_bytes(b"OLD_FFMPEG")
        (self.target / "ffprobe.exe").write_bytes(b"OLD_FFPROBE")
        installer, _ = self.installer(self.good_routes(), checker=lambda: False)
        installer.start()
        installer.wait(10)
        self.assertEqual(installer.state()["status"], "error")
        self.assertIn("无法运行", installer.state()["message"])
        self.assertEqual((self.target / "ffmpeg.exe").read_bytes(), b"OLD_FFMPEG")
        self.assertEqual((self.target / "ffprobe.exe").read_bytes(), b"OLD_FFPROBE")

    def test_non_https_base_and_bad_content_length_are_handled(self):
        with patch.dict(os.environ, {"FFMPEG_DOWNLOAD_BASE": "http://insecure.example/ffmpeg"}):
            installer, _ = self.installer(self.good_routes())
            installer.start()
            installer.wait(10)
        self.assertEqual(installer.state()["status"], "error")
        self.assertIn("HTTPS", installer.state()["message"])

        routes = self.good_routes()
        routes[f"{BASE}/{ASSET}"].headers["Content-Length"] = "not-a-number"
        installer, _ = self.installer(routes)
        installer.start()
        installer.wait(10)
        self.assertEqual(installer.state()["status"], "done")

    def test_custom_download_base(self):
        mirror = "https://mirror.example/ffmpeg"
        routes = {
            f"{mirror}/checksums.sha256": FakeResponse(checksums(ASSET, GOOD_ZIP).encode()),
            f"{mirror}/{ASSET}": FakeResponse(GOOD_ZIP),
        }
        with patch.dict(os.environ, {"FFMPEG_DOWNLOAD_BASE": mirror + "/"}):
            installer, session = self.installer(routes)
            installer.start()
            installer.wait(10)
        self.assertEqual(installer.state()["status"], "done")
        self.assertTrue(all(url.startswith(mirror) for url in session.requested))

    def test_second_start_while_running_does_not_spawn_another(self):
        installer, _ = self.installer(self.good_routes())

        class Alive:
            def is_alive(self):
                return True

        installer._thread = Alive()
        installer._state["status"] = "downloading"
        state = installer.start()
        self.assertEqual(state["status"], "downloading")
        self.assertIsInstance(installer._thread, Alive)


class PlatformTests(unittest.TestCase):
    def test_non_windows_cannot_start_and_gets_guide(self):
        with patch.object(ffmpeg_installer, "platform_key", return_value="linux"):
            installer = FfmpegInstaller(checker=lambda: False)
            with self.assertRaises(FfmpegInstallError):
                installer.start()
            state = installer.state()
        self.assertFalse(state["installable"])
        self.assertIn("apt install ffmpeg", state["guide"])

    def test_install_dir_defaults(self):
        with patch.dict(os.environ, {"FFMPEG_BIN_PATH": "", "BILINOTE_DATA_ROOT": "/data/root"}):
            self.assertEqual(ffmpeg_installer.install_dir(), Path("/data/root") / "bin")


class RouterTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.routers import system_maintenance

        app = FastAPI()
        app.include_router(system_maintenance.router, prefix="/api")
        self.client = TestClient(app)

    def test_state_and_install_endpoints(self):
        installer = FfmpegInstaller(checker=lambda: False)
        with patch.object(ffmpeg_installer, "_installer", installer), \
                patch.object(ffmpeg_installer, "platform_key", return_value="linux"), \
                patch("ffmpeg_helper.check_ffmpeg_exists", return_value=False):
            state = self.client.get("/api/system/ffmpeg").json()
            started = self.client.post("/api/system/ffmpeg/install").json()
        self.assertEqual(state["code"], 0)
        self.assertEqual(state["data"]["status"], "idle")
        self.assertFalse(state["data"]["available"])
        self.assertEqual(started["code"], 400)
        self.assertIn("只支持 Windows", started["msg"])


if __name__ == "__main__":
    unittest.main()
