"""Display names for notes.

The source title stays in ``audioMeta.title``; the name shown in the library lives in
``task["note_title"] = {"text", "source", "updated_at"}``. ``source`` is ``ai``,
``clean`` or ``manual``. A manual name is never replaced by automatic naming.

This module imports nothing from ``app`` at load time so it can be tested alone.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MODES = ("ai", "clean", "original")
DEFAULT_MODE = "ai"
SOURCES = ("ai", "clean", "manual")
MAX_NAME_CHARS = 80
CLEAN_MAX_CHARS = 60
AI_MAX_CHARS = 40
# Room for reasoning models (e.g. gpt-oss on Groq) that spend output tokens thinking first.
AI_MAX_TOKENS = 600
CONTEXT_MAX_CHARS = 1500
_LOCK = threading.RLock()

_PLATFORM_SUFFIX = re.compile(
    r"\s*(?:[-_|｜—–]+\s*)?(?:哔哩哔哩\s*[_-]?\s*bilibili|哔哩哔哩|bilibili|YouTube|抖音|快手|小红书|西瓜视频|腾讯视频|优酷|爱奇艺)\s*$",
    re.IGNORECASE,
)
_BRACKETS = re.compile(r"【[^【】]*】|\[[^\[\]]*\]|（[^（）]*）|\([^()]*\)|「[^「」]*」")
_NOISE_WORDS = (
    "合集", "全集", "完整版", "高清", "超清", "蓝光", "1080p", "720p", "4k", "60帧", "60fps", "hdr",
    "中字", "中英字幕", "双语字幕", "熟肉", "生肉", "搬运", "转载", "授权", "官方", "最新", "持续更新",
    "更新中", "建议收藏", "收藏", "必看", "强烈推荐", "推荐", "干货", "无广告", "免费",
)
_HASHTAG = re.compile(r"#[^#\s]+#?")
_EDGE = " \t-_|｜—–~·•:：,，.。、/\\"
_LOCAL_EXT = re.compile(r"\.(?:mp4|mkv|mov|avi|flv|webm|m4v|wmv|mp3|m4a|wav|flac|aac|ogg|pdf|md|txt)$", re.IGNORECASE)
_COPY_SUFFIX = re.compile(r"\s*(?:\(\d{1,2}\)|（\d{1,2}）|副本|-\s*copy)$", re.IGNORECASE)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_PAIRS = (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"), ("《", "》"), ("「", "」"), ("【", "】"))
_NAME_PREFIX = re.compile(r"^(?:标题|笔记标题|title)\s*[:：]\s*", re.IGNORECASE)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _drop_symbols(text: str) -> str:
    # Emoji and pictographs are category So; variation selectors and ZWJ are Mn/Cf.
    return "".join(
        ch for ch in text
        if unicodedata.category(ch) not in ("So", "Cs", "Co")
        and ch not in ("‍", "️", "︎")
    )


def _is_noise_bracket(segment: str) -> bool:
    inner = segment[1:-1].strip().casefold()
    if not inner:
        return True
    return any(word in inner for word in _NOISE_WORDS)


def clean_title(raw: Any, platform: str = "") -> str:
    """Remove platform suffixes, promo brackets, hashtags and emoji; never invents words."""
    original = str(raw or "").strip()
    if not original:
        return ""
    # No NFKC: it would turn Chinese full-width punctuation into ASCII.
    text = _drop_symbols(original)
    if platform == "local":
        text = _LOCAL_EXT.sub("", text)
        text = _COPY_SUFFIX.sub("", text)
        if " " not in text.strip():
            text = re.sub(r"[_]+", " ", text)
    for _ in range(3):
        stripped = _PLATFORM_SUFFIX.sub("", text)
        if stripped == text:
            break
        text = stripped
    text = _HASHTAG.sub(" ", text)
    text = _BRACKETS.sub(lambda m: " " if _is_noise_bracket(m.group(0)) else m.group(0), text)
    parts = [part for part in re.split(r"\s*[|｜]\s*", text) if part.strip()]
    kept = [part for part in parts if not any(word in part.casefold() for word in _NOISE_WORDS)]
    if kept and len(kept) < len(parts):
        text = " | ".join(kept)
    text = re.sub(r"([!！?？~～。.])\1+", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip(_EDGE + "!！")
    if len(text) > CLEAN_MAX_CHARS:
        text = text[:CLEAN_MAX_CHARS].rstrip(_EDGE)
    return text or original[:CLEAN_MAX_CHARS]


def _span_text(spans: Any) -> str:
    if isinstance(spans, list):
        return "".join(str(s.get("text") or "") for s in spans if isinstance(s, dict))
    return str(spans or "")


def note_outline(note: Any, limit: int = CONTEXT_MAX_CHARS) -> str:
    """A short outline built from content that was already generated (no new long call)."""
    lines: list[str] = []
    doc = note if isinstance(note, dict) else None
    if doc is None and isinstance(note, str):
        stripped = note.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
                doc = parsed if isinstance(parsed, dict) else None
            except ValueError:
                doc = None
    if doc is not None and isinstance(doc.get("sections"), list):
        for section in doc["sections"]:
            if not isinstance(section, dict):
                continue
            heading = str(section.get("title") or "").strip()
            if heading:
                lines.append(f"- {heading}")
            for item in (section.get("core_takeaways") or [])[:2]:
                text = _span_text(item.get("spans") if isinstance(item, dict) else item).strip()
                if text:
                    lines.append(f"  · {text[:120]}")
    elif isinstance(note, str):
        paragraph_budget = 3
        for raw_line in note.splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("![", "*Screenshot", "*Content", "```", "|", "> 来源", "来源：")):
                continue
            heading = re.match(r"^#{1,4}\s+(.*)$", line)
            if heading:
                lines.append(f"- {heading.group(1).strip()}")
            elif paragraph_budget > 0:
                lines.append(f"  · {line[:120]}")
                paragraph_budget -= 1
    text = "\n".join(lines)
    return text[:limit]


def build_naming_messages(source_title: str, outline: str, output_language: str = "zh-CN") -> list[dict]:
    language = "与笔记正文使用同一种语言" if output_language == "source" else "使用简体中文（专有名词可保留原文）"
    prompt = (
        "根据下面这篇学习笔记的原视频标题和提纲，为笔记起一个标题。\n"
        f"要求：概括主题和核心收获，像书签名一样好找；不超过 24 个汉字或 10 个英文单词；{language}；"
        "不要书名号、引号、表情、话题标签、平台名，不要以“笔记”二字结尾，不要句末标点；只输出标题本身。\n\n"
        f"原视频标题：{source_title or '（无）'}\n提纲：\n{outline or '（无）'}"
    )
    return [{"role": "user", "content": prompt}]


def sanitize_ai_name(raw: Any) -> Optional[str]:
    text = _THINK.sub("", str(raw or ""))
    text = next((line.strip() for line in text.splitlines() if line.strip()), "")
    text = _NAME_PREFIX.sub("", text)
    text = _drop_symbols(text)
    for _ in range(3):
        before = text
        text = re.sub(r"\s+", " ", text).strip(_EDGE + "!！?？;；*#`")
        for left, right in _PAIRS:
            wrapped = text.count(left) == 2 if left == right else text.count(left) == text.count(right) == 1
            if len(text) > 2 and text.startswith(left) and text.endswith(right) and wrapped:
                text = text[len(left):-len(right)]
        if text == before:
            break
    if len(text) < 2 or len(text) > AI_MAX_CHARS:
        return None
    return text


def _response_text(response: Any) -> str:
    choices = getattr(response, "choices", None)
    if choices:
        choice = choices[0]
        if getattr(choice, "finish_reason", None) not in (None, "stop"):
            return ""
        message = getattr(choice, "message", None)
        return getattr(message, "content", "") or ""
    if isinstance(response, dict):
        choice = (response.get("choices") or [{}])[0]
        if choice.get("finish_reason") not in (None, "stop"):
            return ""
        return str((choice.get("message") or {}).get("content") or "")
    return ""


def ai_name(gpt: Any, source_title: str, note: Any, output_language: str = "zh-CN") -> Optional[str]:
    """One small chat request; no retries, so a rate-limited provider costs at most one call."""
    client = getattr(gpt, "client", None)
    model = getattr(gpt, "model", None)
    if client is None or not model:
        return None
    outline = note_outline(note)
    if not outline:
        return None
    messages = build_naming_messages(source_title, outline, output_language)
    try:
        response = client.chat.completions.create(model=model, messages=messages,
                                                  temperature=0.3, max_tokens=AI_MAX_TOKENS)
    except TypeError:
        response = client.chat.completions.create(model=model, messages=messages)
    return sanitize_ai_name(_response_text(response))


def entry(text: str, source: str) -> dict:
    return {"text": text, "source": source, "updated_at": _now()}


def auto_title(mode: str, *, source_title: str, platform: str = "", gpt: Any = None,
               note: Any = None, output_language: str = "zh-CN") -> Optional[dict]:
    """Return the automatic ``note_title`` entry, or ``None`` to show the source title."""
    if mode == "original":
        return None
    cleaned = clean_title(source_title, platform)
    if mode == "ai" and gpt is not None:
        try:
            name = ai_name(gpt, source_title, note, output_language)
            if name:
                return entry(name, "ai")
        except Exception as exc:
            if getattr(exc, "cancelled", False):
                raise
            # Naming is optional: a 429 or any provider error falls back to the cleaned title.
            logger.warning("笔记自动命名未完成，改用整理后的原标题：%s", type(exc).__name__)
    return entry(cleaned, "clean") if cleaned else None


def validate_manual(text: Any) -> str:
    if not isinstance(text, str):
        raise ValueError("笔记名称必须是文本")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise ValueError("笔记名称不能为空")
    if len(text) > MAX_NAME_CHARS:
        raise ValueError(f"笔记名称最多 {MAX_NAME_CHARS} 字")
    if any(unicodedata.category(c) == "Cc" for c in text):
        raise ValueError("笔记名称不能含控制字符")
    return text


def is_manual(note_title: Any) -> bool:
    return isinstance(note_title, dict) and note_title.get("source") == "manual"


def valid_entry(value: Any) -> bool:
    return (value is None or (isinstance(value, dict) and value.get("source") in SOURCES
            and isinstance(value.get("text"), str) and bool(value["text"].strip())))


# ---------- settings ----------

def settings_path(notes_root: Path) -> Path:
    explicit = os.getenv("NOTE_NAMING_FILE")
    return Path(explicit) if explicit else Path(notes_root).parent / "data" / "note_naming.json"


def read_settings(notes_root: Path) -> dict:
    with _LOCK:
        path = settings_path(notes_root)
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            raw = {}
        mode = raw.get("mode") if isinstance(raw, dict) else None
        return {"mode": mode if mode in MODES else DEFAULT_MODE}


def write_settings(notes_root: Path, changes: Any, atomic_json) -> dict:
    if not isinstance(changes, dict) or changes.get("mode") not in MODES:
        raise ValueError("命名方式无效")
    with _LOCK:
        path = settings_path(notes_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"mode": changes["mode"]}
        atomic_json(path, data)
        return data
