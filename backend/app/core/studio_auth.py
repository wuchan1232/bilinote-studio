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


COMPANION_TOKEN_HEADER = "X-Companion-Token"
COMPANION_TOKEN_HEADER_BYTES = b"x-companion-token"
COMPANION_TOKEN_QUERY = "companion_token"
_COMPANION_ROUTES = frozenset({
    ("GET", "/api/companion/ping"), ("GET", "/api/notes"),
    ("GET", "/api/library/search"), ("GET", "/api/learning/flashcards/deck"),
    ("POST", "/api/learning/flashcards/rate"), ("POST", "/api/learning/review-bank/practice"),
    ("POST", "/api/learning/review-bank/pit-status"),
})


def _companion_media(method, path):
    return method in ("GET", "HEAD") and bool(re.fullmatch(
        r"(?:/api/notes/[A-Za-z0-9._-]+/assets/|/static/screenshots/).+", path))


def is_companion_allowed_route(method: str, path: str) -> bool:
    if any(piece in (".", "..") for piece in path.split("/")) or "\\" in path:
        return False
    if (method, path) in _COMPANION_ROUTES:
        return True
    if method == "GET" and re.fullmatch(r"/api/notes/[A-Za-z0-9._-]+", path):
        return path != "/api/notes/lookup-by-url"
    return _companion_media(method, path)


def _companion_query(scope):
    return parse_qs(scope.get("query_string", b"").decode("latin-1"),
                    keep_blank_values=True).get(COMPANION_TOKEN_QUERY)


def has_companion_access(scope):
    from app.services.mobile_companion import verify_companion_token
    method, path = scope["method"], scope["path"]
    if not is_companion_allowed_route(method, path):
        return False
    query = _companion_query(scope)
    if query is not None:
        if (not _companion_media(method, path) or len(query) != 1
                or any(k.lower() == COMPANION_TOKEN_HEADER_BYTES for k, _ in scope["headers"])):
            return False
        return verify_companion_token(query[0])
    return verify_companion_token(_one(scope, COMPANION_TOKEN_HEADER_BYTES))


EXTENSION_TOKEN_HEADER = "X-Extension-Token"
EXTENSION_TOKEN_HEADER_BYTES = b"x-extension-token"
_EXTENSION_ROUTES = frozenset({
    ("GET", "/api/sys_health"), ("GET", "/api/extension/status"),
    ("GET", "/api/notes/lookup-by-url"), ("POST", "/api/generate_note"),
    ("POST", "/api/ingestion/resolve-collection"), ("GET", "/api/jobs"),
})


def is_extension_allowed_route(method, path):
    return (method, path) in _EXTENSION_ROUTES


def _one(scope, name):
    values = [v.decode("latin-1") for k, v in scope.get("headers", ()) if k.lower() == name]
    return values[0] if len(values) == 1 else ""


def has_studio_header(scope):
    expected = get_expected_studio_token()
    token = _one(scope, STUDIO_TOKEN_HEADER_BYTES).strip()
    return bool(expected and token and hmac.compare_digest(token.encode(), expected.encode()))


def _paired(scope):
    from app.services.extension_pairing import verify_extension_token
    origin = _one(scope, b"origin")
    return bool(origin and verify_extension_token(_one(scope, EXTENSION_TOKEN_HEADER_BYTES), origin))


def has_extension_access(scope):
    return is_extension_allowed_route(scope["method"], scope["path"]) and _paired(scope)


def _denied(msg):
    return JSONResponse({"code": 403, "msg": msg, "data": None}, status_code=403)


class StudioCORSMiddleware:
    """Use Starlette's streaming CORS implementation, selecting policy per request."""

    def __init__(self, app: ASGIApp, allow_origin_regex: str | None = None):
        from starlette.middleware.cors import CORSMiddleware
        self.app = app
        self.base = CORSMiddleware(
            app, allow_origin_regex=allow_origin_regex or resolve_cors_origin_regex(),
            allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
        )
        async def require_credentials(scope, receive, send):
            if not has_studio_header(scope) and not any(
                key.lower() == EXTENSION_TOKEN_HEADER_BYTES for key, _ in scope["headers"]
            ):
                return await _denied("需要扩展令牌")(scope, receive, send)
            return await app(scope, receive, send)

        self.extension = CORSMiddleware(
            require_credentials, allow_origin_regex=r"chrome-extension://[a-p]{32}",
            allow_credentials=True, allow_methods=["GET", "POST"],
            allow_headers=[STUDIO_TOKEN_HEADER, EXTENSION_TOKEN_HEADER, "Content-Type"],
            max_age=0,
        )

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        origins = [v for k, v in scope["headers"] if k.lower() == b"origin"]
        if len(origins) > 1:
            return await _denied("来源无效")(scope, receive, send)
        origin = _one(scope, b"origin")
        if not origin.lower().startswith(("chrome-extension:", "moz-extension:")):
            return await self.base(scope, receive, send)
        from app.services.extension_pairing import is_allowed_extension_origin
        from starlette.responses import Response
        if not is_allowed_extension_origin(origin):
            if scope["method"] == "OPTIONS":
                return await Response(status_code=400, headers={"Vary": "Origin"})(scope, receive, send)
            return await _denied("未配对的扩展来源")(scope, receive, send)
        if scope["method"] == "OPTIONS":
            verb = _one(scope, b"access-control-request-method")
            if not is_extension_allowed_route(verb, scope["path"]):
                return await Response(status_code=400, headers={"Vary": "Origin"})(scope, receive, send)
        return await self.extension(scope, receive, send)


class StudioAuthMiddleware:
    """纯 ASGI 鉴权中间件：当设置 STUDIO_IPC_TOKEN 时校验桌面会话令牌，透传 SSE/Range 流零开销。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        expected = get_expected_studio_token()
        path = scope.get("path", "")
        has_ext = any(k.lower() == EXTENSION_TOKEN_HEADER_BYTES for k, _ in scope["headers"])
        if not has_studio_header(scope):
            if scope["method"] != "OPTIONS" and (
                path.startswith("/api/mcp/") or path.rstrip("/") in
                ("/api/companion/config", "/api/companion/rotate")
            ):
                return await _denied("需要桌面会话令牌")(scope, receive, send)
            if _companion_query(scope) is not None or any(
                k.lower() == COMPANION_TOKEN_HEADER_BYTES for k, _ in scope["headers"]
            ):
                if has_ext or not has_companion_access(scope):
                    return await _denied("无权访问该伴侣接口")(scope, receive, send)
                # Never forward mobile credentials to the unrestricted desktop routers.
                from app.services.mobile_companion_server import companion_gateway
                return await companion_gateway()(scope, receive, send)
        if has_ext and not has_studio_header(scope):
            if not _paired(scope):
                return await _denied("扩展令牌或来源无效")(scope, receive, send)
            if not is_extension_allowed_route(scope["method"], path):
                return await _denied("扩展令牌无权访问该接口")(scope, receive, send)
            return await self.app(scope, receive, send)
        if path.startswith("/api/extension/") and scope["method"] != "OPTIONS" and not has_studio_header(scope):
            return await _denied("需要有效令牌")(scope, receive, send)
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
