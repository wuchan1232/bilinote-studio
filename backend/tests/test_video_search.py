"""Offline unit tests for backend/app/services/video_search.py (including 3A Bilibili 412 fallback)."""
from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if "app" not in sys.modules:
    app_pkg = types.ModuleType("app")
    app_pkg.__path__ = [str(BACKEND / "app")]
    sys.modules["app"] = app_pkg


class VideoSearchTests(unittest.TestCase):
    def test_search_videos_merges_youtube_and_bilibili_and_marks_existing(self):
        from app.services import video_search

        def fake_fetcher(platform: str, query: str, count: int, timeout_seconds: int):
            if platform == "youtube":
                return [
                    {
                        "id": "Qb9s3UiMSTA",
                        "title": "Asyncio in Python - Full Tutorial",
                        "uploader": "Tech With Tim",
                        "duration": 1499,
                        "upload_date": "20250412",
                        "url": "https://www.youtube.com/watch?v=Qb9s3UiMSTA&si=track",
                        "thumbnails": [{"url": "https://i.ytimg.com/vi/Qb9s3UiMSTA/hqdefault.jpg"}],
                        "description": "Learn Python asyncio in depth.",
                    }
                ]
            if platform == "bilibili":
                return [
                    {
                        "id": "BV1xx411c7mD",
                        "title": "<em>Python</em> 异步编程实战",
                        "uploader": "测试UP主",
                        "duration": "12:30",
                        "upload_date": "20250601",
                        "webpage_url": "https://www.bilibili.com/video/BV1xx411c7mD?spm_id_from=333",
                        "thumbnail": "//i0.hdslb.com/bfs/archive/demo.jpg",
                        "description": "从事件循环讲到协程调度",
                    }
                ]
            return []

        existing_tasks = [
            {
                "id": "task-existing-bili",
                "formData": {"video_url": "https://www.bilibili.com/video/BV1xx411c7mD"},
                "audioMeta": {"video_id": "BV1xx411c7mD"},
            }
        ]

        with patch("app.services.video_search._build_existing_index") as mock_idx:
            from app.domains.ingestion.collection import _build_existing_index

            mock_idx.return_value = _build_existing_index(existing_tasks)
            result = video_search.search_videos(
                "python asyncio",
                platforms=["bilibili", "youtube"],
                limit=6,
                fetcher=fake_fetcher,
            )

        self.assertEqual(result["query"], "python asyncio")
        self.assertEqual(len(result["candidates"]), 2)
        by_platform = {c["platform"]: c for c in result["candidates"]}

        bili = by_platform["bilibili"]
        self.assertEqual(bili["video_id"], "BV1xx411c7mD")
        self.assertEqual(bili["title"], "Python 异步编程实战")
        self.assertEqual(bili["duration_seconds"], 750)
        self.assertEqual(bili["thumbnail"], "https://i0.hdslb.com/bfs/archive/demo.jpg")
        self.assertTrue(bili["already_imported"])
        self.assertEqual(bili["existing_task_id"], "task-existing-bili")

        yt = by_platform["youtube"]
        self.assertEqual(yt["video_id"], "Qb9s3UiMSTA")
        self.assertEqual(yt["url"], "https://www.youtube.com/watch?v=Qb9s3UiMSTA")
        self.assertEqual(yt["thumbnail"], "https://i.ytimg.com/vi/Qb9s3UiMSTA/hqdefault.jpg")
        self.assertFalse(yt["already_imported"])
        self.assertIsNone(yt["existing_task_id"])
        self.assertEqual(result["platform_status"]["bilibili"]["status"], "ok")
        self.assertEqual(result["platform_status"]["youtube"]["status"], "ok")

    def test_bilibili_412_falls_back_to_external_web_search_when_available(self):
        from app.services import video_search

        def fake_fetcher(platform: str, query: str, count: int, timeout_seconds: int):
            if platform == "bilibili":
                raise RuntimeError("HTTP Error 412: Precondition Failed (code -412)")
            return [
                {
                    "id": "abcDEF12345",
                    "title": "YouTube Result",
                    "uploader": "Channel",
                    "duration": 300,
                    "url": "https://www.youtube.com/watch?v=abcDEF12345",
                }
            ]

        def fake_web_fallback(query: str):
            self.assertIn("site:bilibili.com", query)
            return [
                {
                    "url": "https://www.bilibili.com/video/BV1CPXpBYEui/?vd_source=abc",
                    "title": "B站外部搜索降级命中的好视频 - 哔哩哔哩",
                    "text": "完整讲解连接池与并发控制实战。",
                },
                {
                    "url": "https://www.bilibili.com/read/cv123456",
                    "title": "这是一篇专栏文章不是视频",
                    "text": "应被过滤掉",
                },
            ]

        with patch("app.services.video_search._build_existing_index", return_value=({}, {})):
            result = video_search.search_videos(
                "连接池调优",
                platforms=["bilibili", "youtube"],
                limit=6,
                fetcher=fake_fetcher,
                web_fallback=fake_web_fallback,
            )

        platforms = [c["platform"] for c in result["candidates"]]
        self.assertIn("bilibili", platforms)
        self.assertIn("youtube", platforms)
        bili = next(c for c in result["candidates"] if c["platform"] == "bilibili")
        self.assertEqual(bili["video_id"], "BV1CPXpBYEui")
        self.assertEqual(bili["url"], "https://www.bilibili.com/video/BV1CPXpBYEui")
        self.assertEqual(result["platform_status"]["bilibili"]["status"], "fallback")
        self.assertEqual(result["platform_status"]["bilibili"]["code"], "web_fallback")

    def test_bilibili_412_returns_cookie_guidance_without_external_search(self):
        from app.services import video_search

        def fake_fetcher(platform: str, query: str, count: int, timeout_seconds: int):
            if platform == "bilibili":
                raise RuntimeError("Unable to download JSON metadata: HTTP Error 412: Precondition Failed")
            return [
                {
                    "id": "ytVid123456",
                    "title": "Still Works On YouTube",
                    "uploader": "Author",
                    "duration": 420,
                    "url": "https://www.youtube.com/watch?v=ytVid123456",
                }
            ]

        with (
            patch("app.services.video_search._build_existing_index", return_value=({}, {})),
            patch("app.services.web_search.available", return_value=False),
        ):
            result = video_search.search_videos(
                "python 教程",
                platforms=["bilibili", "youtube"],
                limit=6,
                fetcher=fake_fetcher,
            )

        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["platform"], "youtube")
        bili_status = result["platform_status"]["bilibili"]
        self.assertEqual(bili_status["code"], "cookie_required")
        self.assertIn("设置 · 视频下载", bili_status["message"])
        self.assertTrue(any("设置 · 视频下载" in w for w in result["warnings"]))

    def test_search_videos_enforces_limit_and_sanitizes_urls(self):
        from app.services import video_search

        def fake_fetcher(platform: str, query: str, count: int, timeout_seconds: int):
            if platform == "youtube":
                return [
                    {"id": f"vid{i:08d}", "title": f"YT {i}", "url": f"https://www.youtube.com/watch?v=vid{i:08d}"}
                    for i in range(15)
                ] + [
                    {"id": "evil1", "title": "Evil Local", "url": "http://127.0.0.1:8483/admin"},
                    {"id": "evil2", "title": "Evil Domain", "url": "https://evil.example.com/watch?v=123"},
                ]
            return []

        with patch("app.services.video_search._build_existing_index", return_value=({}, {})):
            result = video_search.search_videos(
                "test",
                platforms=["youtube"],
                limit=99,
                fetcher=fake_fetcher,
            )

        self.assertEqual(len(result["candidates"]), 10)
        for cand in result["candidates"]:
            self.assertTrue(cand["url"].startswith("https://www.youtube.com/"))


if __name__ == "__main__":
    unittest.main()
