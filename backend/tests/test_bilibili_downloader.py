"""Bilibili downloader requests, checked against a stand-in for yt-dlp."""
import tempfile
import unittest
from unittest.mock import patch

from app.downloaders import bilibili_downloader as module

URL = "https://www.bilibili.com/video/BV1xx411c7mD"


class FakeYdl:
    calls = []
    info = {"id": "BV1xx411c7mD_p1", "title": "课程", "duration": 60, "thumbnail": "https://i0.hdslb.com/a.jpg"}

    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def extract_info(self, url, download=True):
        FakeYdl.calls.append((url, download, self.options))
        return dict(self.info)


class BilibiliDownloaderTests(unittest.TestCase):
    def setUp(self):
        FakeYdl.calls = []
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name
        change = patch.object(module.yt_dlp, "YoutubeDL", FakeYdl)
        change.start()
        self.addCleanup(change.stop)
        self.downloader = module.BilibiliDownloader()

    def test_metadata_only_request_downloads_no_audio(self):
        result = self.downloader.download(URL, output_dir=self.folder, skip_download=True)
        (_url, download, options), = FakeYdl.calls
        self.assertFalse(download)
        self.assertTrue(options["skip_download"])
        self.assertEqual((result.title, result.duration, result.video_id), ("课程", 60, "BV1xx411c7mD_p1"))
        self.assertIsNone(result.video_path)

        self.downloader.download(URL, output_dir=self.folder)
        self.assertTrue(FakeYdl.calls[-1][1])
        self.assertNotIn("skip_download", FakeYdl.calls[-1][2])

    def test_subtitle_fallback_requests_one_part_of_a_course(self):
        with patch.object(module.BilibiliSubtitleFetcher, "fetch_subtitles", return_value=None):
            self.assertIsNone(self.downloader.download_subtitles(URL, output_dir=self.folder))
        self.assertTrue(FakeYdl.calls[-1][2]["noplaylist"])


if __name__ == "__main__":
    unittest.main()
