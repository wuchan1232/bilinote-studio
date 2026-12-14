"""Isolated mobile surface: never mount the full desktop app or proxy to it."""
from __future__ import annotations

from functools import lru_cache
import inspect
import math
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import uvicorn

from app.core.studio_auth import has_companion_access
from app.services import mobile_companion as pairing
from app.utils.response import ResponseWrapper as R

_IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif"}
_FIELDS = frozenset("""
id task_id title status createdAt created_at updated_at archived_at audioMeta platform
duration video_id markdown structured ver_id content sections blocks type level spans text
emphasis time_ranges start end label timestamp timestamp_label core_takeaways annotations
kind short_hint full_detail quiz short_prompt full_question options correct_key explanation
key annotation_id note_id note_title section_id section_title snippet items total results
cards counts due_total pending_total mastered_total wrong_quiz pit qa image_occlusion
card_key source_kind version_id card_id front back selected_key image_url occlusions
x y w h is_due mastered fsrs scheduler fsrs_state stability difficulty lapses reps
interval_days ease review_count last_rating last_reviewed_at next_review_at rating_previews
1 2 3 4 rating remembered correct is_correct quiz_id ever_wrong tags rows cells
schema_version resource_base columns column_modes steps caption language code ordered checked
summary keywords value mode style model_name excerpt match_text match_kind char_offset locator
returned offset limit has_more next_offset scope folder_id folder_name query warnings warning_count
ok url total_count note_count
track_id tracks provider voice duration_seconds size_bytes mime_type format item_count script
""".split())
_UNSAFE = re.compile(
    r"(?i)(?:(?<![A-Z])[A-Z]:[\\/]|\\\\|file:|(?<!\w)/(?:home|users|private|var|tmp|etc|opt|root|mnt|volumes|data|workspace|srv)/"
    r"|(?:bn[me]_|sk-)[a-z0-9_-]{8,}|(?:api[_-]?key|token|authorization|cookie|password|secret)\s*[:=]"
    r"|\bbearer\s+\S+|https?://[^\s/]+@)")


def _public(value, depth=0):
    """Publish only note/learning fields. Do not serialize opaque provider or filesystem data."""
    if depth > 20:
        return None
    if isinstance(value, dict):
        return {k: _public(v, depth + 1) for k, v in value.items() if k in _FIELDS}
    if isinstance(value, (list, tuple)):
        return [_public(v, depth + 1) for v in value]
    if isinstance(value, str):
        if _UNSAFE.search(value) or (value.startswith("/") and not value.startswith(
                ("/api/notes/", "/static/screenshots/"))):
            return ""
        for secret in (os.getenv("STUDIO_IPC_TOKEN"), os.getenv("OPENAI_API_KEY")):
            if secret and secret in value:
                return ""
        return value
    if type(value) in (int, bool) or isinstance(value, float) and math.isfinite(value):
        return value
    return None


def _result(fn, *args, **kwargs):
    try:
        data = fn(*args, **kwargs)
        if data is None:
            raise FileNotFoundError()
        return R.success(_public(data))
    except FileNotFoundError:
        raise HTTPException(404, "未找到记录") from None
    except (TypeError, ValueError):
        raise HTTPException(400, "请求参数无效") from None
    except Exception:
        raise HTTPException(500, "伴侣服务暂不可用") from None


def _relative(path):
    if (not path or len(path) > 1024 or ":" in path or "\\" in path or "%" in path
            or any(not p or p.startswith(".") or p.endswith((" ", ".")) for p in path.split("/"))):
        raise HTTPException(404, "资源不存在")
    return path


def _safe_file(root, relative, extensions):
    try:
        root = Path(root)
        if root.is_symlink():
            raise ValueError
        root = root.resolve(strict=True)
        file = (root / _relative(relative)).resolve(strict=True)
        if not file.is_relative_to(root) or file.suffix.lower() not in extensions or not file.is_file():
            raise ValueError
        return FileResponse(file)
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(404, "资源不存在") from None


def _dist():
    if os.getenv("BILINOTE_MOBILE_DIST_DIR"):
        return Path(os.environ["BILINOTE_MOBILE_DIST_DIR"])
    if getattr(sys, "frozen", False):
        root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "mobile_dist"
        return root if root.is_dir() else Path(sys.executable).parent / "mobile_dist"
    return Path(__file__).resolve().parents[3] / "BillNote_frontend" / "dist"


class _Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]

        async def secured(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                message["headers"] = headers + [(b"cache-control", b"no-store"),
                    (b"referrer-policy", b"no-referrer"), (b"x-content-type-options", b"nosniff")]
            await send(message)

        if path.startswith("/api/audio-study"):
            req = Request(scope)
            listing = path == "/api/audio-study/tracks" and req.method == "GET"
            streaming = (req.method in ("GET", "HEAD") and
                         re.fullmatch(r"/api/audio-study/tracks/trk_[0-9a-f]{32}/stream", path))
            tokens = req.headers.getlist("x-companion-token")
            allowed = (bool(listing or streaming) and len(tokens) == 1 and bool(tokens[0])
                       and all(k in ("scope", "task_id") for k in req.query_params)
                       and pairing.verify_companion_token(tokens[0]))
        else:
            allowed = not path.startswith(("/api", "/static/")) or has_companion_access(scope)
        if not allowed:
            return await JSONResponse(dict(code=403, msg="伴侣令牌或接口无效", data=None), 403)(
                scope, receive, secured)
        await self.app(scope, receive, secured)


class _Body(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_max_length=512)
    task_id: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$")
    rating: int | None = Field(None, ge=1, le=4)
    mastered: bool | None = None


class _Rate(_Body):
    source_kind: str
    section_id: str = ""
    annotation_id: str = ""
    card_id: str = ""
    selected_key: str | None = None


class _Practice(_Body):
    section_id: str = Field(min_length=1)
    selected_key: str | None = None


class _Pit(_Body):
    section_id: str = Field(min_length=1)
    annotation_id: str = Field(min_length=1)
    remembered: bool | None = None


def create_companion_app():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.add_middleware(_Guard)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc):
        return JSONResponse(dict(code=400, msg="请求参数无效", data=None), 400)

    @app.get("/api/audio-study/tracks")
    def audio_tracks(scope: str | None = None, task_id: str | None = None):
        from app.services import audio_study
        return _result(lambda: {"items": audio_study.list_tracks(scope, task_id)})

    @app.api_route("/api/audio-study/tracks/{track_id}/stream", methods=["GET", "HEAD"])
    def audio_stream(request: Request, track_id: str):
        from app.routers.audio_study import stream
        return stream(request, track_id)

    @app.get("/api/companion/ping")
    def ping():
        return R.success({"ok": True})

    @app.get("/api/notes")
    def notes():
        from app.services import note_storage
        return _result(note_storage.list_tasks)

    @app.get("/api/notes/{task_id}")
    def note(task_id: str):
        from app.services import note_storage
        return _result(note_storage.get_task, task_id)

    @app.api_route("/api/notes/{task_id}/assets/{relative:path}", methods=["GET", "HEAD"])
    def asset(task_id: str, relative: str):
        from app.services import note_storage
        try:
            if Path(_relative(relative)).suffix.lower() not in _IMAGES:
                raise ValueError
            folder = note_storage._note_dir(task_id)
            if not folder or folder.is_symlink():
                raise ValueError
            root = folder.resolve(strict=True)
            if not root.is_relative_to(Path(note_storage.ROOT).resolve(strict=True)):
                raise ValueError
            file = Path(note_storage.asset(task_id, relative)).resolve(strict=True)
            if not file.is_relative_to(root) or file.suffix.lower() not in _IMAGES or not file.is_file():
                raise ValueError
            return FileResponse(file)
        except (ValueError, TypeError, OSError, RuntimeError):
            raise HTTPException(404, "资源不存在") from None

    @app.api_route("/static/screenshots/{relative:path}", methods=["GET", "HEAD"])
    def screenshot(relative: str):
        from app.core.runtime import get_runtime
        return _safe_file(Path(get_runtime().static_dir) / "screenshots", relative, _IMAGES)

    @app.get("/api/library/search")
    def search(q: str = Query("", max_length=500), query: str = Query("", max_length=500),
               limit: int = Query(20, ge=1, le=30)):
        from app.services import library_search
        text = (query or q).strip()
        if not text:
            raise HTTPException(400, "请输入检索词")
        fn = getattr(library_search, "search_notes", None)
        if fn is None:
            return _result(library_search.search_library, text, filters={}, limit=limit)
        kwargs = {"limit": limit} if "limit" in inspect.signature(fn).parameters else {}
        return _result(fn, text, **kwargs)

    @app.get("/api/learning/flashcards/deck")
    def deck(status: str = "due", source: str = "all", task_id: str | None = None,
             limit: int = Query(100, ge=1, le=500), include_archived: bool = False):
        from app.services import learning_state
        return _result(learning_state.query_flashcard_deck, status=status, source=source,
                       task_id=task_id, limit=limit, include_archived=include_archived)

    @app.post("/api/learning/flashcards/rate")
    def rate(body: _Rate):
        from app.services import learning_state
        return _result(learning_state.rate_flashcard, **body.model_dump(exclude_none=True))

    @app.post("/api/learning/review-bank/practice")
    def practice(body: _Practice):
        from app.services import learning_state
        return _result(learning_state.record_quiz_practice, **body.model_dump(exclude_none=True))

    @app.post("/api/learning/review-bank/pit-status")
    def pit(body: _Pit):
        from app.services import learning_state
        return _result(learning_state.set_pit_mastered, **body.model_dump(exclude_none=True))

    @app.api_route("/assets/{asset_path:path}", methods=["GET", "HEAD"])
    def assets(asset_path: str):
        return _safe_file(_dist() / "assets", asset_path,
                          _IMAGES | {".js", ".mjs", ".css", ".svg", ".woff2", ".woff", ".ttf"})

    @app.api_route("/", methods=["GET", "HEAD"])
    @app.api_route("/{name}", methods=["GET", "HEAD"])
    def entry(name: str = "mobile.html"):
        if name not in ("mobile.html", "mobile-manifest.webmanifest", "mobile-sw.js", "studio-icon.svg"):
            raise HTTPException(404, "资源不存在")
        return _safe_file(_dist(), name, {".html", ".webmanifest", ".js", ".svg"})

    return app


@lru_cache(maxsize=1)
def companion_gateway():
    return create_companion_app()


_lock = threading.RLock()
_server = _thread = None
_host, _port, _error = "", 0, ""


def get_companion_server_status() -> dict:
    with _lock:
        running = bool(_thread and _thread.is_alive() and _server.started and not _server.should_exit)
        return dict(running=running, host=_host, port=_port,
                    error=_error or ("伴侣服务已退出" if _thread and not running else ""))


def stop_companion_server():
    global _server, _thread, _host, _port, _error
    with _lock:
        if _server is not None:
            _server.should_exit = True
        if _thread is not None and _thread.is_alive():
            _thread.join(timeout=5)
            if _thread.is_alive():
                _error = "伴侣服务尚未停止"
                return
        _server = _thread = None
        _host, _port, _error = "", 0, ""


def sync_companion_server():
    global _server, _thread, _host, _port, _error
    with _lock:
        cfg = pairing.read_companion_config()
        target = (cfg["bind_host"] or "0.0.0.0", cfg["port"])
        if cfg["enabled"] and target == (_host, _port) and get_companion_server_status()["running"]:
            return get_companion_server_status()
        stop_companion_server()
        if not cfg["enabled"] or _thread is not None:
            return get_companion_server_status()
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(target)
            sock.listen(128)
            sock.setblocking(False)
            server = uvicorn.Server(uvicorn.Config(
                create_companion_app(), host=target[0], port=target[1], log_level="warning",
                log_config=None, access_log=False, proxy_headers=False, ws="none",
                timeout_graceful_shutdown=2, timeout_keep_alive=2))
            server.install_signal_handlers = lambda: None

            def run():
                try:
                    server.run(sockets=[sock])
                finally:
                    sock.close()

            _host, _port = target
            _server = server
            _thread = threading.Thread(target=run, name="bilinote-mobile", daemon=True)
            _thread.start()
        except Exception:
            if sock is not None:
                sock.close()
            stop_companion_server()
            _error = "伴侣服务启动失败，请检查监听地址和端口占用"
            return get_companion_server_status()
        deadline = time.monotonic() + 5
        while _thread.is_alive() and not _server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        if not get_companion_server_status()["running"]:
            stop_companion_server()
            _error = "伴侣服务未能就绪"
        return get_companion_server_status()
