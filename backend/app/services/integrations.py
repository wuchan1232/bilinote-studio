"""笔记外带集成：写入本地 Obsidian 库，以及通过 AnkiConnect 推送闪卡。

两者都只和用户本机交互：Obsidian 是本地文件夹，AnkiConnect 默认监听 127.0.0.1:8765。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
from contextlib import contextmanager
import tempfile
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

import requests

DEFAULT_OBSIDIAN_SUBFOLDER = "BiliNote"
DEFAULT_ANKI_DECK = "BiliNote"
DEFAULT_ANKICONNECT_URL = "http://127.0.0.1:8765"
ANKICONNECT_VERSION = 6
MAX_ANKI_CARDS = 500
MAX_NOTE_BYTES = 5 * 1024 * 1024
MARKER_KEY = "bilinote_id"
_MARKER_SCAN_BYTES = 4096
_MARKER_SCAN_LIMIT = 2000

_TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
_ILLEGAL_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_PREFERRED_NOTE_TYPES = ("Basic", "问答题", "基础", "基本", "Basic (and reversed card)")


class IntegrationError(ValueError):
    """用户可以理解并自行处理的错误，消息直接展示给用户。"""


# ---------------------------------------------------------------------------
# Obsidian
# ---------------------------------------------------------------------------

def sanitize_name(raw: str, fallback: str = "note", max_length: int = 120) -> str:
    cleaned = _ILLEGAL_NAME_CHARS.sub("_", raw or "").strip().strip(".").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if cleaned.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        cleaned = f"_{cleaned}"
    cleaned = cleaned[:max_length].rstrip(". ")
    return cleaned or fallback


def _sanitize_subfolder(raw: Optional[str]) -> Path:
    value = (raw if raw is not None else DEFAULT_OBSIDIAN_SUBFOLDER).replace("\\", "/").strip()
    parts = []
    for part in value.split("/"):
        part = part.strip()
        if not part or part == ".":
            continue
        if part == "..":
            raise IntegrationError("子文件夹不能包含 ..")
        parts.append(sanitize_name(part, fallback="BiliNote", max_length=80))
    return Path(*parts) if parts else Path()


def _marker_line(task_id: str) -> str:
    return f'{MARKER_KEY}: "{task_id}"'


def with_marker(content: str, task_id: str) -> str:
    """在 YAML 属性头里写入笔记 id，之后再次写入时据此找到同一个文件。"""
    text = content.lstrip("﻿")
    marker = _marker_line(task_id)
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        try:
            end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
        except StopIteration:
            end = -1
        if end > 0:
            body = [line for line in lines[1:end] if not line.startswith(f"{MARKER_KEY}:")]
            return "\n".join(["---", marker, *body, *lines[end:]])
    return f"---\n{marker}\n---\n\n{text}"


def _linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _folder(root, parts):
    folder = root
    for part in parts:
        folder /= part
        folder.mkdir(exist_ok=True)
        if _linked(folder) or not folder.is_dir():
            raise IntegrationError("目标目录不允许链接")
    return folder


def _matches(folder, task_id):
    found = []
    count = 0
    for path in folder.iterdir():
        if path.suffix.lower() != ".md":
            continue
        count += 1
        if count > _MARKER_SCAN_LIMIT:
            raise IntegrationError("同目录笔记过多，无法安全判断唯一性")
        if _linked(path) or not stat.S_ISREG(path.lstat().st_mode):
            continue
        with path.open("rb") as f:
            lines = f.read(_MARKER_SCAN_BYTES).decode("utf-8-sig", "replace").splitlines()
        if not lines or lines[0] != "---":
            continue
        for line in lines[1:]:
            if line.strip() in ("---", "..."):
                break
            if line.rstrip() in (_marker_line(task_id), f"{MARKER_KEY}: {task_id}"):
                found.append(path)
                break
    return sorted(found)


def _digest(path):
    if _linked(path) or not stat.S_ISREG(path.lstat().st_mode):
        raise IntegrationError("目标文件不能是链接或特殊文件")
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _free(folder, stem):
    target = folder / (stem + ".md")
    index = 1
    while os.path.lexists(target):
        index += 1
        target = folder / f"{stem} ({index}).md"
    return target


def _state_file():
    root = os.environ.get("NOTE_OUTPUT_DIR")
    if not root:
        from app.services import note_storage
        root = str(note_storage.ROOT)
    base = Path(root)
    base.mkdir(parents=True, exist_ok=True)
    return _folder(base.resolve(strict=True), ["_meta"]) / "obsidian_sync_state.json"


def _pending_state_file(state_path):
    path = state_path.with_name("obsidian_sync_pending.json")
    if os.path.lexists(path) and (_linked(path) or not path.is_file()):
        raise IntegrationError("待恢复基线文件不安全")
    return path


def _load_mapping(path):
    if not os.path.lexists(path):
        return {}
    if _linked(path) or not path.is_file():
        raise IntegrationError("同步基线文件不安全")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise IntegrationError("同步基线损坏，未写入") from exc
    if not isinstance(value, dict):
        raise IntegrationError("同步基线格式错误")
    return value


def _save_mapping(path, value):
    _atomic_write(path, json.dumps(value, ensure_ascii=False, sort_keys=True))


_MAX_TOTAL_ASSET_BYTES = 64 * 1024 * 1024
_SYNC_LOCKS_GUARD = threading.Lock()
_SYNC_LOCKS: dict[str, threading.Lock] = {}
_ASSET_TARGET_RE = re.compile(r"(!\[[^\]\r\n]*\]\()(bilinote-asset:[0-9]+)(\))")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def _process_lock(lock_path: Path) -> threading.Lock:
    key = os.path.normcase(str(lock_path))
    with _SYNC_LOCKS_GUARD:
        lock = _SYNC_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _SYNC_LOCKS[key] = lock
        return lock


def _acquire_os_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        if os.fstat(fd).st_size == 0:
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release_os_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def _sync_state(*, include_pending=False):
    path = _state_file()
    lock = path.with_suffix(".lock")
    tlock = _process_lock(lock)
    if not tlock.acquire(blocking=False):
        raise IntegrationError("同步状态忙，请稍后重试")
    fd = None
    locked = False
    try:
        if os.path.lexists(lock):
            if _linked(lock) or not stat.S_ISREG(lock.lstat().st_mode):
                raise IntegrationError("同步锁文件不安全")
        fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            _acquire_os_lock(fd)
        except OSError as exc:
            raise IntegrationError("同步状态忙，请稍后重试") from exc
        locked = True
        state = _load_mapping(path)
        if include_pending:
            pending_path = _pending_state_file(path)
            yield path, state, pending_path, _load_mapping(pending_path)
        else:
            yield path, state
    finally:
        if locked and fd is not None:
            try:
                _release_os_lock(fd)
            except OSError:
                pass
        if fd is not None:
            os.close(fd)
        tlock.release()


def _publish_new(path, data):
    # Publish completed bytes without replacing any file, including broken links.
    fd, tmp = tempfile.mkstemp(prefix=".bilinote-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.link(tmp, path)
    finally:
        os.unlink(tmp)


def _controlled_asset(task_id, source, max_bytes: int = _MAX_TOTAL_ASSET_BYTES):
    """通过受控 note_storage.asset 限量读取当前笔记任务名下的图片字节，拒绝任意路径或外链。"""
    if max_bytes <= 0:
        raise IntegrationError("附件总大小过大")
    if not isinstance(source, str) or not source.strip():
        raise IntegrationError("附件路径无效")
    rel = source.strip().replace("\\", "/")
    if rel.startswith("../images/"):
        rel = rel[3:]
    elif not rel.startswith("images/"):
        prefix = f"/api/notes/{task_id}/assets/"
        if rel.startswith(prefix):
            rel = rel[len(prefix):]
        else:
            raise IntegrationError("附件路径不在本笔记受控图片范围内")
    parts = rel.split("/")
    if ".." in parts or parts[0] != "images" or len(parts) != 2 or not parts[1]:
        raise IntegrationError("附件路径无效")
    from app.services import note_storage
    try:
        asset_path = note_storage.asset(task_id, rel)
    except (ValueError, FileNotFoundError) as exc:
        raise IntegrationError(f"找不到受控附件：{rel}") from exc
    if _linked(asset_path) or not stat.S_ISREG(asset_path.lstat().st_mode):
        raise IntegrationError("附件文件不安全")
    ext = asset_path.suffix.lower().lstrip(".")
    if ext not in ("png", "jpg", "jpeg", "webp", "gif"):
        raise IntegrationError("不支持的附件类型")
    if asset_path.stat().st_size > max_bytes:
        raise IntegrationError("附件总大小过大")
    with asset_path.open("rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise IntegrationError("附件总大小过大")
    import io
    import warnings
    try:
        from PIL import Image
    except ImportError as exc:
        raise IntegrationError("缺少图片校验组件，未写入附件") from exc
    fmt = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "gif": "GIF", "webp": "WEBP"}[ext]
    if ((fmt == "PNG" and not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"))
            or (fmt == "JPEG" and not data.endswith(b"\xff\xd9"))):
        raise IntegrationError("附件图片不完整")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=[fmt]) as image:
                image.verify()
            with Image.open(io.BytesIO(data), formats=[fmt]) as image:
                image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise IntegrationError("附件图片损坏或无法安全解码") from exc
    return data, ext


def _rewrite_inline_code_and_targets(segment: str, tokens: set[str], resolver=None) -> str:
    """在单个连续正文段内切分（可跨行）反引号代码段，仅重写非代码段的图片目标。"""
    def rewrite_prose(chunk: str) -> str:
        def repl(match: re.Match[str]) -> str:
            token = match.group(2)
            tokens.add(token)
            if resolver is None:
                return match.group(0)
            return f"{match.group(1)}{resolver(token)}{match.group(3)}"
        return _ASSET_TARGET_RE.sub(repl, chunk)

    parts: list[str] = []
    pos = 0
    n = len(segment)
    while pos < n:
        tick = segment.find("`", pos)
        if tick == -1:
            parts.append(rewrite_prose(segment[pos:]))
            break
        if tick > pos:
            parts.append(rewrite_prose(segment[pos:tick]))
        end_tick = tick
        while end_tick < n and segment[end_tick] == "`":
            end_tick += 1
        delim = segment[tick:end_tick]
        close = segment.find(delim, end_tick)
        while close != -1 and close + len(delim) < n and segment[close + len(delim)] == "`":
            after = close + len(delim)
            while after < n and segment[after] == "`":
                after += 1
            close = segment.find(delim, after)
        if close == -1:
            parts.append(segment[tick:end_tick])
            pos = end_tick
        else:
            parts.append(segment[tick:close + len(delim)])
            pos = close + len(delim)
    return "".join(parts)


def _scan_and_rewrite_asset_targets(content: str, resolver=None) -> tuple[set[str], str]:
    """仅扫描并替换非代码块（围栏/缩进/行内与跨行反引号）内的 Markdown 图片目标 bilinote-asset:<N>。"""
    tokens: set[str] = set()
    lines = content.splitlines(keepends=True)
    out_parts: list[str] = []
    prose_buf: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    can_start_indented = True

    def flush_prose() -> None:
        if prose_buf:
            out_parts.append(_rewrite_inline_code_and_targets("".join(prose_buf), tokens, resolver))
            prose_buf.clear()

    for line in lines:
        if fence_char is None:
            fence_match = None if line.startswith("\t") else _FENCE_RE.match(line)
            if fence_match and "\t" not in line[:fence_match.start(1)]:
                flush_prose()
                marker = fence_match.group(1)
                fence_char = marker[0]
                fence_len = len(marker)
                out_parts.append(line)
                can_start_indented = False
                continue
            if not line.strip():
                flush_prose()
                out_parts.append(line)
                can_start_indented = True
                continue
            if can_start_indented and (line.startswith("    ") or line.startswith("\t")):
                out_parts.append(line)
                continue
            prose_buf.append(line)
            can_start_indented = False
        else:
            if not line.startswith("\t"):
                stripped = line.lstrip(" ")
                indent = len(line) - len(stripped)
                if indent <= 3 and stripped.startswith(fence_char * fence_len):
                    if not stripped.lstrip(fence_char).strip():
                        fence_char = None
                        fence_len = 0
                        can_start_indented = True
            out_parts.append(line)

    flush_prose()
    return tokens, "".join(out_parts)


def _media(folder, content, task_id, attachments):
    mapping = {}
    tokens, _ = _scan_and_rewrite_asset_targets(content)
    if len(attachments) > 128:
        raise IntegrationError("附件数量过多")
    for item in attachments:
        token = item["token"]
        if not re.fullmatch(r"bilinote-asset:(?:0|[1-9][0-9]*)", token) or token in mapping:
            raise IntegrationError("附件标记无效或重复")
        mapping[token] = item["source"]
    if tokens != set(mapping):
        raise IntegrationError("附件标记与请求不一致")
    names = {}
    total = 0
    for token, source in mapping.items():
        remaining = _MAX_TOTAL_ASSET_BYTES - total
        data, ext = _controlled_asset(task_id, source, remaining)
        if ext not in ("png", "jpg", "jpeg", "webp", "gif") or not isinstance(data, bytes) or not data:
            raise IntegrationError("不支持的附件类型")
        total += len(data)
        if total > _MAX_TOTAL_ASSET_BYTES:
            raise IntegrationError("附件总大小过大")
        digest = hashlib.sha256(data).hexdigest()
        directory = _folder(folder, ["BiliNote-assets"])
        for counter in range(1000):
            suffix = f"-{counter}" if counter else ""
            target = directory / f"{digest}{suffix}.{ext}"
            try:
                _publish_new(target, data)
            except FileExistsError:
                if _linked(target) or not target.is_file() or _digest(target) != digest:
                    continue
            names[token] = target.relative_to(folder).as_posix()
            break
        else:
            raise IntegrationError("找不到安全的附件名称")
    _, rewritten = _scan_and_rewrite_asset_targets(content, lambda t: names[t])
    return rewritten


def _atomic_write(path: Path, content: str, before_replace=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".bilinote-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        if before_replace is not None:
            before_replace()
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_obsidian_note(
    *,
    vault_path: str,
    filename: str,
    content: str,
    task_id: str,
    subfolder: Optional[str] = None,
    conflict_action: Optional[str] = None,
    expected_target_path: Optional[str] = None,
    expected_target_sha256: Optional[str] = None,
    attachments=None,
) -> dict[str, Any]:
    if not task_id or not _TASK_ID_PATTERN.fullmatch(task_id):
        raise IntegrationError("笔记 id 无效")
    if not content or not content.strip():
        raise IntegrationError("笔记内容为空")
    if len(content.encode("utf-8")) > MAX_NOTE_BYTES:
        raise IntegrationError("笔记内容过大")

    raw_vault = (vault_path or "").strip()
    if not raw_vault:
        raise IntegrationError("请先填写 Obsidian 库所在的文件夹")
    vault = Path(raw_vault).expanduser()
    if not vault.is_absolute():
        raise IntegrationError("Obsidian 库路径需要是完整路径")
    if not vault.is_dir():
        raise IntegrationError("找不到这个 Obsidian 库文件夹")
    vault = vault.resolve()

    if conflict_action not in (None, "overwrite", "save_copy"):
        raise IntegrationError("未知的冲突处理方式")
    parts = _sanitize_subfolder(subfolder).parts
    folder = _folder(vault, parts)
    key = json.dumps([os.path.normcase(str(folder)), task_id], ensure_ascii=False)
    with _sync_state(include_pending=True) as (state_path, state, pending_path, pending):
        seen = _matches(folder, task_id)
        relative = lambda p: p.relative_to(vault).as_posix()
        def conflict(reason, paths):
            return {"status": "conflict", "conflict_reason": reason,
                    "candidates": [{"path": relative(p), "sha256": _digest(p)} for p in paths],
                    "looks_like_vault": (vault / ".obsidian").is_dir()}
        copy = conflict_action == "save_copy"
        confirmed = conflict_action == "overwrite"
        warning = "正文已写入，但同步基线尚未保存；请保留文件并稍后重试。"
        baseline_synced = True
        entry = pending.get(key)
        current = _digest(seen[0]) if len(seen) == 1 else None
        if key in pending:
            if (not isinstance(entry, dict) or not isinstance(entry.get("target"), str)
                    or not isinstance(entry.get("candidate"), str)
                    or not re.fullmatch("[0-9a-f]{64}", entry["candidate"])
                    or "expected" not in entry or (entry["expected"] is not None and
                    (not isinstance(entry["expected"], str) or
                     not re.fullmatch("[0-9a-f]{64}", entry["expected"])))):
                raise IntegrationError("待恢复基线格式错误")
            # Only compare the saved relative name; never open a journal-provided path.
            same = len(seen) == 1 and relative(seen[0]) == entry["target"]
            if same and current == entry["candidate"]:
                state[key] = current
                try:
                    _save_mapping(state_path, state)
                except OSError:
                    baseline_synced = False
            elif not seen:
                occupied = [p for p in folder.iterdir() if relative(p) == entry["target"]]
                if occupied:
                    # Marker removed or changed: do not silently create a duplicate.
                    return conflict("external_edit", [p for p in occupied
                                    if not _linked(p) and p.is_file()])
            elif not (same and current == entry["expected"]) and not confirmed and not copy:
                return conflict("external_edit" if key in state else "missing_baseline", seen)
            if baseline_synced and (not seen or (same and current in
                    (entry["expected"], entry["candidate"]))):
                pending.pop(key)
                try:
                    _save_mapping(pending_path, pending)
                except OSError:
                    pending[key] = entry  # harmless stale entry, retry under the lock
        def baseline_fields():
            return {"baseline_synced": True} if baseline_synced else {
                "baseline_synced": False, "warning": warning}
        if confirmed:
            selected = [p for p in seen if relative(p) == expected_target_path]
            if len(selected) != 1 or _digest(selected[0]) != expected_target_sha256:
                return conflict("target_changed_during_confirm", seen)
            target = selected[0]
            expected = expected_target_sha256
        elif copy:
            target = _free(folder, sanitize_name(filename) + " - 副本")
            expected = None
        elif len(seen) > 1:
            return conflict("multiple_matches", seen)
        elif seen:
            target = seen[0]
            expected = state.get(key)
            if _digest(target) != expected:
                return conflict("external_edit" if expected else "missing_baseline", seen)
        else:
            target = _free(folder, sanitize_name(filename))
            expected = None

        marked = with_marker(content, task_id)
        if copy:
            marked = marked.replace(_marker_line(task_id), f'bilinote_source_id: "{task_id}"', 1)
        if expected is not None and not copy and not (attachments or []):
            cand_bytes = marked.encode("utf-8")
            if hashlib.sha256(cand_bytes).hexdigest() == expected:
                return {
                    "status": "unchanged", **baseline_fields(),
                    "path": str(target),
                    "relative_path": relative(target),
                    "looks_like_vault": (vault / ".obsidian").is_dir(),
                }
        marked = _media(folder, marked, task_id, attachments or [])
        data = marked.encode("utf-8")
        if expected is not None and not copy and hashlib.sha256(data).hexdigest() == expected:
            return {
                "status": "unchanged", **baseline_fields(),
                "path": str(target),
                "relative_path": relative(target),
                "looks_like_vault": (vault / ".obsidian").is_dir(),
            }

        class Changed(Exception):
            pass

        def check():
            if folder.resolve() != folder or any(_linked(p) for p in (folder, *folder.parents)
                                                   if p == vault or vault in p.parents):
                raise IntegrationError("目标目录发生变化")
            matches = _matches(folder, task_id)
            if matches != seen or (expected is not None and
                                   (target not in matches or _digest(target) != expected)):
                raise Changed()

        previous = pending.get(key)
        candidate = hashlib.sha256(data).hexdigest()
        staged = False

        def undo_pending():
            if not staged:
                return
            if previous is None:
                pending.pop(key, None)
            else:
                pending[key] = previous
            try:
                _save_mapping(pending_path, pending)
            except OSError:
                pass  # The persisted intent is not a committed baseline.

        try:
            check()
            if not copy:
                pending[key] = {"candidate": candidate, "expected": expected, "target": relative(target)}
                _save_mapping(pending_path, pending)
                staged = True
                check()
            if expected is None:
                _publish_new(target, data)
            else:
                _atomic_write(target, marked, before_replace=check)
        except (Changed, FileExistsError, FileNotFoundError):
            undo_pending()
            return conflict("target_changed_during_confirm", _matches(folder, task_id))
        except OSError:
            undo_pending()
            raise
        if not copy:
            state[key] = candidate
            try:
                _save_mapping(state_path, state)
            except OSError:
                baseline_synced = False
            else:
                baseline_synced = True
                pending.pop(key)
                try:
                    _save_mapping(pending_path, pending)
                except OSError:
                    pass  # State is committed; next invocation reconciles this entry.
        return {
            **({} if copy else baseline_fields()),
            "status": "copied" if copy else ("updated" if expected is not None else "created"),
            "path": str(target), "relative_path": relative(target),
            "looks_like_vault": (vault / ".obsidian").is_dir(),
        }


# ---------------------------------------------------------------------------
# AnkiConnect
# ---------------------------------------------------------------------------

_ANKICONNECT_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def ankiconnect_url() -> str:
    url = (os.getenv("ANKICONNECT_URL") or DEFAULT_ANKICONNECT_URL).strip()
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in _ANKICONNECT_LOOPBACK_HOSTS:
        raise IntegrationError("AnkiConnect 地址仅支持本机回环服务（127.0.0.1 / localhost）")
    return url


def _invoke(action: str, session: Optional[requests.Session] = None, **params: Any) -> Any:
    owns_session = session is None
    session = session or requests.Session()
    # AnkiConnect 在本机，绕过系统代理
    session.trust_env = False
    payload = {"action": action, "version": ANKICONNECT_VERSION, "params": params}
    try:
        response = session.post(ankiconnect_url(), json=payload, timeout=15)
        response.raise_for_status()
        body = response.json()
    except requests.RequestException as exc:
        raise IntegrationError("连不上 Anki：请确认 Anki 已经打开，并安装了 AnkiConnect 插件") from exc
    except ValueError as exc:
        raise IntegrationError("AnkiConnect 返回了无法识别的内容") from exc
    finally:
        if owns_session:
            session.close()
    if not isinstance(body, dict) or "result" not in body:
        raise IntegrationError("AnkiConnect 返回了无法识别的内容，请更新插件")
    if body.get("error"):
        raise IntegrationError(f"Anki 拒绝了请求：{body['error']}")
    return body["result"]


def anki_status(session: Optional[requests.Session] = None) -> dict[str, Any]:
    version = _invoke("version", session)
    decks = _invoke("deckNames", session) or []
    return {"version": version, "decks": sorted(str(deck) for deck in decks)}


def choose_note_type(
    session: Optional[requests.Session] = None,
    requested: Optional[str] = None,
) -> tuple[str, list[str]]:
    models = [str(name) for name in (_invoke("modelNames", session) or [])]
    if not models:
        raise IntegrationError("Anki 里没有可用的笔记类型")
    ordered: list[str] = []
    for name in ([requested] if requested else []) + list(_PREFERRED_NOTE_TYPES) + models:
        if name and name in models and name not in ordered:
            ordered.append(name)
    if requested and requested not in models:
        raise IntegrationError(f"Anki 里没有名为「{requested}」的笔记类型")
    for name in ordered:
        fields = [str(field) for field in (_invoke("modelFieldNames", session, modelName=name) or [])]
        if len(fields) >= 2:
            return name, fields[:2]
        if requested and name == requested:
            raise IntegrationError(f"笔记类型「{requested}」少于两个字段，无法放正反面")
    raise IntegrationError("Anki 里没有至少两个字段的笔记类型")


def _clean_tags(tags: Iterable[Any]) -> list[str]:
    cleaned = []
    for tag in tags or []:
        value = re.sub(r"\s+", "_", str(tag or "").strip())
        if value and value not in cleaned:
            cleaned.append(value[:80])
    return cleaned


def push_anki_cards(
    *,
    cards: list[dict[str, Any]],
    deck: Optional[str] = None,
    note_type: Optional[str] = None,
    session: Optional[requests.Session] = None,
) -> dict[str, Any]:
    deck_name = (deck or DEFAULT_ANKI_DECK).strip() or DEFAULT_ANKI_DECK
    if len(deck_name) > 200:
        raise IntegrationError("牌组名称过长")
    valid = [
        card for card in (cards or [])
        if str(card.get("front") or "").strip() and str(card.get("back") or "").strip()
    ]
    if not valid:
        raise IntegrationError("这篇笔记没有可推送的闪卡")
    if len(valid) > MAX_ANKI_CARDS:
        raise IntegrationError(f"一次最多推送 {MAX_ANKI_CARDS} 张闪卡")

    model_name, (front_field, back_field) = choose_note_type(session, note_type)
    _invoke("createDeck", session, deck=deck_name)
    notes = [
        {
            "deckName": deck_name,
            "modelName": model_name,
            "fields": {front_field: str(card["front"]), back_field: str(card["back"])},
            "tags": _clean_tags(card.get("tags") or []),
            "options": {"allowDuplicate": False, "duplicateScope": "deck"},
        }
        for card in valid
    ]
    addable = _invoke("canAddNotes", session, notes=notes) or []
    to_add = [note for note, ok in zip(notes, addable) if ok]
    duplicates = len(notes) - len(to_add)
    added = 0
    failed = 0
    if to_add:
        result = _invoke("addNotes", session, notes=to_add) or []
        added = sum(1 for note_id in result if note_id)
        failed = len(to_add) - added
    return {
        "deck": deck_name,
        "note_type": model_name,
        "added": added,
        "duplicates": duplicates,
        "failed": failed,
    }
