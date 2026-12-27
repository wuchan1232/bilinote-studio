"""Durable, task-owned notes. Legacy flat files are read only until imported."""

import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import struct
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.services import note_naming

logger = logging.getLogger(__name__)

ROOT = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))
TASK_ID = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
IMAGE_LINK = re.compile(r"(!\[[^\]]*\]\()([^\s)]+)(\))")
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
_JPEG_SOF_MARKERS = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})
_IMAGE_DIM_CACHE = {}
LOCK = threading.RLock()
_STRUCTURED_MODULE = None
NOTE_READ_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError)
_SKIP_LOGGED = {}
_FOLDER_OWNERS = {}
_LOOKUP = object()  # folder 参数的默认值：调用方没有现成目录，需要自己扫描（None 表示已确认没有目录）


class UnreadableNoteError(ValueError):
    """磁盘上已有这篇笔记，但记录损坏或目录重复，不能读取也不能覆盖。"""


def log_skipped(task_id, error):
    """全库读取跳过单篇笔记时留痕；同一原因只记一次，避免每次刷新重复刷日志。"""
    reason = f"{type(error).__name__}: {error}"
    if _SKIP_LOGGED.get(task_id) == reason:
        return
    if len(_SKIP_LOGGED) >= 1000:
        _SKIP_LOGGED.clear()
    _SKIP_LOGGED[task_id] = reason
    logger.warning("笔记无法读取，已跳过，原文件未修改 task_id=%s: %s", task_id, reason)


def _structured_module():
    global _STRUCTURED_MODULE
    if _STRUCTURED_MODULE is not None:
        return _STRUCTURED_MODULE
    try:
        from app.models import structured_note as mod
        _STRUCTURED_MODULE = mod
        return mod
    except ImportError:
        path = Path(__file__).resolve().parents[1] / "models" / "structured_note.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("_bilinote_structured_note", path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _STRUCTURED_MODULE = mod
                return mod
    return None


def _diagnostic(task_id, event, **fields):
    try:
        from app.services.note_diagnostics import record_event
        record_event(task_id, event, **fields)
    except Exception:
        pass


def _replace_note_file(source, target):
    target = Path(target)
    task_id = next((part.name.rsplit('__', 1)[-1] for part in target.parents
                    if '__' in part.name and TASK_ID.fullmatch(part.name.rsplit('__', 1)[-1])), None)
    role = {'manifest.json': 'manifest', 'result.json': 'metadata', 'transcript.json': 'transcript',
            'status.json': 'status'}.get(target.name, 'markdown' if target.suffix == '.md' else 'metadata')
    delays = (0.04, 0.12, 0.3, 0.6)
    for attempt in range(len(delays) + 1):
        try:
            os.replace(source, target)
            return
        except OSError as error:
            retryable = isinstance(error, PermissionError) or getattr(error, 'winerror', None) in (5, 32, 33)
            existed = parent_exists = None
            try:
                existed = target.exists()
            except OSError:
                pass
            try:
                parent_exists = target.parent.exists()
            except OSError:
                pass
            try:
                read_only = existed and not bool(target.stat().st_mode & 0o200)
            except OSError:
                read_only = None
            fields = dict(target=role, attempt=attempt + 1, errno=error.errno,
                          winerror=getattr(error, 'winerror', None), existed=existed,
                          parent_exists=parent_exists, read_only=read_only)
            if not retryable or attempt == len(delays):
                if task_id:
                    outcome = {'content_saved': False} if role == 'markdown' else {'index_saved': False}
                    _diagnostic(task_id, 'replace_failed', **fields, **outcome)
                raise
            if task_id:
                _diagnostic(task_id, 'replace_retry', delay_ms=int(delays[attempt] * 1000), **fields)
            time.sleep(delays[attempt])


def read_text(path):
    """Windows 上文件被其他程序短暂占用时读取会报 PermissionError，稍候重试后仍失败才抛出。"""
    for delay in (0.04, 0.12):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            time.sleep(delay)
    return path.read_text(encoding="utf-8")


def valid_id(task_id):
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise ValueError("Invalid task ID")
    return task_id


def _atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".note-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        _replace_note_file(name, path)
    finally:
        if os.path.exists(name):
            try:
                os.unlink(name)
            except OSError:
                pass


def _atomic_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".note-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        _replace_note_file(name, path)
    finally:
        if os.path.exists(name):
            try:
                os.unlink(name)
            except OSError:
                pass


def _owned(folder):
    resolved = _inside(folder, ROOT)
    for part in (folder / "images", folder / "versions", folder / "_meta"):
        if part.is_symlink() or (part.exists() and not part.resolve().is_relative_to(resolved)):
            raise ValueError("Linked note contents require manual inspection")
    return resolved


def _safe_title(title):
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title or "教程").strip(" .")[:75]
    return title if title and title.upper() not in {"CON", "PRN", "AUX", "NUL", "COM1", "LPT1"} else "教程"


def _inside(path, root):
    root = root.resolve()
    path = path.resolve()
    if not path.is_relative_to(root):
        raise ValueError("Path escapes note storage")
    return path


def _scan_root(suffix=""):
    """一次扫描列出笔记目录；先比对名字，只对可能的条目查询类型。"""
    with os.scandir(ROOT) as entries:
        return [ROOT / entry.name for entry in entries
                if "__" in entry.name and entry.name.endswith(suffix)
                and entry.is_dir() and not entry.is_symlink()]


def _folder_record(folder, hint=None):
    """Resolve identity from the owned record, not from a possibly ambiguous suffix."""
    folder = _owned(folder)
    path = folder / "_meta" / "manifest.json"
    if path.is_symlink():
        raise UnreadableNoteError("Linked note manifest")
    if not path.exists():
        inferred = folder.name.rsplit("__", 1)[-1]
        task_id = hint or inferred
        manifest = _manifest(task_id, folder)
        if manifest is None:
            return valid_id(task_id), folder, None
    else:
        manifest = json.loads(read_text(path))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("task"), dict):
        raise UnreadableNoteError("笔记记录已损坏，原文件已保留")
    task_id = valid_id(manifest["task"].get("id"))
    if not folder.name.endswith("__" + task_id):
        raise UnreadableNoteError("笔记目录与记录不符，原文件已保留")
    return task_id, folder, manifest


def _records_by_id(*, skip_finished=False):
    """逐组给出 (task_id, [(folder, manifest), ...])，不把全库清单同时留在内存里。

    同一篇笔记的目录名末段必然相同，因此只需在末段相同的目录之间判断归属与重复。
    """
    groups = {}
    for folder in sorted(_scan_root(), key=lambda path: path.name):
        groups.setdefault(folder.name.rsplit("__", 1)[-1], []).append(folder)
    for folders in groups.values():
        yield from _group_records(folders, skip_finished).items()


def _group_records(folders, skip_finished):
    found = {}
    for folder in folders:
        try:
            # Startup need not parse a complete note just to read its status.
            if skip_finished and not (folder / "_meta").is_symlink() and not (folder / "_meta" / "status.json").is_symlink():
                if _read_json(folder / "_meta" / "status.json").get("status") in ("SUCCESS", "FAILED"):
                    continue
            task_id, path, record = _folder_record(folder)
            found.setdefault(task_id, []).append((path, record))
        except NOTE_READ_ERRORS as exc:
            log_skipped(folder.name.rsplit("__", 1)[-1], exc)
            # A damaged record must not make an apparent duplicate writable.
            for pos in range(len(folder.name) - 1):
                if folder.name.startswith("__", pos):
                    possible = folder.name[pos + 2:]
                    if TASK_ID.fullmatch(possible):
                        found.setdefault(possible, []).append((folder, None))
    return found


def _locate(task_id):
    valid_id(task_id)
    ROOT.mkdir(parents=True, exist_ok=True)
    matches = []
    for folder in _scan_root("__" + task_id):
        owner, path, record = _folder_record(folder, task_id)
        if owner == task_id:
            matches.append((path, record))
    if len(matches) > 1:
        raise UnreadableNoteError("Duplicate note directories")
    return matches[0] if matches else (None, _manifest(task_id, None))


def _note_dir(task_id, create=False, title=""):
    valid_id(task_id)
    ROOT.mkdir(parents=True, exist_ok=True)
    folders = _scan_root("__" + task_id)
    if folders:
        # 取消检查等高频调用只需要位置，而 Windows 上读取正在被替换的清单会与写入互相阻塞：
        # 目录名只有一种拆法时不读清单，有歧义时（标题含 "__" 或以 "?" 等字符结尾）只核对一次。
        only = folders[0] if len(folders) == 1 else None
        if only and (only.name.find("__") == only.name.rfind("__")
                     or _FOLDER_OWNERS.get(only) == (task_id, only.stat().st_ino)):
            return _owned(only)
        folder, record = _locate(task_id)
        if only and record:
            if len(_FOLDER_OWNERS) > 4096:
                _FOLDER_OWNERS.clear()
            _FOLDER_OWNERS[only] = (task_id, only.stat().st_ino)
        if folder:
            return folder
    if create:
        path = ROOT / f"{_safe_title(title)}__{task_id}"
        path.mkdir(parents=True, exist_ok=False)
        _owned(path)
        return path
    return None


def _manifest(task_id, folder=_LOOKUP):
    if folder is _LOOKUP:
        folder = _note_dir(task_id)
    path = (folder / "_meta" / "manifest.json") if folder else ROOT / "_pending_deletions" / f"{task_id}.json"
    if not path.is_file():
        path = ROOT / "_pending_deletions" / f"{task_id}.json"
    if not path.is_file():
        return None
    manifest = json.loads(read_text(path))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("task"), dict):
        raise UnreadableNoteError("笔记记录已损坏，原文件已保留")
    return manifest


def _parse_image_dimensions(path: Path):
    """仅读文件头解析图片真实宽高，避免全量解码。"""
    try:
        with path.open("rb") as fh:
            head = fh.read(32)
            if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n":
                w, h = struct.unpack(">II", head[16:24])
                return (w, h) if w > 0 and h > 0 else None
            if len(head) >= 10 and head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
                return (w, h) if w > 0 and h > 0 else None
            if len(head) >= 25 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                chunk = head[12:16]
                if chunk == b"VP8X" and len(head) >= 30:
                    w = 1 + int.from_bytes(head[24:27], "little")
                    h = 1 + int.from_bytes(head[27:30], "little")
                    return (w, h) if w > 0 and h > 0 else None
                if chunk == b"VP8 " and len(head) >= 30 and head[23:26] == b"\x9d\x01\x2a":
                    w = struct.unpack("<H", head[26:28])[0] & 0x3FFF
                    h = struct.unpack("<H", head[28:30])[0] & 0x3FFF
                    return (w, h) if w > 0 and h > 0 else None
                if chunk == b"VP8L" and head[20] == 0x2F:
                    bits = struct.unpack("<I", head[21:25])[0]
                    w = (bits & 0x3FFF) + 1
                    h = ((bits >> 14) & 0x3FFF) + 1
                    return (w, h) if w > 0 and h > 0 else None
            if len(head) >= 2 and head[:2] == b"\xff\xd8":
                fh.seek(2)
                for _ in range(128):
                    byte = fh.read(1)
                    if not byte:
                        break
                    if byte != b"\xff":
                        continue
                    marker_b = fh.read(1)
                    while marker_b == b"\xff":
                        marker_b = fh.read(1)
                    if not marker_b:
                        break
                    marker = marker_b[0]
                    if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                        continue
                    if marker in (0xD9, 0xDA):
                        break
                    seg_raw = fh.read(2)
                    if len(seg_raw) < 2:
                        break
                    seg_len = struct.unpack(">H", seg_raw)[0]
                    if seg_len < 2:
                        break
                    if marker in _JPEG_SOF_MARKERS:
                        sof = fh.read(5)
                        if len(sof) < 5:
                            break
                        _, h, w = struct.unpack(">BHH", sof)
                        return (w, h) if w > 0 and h > 0 else None
                    fh.seek(seg_len - 2, os.SEEK_CUR)
    except (OSError, struct.error, ValueError):
        return None
    return None


def _read_image_dimensions(path: Path):
    try:
        st = path.stat()
    except OSError:
        return None
    key = str(path)
    cached = _IMAGE_DIM_CACHE.get(key)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    dims = _parse_image_dimensions(path)
    if len(_IMAGE_DIM_CACHE) > 4096:
        _IMAGE_DIM_CACHE.clear()
    _IMAGE_DIM_CACHE[key] = (st.st_mtime_ns, st.st_size, dims)
    return dims


def _task_image_dimensions(task_id: str, folder=_LOOKUP) -> dict:
    if folder is _LOOKUP:
        folder = _note_dir(task_id)
    if not folder:
        return {}
    images = folder / "images"
    if not images.is_dir() or images.is_symlink():
        return {}
    dims = {}
    try:
        entries = list(images.iterdir())
    except OSError:
        return {}
    for entry in entries:
        try:
            if entry.is_symlink() or not entry.is_file() or entry.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            size = _read_image_dimensions(entry)
            if size:
                dims[entry.name] = [size[0], size[1]]
        except OSError:
            continue
    return dims


def _with_saved_state(task, folder):
    """The task with its live status and title, without the parts only a reader needs."""
    task = dict(task)
    task_id = task["id"]
    # Older manifests did not retain errors. Read the task-owned status snapshot
    # as well so detail/list reloads do not erase a failure already shown by polling.
    snapshot = status_path(task_id, folder)
    if snapshot.is_file():
        try:
            state = json.loads(snapshot.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                raise ValueError("status")
            task["status"] = state.get("status") or task.get("status")
            task["statusMessage"] = state.get("message") or ""
            task['cancelled'] = bool(state.get('cancelled'))
            task["last_active_status"] = state.get("last_active_status") or task.get("last_active_status")
            task["status_updated_at"] = state.get("status_updated_at") or datetime.fromtimestamp(snapshot.stat().st_mtime, timezone.utc).isoformat()
            task["started_at"] = state.get("started_at") or task.get("started_at")
            task["finished_at"] = (state.get("finished_at") or task["status_updated_at"]) if task["status"] in ("SUCCESS", "FAILED") else None
        except (OSError, ValueError):
            pass
    if not (task.get("audioMeta") or {}).get("title"):
        try:
            cached = json.loads(cache_path(task_id, "audio", folder).read_text(encoding="utf-8"))
            if cached.get("title"):
                task["audioMeta"] = dict(task.get("audioMeta") or {}, title=cached["title"])
        except (OSError, ValueError):
            pass
    return task


def _public(task, updated_at=None, folder=_LOOKUP):
    task_id = task["id"]
    if folder is _LOOKUP:
        folder = _note_dir(task_id)
    task = _with_saved_state(task, folder)
    if updated_at is not None:
        task["updated_at"] = updated_at
    task.setdefault("note_title", None)
    task["resource_base"] = f"/api/notes/{task_id}/assets/"
    image_dims = _task_image_dimensions(task_id, folder)
    if image_dims:
        task["image_dimensions"] = image_dims
    if isinstance(task.get("markdown"), list):
        task["markdown"] = [dict(ver, resource_base=f"/api/notes/{task_id}/assets/versions/")
                            for ver in task["markdown"]]
    return task


def _loaded(task_id, folder, manifest):
    if not manifest:
        return None
    if manifest["task"].get("id") != task_id:
        raise UnreadableNoteError("笔记标识不匹配，原文件已保留")
    return _public(manifest["task"], updated_at=manifest.get("updated_at"), folder=folder)


def get_task(task_id):
    with LOCK:
        return _loaded(task_id, *_locate(task_id))


def get_task_state(task_id):
    """The saved task for status checks: like get_task, but without probing its image files."""
    with LOCK:
        folder, manifest = _locate(task_id)
        return _with_saved_state(manifest["task"], folder) if manifest else None


def poll_task(task_id):
    """轮询一次所需的 (status_path, status, result_path, task)：一次扫描、一次清单解析。

    在同一把锁内读取，状态已是 SUCCESS 时 task 必然是写入正文之后的内容。
    """
    with LOCK:
        folder, manifest = _locate(task_id)
        task = _loaded(task_id, folder, manifest)
        path = status_path(task_id, folder)
        status = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        result = folder / "_meta" / "result.json" if folder and task else _inside(ROOT / f"{task_id}.json", ROOT)
        return path, status, result, task


def library_manifests():
    """Yield each live note with the manifest already parsed to verify its identity."""
    if not ROOT.is_dir():
        return
    for task_id, records in _records_by_id():
        if (ROOT / "_tombstones" / f"{task_id}.json").exists():
            continue
        if len(records) > 1:
            log_skipped(task_id, ValueError("Duplicate note directories"))
            continue
        folder, record = records[0]
        if record:
            yield task_id, folder, record


def list_tasks():
    with LOCK:
        ROOT.mkdir(parents=True, exist_ok=True)
        tasks = []
        for task_id, folder, record in library_manifests():
            try:
                tasks.append(_loaded(task_id, folder, record))
            except NOTE_READ_ERRORS as exc:
                log_skipped(task_id, exc)
        pending_dir = ROOT / "_pending_deletions"
        if pending_dir.exists():
            known = {task["id"] for task in tasks}
            for path in pending_dir.glob("*.json"):
                if TASK_ID.fullmatch(path.stem) and path.stem not in known:
                    try:
                        task = get_task(path.stem)
                    except NOTE_READ_ERRORS as exc:
                        log_skipped(path.stem, exc)
                        continue
                    if task:
                        tasks.append(task)
        return sorted(tasks, key=lambda t: t.get("createdAt") or "", reverse=True)


def _image_source(url, staging):
    parsed = urlparse(unquote(url))
    if parsed.scheme not in ("", "http", "https"):
        return None
    if parsed.scheme and parsed.hostname not in ("localhost", "127.0.0.1"):
        return None
    path = parsed.path.replace("\\", "/")
    if path.startswith("/static/screenshots/"):
        name = Path(path).name
        if name == path.rsplit("/", 1)[-1]:
            return _inside(Path(os.getenv("OUT_DIR", "./static/screenshots")) / name,
                           Path(os.getenv("OUT_DIR", "./static/screenshots")))
    if staging and path.startswith("images/") and len(Path(path).parts) == 2:
        return _inside(Path(staging) / path, Path(staging) / "images")
    return None


def _copy_image_asset(url, folder, version_id, staging=None, version=False):
    source = _image_source(url, staging)
    if source is None:
        return url
    if not source.is_file():
        if staging and source.is_relative_to((Path(staging) / "images").resolve()):
            raise FileNotFoundError(f"Missing generated image: {source}")
        return url
    suffix = source.suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        raise ValueError("Unsupported note image")
    name = f"{version_id}_{uuid.uuid5(uuid.NAMESPACE_URL, str(source)).hex[:16]}{suffix}"
    target = folder / "images" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(source, target)
    return ("../images/" if version else "images/") + name


def _copy_images(markdown, folder, version_id, staging=None, version=False):
    def replace(match):
        url = match.group(2)
        updated = _copy_image_asset(url, folder, version_id, staging, version=version)
        return match.group(1) + updated + match.group(3)
    return IMAGE_LINK.sub(replace, markdown)


def _copy_structured_images(structured, folder, version_id, staging=None, version=True):
    copied = json.loads(json.dumps(structured))
    helper = _structured_module()
    if helper is not None:
        slots = helper.structured_image_slots(copied)
    else:
        slots = [block for section in copied.get("sections") or [] if isinstance(section, dict)
                 for block in section.get("blocks") or [] if isinstance(block, dict) and block.get("type") == "screenshot"]
    for slot in slots:
        if slot.get("image_url"):
            slot["image_url"] = _copy_image_asset(str(slot["image_url"]), folder, version_id, staging, version=version)
    return copied


def _version_id(value):
    candidate = str(value or uuid.uuid4())
    return candidate if TASK_ID.fullmatch(candidate) else uuid.uuid4().hex


def _publish_evidence(evidence, folder, version_id, staging):
    """Preserve frame evidence before generation staging is removed."""
    result = json.loads(json.dumps(evidence))
    for group in ('frames', 'screenshots'):
        for item in result.get(group) or []:
            relative = item.pop('path', None)
            if not relative or not staging:
                continue
            source = _inside(Path(staging) / relative, Path(staging))
            if not source.is_file() or source.suffix.lower() not in ('.jpg', '.png', '.webp'):
                raise FileNotFoundError('Missing generated evidence frame')
            name = f'{version_id}_evidence_{uuid.uuid5(uuid.NAMESPACE_URL, relative).hex[:16]}{source.suffix.lower()}'
            destination = folder / 'images' / name
            destination.parent.mkdir(exist_ok=True)
            if not destination.exists():
                shutil.copy2(source, destination)
            item['path'] = '../images/' + name
    return result


def _recover_import(folder, task_id, title):
    """Rebuild a missing index before considering client versions."""
    meta, directory = folder / "_meta", folder / "versions"
    current_file = folder / "笔记.md"
    paths = [meta / name for name in ("result.json", "transcript.json", "status.json", "audio.json")]
    if any(p.is_symlink() or (p.exists() and not p.is_file()) for p in [current_file, *paths]):
        raise UnreadableNoteError("笔记包含不可恢复的文件，原文件已保留")

    def read_object(path):
        if not path.is_file():
            return None
        value = json.loads(read_text(path))
        if not isinstance(value, dict):
            raise UnreadableNoteError("笔记记录已损坏，原文件已保留")
        return value

    result, transcript, status, audio = map(read_object, paths)
    result = result or {}
    saved = {}
    result_audio = result.get("audio_meta") or {}
    if not isinstance(result_audio, dict):
        raise UnreadableNoteError("笔记记录已损坏，原文件已保留")
    if result_audio or audio:
        saved["audioMeta"] = {**(audio or {}), **result_audio}
    if folder.name.find("__") != folder.name.rfind("__"):
        source_title = saved.get("audioMeta", {}).get("title") or title
        if folder.name not in {f"{_safe_title(value)}__{task_id}" for value in (source_title, task_id, "正在解析视频标题")}:
            raise UnreadableNoteError("目录归属不明确，原文件已保留")
    if transcript is not None or isinstance(result.get("transcript"), dict):
        saved["transcript"] = transcript if transcript is not None else result["transcript"]

    versions, reserved = [], set()
    if directory.is_dir():
        for entry in directory.iterdir():
            if entry.suffix.lower() in (".md", ".json"):
                reserved.add(entry.stem.casefold())
                if not TASK_ID.fullmatch(entry.stem) or entry.suffix != ".md" or entry.is_symlink() or not entry.is_file():
                    continue
                row = {"ver_id": entry.stem, "content": read_text(entry)}
                paired = entry.with_suffix(".json")
                if not paired.is_symlink():
                    structured = read_object(paired)
                    if structured is not None:
                        row["structured"] = structured
                versions.append((entry.stat().st_mtime_ns, row))
    versions = [row for _, row in sorted(versions, key=lambda pair: (-pair[0], pair[1]["ver_id"]))]
    current = read_text(current_file) if current_file.is_file() else result.get("markdown")
    if isinstance(current, str) and current:
        for index, row in enumerate(versions):
            if current in (row["content"], row["content"].replace("../images/", "images/")):
                versions.insert(0, versions.pop(index))
                break
        else:
            # The published body may have survived even if no version file did.
            ver_id = uuid.uuid4().hex
            while ver_id.casefold() in reserved:
                ver_id = uuid.uuid4().hex
            # The caller stages this version with the rest of the import.
            versions.insert(0, {"ver_id": ver_id, "content": current})
    if (status or {}).get("status") in ("SUCCESS", "FAILED"):
        saved["status"] = status["status"]
    elif versions:
        saved["status"] = "SUCCESS"
    return saved, versions, reserved


def stored_for_import(task_id):
    """导入前核对磁盘：返回已有笔记，没有则返回 None；已有内容但读不出来时抛出 UnreadableNoteError。"""
    with LOCK:
        try:
            return get_task(task_id)
        except UnreadableNoteError:
            raise
        except NOTE_READ_ERRORS as exc:
            raise UnreadableNoteError("笔记无法读取，原文件已保留") from exc


def _keep_translations(previous, current):
    """重新生成会写回旧的字幕缓存；原句没变时保留已有译文和翻译进度。"""
    if not isinstance(previous, dict) or not isinstance(current, dict) or current.get("translation"):
        return current
    old, new = previous.get("segments"), current.get("segments")
    if not isinstance(old, list) or not isinstance(new, list) or len(old) != len(new):
        return current
    if not all(isinstance(item, dict) for item in (*old, *new)):
        return current
    if any(str(a.get("text") or "").strip() != str(b.get("text") or "").strip() for a, b in zip(old, new)):
        return current
    merged = [{**b, "translated_text": a["translated_text"]} if a.get("translated_text") else b for a, b in zip(old, new)]
    result = {**current, "segments": merged}
    if isinstance(previous.get("translation"), dict):
        result["translation"] = previous["translation"]
    return result


def save_task(task, staging=None, import_legacy=False, recoverable=False):
    """Merge versions by ID. Import never overwrites a newer server-owned version."""
    task_id = valid_id(task["id"])
    with LOCK:
        if (ROOT / "_tombstones" / f"{task_id}.json").exists():
            raise ValueError("This note was permanently deleted")
        folder, existing = _locate(task_id)
        if existing and import_legacy:
            return _public(existing["task"], updated_at=existing.get("updated_at"), folder=folder)
        title = (task.get("audioMeta") or {}).get("title") or task_id
        recovering = bool(import_legacy and folder and not existing)
        saved, recovered, reserved = _recover_import(folder, task_id, title) if recovering else ({}, [], set())
        if not existing and not folder:
            folder = _note_dir(task_id, create=True, title=title)
        if existing and title != task_id and folder.name in (f"{task_id}__{task_id}", f"正在解析视频标题__{task_id}"):
            target = ROOT / f"{_safe_title(title)}__{task_id}"
            if not target.exists():
                try:
                    folder.rename(target)
                    folder = target
                except OSError:
                    # 目录可能正被占用；改名只为好认，不能让已生成的内容存不下来，下次保存会再试。
                    logger.warning("笔记目录暂时无法改名，沿用原目录 task_id=%s", task_id)
        versions = list(recovered)
        previous = existing["task"] if existing else None
        if previous and isinstance(previous.get("markdown"), list):
            versions = list(previous["markdown"])
        incoming = task.get("markdown") or ""
        if isinstance(incoming, str):
            form = task.get("formData") or (previous or {}).get("formData") or {}
            incoming = ([{"ver_id": uuid.uuid4().hex, "content": incoming,
                          "style": form.get("style") or "", "model_name": form.get("model_name") or "",
                          "created_at": datetime.now(timezone.utc).isoformat()}] if incoming else [])
        known = {v["ver_id"] for v in versions}
        recovered_by_id = {v["ver_id"]: v for v in recovered}
        pending_version_files = [(folder / "versions" / (v["ver_id"] + ".md"), v["content"])
                                 for v in recovered if v["ver_id"].casefold() not in reserved]
        pending_structured_files = []
        helper = _structured_module()
        audio_meta = task.get("audioMeta") or (previous or {}).get("audioMeta") or {}
        form_data = task.get("formData") or (previous or {}).get("formData") or {}
        for item in incoming if recovering else reversed(incoming):
            ver = dict(item)
            ver_id = _version_id(ver.get("ver_id"))
            disk = recovered_by_id.get(ver_id)
            if disk and (disk["content"], disk.get("structured")) == (ver.get("content") or "", ver.get("structured")):
                continue
            if recovering:
                # Also reserve orphan sidecars and linked files; do not replace them.
                while ver_id in known or ver_id.casefold() in reserved:
                    ver_id = uuid.uuid4().hex
                reserved.add(ver_id.casefold())
            elif ver_id in known:
                continue
            raw_content = ver.get("content") or ""
            structured = ver.get("structured") if isinstance(ver.get("structured"), dict) else None
            if helper is not None:
                if structured is not None:
                    structured = helper.normalize_structured_note(
                        structured,
                        fallback_title=title,
                        default_style=ver.get("style") or form_data.get("style") or "tutorial",
                        source_url=str(form_data.get("video_url") or ""),
                        platform=str(audio_meta.get("platform") or form_data.get("platform") or ""),
                        video_id=str(audio_meta.get("video_id") or ""),
                    )
                elif isinstance(raw_content, str) and raw_content.strip():
                    structured = helper.extract_structured_note_json(
                        raw_content,
                        fallback_title=title,
                        default_style=ver.get("style") or form_data.get("style") or "tutorial",
                        source_url=str(form_data.get("video_url") or ""),
                        platform=str(audio_meta.get("platform") or form_data.get("platform") or ""),
                        video_id=str(audio_meta.get("video_id") or ""),
                    )
            if structured is not None and (helper is not None or recovering):
                structured = _copy_structured_images(structured, folder, ver_id, staging, version=True)
                md_text = helper.serialize_structured_note_to_markdown(structured) if helper is not None else raw_content
                content = _copy_images(md_text, folder, ver_id, staging, version=True)
                ver["structured"] = structured
                structured_path = folder / "versions" / f"{ver_id}.json"
                structured_path.parent.mkdir(parents=True, exist_ok=True)
                pending_structured_files.append((structured_path, structured))
            else:
                ver.pop("structured", None)
                content = _copy_images(raw_content, folder, ver_id, staging, version=True)
            if isinstance(ver.get('evidence'), dict):
                ver['evidence'] = _publish_evidence(ver['evidence'], folder, ver_id, staging)
            ver.update(ver_id=ver_id, content=content)
            ver.pop("resource_base", None)
            if recovering:
                versions.append(ver)
            else:
                versions.insert(0, ver)
            known.add(ver_id)
            version_path = folder / "versions" / f"{ver_id}.md"
            version_path.parent.mkdir(parents=True, exist_ok=True)
            pending_version_files.append((version_path, content))
        data = dict(previous or {}, **task)
        data.update(saved)
        data.pop("resource_base", None)
        if previous and "transcript" in task:
            data["transcript"] = _keep_translations(previous.get("transcript"), data.get("transcript"))
        previous_name = (previous or {}).get("note_title")
        if note_naming.is_manual(previous_name) and not note_naming.is_manual(task.get("note_title")):
            # A name the user set is never replaced by automatic naming or imports.
            data["note_title"] = previous_name
        elif not data.get("note_title") or not note_naming.valid_entry(data.get("note_title")):
            data.pop("note_title", None)
        data.update(id=task_id, markdown=versions,
                    archived_at=(previous or {}).get("archived_at"),
                    createdAt=(previous or {}).get("createdAt") or task.get("createdAt") or datetime.now(timezone.utc).isoformat())
        manifest = {"schema_version": 1, "task": data, "updated_at": datetime.now(timezone.utc).isoformat()}
        if recoverable and versions:
            # Persist recovery data before publishing new versions. Never include this file in diagnostics.
            state = _read_json(status_path(task_id, folder))
            publication = _publication_contents(data)
            _atomic_json(folder / '_meta' / 'save-recovery.json', {
                'schema_version': 1, 'task_id': task_id,
                'started_at': state.get('started_at'),
                'request_id': (data.get('formData') or {}).get('request_id'),
                'previous_fingerprint': _task_fingerprint(previous or {}),
                'publication_before': {name: _file_digest(_inside(folder / name, folder)) for name in publication},
                'publication_target': {name: _written_digest(text) for name, text in publication.items()},
                'manifest': manifest,
            })
        for version_path, content in pending_version_files:
            _atomic_text(version_path, content)
        for structured_path, structured_doc in pending_structured_files:
            _atomic_json(structured_path, structured_doc)
        if recoverable and versions:
            _diagnostic(task_id, 'content_saved', target='content')
        if versions and not (recovering and (folder / "笔记.md").is_file()):
            current = versions[0]["content"].replace("../images/", "images/")
            _atomic_text(folder / "笔记.md", current)
        meta = folder / "_meta"
        meta.mkdir(exist_ok=True)
        if not (recovering and (meta / "result.json").is_file()):
            _atomic_json(meta / "result.json", {
                "markdown": versions[0]["content"] if versions else "",
                "transcript": data.get("transcript") or {},
                "audio_meta": data.get("audioMeta") or {},
            })
        # This file is also the generation cache. A metadata-only retry must not
        # overwrite valid transcribed segments with the original empty draft.
        if ("transcript" in task and not recovering) or not (meta / "transcript.json").exists():
            _atomic_json(meta / "transcript.json", data.get("transcript") or {})
        _atomic_json(meta / "manifest.json", manifest)
        if recoverable:
            _diagnostic(task_id, 'index_saved', target='index')
        return _public(data, updated_at=manifest.get("updated_at"), folder=folder)


class NoteEditConflictError(ValueError):
    pass


def _editable_note(task_id, expected_version_id, expected_updated_at=None):
    folder = _note_dir(valid_id(task_id))
    root = ROOT.resolve()
    path = None
    if folder:
        if folder.parent != root or not folder.name.endswith("__" + task_id):
            raise ValueError("笔记目录需要检查")
        path = folder / "_meta" / "manifest.json"
        for target in (folder / "versions", folder / "_meta", path):
            if target.is_symlink() or target.resolve() != target:
                raise ValueError("笔记目录需要检查")
    pending = path is None or not path.is_file()
    if pending:
        path = root / "_pending_deletions" / f"{task_id}.json"
        if path.parent.is_symlink() or path.is_symlink() or path.resolve() != path:
            raise ValueError("笔记目录需要检查")
    if not path.is_file():
        raise FileNotFoundError("笔记不存在")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not manifest:
        raise FileNotFoundError("笔记不存在")
    if manifest.get("deletion_pending"):
        raise ValueError("笔记正在删除，请刷新后重试")
    if pending:
        raise FileNotFoundError("笔记不存在")
    task = manifest["task"]
    if task.get("id") != task_id:
        raise ValueError("笔记标识不匹配")
    if task.get("archived_at"):
        raise ValueError("已归档笔记请先恢复后再编辑")
    raw = task.get("markdown")
    if isinstance(raw, str):
        raw = [{"content": raw}]
    if raw is None:
        raw = []
    if not isinstance(raw, list) or not all(isinstance(v, dict) for v in raw):
        raise ValueError("笔记版本格式错误")
    versions = list(raw)
    current = versions[0].get("ver_id") if versions else None
    # 每次改正文都会换版本号；改名、翻译字幕只更新时间，不算正文冲突。
    changed = (expected_version_id != current if expected_version_id
               else expected_updated_at and expected_updated_at != manifest.get("updated_at"))
    if changed:
        raise NoteEditConflictError("笔记版本已变化，请刷新后再编辑")
    task["markdown"] = versions
    return folder, manifest, versions


def _clean_edit(folder, removed_id, versions):
    if not isinstance(removed_id, str) or not removed_id.startswith("edit-") or not TASK_ID.fullmatch(removed_id):
        return
    if any(str(v.get("ver_id")).casefold() == removed_id.casefold() for v in versions):
        return
    for suffix in (".md", ".json"):
        path = folder / "versions" / (removed_id + suffix)
        try:
            if path.parent.resolve() == path.parent and not path.is_symlink():
                path.unlink(missing_ok=True)
        except (OSError, RuntimeError):
            # Publication already committed; cleanup failure must not invite a retry.
            continue


def _publish_edit(folder, manifest, now, removed_id, *, create):
    task = manifest["task"]
    versions = task["markdown"]
    head = versions[0]
    content = head.get("content")
    if not isinstance(content, str):
        raise ValueError("笔记正文格式错误")
    manifest["updated_at"] = now
    public = _public(task, updated_at=now, folder=folder)
    meta = folder / "_meta"
    result = {"markdown": content, "transcript": task.get("transcript") or {},
              "audio_meta": task.get("audioMeta") or {}}
    writes = []
    if create:
        base = folder / "versions" / head["ver_id"]
        if any(os.path.lexists(base.with_suffix(ext)) for ext in (".md", ".json")):
            raise NoteEditConflictError("笔记版本已变化，请刷新后再编辑")
        writes.append((base.with_suffix(".md"), _atomic_text, content))
        if "structured" in head:
            writes.append((base.with_suffix(".json"), _atomic_json, head["structured"]))
    writes.extend([(folder / "笔记.md", _atomic_text, content.replace("../images/", "images/")),
                   (meta / "result.json", _atomic_json, result)])
    # Keep exact prior bytes, including platform-specific newlines. Manifest is the commit point.
    undo = []
    try:
        for path, writer, value in writes:
            if path.is_symlink():
                raise ValueError("笔记文件需要检查")
            before = path.read_bytes() if path.exists() else None
            writer(path, value)
            undo.append((path, before))
        _atomic_json(meta / "manifest.json", manifest)
    except Exception:
        failed = False
        for path, before in reversed(undo):
            try:
                if before is None:
                    path.unlink(missing_ok=True)
                else:
                    fd, temp = tempfile.mkstemp(prefix=".rollback-", dir=path.parent)
                    try:
                        with os.fdopen(fd, "wb") as backup:
                            backup.write(before)
                            backup.flush()
                            os.fsync(backup.fileno())
                        _replace_note_file(temp, path)
                    finally:
                        Path(temp).unlink(missing_ok=True)
            except OSError:
                failed = True
        if failed:
            raise OSError("保存失败，笔记文件需要检查")
        raise
    _clean_edit(folder, removed_id, versions)
    return public


def save_user_edit(task_id, *, structured=None, markdown=None, expected_version_id=None, expected_updated_at=None):
    with LOCK:
        folder, manifest, versions = _editable_note(task_id, expected_version_id, expected_updated_at)
        if ((structured is None and markdown is None)
                or (structured is not None and not isinstance(structured, dict))
                or (markdown is not None and not isinstance(markdown, str))):
            raise ValueError("请提供结构化笔记或 Markdown 正文")
        task = manifest["task"]
        form = task.get("formData") or {}
        audio = task.get("audioMeta") or {}
        head = versions[0] if versions else {}
        replacing = head.get("source") == "user_edit"
        now = datetime.now(timezone.utc).isoformat()
        version = {key: head.get(key, form.get(key)) for key in ("style", "model_name", "provider_id")}
        version.update(source="user_edit", ver_id=f"edit-{uuid.uuid4().hex[:12]}",
                       base_ver_id=head.get("base_ver_id" if replacing else "ver_id"),
                       created_at=now, updated_at=now)
        if structured is not None:
            helper = _structured_module()
            if not helper:
                raise ValueError("结构化笔记功能不可用")
            normalized = helper.normalize_structured_note(
                structured, fallback_title=audio.get("title") or task_id,
                default_style=version["style"] or "tutorial", source_url=str(form.get("video_url") or ""),
                platform=str(audio.get("platform") or form.get("platform") or ""),
                video_id=str(audio.get("video_id") or ""),
            )
            if not isinstance(normalized, dict):
                raise ValueError("结构化笔记格式错误")
            version["structured"] = normalized
            version["content"] = helper.serialize_structured_note_to_markdown(normalized)
        else:
            version["content"] = str(markdown)
        removed_id = versions.pop(0).get("ver_id") if replacing else None
        versions.insert(0, version)
        return _publish_edit(folder, manifest, now, removed_id, create=True)


def revert_user_edit(task_id, *, expected_version_id=None):
    with LOCK:
        folder, manifest, versions = _editable_note(task_id, expected_version_id)
        if len(versions) < 2 or versions[0].get("source") != "user_edit":
            raise ValueError("当前已是 AI 原版，无需恢复")
        removed = versions.pop(0)
        return _publish_edit(folder, manifest, datetime.now(timezone.utc).isoformat(),
                             removed.get("ver_id"), create=False)


def save_result(task_id, note, staging=None):
    from dataclasses import asdict
    result = asdict(note)
    markdown = result['markdown']
    if result.get('evidence'):
        task = get_task(task_id) or {}
        form = task.get('formData') or {}
        markdown = [{'ver_id': uuid.uuid4().hex, 'content': markdown, 'evidence': result['evidence'],
                     'style': form.get('style') or 'tutorial', 'model_name': form.get('model_name') or '',
                     'provider_id': form.get('provider_id'), 'created_at': datetime.now(timezone.utc).isoformat()}]
    payload = {"id": task_id, "markdown": markdown,
               "transcript": result["transcript"], "audioMeta": result["audio_meta"],
               "status": "SUCCESS"}
    if result.get("note_title_set"):
        payload["note_title"] = result.get("note_title")
    return save_task(payload, staging=staging, recoverable=True)


def _read_json(path):
    try:
        if path.is_file() and path.stat().st_size <= 64 * 1024 * 1024:
            value = json.loads(path.read_text(encoding='utf-8'))
            return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        pass
    return {}


def _task_fingerprint(task):
    ignored = {'status', 'statusMessage', 'last_active_status', 'started_at', 'finished_at',
               'status_updated_at', 'archived_at', 'resource_base'}
    return hashlib.sha256(json.dumps({k: v for k, v in task.items() if k not in ignored},
                                    ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _written_digest(text):
    return hashlib.sha256(text.replace('\n', os.linesep).encode('utf-8')).hexdigest()


def _publication_contents(task):
    content = task['markdown'][0]['content']
    return {'笔记.md': content.replace('../images/', 'images/'),
            '_meta/result.json': json.dumps({'markdown': content, 'transcript': task.get('transcript') or {},
                                             'audio_meta': task.get('audioMeta') or {}}, ensure_ascii=False, indent=2),
            '_meta/transcript.json': json.dumps(task.get('transcript') or {}, ensure_ascii=False, indent=2)}


def _verified_versions(folder, versions, allow_missing_ids=()):
    if not isinstance(versions, list) or not versions:
        return False
    for version in versions:
        if not isinstance(version, dict) or not TASK_ID.fullmatch(str(version.get('ver_id', ''))):
            return False
        content = version.get('content')
        path = _inside(folder / 'versions' / (version['ver_id'] + '.md'), folder)
        if not isinstance(content, str) or not content.strip():
            return False
        if not path.is_file():
            if version['ver_id'] in allow_missing_ids:
                continue
            return False
        if path.read_text(encoding='utf-8') != content:
            return False
        if isinstance(version.get('structured'), dict):
            json_path = _inside(folder / 'versions' / (version['ver_id'] + '.json'), folder)
            if json_path.is_file():
                try:
                    if json.loads(json_path.read_text(encoding='utf-8')) != version['structured']:
                        return False
                except ValueError:
                    return False
            elif version['ver_id'] not in allow_missing_ids:
                return False
    return True


def _recovery_candidate(task_id):
    manifest = _manifest(task_id)
    if not manifest:
        return None, '笔记不存在'
    task = manifest['task']
    public = _public(task)
    if public.get('archived_at'):
        return None, '请先恢复归档笔记'
    if public.get('status') != 'FAILED' or public.get('last_active_status') != 'SAVING':
        return None, '仅保存阶段失败的任务可重试保存'
    folder = _note_dir(task_id)
    journal = _read_json(folder / '_meta' / 'save-recovery.json')
    if journal:
        saved_manifest = journal.get('manifest')
        candidate = saved_manifest.get('task') if isinstance(saved_manifest, dict) else None
        if not isinstance(candidate, dict):
            return None, '保存记录损坏，请保留现场检查'
        if (journal.get('schema_version') != 1 or journal.get('task_id') != task_id or candidate.get('id') != task_id
                or journal.get('started_at') != public.get('started_at')
                or journal.get('request_id') != (task.get('formData') or {}).get('request_id')
                or _task_fingerprint(task) not in (journal.get('previous_fingerprint'), _task_fingerprint(candidate))):
            return None, '保存记录已变化，不能覆盖当前笔记'
        publication = _publication_contents(candidate)
        before, intended = journal.get('publication_before'), journal.get('publication_target')
        if not isinstance(before, dict) or not isinstance(intended, dict) or set(before) != set(publication) or set(intended) != set(publication):
            return None, '保存记录不完整，请保留现场检查'
        for name, text in publication.items():
            expected = _written_digest(text)
            if intended[name] != expected or _file_digest(_inside(folder / name, folder)) not in (before[name], expected):
                return None, '正文或保存文件已修改，不能覆盖现有内容'
        current_ids = {v.get('ver_id') for v in task.get('markdown', []) if isinstance(v, dict)} if isinstance(task.get('markdown'), list) else set()
        pending_ids = {v.get('ver_id') for v in candidate.get('markdown', []) if isinstance(v, dict)} - current_ids
        if not _verified_versions(folder, candidate.get('markdown'), allow_missing_ids=pending_ids):
            return None, '正文文件缺失或已更改，请保留现场检查'
        return candidate, '已有完整结果，可重试保存'
    # Legacy repair requires the current attempt's durable version and all published copies to agree.
    versions = task.get('markdown')
    if not _verified_versions(folder, versions):
        return None, '历史任务缺少完整保存记录'
    latest = versions[0]
    try:
        started = datetime.fromisoformat(public['started_at'])
        created = datetime.fromisoformat(latest['created_at'])
        finished = datetime.fromisoformat(public['finished_at'])
        if not started <= created <= finished:
            return None, '现有正文来自其他生成任务'
        result = _read_json(folder / '_meta' / 'result.json')
        if (result.get('markdown') != latest['content']
                or result.get('transcript') != (task.get('transcript') or {})
                or result.get('audio_meta') != (task.get('audioMeta') or {})
                or (folder / '笔记.md').read_text(encoding='utf-8') != latest['content'].replace('../images/', 'images/')):
            return None, '历史保存结果不一致，请保留现场检查'
    except (OSError, ValueError, KeyError, TypeError):
        return None, '历史任务缺少可核验的保存时间或结果'
    return task, '已核验本次正文与结果，可重试保存'


def save_recovery_summary(task_id):
    with LOCK:
        try:
            candidate, reason = _recovery_candidate(valid_id(task_id))
            return {'available': candidate is not None, 'reason': reason}
        except (OSError, ValueError, KeyError, TypeError):
            return {'available': False, 'reason': '保存现场暂时无法读取，请稍后重试'}


def complete_save_recovery(task_id):
    with LOCK:
        folder = _note_dir(task_id)
        if folder:
            try:
                (folder / '_meta' / 'save-recovery.json').unlink(missing_ok=True)
            except OSError:
                pass
        _discard_finished_result(task_id)


def retry_saved_result(task_id):
    with LOCK:
        candidate, reason = _recovery_candidate(valid_id(task_id))
        if candidate is None:
            raise ValueError(reason)
        folder = _note_dir(task_id)
        versions = candidate['markdown']
        current = versions[0]['content']
        for version in versions:
            path = _inside(folder / 'versions' / (version['ver_id'] + '.md'), folder)
            if not path.is_file():
                _atomic_text(path, version['content'])
            if isinstance(version.get('structured'), dict):
                json_path = _inside(folder / 'versions' / (version['ver_id'] + '.json'), folder)
                if not json_path.is_file():
                    _atomic_json(json_path, version['structured'])
        _atomic_text(folder / '笔记.md', current.replace('../images/', 'images/'))
        _atomic_json(folder / '_meta' / 'result.json', {
            'markdown': current, 'transcript': candidate.get('transcript') or {}, 'audio_meta': candidate.get('audioMeta') or {},
        })
        _atomic_json(folder / '_meta' / 'transcript.json', candidate.get('transcript') or {})
        _diagnostic(task_id, 'content_saved', target='content')
        _atomic_json(folder / '_meta' / 'manifest.json', {
            'schema_version': 1, 'task': dict(candidate, status='SUCCESS'), 'updated_at': datetime.now(timezone.utc).isoformat(),
        })
        _diagnostic(task_id, 'index_saved', target='index')
        write_status(task_id, 'SUCCESS', '已有正文保存完成')
        complete_save_recovery(task_id)
        return get_task(task_id)


def set_status(task_id, status):
    with LOCK:
        folder = _note_dir(task_id)
        manifest = _manifest(task_id, folder)
        if not manifest:
            return
        manifest["task"]["status"] = status
        _atomic_json(folder / "_meta" / "manifest.json", manifest)


class GenerationCancelled(Exception):
    cancelled = True


def request_cancellation(task_id, request_id):
    _atomic_json(status_path(task_id).with_suffix('.cancel.json'), {'request_id': request_id})


def clear_cancellation(task_id):
    path = status_path(task_id).with_suffix('.cancel.json')
    if path.is_file():
        path.unlink()


def check_cancellation(task_id, request_id):
    path = status_path(task_id).with_suffix('.cancel.json')
    if path.is_file() and json.loads(path.read_text(encoding='utf-8')).get('request_id') == request_id:
        raise GenerationCancelled('已取消生成；已发出的请求结束后不再继续处理')


def write_status(task_id, status, message=None, *, cancelled=False):
    """Persist both polling and library snapshots; a new attempt resets progress."""
    active = {"PENDING", "PARSING", "DOWNLOADING", "TRANSCRIBING", "SUMMARIZING", "FORMATTING", "SAVING"}
    try:
        from app.services.note_diagnostics import record_stage
        if status in active:
            record_stage(task_id, status)
    except Exception:
        pass
    with LOCK:
        folder, manifest = _locate(task_id)
        path = status_path(task_id, folder)
        try:
            previous = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            previous = {}
        last = status if status in active else previous.get("last_active_status")
        if not last and previous.get("status") in active:
            last = previous["status"]
        now = datetime.now(timezone.utc).isoformat()
        state = {"status": status, "message": message or "", "status_updated_at": now,
                 "cancelled": cancelled,
                 "started_at": now if status == "PENDING" else previous.get("started_at"),
                 "finished_at": (previous.get("finished_at") or now) if status in ("SUCCESS", "FAILED") else None}
        if last:
            state["last_active_status"] = last
        _atomic_json(path, state)
        if manifest:
            manifest["task"].update(status=status, statusMessage=message or "", last_active_status=last,
                                    cancelled=cancelled)
            manifest["task"].update({key: state[key] for key in ("started_at", "finished_at", "status_updated_at")})
            _atomic_json(folder / "_meta" / "manifest.json", manifest)
        if status not in active:
            try:
                from app.services.note_diagnostics import record_stage
                record_stage(task_id, status)
            except Exception:
                pass
        return state


def update_audio_metadata(task_id, audio_meta):
    """Publish the source title before transcription/model generation completes."""
    if not task_id:
        return
    with LOCK:
        folder = _note_dir(task_id)
        manifest = _manifest(task_id, folder)
        if manifest:
            manifest["task"]["audioMeta"] = dict(manifest["task"].get("audioMeta") or {}, **audio_meta)
            _atomic_json(folder / "_meta" / "manifest.json", manifest)


def set_note_title(task_id, value, *, replace_manual=True):
    """Write the display name. ``value`` is a note_title entry or ``None`` (show the source title)."""
    if not note_naming.valid_entry(value):
        raise ValueError("笔记名称无效")
    with LOCK:
        folder = _note_dir(task_id)
        manifest = _manifest(task_id, folder)
        if not manifest:
            raise FileNotFoundError("笔记不存在")
        if manifest.get("deletion_pending"):
            raise ValueError("笔记正在删除，请刷新后重试")
        task = manifest["task"]
        if not replace_manual and note_naming.is_manual(task.get("note_title")):
            return _public(task, updated_at=manifest.get("updated_at"), folder=folder)
        if value is None:
            task.pop("note_title", None)
        else:
            task["note_title"] = dict(value)
        manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
        _atomic_json(folder / "_meta" / "manifest.json", manifest)
        return _public(task, updated_at=manifest["updated_at"], folder=folder)


def set_archived(task_id, archived, archived_at=None):
    with LOCK:
        folder, manifest = _locate(task_id)
        if not manifest:
            raise FileNotFoundError("Note not imported")
        task = manifest["task"]
        if manifest.get("deletion_pending"):
            raise ValueError("Deletion pending; retry deletion")
        if task.get("status") not in ("SUCCESS", "FAILED"):
            raise ValueError("Running notes cannot be archived")
        task["archived_at"] = (archived_at or datetime.now(timezone.utc).isoformat()) if archived else None
        _atomic_json(folder / "_meta" / "manifest.json", manifest)
        return _public(task, folder=folder)


def asset(task_id, relative):
    folder = _note_dir(task_id)
    if not folder or not _manifest(task_id, folder):
        raise FileNotFoundError("Note not found")
    # Only images are public, even when the relative URL starts in versions/.
    candidate = (folder / relative).resolve()
    images = folder / "images"
    if images.is_symlink():
        raise ValueError("Linked image directory")
    images = images.resolve()
    if not candidate.is_relative_to(images) or candidate.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        raise ValueError("Invalid image path")
    if not candidate.is_file():
        raise FileNotFoundError("Image not found")
    return candidate


def result_path(task_id):
    folder = _note_dir(task_id)
    if folder and _manifest(task_id, folder):
        return folder / "_meta" / "result.json"
    return _inside(ROOT / f"{valid_id(task_id)}.json", ROOT)


def cache_path(task_id, kind, folder=_LOOKUP):
    valid_id(task_id)
    if kind not in ("audio", "transcript", "markdown"):
        raise ValueError("Invalid cache type")
    suffix = ".md" if kind == "markdown" else ".json"
    legacy = ROOT / f"{task_id}_{kind}{suffix}"
    if folder is _LOOKUP:
        folder = _note_dir(task_id)
    current = folder / "_meta" / f"{kind}{suffix}" if folder else None
    return current if current and (current.exists() or not legacy.exists()) else legacy


def status_path(task_id, folder=_LOOKUP):
    valid_id(task_id)
    if folder is _LOOKUP:
        folder = _note_dir(task_id)
    current = folder / "_meta" / "status.json" if folder else None
    legacy = ROOT / f"{task_id}.status.json"
    return current if current and (current.exists() or not legacy.exists()) else legacy


def checkpoint_path(task_id):
    valid_id(task_id)
    return _inside(ROOT / f"{task_id}.gpt.checkpoint.json", ROOT)


def _delete_task_checkpoints(task_id):
    """删除任务专属 GPT 分段检查点及临时写入文件，防 symlink 越界。"""
    removed = []
    base = checkpoint_path(task_id)
    for candidate in (base, base.with_suffix(".tmp")):
        if candidate.is_symlink():
            raise ValueError("Linked checkpoint file; manual inspection required")
        if candidate.exists():
            candidate.unlink(missing_ok=True)
            removed.append(candidate.name)
    return removed


def _discard_finished_result(task_id):
    """正文已保存，留待失败重试用的模型结果不再需要；留着会让下次重新生成拿到旧内容。"""
    try:
        _delete_task_checkpoints(task_id)
    except (OSError, ValueError):
        logger.warning("生成检查点清理失败 task_id=%s", task_id)


def create_draft(task_id, form_data):
    existing = get_task(task_id)
    if existing:
        if existing.get("archived_at"):
            raise ValueError("Archived notes must be restored before regeneration")
        if existing.get("status") == "SUCCESS":
            _discard_finished_result(task_id)
        set_status(task_id, "PENDING")
        return
    source = str(form_data.get("video_url") or "").replace("\\", "/")
    title = Path(unquote(source)).stem if form_data.get("platform") == "local" else "正在解析视频标题"
    save_task({"id": task_id, "status": "PENDING", "markdown": "",
               "audioMeta": {"title": title or "本地视频", "video_id": "", "platform": form_data.get("platform", "")},
               "transcript": {"full_text": "", "segments": []},
               "formData": form_data})


def delete_task(task_id):
    """Keep a retryable manifest on failure; never touch legacy/shared resources."""
    with LOCK:
        task = get_task(task_id)
        if not task:
            if (ROOT / "_tombstones" / f"{valid_id(task_id)}.json").exists():
                _delete_task_checkpoints(task_id)
                return True
            raise FileNotFoundError("Note not found")
        if not task.get("archived_at") or task.get("status") not in ("SUCCESS", "FAILED"):
            raise ValueError("Only archived, inactive notes can be deleted")
        folder = _note_dir(task_id)
        manifest = _manifest(task_id, folder)
        manifest["deletion_pending"] = True
        journal = ROOT / "_pending_deletions" / f"{task_id}.json"
        _atomic_json(journal, manifest)
        if folder and (folder / "_meta").is_dir():
            _atomic_json(folder / "_meta" / "manifest.json", manifest)
        tombstone = ROOT / "_tombstones" / f"{task_id}.json"
        _atomic_json(tombstone, {"id": task_id, "deletion_pending": True})
        from app.services.vector_store import VectorStoreManager
        VectorStoreManager().delete_index(task_id)
        from app.db.video_task_dao import delete_task_by_id
        delete_task_by_id(task_id)
        # Descendant symlinks must never lead deletion outside the task directory.
        if folder:
            for path in folder.rglob("*"):
                if path.is_symlink():
                    raise ValueError("Linked content in note directory; manual inspection required")
            shutil.rmtree(folder)
        _delete_task_checkpoints(task_id)
        _atomic_json(tombstone, {"id": task_id, "deleted_at": datetime.now(timezone.utc).isoformat()})
        journal.unlink(missing_ok=True)
        return True


def clear_restored_tombstones():
    """从备份恢复回来的笔记不再算已删除，否则无法重新生成，也搜不到。"""
    tombstones = ROOT / "_tombstones"
    if not tombstones.is_dir():
        return []
    restored = []
    with LOCK:
        for marker in tombstones.glob("*.json"):
            if marker.is_symlink() or not TASK_ID.fullmatch(marker.stem):
                continue
            state = _read_json(marker)
            # 只有目录删净后才会写入 deleted_at，之后目录又出现即为恢复所得。
            if not state.get("deleted_at") or state.get("deletion_pending"):
                continue
            try:
                folder, manifest = _locate(marker.stem)
                if folder is None or not manifest or manifest.get("deletion_pending"):
                    continue
                marker.unlink()
            except NOTE_READ_ERRORS as exc:
                log_skipped(marker.stem, exc)
                continue
            restored.append(marker.stem)
    return restored


def cleanup_deleted_checkpoints():
    """启动时清理已确认永久删除（已有最终 tombstone）笔记遗留的 GPT 分段检查点。"""
    tombstones = ROOT / "_tombstones"
    if not tombstones.is_dir():
        return []
    removed = []
    with LOCK:
        for marker in tombstones.glob("*.json"):
            task_id = marker.stem
            if marker.is_symlink() or not TASK_ID.fullmatch(task_id):
                continue
            data = _read_json(marker)
            if not data.get("deleted_at") or data.get("deletion_pending"):
                continue
            try:
                if _note_dir(task_id) is not None:
                    continue
            except (OSError, ValueError) as exc:
                log_skipped(task_id, exc)
                continue
            base = _inside(ROOT / f"{task_id}.gpt.checkpoint.json", ROOT)
            for candidate in (base, base.with_suffix(".tmp")):
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                try:
                    candidate.unlink(missing_ok=True)
                    removed.append(candidate.name)
                except OSError:
                    pass
    return removed


def cleanup_completed_runs(temp_root=None):
    """At startup, retry only runs of durable successful notes."""
    temp_root = Path(temp_root or Path("Temp") / "note_jobs")
    if not temp_root.exists():
        return []
    pending = []
    for task_dir in temp_root.iterdir():
        if task_dir.is_symlink() or not task_dir.is_dir() or not TASK_ID.fullmatch(task_dir.name):
            continue
        try:
            task = get_task(task_dir.name)
            status_file = status_path(task_dir.name)
        except NOTE_READ_ERRORS as exc:
            log_skipped(task_dir.name, exc)
            continue
        try:
            status = json.loads(status_file.read_text(encoding="utf-8")) if status_file.exists() else {}
        except (OSError, ValueError):
            status = {}
        if not task or task.get("status") != "SUCCESS" or status.get("status") != "SUCCESS":
            continue
        for run in task_dir.iterdir():
            if run.is_symlink() or not run.is_dir() or not TASK_ID.fullmatch(run.name):
                continue
            if any(path.is_symlink() for path in run.rglob("*")):
                pending.append(str(run))
                continue
            try:
                shutil.rmtree(run)
            except OSError:
                pending.append(str(run))
    return pending


def update_transcript(task_id, change):
    """在锁内读出转写内容，用 change(transcript) 的返回值更新，不触碰正文、版本和更新时间。"""
    valid_id(task_id)
    with LOCK:
        folder = _note_dir(task_id)
        if not folder:
            raise FileNotFoundError("笔记不存在")
        manifest = _manifest(task_id, folder)
        if not manifest:
            raise FileNotFoundError("笔记元数据不存在")
        meta_dir = folder / "_meta"
        meta_dir.mkdir(parents=True, exist_ok=True)
        task = manifest["task"]
        transcript = change(task.get("transcript") or {})
        if not isinstance(transcript, dict):
            raise ValueError("Invalid transcript payload")
        manifest = {**manifest, "task": {**task, "transcript": transcript}}
        _atomic_json(meta_dir / "manifest.json", manifest)
        _atomic_json(meta_dir / "transcript.json", transcript)
        result_path = meta_dir / "result.json"
        if result_path.is_file():
            existing_result = _read_json(result_path)
            existing_result["transcript"] = transcript
            _atomic_json(result_path, existing_result)
        t_cache = cache_path(task_id, "transcript")
        if t_cache.is_file():
            try:
                _atomic_json(t_cache, transcript)
            except OSError:
                pass
        return transcript


def recover_interrupted_runs():
    """No job survives backend restart; keep its data but make retry possible."""
    recovered = []
    with LOCK:
        ROOT.mkdir(parents=True, exist_ok=True)
        found = dict(_records_by_id(skip_finished=True))
        pending = ROOT / "_pending_deletions"
        if pending.exists():
            for path in pending.glob("*.json"):
                if TASK_ID.fullmatch(path.stem) and path.stem not in found:
                    try:
                        found[path.stem] = [_locate(path.stem)]
                    except NOTE_READ_ERRORS as exc:
                        log_skipped(path.stem, exc)
        for note_id, records in found.items():
            if len(records) != 1:
                log_skipped(note_id, ValueError("Duplicate note directories"))
                continue
            try:
                task = _loaded(note_id, *records[0])
            except NOTE_READ_ERRORS as exc:
                log_skipped(note_id, exc)
                continue
            if not task or task.get("status") in ("SUCCESS", "FAILED"):
                continue
            task_id = task["id"]
            try:
                write_status(task_id, "FAILED", "上次生成中断，可在蒸馏队列中继续")
            except NOTE_READ_ERRORS:
                # 单篇写不进去不能拖垮后端启动。
                logger.exception("中断任务标记失败 task_id=%s", task_id)
                continue
            recovered.append(task_id)
    return recovered
