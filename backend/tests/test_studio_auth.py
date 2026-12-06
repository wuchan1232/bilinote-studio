"""桌面受控模式会话令牌鉴权（StudioAuthMiddleware）与 CORS 收紧策略测试。"""

from __future__ import annotations

import os
import re
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

from app.core.studio_auth import (
    DESKTOP_CORS_ORIGIN_REGEX,
    DESKTOP_DEBUG_CORS_ORIGIN_REGEX,
    DEV_CORS_ORIGIN_REGEX,
    STUDIO_CORS_MODE_ENV,
    STUDIO_TOKEN_ENV,
    STUDIO_TOKEN_HEADER,
    StudioAuthMiddleware,
    resolve_cors_origin_regex,
)


def _build_test_app() -> FastAPI:
    app = FastAPI()

    @app.get("/api/sys_check")
    def sys_check():
        return {"code": 0, "msg": "ok", "data": None}

    @app.get("/api/sys_health")
    def sys_health():
        return {"code": 0, "msg": "ok", "data": {"backend": "ok"}}

    @app.get("/api/notes")
    def list_notes():
        return {"code": 0, "msg": "ok", "data": []}

    @app.post("/api/notes")
    def create_note():
        return {"code": 0, "msg": "ok", "data": {"id": "n1"}}

    @app.get("/api/system/backup")
    def backup():
        return {"code": 0, "msg": "ok", "data": "zip"}

    @app.get("/api/jobs/events")
    def job_events():
        return {"code": 0, "msg": "ok", "data": "sse"}

    @app.post("/api/jobs/events")
    def job_events_post():
        return {"code": 0, "msg": "ok", "data": "post"}

    @app.get("/api/image_proxy")
    def image_proxy():
        return {"code": 0, "msg": "ok", "data": "img"}

    @app.get("/api/media/{task_id}")
    def media_stream(task_id: str):
        return {"code": 0, "msg": "ok", "data": task_id}

    @app.get("/api/media/{task_id}/info")
    def media_info(task_id: str):
        return {"code": 0, "msg": "ok", "data": task_id}

    @app.get("/api/notes/{task_id}/media")
    def legacy_media_stream(task_id: str):
        return {"code": 0, "msg": "ok", "data": task_id}

    @app.get("/api/notes/{task_id}/assets/{relative:path}")
    def note_asset(task_id: str, relative: str):
        return {"code": 0, "msg": "ok", "data": f"{task_id}/{relative}"}

    @app.get("/static/screenshots/{name}")
    def static_shot(name: str):
        return {"code": 0, "msg": "ok", "data": name}

    @app.get("/uploads/{name}")
    def uploads_file(name: str):
        return {"code": 0, "msg": "ok", "data": name}

    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(StudioAuthMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=resolve_cors_origin_regex(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


class StudioAuthAndCorsTests(unittest.TestCase):
    def test_dev_mode_allows_requests_without_token_and_keeps_dev_cors(self):
        with patch.dict(
            os.environ,
            {STUDIO_TOKEN_ENV: "", "BILINOTE_INSTALLER": "0", STUDIO_CORS_MODE_ENV: ""},
            clear=False,
        ):
            self.assertEqual(resolve_cors_origin_regex(), DEV_CORS_ORIGIN_REGEX)
            client = TestClient(_build_test_app())
            resp = client.get("/api/notes", headers={"Origin": "http://localhost:3015"})
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("access-control-allow-origin"), "http://localhost:3015")

            ext_resp = client.get("/api/notes", headers={"Origin": "chrome-extension://abcdefghijklmnop"})
            self.assertEqual(ext_resp.status_code, 200)
            self.assertEqual(
                ext_resp.headers.get("access-control-allow-origin"),
                "chrome-extension://abcdefghijklmnop",
            )

    def test_desktop_mode_enforces_token_and_tightens_cors(self):
        token = "a" * 64
        with patch.dict(
            os.environ,
            {STUDIO_TOKEN_ENV: token, "BILINOTE_INSTALLER": "1", STUDIO_CORS_MODE_ENV: ""},
            clear=False,
        ):
            self.assertEqual(resolve_cors_origin_regex(), DESKTOP_CORS_ORIGIN_REGEX)
            client = TestClient(_build_test_app())

            # 1. 白名单探活接口无需令牌
            self.assertEqual(client.get("/api/sys_check").status_code, 200)
            self.assertEqual(client.get("/api/sys_health").status_code, 200)

            # 2. 受保护接口无令牌或错误令牌返回 403，且合法 Tauri 源保留 CORS 头
            missing = client.get("/api/notes", headers={"Origin": "https://tauri.localhost"})
            self.assertEqual(missing.status_code, 403)
            self.assertEqual(missing.json()["code"], 403)
            self.assertEqual(missing.headers.get("access-control-allow-origin"), "https://tauri.localhost")

            wrong = client.get("/api/notes", headers={STUDIO_TOKEN_HEADER: "b" * 64})
            self.assertEqual(wrong.status_code, 403)

            # 3. 正确 Header 令牌放行读写与备份接口
            ok_get = client.get("/api/notes", headers={STUDIO_TOKEN_HEADER: token})
            self.assertEqual(ok_get.status_code, 200)
            ok_post = client.post("/api/notes", headers={STUDIO_TOKEN_HEADER: token})
            self.assertEqual(ok_post.status_code, 200)
            ok_backup = client.get("/api/system/backup", headers={STUDIO_TOKEN_HEADER: token})
            self.assertEqual(ok_backup.status_code, 200)

            # 4. 仅只读流/媒体/静态资源端点允许 query 令牌
            for allowed_path in (
                f"/api/jobs/events?studio_token={token}",
                f"/api/image_proxy?url=https://example.com/a.jpg&studio_token={token}",
                f"/api/media/task-1?studio_token={token}",
                f"/api/notes/task-1/media?studio_token={token}",
                f"/api/notes/task-1/assets/images/frame.png?studio_token={token}",
                f"/static/screenshots/shot.png?studio_token={token}",
                f"/uploads/file.png?studio_token={token}",
            ):
                resp = client.get(allowed_path)
                self.assertEqual(resp.status_code, 200, msg=f"预期放行失败: {allowed_path}")

            # 5. 非白名单只读或写端点拒绝 query 令牌
            self.assertEqual(client.get(f"/api/notes?studio_token={token}").status_code, 403)
            self.assertEqual(client.get(f"/api/system/backup?studio_token={token}").status_code, 403)
            self.assertEqual(client.get(f"/api/media/task-1/info?studio_token={token}").status_code, 403)
            self.assertEqual(client.post(f"/api/jobs/events?studio_token={token}").status_code, 403)
            self.assertEqual(client.get("/static/screenshots/shot.png").status_code, 403)
            self.assertEqual(client.get("/uploads/file.png").status_code, 403)

            # 6. 桌面 CORS 仅放行 Tauri 源并支持 X-Studio-Token 预检，拒绝浏览器扩展与任意本地端口
            preflight_ok = client.options(
                "/api/notes",
                headers={
                    "Origin": "https://tauri.localhost",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type, x-studio-token",
                },
            )
            self.assertEqual(preflight_ok.status_code, 200)
            self.assertEqual(preflight_ok.headers.get("access-control-allow-origin"), "https://tauri.localhost")
            self.assertIn("x-studio-token", (preflight_ok.headers.get("access-control-allow-headers") or "").lower())

            for allowed_origin in ("tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"):
                r = client.get("/api/notes", headers={STUDIO_TOKEN_HEADER: token, "Origin": allowed_origin})
                self.assertEqual(r.headers.get("access-control-allow-origin"), allowed_origin)

            for blocked_origin in (
                "chrome-extension://abcdefghijklmnop",
                "moz-extension://1234-5678",
                "http://localhost:3000",
                "http://127.0.0.1:5173",
                "https://evil.example",
            ):
                r = client.get("/api/notes", headers={STUDIO_TOKEN_HEADER: token, "Origin": blocked_origin})
                self.assertIsNone(
                    r.headers.get("access-control-allow-origin"),
                    msg=f"桌面模式不应放行来源: {blocked_origin}",
                )

    def test_desktop_debug_cors_allows_localhost_but_still_blocks_extensions(self):
        with patch.dict(
            os.environ,
            {STUDIO_TOKEN_ENV: "c" * 64, STUDIO_CORS_MODE_ENV: "desktop-debug"},
            clear=False,
        ):
            regex = resolve_cors_origin_regex()
            self.assertEqual(regex, DESKTOP_DEBUG_CORS_ORIGIN_REGEX)
            self.assertIsNotNone(re.match(regex, "http://localhost:3015"))
            self.assertIsNotNone(re.match(regex, "https://tauri.localhost"))
            self.assertIsNone(re.match(regex, "chrome-extension://abcdefghijklmnop"))
            self.assertIsNone(re.match(regex, "moz-extension://abcd"))


if __name__ == "__main__":
    unittest.main()
