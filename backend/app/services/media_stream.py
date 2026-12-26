"""Sandboxed local media streaming with HTTP Range (206 Partial Content) support."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import stat
from pathlib import Path
from typing import Iterator

from app.services import note_storage

ALLOWED_MEDIA_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v",
    ".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac",
}
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_BLOCKED_PREFIXES_WIN = ("windows", "program files", "program files (x86)", "programdata")
CHUNK_SIZE = 64 * 1024


def _is_forbidden_system_path(resolved: Path) -> bool:
    parts = [p.lower() for p in resolved.parts]
    if os.name == "nt" and len(parts) >= 2:
        if parts[1] in _BLOCKED_PREFIXES_WIN:
            return True
    if os.name != "nt" and len(parts) >= 2 and parts[1] in ("etc", "proc", "sys", "dev", "root", "boot"):
        return True
    return False


def _validate_media_candidate(raw_path: str, allowed_roots: list[Path] | None = None) -> Path | None:
    if not isinstance(raw_path, str):
        return None
    text = raw_path.strip()
    if not text or re.match(r"^https?://", text, re.IGNORECASE):
        return None
    # Reject explicit traversal segments before resolution.
    raw_parts = Path(text).parts
    if ".." in raw_parts:
        return None
    candidate = Path(text)
    if candidate.suffix.lower() not in ALLOWED_MEDIA_EXTENSIONS:
        return None
    try:
        linfo = candidate.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(linfo.st_mode) or (getattr(linfo, "st_file_attributes", 0) & 0x400):
        return None
    if not stat.S_ISREG(linfo.st_mode):
        return None
    resolved = candidate.resolve()
    if _is_forbidden_system_path(resolved):
        return None
    if allowed_roots is not None:
        if not allowed_roots or not any(resolved.is_relative_to(root.resolve()) for root in allowed_roots if root is not None):
            return None
    return resolved


def _allowed_media_roots() -> list[Path] | None:
    env_roots = os.getenv("MEDIA_STREAM_ALLOWED_ROOTS")
    if env_roots is None or env_roots == "":
        return None
    return [Path(p.strip()) for p in env_roots.split(os.pathsep) if p.strip()]


def _has_symlink_or_reparse_in_chain(path: Path) -> bool:
    current = path
    seen: set[Path] = set()
    while current not in seen:
        seen.add(current)
        parent = current.parent
        if parent == current:
            break
        try:
            info = current.lstat()
        except OSError:
            return True
        if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
            return True
        current = parent
    return False


def relink_note_media_path(task_id: str, raw_path: str) -> Path:
    """Validate and atomically relink a local audio/video file to an existing note."""
    note_storage.valid_id(task_id)
    task = note_storage.get_task(task_id)
    if not task:
        raise FileNotFoundError("笔记不存在")
    if task.get("archived_at"):
        raise ValueError("已归档笔记不能修改原片关联，请先恢复")
    if task.get("deletion_pending"):
        raise ValueError("笔记正在删除，无法修改原片关联")

    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("请填写本机音视频文件的完整路径")
    text = raw_path.strip()
    if re.match(r"^https?://", text, re.IGNORECASE):
        raise ValueError("仅支持关联本地音视频文件路径，不支持网络链接")
    if text.startswith("\\\\") or text.startswith("//"):
        raise ValueError("仅支持本机磁盘文件路径，不支持网络共享路径")
    candidate = Path(text)
    if not candidate.is_absolute():
        raise ValueError("请填写本机音视频文件的完整绝对路径")
    if ".." in candidate.parts:
        raise ValueError("路径不能包含 .. 越界片段")
    if candidate.suffix.lower() not in ALLOWED_MEDIA_EXTENSIONS:
        raise ValueError("不支持的音视频格式，请选择常见视频或音频文件")
    try:
        linfo = candidate.lstat()
    except OSError:
        raise ValueError("找不到指定文件，请检查路径是否正确")
    if stat.S_ISLNK(linfo.st_mode) or (getattr(linfo, "st_file_attributes", 0) & 0x400):
        raise ValueError("不允许关联符号链接或重解析点")
    if _has_symlink_or_reparse_in_chain(candidate):
        raise ValueError("不允许关联符号链接或重解析点目录内的文件")
    if not stat.S_ISREG(linfo.st_mode):
        raise ValueError("目标路径不是普通文件")

    allowed_roots = _allowed_media_roots()
    if allowed_roots is not None and not allowed_roots:
        raise ValueError("MEDIA_STREAM_ALLOWED_ROOTS 配置无效（未包含有效目录），已拒绝关联")
    resolved = _validate_media_candidate(text, allowed_roots=allowed_roots)
    if resolved is None:
        raise ValueError("不允许访问该路径，请选择允许目录内的普通音视频文件")

    media_type = guess_media_type(resolved)
    if media_type.startswith("audio/"):
        updates = {"file_path": str(resolved), "video_path": None}
    else:
        updates = {"video_path": str(resolved), "file_path": None}
    note_storage.update_audio_metadata(task_id, updates)
    return resolved


def local_media_source(video_url: str) -> str:
    """把 /uploads/ 地址换成当前数据目录里的文件；笔记里记录的绝对路径在搬家或恢复备份后会失效。"""
    return str(Path.cwd() / video_url.lstrip("/")) if video_url.startswith("/uploads/") else video_url


def resolve_note_media_path(task_id: str) -> Path:
    """Resolve the verified local audio/video file belonging to a saved note."""
    note_storage.valid_id(task_id)
    task = note_storage.get_task(task_id)
    if not task:
        raise FileNotFoundError("笔记不存在")

    audio_meta = task.get("audioMeta") or {}
    form_data = task.get("formData") or {}

    # Priority 1: paths recorded inside trusted note metadata & cache
    candidates: list[str] = []
    for key in ("video_path", "file_path"):
        val = audio_meta.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val)

    cache_file = note_storage.cache_path(task_id, "audio")
    if cache_file.is_file() and not cache_file.is_symlink():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict):
                for key in ("video_path", "file_path"):
                    val = cached.get(key)
                    if isinstance(val, str) and val.strip():
                        candidates.append(val)
        except (OSError, ValueError):
            pass

    if form_data.get("platform") == "local" and isinstance(form_data.get("video_url"), str):
        candidates.append(local_media_source(form_data["video_url"]))

    # Optional strict sandbox root override via env (defaults to trusting verified note metadata paths outside system dirs).
    allowed_roots = _allowed_media_roots()

    for raw in candidates:
        valid = _validate_media_candidate(raw, allowed_roots=allowed_roots)
        if valid is not None:
            return valid

    raise FileNotFoundError("该笔记没有可播放的本地原片音视频文件")


def parse_http_range(range_header: str | None, file_size: int) -> tuple[int, int] | None:
    """Parse RFC 7233 single byte range. Returns (start, end) inclusive, or None if no Range header.

    Raises ValueError on unsatisfiable or malformed Range header (caller maps to HTTP 416).
    """
    if not range_header:
        return None
    header = range_header.strip()
    if "," in header:
        raise ValueError("暂不支持多段并发 Range 请求")
    match = _RANGE_RE.fullmatch(header)
    if not match or file_size <= 0:
        raise ValueError("无效的 Range 范围")
    start_s, end_s = match.group(1), match.group(2)
    if not start_s and not end_s:
        raise ValueError("无效的 Range 范围")
    if not start_s:
        suffix = int(end_s)
        if suffix <= 0:
            raise ValueError("无效的 Range 范围")
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
        if start >= file_size or end < start:
            raise ValueError("请求的字节范围越界")
        end = min(end, file_size - 1)
    return start, end


def guess_media_type(path: Path) -> str:
    ext = path.suffix.lower()
    explicit = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".mov": "video/quicktime",
        ".avi": "video/x-msvideo",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }
    if ext in explicit:
        return explicit[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def iter_file_range(path: Path, start: int, end: int, chunk_size: int = CHUNK_SIZE) -> Iterator[bytes]:
    remaining = end - start + 1
    with path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
