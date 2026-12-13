"""笔记外带集成：写入本地 Obsidian 库，以及通过 AnkiConnect 推送闪卡。

两者都只和用户本机交互：Obsidian 是本地文件夹，AnkiConnect 默认监听 127.0.0.1:8765。
"""
from __future__ import annotations

import os
import re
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


def _file_marker(path: Path) -> Optional[str]:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            head = handle.read(_MARKER_SCAN_BYTES)
    except OSError:
        return None
    if not head.lstrip("﻿").startswith("---"):
        return None
    match = re.search(rf'^{MARKER_KEY}:\s*"?([^"\r\n]+)"?\s*$', head, flags=re.MULTILINE)
    return match.group(1).strip() if match else None


def _find_existing(folder: Path, task_id: str) -> Optional[Path]:
    if not folder.is_dir():
        return None
    for index, path in enumerate(sorted(folder.glob("*.md"))):
        if index >= _MARKER_SCAN_LIMIT:
            break
        if path.is_file() and _file_marker(path) == task_id:
            return path
    return None


def _free_path(folder: Path, stem: str, task_id: str) -> Path:
    candidate = folder / f"{stem}.md"
    counter = 2
    # 同名文件如果不是这篇笔记写的，就换一个名字，绝不覆盖用户自己的笔记
    while candidate.exists() and _file_marker(candidate) != task_id:
        candidate = folder / f"{stem} ({counter}).md"
        counter += 1
    return candidate


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".bilinote-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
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
) -> dict[str, Any]:
    if not task_id or not _TASK_ID_PATTERN.match(task_id):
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

    folder = (vault / _sanitize_subfolder(subfolder)).resolve()
    if folder != vault and vault not in folder.parents:
        raise IntegrationError("子文件夹必须在 Obsidian 库里面")

    existing = _find_existing(folder, task_id)
    target = existing or _free_path(folder, sanitize_name(filename), task_id)
    target = target.resolve()
    if vault not in target.parents:
        raise IntegrationError("目标文件必须在 Obsidian 库里面")

    status = "updated" if target.exists() else "created"
    _atomic_write(target, with_marker(content, task_id))
    return {
        "status": status,
        "path": str(target),
        "relative_path": target.relative_to(vault).as_posix(),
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
