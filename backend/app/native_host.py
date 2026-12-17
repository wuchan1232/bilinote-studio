"""Lightweight Chrome/Edge Native Messaging host for BiliNote Studio.

Standard-library only so cold starts stay fast (~80ms) without importing FastAPI
or heavy ML/database packages. Strictly proxies only the allowlisted extension
routes using the local user's pairing token (never the full desktop IPC token).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request

NATIVE_HOST_NAME = "com.bilinote.studio"
OFFICIAL_EXTENSION_ID = "anpglefhaoedippfpgjmjkeoefnpaloa"
OFFICIAL_EXTENSION_ORIGIN = f"chrome-extension://{OFFICIAL_EXTENSION_ID}"
DEFAULT_API_BASE = "http://127.0.0.1:38484"
MAX_MESSAGE_BYTES = 1024 * 1024

_BASE_RE = re.compile(r"^http://127\.0\.0\.1:[1-9]\d{0,4}/?$")
_TOKEN_RE = re.compile(r"^bne_[0-9a-f]{48}$")
_ROUTES = {
    "status": ("GET", "/api/extension/status"),
    "jobs": ("GET", "/api/jobs"),
    "lookup": ("GET", "/api/notes/lookup-by-url"),
    "submit": ("POST", "/api/generate_note"),
}


def _configure_binary_stdio() -> None:
    if os.name == "nt":
        import msvcrt
        msvcrt.setmode(sys.stdin.buffer.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.buffer.fileno(), os.O_BINARY)


def read_message(stream=None) -> dict | None:
    src = stream or sys.stdin.buffer
    header = src.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError("Invalid native message header")
    length = struct.unpack("<I", header)[0]
    if length == 0 or length > MAX_MESSAGE_BYTES:
        raise ValueError(f"Unsupported native message length: {length}")
    payload = src.read(length)
    if len(payload) != length:
        raise ValueError("Truncated native message body")
    parsed = json.loads(payload.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Native message must be a JSON object")
    return parsed


def write_message(payload: dict, stream=None) -> None:
    dst = stream or sys.stdout.buffer
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_MESSAGE_BYTES:
        encoded = json.dumps(
            {"ok": False, "code": "TOO_LARGE", "error": "返回数据过大"},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    dst.write(struct.pack("<I", len(encoded)))
    dst.write(encoded)
    dst.flush()


def resolve_default_data_dir() -> Path:
    """Stdlib-only default data directory aligned with app.utils.path_helper.get_data_dir()."""
    for env_key in ("BILINOTE_DATA_ROOT", "BILINOTE_STUDIO_DATA_ROOT"):
        val = os.getenv(env_key, "").strip()
        if val:
            return Path(val) / "data"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "data"
    return Path(__file__).resolve().parents[1] / "data" / "data"


def _candidate_locations() -> list[tuple[Path, Path]]:
    """Return deduplicated (runtime_pointer_path, pairing_file_path) pairs."""
    explicit: list[tuple[Path, Path]] = []
    explicit_pairing = os.getenv("EXTENSION_PAIRING_FILE", "").strip()
    if explicit_pairing:
        pairing_path = Path(explicit_pairing)
        explicit.append((pairing_path.parent / "native_runtime.json", pairing_path))
    for env_key in ("BILINOTE_DATA_ROOT", "BILINOTE_STUDIO_DATA_ROOT"):
        val = os.getenv(env_key, "").strip()
        if val:
            data_dir = Path(val) / "data"
            explicit.append((data_dir / "native_runtime.json", data_dir / "extension_pairing.json"))
    if explicit:
        pairs = explicit
    else:
        pairs = []
        local_app = os.getenv("LOCALAPPDATA", "").strip()
        if local_app:
            app_data = Path(local_app) / "BiliNoteStudio" / "data"
            pairs.append((app_data / "native_runtime.json", app_data / "extension_pairing.json"))
        default_dir = resolve_default_data_dir()
        pairs.append((default_dir / "native_runtime.json", default_dir / "extension_pairing.json"))
    seen: set[tuple[str, str]] = set()
    unique: list[tuple[Path, Path]] = []
    for runtime_path, pairing_path in pairs:
        key = (
            os.path.normcase(os.path.abspath(str(runtime_path))),
            os.path.normcase(os.path.abspath(str(pairing_path))),
        )
        if key not in seen:
            seen.add(key)
            unique.append((runtime_path, pairing_path))
    return unique


def _official_id_allowed(pairing: dict) -> bool:
    raw_ids = pairing.get("allowed_extension_ids")
    if not isinstance(raw_ids, list):
        return False
    for raw in raw_ids:
        if not isinstance(raw, str):
            continue
        key = raw.strip().lower().removeprefix("chrome-extension://")
        if key == OFFICIAL_EXTENSION_ID:
            return True
    return False


def _read_json_file(path: Path) -> dict | None:
    try:
        raw = path.read_bytes()
        if len(raw) > 8192:
            return None
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _is_pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def discover_studio_connection() -> tuple[str, str, str]:
    """Return (api_base, token, state) from a verified live Studio instance.

    state is one of: 'ready', 'disabled', 'unauthorized', 'offline'.
    Never returns a pairing token unless a live Studio runtime pointer with a
    valid loopback api_base is present and the official extension ID is allowed.
    """
    for runtime_path, pairing_path in _candidate_locations():
        runtime = _read_json_file(runtime_path) or {}
        raw_base = str(runtime.get("api_base") or "").strip().rstrip("/")
        pid = runtime.get("pid")
        if not _BASE_RE.match(raw_base) or not _is_pid_alive(pid):
            continue
        pairing = _read_json_file(pairing_path) or {}
        token = str(pairing.get("token") or "").strip()
        if pairing.get("enabled") is not True or not _TOKEN_RE.match(token):
            return raw_base, "", "disabled"
        if not _official_id_allowed(pairing):
            return raw_base, "", "unauthorized"
        return raw_base, token, "ready"
    return DEFAULT_API_BASE, "", "offline"


def _connection_error(state: str) -> dict:
    if state == "offline":
        return {
            "ok": False,
            "code": "OFFLINE",
            "error": "未连接到本机 Studio，请先打开 BiliNote Studio 桌面端",
        }
    if state == "unauthorized":
        return {
            "ok": False,
            "code": "UNAUTHORIZED",
            "error": "官方浏览器扩展未在白名单中，请在「设置 → 连接与集成」重新启用",
        }
    return {
        "ok": False,
        "code": "DISABLED",
        "error": "桌面端尚未开启浏览器扩展接入，请在「设置 → 连接与集成」开启",
    }


def _validate_api_base(base: str) -> str:
    cleaned = str(base or "").strip().rstrip("/")
    if not _BASE_RE.match(cleaned):
        raise ValueError("INVALID_BASE")
    return cleaned


def should_run_native_host(argv: list[str] | None = None) -> bool:
    args = sys.argv[1:] if argv is None else list(argv)
    return "--native-host" in args or any(arg.startswith("chrome-extension://") for arg in args)


def handle_request(msg: dict, transport=None) -> dict:
    op = str(msg.get("op") or "").strip()
    if op == "host_info":
        api_base, _, state = discover_studio_connection()
        return {
            "ok": True,
            "data": {
                "host": NATIVE_HOST_NAME,
                "base": api_base,
                "enabled": state == "ready",
                "online": state != "offline",
                "state": state,
                "extension_id": OFFICIAL_EXTENSION_ID,
            },
        }
    if op == "bootstrap":
        api_base, token, state = discover_studio_connection()
        if state != "ready" or not _TOKEN_RE.match(token):
            return _connection_error(state)
        return {
            "ok": True,
            "data": {
                "host": NATIVE_HOST_NAME,
                "base": api_base,
                "token": token,
                "enabled": True,
                "extension_id": OFFICIAL_EXTENSION_ID,
            },
        }
    if op not in _ROUTES:
        return {"ok": False, "code": "BAD_OP", "error": "不支持的原生扩展操作"}

    api_base, token, state = discover_studio_connection()
    if state != "ready" or not _TOKEN_RE.match(token):
        return _connection_error(state)

    method, route = _ROUTES[op]
    try:
        url = _validate_api_base(api_base) + route
    except ValueError:
        return {"ok": False, "code": "BAD_BASE", "error": "本机 Studio 接口地址无效"}

    body_bytes = None
    headers = {
        "Origin": OFFICIAL_EXTENSION_ORIGIN,
        "X-Extension-Token": token,
    }
    if op == "lookup":
        video_url = str(msg.get("url") or "").strip()
        if not video_url:
            return {"ok": False, "code": "BAD_VIDEO", "error": "缺少视频链接"}
        url = f"{url}?url={urllib.parse.quote(video_url, safe='')}"
    elif op == "submit":
        payload = msg.get("payload")
        if not isinstance(payload, dict):
            return {"ok": False, "code": "BAD_PAYLOAD", "error": "提交参数无效"}
        headers["Content-Type"] = "application/json"
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
    opener = transport or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=15) as resp:
            status = getattr(resp, "status", 200)
            parsed = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err_body = json.loads(exc.read().decode("utf-8"))
            detail = str(err_body.get("msg") or "").strip()
        except Exception:
            pass
        if exc.code == 403:
            return {
                "ok": False,
                "code": "UNAUTHORIZED",
                "error": detail or "桌面端未授权此扩展或配对令牌已失效",
            }
        return {
            "ok": False,
            "code": "HTTP_ERROR",
            "error": detail or f"本机 Studio 返回异常状态（HTTP {exc.code}）",
        }
    except (urllib.error.URLError, TimeoutError, OSError):
        return {
            "ok": False,
            "code": "OFFLINE",
            "error": "未连接到本机 Studio，请先打开 BiliNote Studio 桌面端",
        }
    except Exception:
        return {"ok": False, "code": "BAD_RESPONSE", "error": "本机 Studio 返回数据无法解析"}

    if status != 200 or parsed.get("code") not in (0, 200) or parsed.get("data") is None:
        detail = str(parsed.get("msg") or "本机 Studio 返回异常").strip()
        return {
            "ok": False,
            "code": "UNAUTHORIZED" if parsed.get("code") == 403 else "BAD_RESPONSE",
            "error": detail,
        }
    return {"ok": True, "data": parsed["data"], "base": api_base}


def main() -> int:
    _configure_binary_stdio()
    try:
        while True:
            msg = read_message()
            if msg is None:
                return 0
            write_message(handle_request(msg))
    except Exception as exc:
        try:
            write_message({"ok": False, "code": "HOST_ERROR", "error": f"本机直连桥异常：{exc}"})
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
