"""桌面受控模式下的会话令牌鉴权中间件与 CORS 策略。"""

from __future__ import annotations

import hmac
import os
import re
from urllib.parse import parse_qs

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

STUDIO_TOKEN_ENV = "STUDIO_IPC_TOKEN"
STUDIO_TOKEN_HEADER = "X-Studio-Token"
STUDIO_TOKEN_HEADER_BYTES = b"x-studio-token"
STUDIO_TOKEN_QUERY = "studio_token"
STUDIO_CORS_MODE_ENV = "BILINOTE_CORS_MODE"

# 开发 / 容器 / 浏览器扩展兼容模式
DEV_CORS_ORIGIN_REGEX = (
    r"^chrome-extension://[a-z]+$"
    r"|^moz-extension://.+$"
    r"|^http://(localhost|127\.0\.0\.1)(:\d+)?$"
    r"|^tauri://localhost$"
    r"|^https?://tauri\.localhost$"
)

# 桌面发布版严格模式：仅允许 Tauri WebView 源，阻断浏览器扩展与任意本地端口网页
DESKTOP_CORS_ORIGIN_REGEX = (
    r"^tauri://localhost$"
    r"|^https?://tauri\.localhost$"
)

# Tauri 调试模式（tauri dev）：允许本地开发页与 Tauri WebView，但仍阻断浏览器扩展
DESKTOP_DEBUG_CORS_ORIGIN_REGEX = (
    r"^tauri://localhost$"
    r"|^https?://tauri\.localhost$"
    r"|^http://(localhost|127\.0\.0\.1)(:\d+)?$"
)

_PUBLIC_PATHS = frozenset({"/api/sys_check", "/api/sys_health"})
_QUERY_TOKEN_EXACT_PATHS = frozenset({"/api/jobs/events", "/api/image_proxy"})
_MEDIA_STREAM_RE = re.compile(r"^/api/media/[^/]+$")
_LEGACY_MEDIA_STREAM_RE = re.compile(r"^/api/notes/[^/]+/media$")
_NOTE_ASSETS_RE = re.compile(r"^/api/notes/[^/]+/assets/.+$")


def get_expected_studio_token() -> str:
    return os.getenv(STUDIO_TOKEN_ENV, "").strip()


def resolve_cors_origin_regex() -> str:
    mode = os.getenv(STUDIO_CORS_MODE_ENV, "").strip().lower()
    if mode == "desktop":
        return DESKTOP_CORS_ORIGIN_REGEX
    if mode == "desktop-debug":
        return DESKTOP_DEBUG_CORS_ORIGIN_REGEX
    if mode == "dev":
        return DEV_CORS_ORIGIN_REGEX
    if os.getenv("BILINOTE_INSTALLER", "").strip() == "1" or bool(get_expected_studio_token()):
        return DESKTOP_CORS_ORIGIN_REGEX
    return DEV_CORS_ORIGIN_REGEX


def is_protected_path(path: str) -> bool:
    return (
        path == "/api"
        or path.startswith("/api/")
        or path.startswith("/static/")
        or path.startswith("/uploads/")
    )


def is_public_path(path: str) -> bool:
    return path in _PUBLIC_PATHS


def allows_query_token(method: str, path: str) -> bool:
    """仅对浏览器原生标签 / EventSource 无法附带自定义 Header 的只读端点开放 query 令牌。"""
    if method.upper() not in ("GET", "HEAD"):
        return False
    if path in _QUERY_TOKEN_EXACT_PATHS:
        return True
    if path.startswith("/static/") or path.startswith("/uploads/"):
        return True
    return bool(
        _MEDIA_STREAM_RE.match(path)
        or _LEGACY_MEDIA_STREAM_RE.match(path)
        or _NOTE_ASSETS_RE.match(path)
    )


def _extract_header_token(scope: Scope) -> str:
    for key, value in scope.get("headers", ()):
        if key.lower() == STUDIO_TOKEN_HEADER_BYTES:
            return value.decode("latin-1").strip()
    return ""


def _extract_query_token(scope: Scope) -> str:
    raw_query = scope.get("query_string", b"")
    if not raw_query:
        return ""
    try:
        parsed = parse_qs(raw_query.decode("latin-1"), keep_blank_values=False)
    except Exception:
        return ""
    values = parsed.get(STUDIO_TOKEN_QUERY)
    if not values:
        return ""
    return values[0].strip()


class StudioAuthMiddleware:
    """纯 ASGI 鉴权中间件：当设置 STUDIO_IPC_TOKEN 时校验桌面会话令牌，透传 SSE/Range 流零开销。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        expected = get_expected_studio_token()
        if not expected:
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        if not is_protected_path(path) or is_public_path(path):
            await self.app(scope, receive, send)
            return

        provided = _extract_header_token(scope)
        if not provided and allows_query_token(method, path):
            provided = _extract_query_token(scope)

        if not provided or not hmac.compare_digest(provided, expected):
            response = JSONResponse(
                status_code=403,
                content={
                    "code": 403,
                    "msg": "缺少或无效的桌面会话令牌",
                    "data": None,
                },
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
