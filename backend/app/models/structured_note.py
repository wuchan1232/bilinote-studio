"""Structured note Schema v1 normalization, extraction, and Markdown serialization."""
from __future__ import annotations

import json
import math
import re
from typing import Any
from urllib.parse import quote, urlencode

SCHEMA_VERSION = 1
VALID_STYLES = ("knowledge", "tutorial")
VALID_EMPHASIS = ("plain", "hl", "ul", "wave", "code")
VALID_ANNOTATION_KINDS = ("why", "case", "pit")
VALID_TABLE_KINDS = ("comparison", "params", "troubleshooting")

ANNOTATION_LABELS = {
    "why": "底层原理",
    "case": "原片案例",
    "pit": "高频避坑",
}

_CONTENT_MARKER_RE = re.compile(
    r"\s*\*?Content-(?:\[(\d+:\d{2}(?::\d{2})?)\]|(\d+:\d{2}(?::\d{2})?))\*?"
)
_ORIGIN_LINK_RE = re.compile(r"\s*\[原片\s*@\s*\d+:\d{2}(?::\d{2})?\]\([^)]+\)")
_TIMECODE_RE = re.compile(r"\b(\d{1,3}:\d{2}(?::\d{2})?)\b")
_HEADING_PREFIX_RE = re.compile(r"^#{1,6}\s*")
_WRAP_HEADER_KEYWORDS = (
    "作用", "后果", "原因", "处理", "动作", "解决", "场景", "适用",
    "局限", "限制", "缺点", "特点", "说明", "描述", "细节", "注意事项", "建议",
)
_NUMERIC_UNIT_RE = re.compile(
    r"^\s*(?:约|至少|不超过|小于|大于|比.{1,6}短|比.{1,6}长|CPU核数|[<>≤≥~±]?\s*\d+(?:\.\d+)?)\s*"
    r"(?:ms|s|秒|分钟|小时|h|min|%|px|pt|mm|cm|m|GB|MB|KB|B|核|倍|次|个|条|行|×.*)?\s*$",
    re.IGNORECASE,
)


def format_timecode(seconds: int | float | None) -> str:
    if seconds is None or not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return "00:00"
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def parse_timecode_seconds(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if math.isfinite(value) and value >= 0:
            return int(round(value))
        return None
    if not isinstance(value, str):
        return None
    match = _TIMECODE_RE.search(value.strip())
    if not match:
        return None
    parts = [int(part) for part in match.group(1).split(":")]
    if len(parts) == 2:
        minutes, secs = parts
        if secs >= 60:
            return None
        return minutes * 60 + secs
    if len(parts) == 3:
        hours, minutes, secs = parts
        if minutes >= 60 or secs >= 60:
            return None
        return hours * 3600 + minutes * 60 + secs
    return None


def _strip_inline_time_markers(text: str) -> str:
    cleaned = _ORIGIN_LINK_RE.sub("", text)
    cleaned = _CONTENT_MARKER_RE.sub("", cleaned)
    return cleaned


def _normalize_style(style: Any, fallback: str = "tutorial") -> str:
    if style in VALID_STYLES:
        return style
    legacy_knowledge = {"academic", "xiaohongshu", "life_journal", "business", "meeting_minutes"}
    if style in legacy_knowledge:
        return "knowledge"
    return fallback if fallback in VALID_STYLES else "tutorial"


def _normalize_emphasis(raw: Any) -> str:
    if not isinstance(raw, str):
        return "plain"
    low = raw.strip().lower()
    alias = {
        "plain": "plain",
        "text": "plain",
        "normal": "plain",
        "hl": "hl",
        "highlight": "hl",
        "bold": "hl",
        "strong": "hl",
        "ul": "ul",
        "underline": "ul",
        "wave": "wave",
        "wavy": "wave",
        "risk": "wave",
        "warning": "wave",
        "code": "code",
        "mono": "code",
        "inline_code": "code",
    }
    return alias.get(low, "plain")


def _normalize_spans(raw: Any, valid_anno_ids: set[str] | None = None) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        items: list[Any] = [{"text": raw, "emphasis": "plain"}]
    elif isinstance(raw, dict):
        items = [raw]
    elif isinstance(raw, list):
        items = raw
    else:
        return []

    spans: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, str):
            text = _strip_inline_time_markers(item)
            if text:
                spans.append({"text": text, "emphasis": "plain", "annotation_id": None})
            continue
        if not isinstance(item, dict):
            continue
        raw_text = item.get("text")
        if raw_text is None:
            raw_text = item.get("content") or ""
        text = _strip_inline_time_markers(str(raw_text))
        if not text and not item.get("annotation_id"):
            continue
        emphasis = _normalize_emphasis(
            item.get("emphasis") or item.get("style") or ("code" if item.get("code") else "hl" if item.get("bold") else "plain")
        )
        anno_id = item.get("annotation_id") or item.get("anno_id")
        if not isinstance(anno_id, str) or not anno_id.strip():
            anno_id = None
        else:
            anno_id = anno_id.strip()
            if valid_anno_ids is not None and anno_id not in valid_anno_ids:
                anno_id = None
        spans.append({"text": text, "emphasis": emphasis, "annotation_id": anno_id})
    return spans


def _spans_plain_text(spans: list[dict[str, Any]]) -> str:
    return "".join(str(span.get("text") or "") for span in spans).strip()


def _normalize_time_ranges(raw_ranges: Any, annotations: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    items = raw_ranges if isinstance(raw_ranges, list) else ([raw_ranges] if raw_ranges else [])
    for item in items:
        start: int | None = None
        end: int | None = None
        if isinstance(item, dict):
            start = parse_timecode_seconds(item.get("start") if "start" in item else item.get("time"))
            end = parse_timecode_seconds(item.get("end"))
        elif isinstance(item, (list, tuple)) and item:
            start = parse_timecode_seconds(item[0])
            end = parse_timecode_seconds(item[1]) if len(item) > 1 else None
        else:
            start = parse_timecode_seconds(item)
        if start is None:
            continue
        if end is None or end < start:
            end = start
        key = (start, end)
        if key in seen:
            continue
        seen.add(key)
        normalized.append({"start": start, "end": end, "label": format_timecode(start)})

    if not normalized and annotations:
        for anno in annotations:
            ts = anno.get("timestamp")
            if isinstance(ts, int) and (ts, ts) not in seen:
                seen.add((ts, ts))
                normalized.append({"start": ts, "end": ts, "label": format_timecode(ts)})

    normalized.sort(key=lambda item: (item["start"], item["end"]))
    return normalized


def _normalize_annotations(raw: Any, section_index: int) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    kind_alias = {
        "why": "why",
        "reason": "why",
        "principle": "why",
        "底层原理": "why",
        "原理": "why",
        "case": "case",
        "example": "case",
        "metaphor": "case",
        "案例": "case",
        "原片案例": "case",
        "举例": "case",
        "pit": "pit",
        "pitfall": "pit",
        "warning": "pit",
        "tip": "pit",
        "避坑": "pit",
        "踩坑": "pit",
    }
    annotations: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            continue
        full = str(item.get("full_detail") or item.get("detail") or item.get("content") or item.get("text") or "").strip()
        hint = str(item.get("short_hint") or item.get("hint") or item.get("summary") or "").strip()
        if not full and not hint:
            continue
        if not full:
            full = hint
        if not hint:
            hint = full[:28] + ("…" if len(full) > 28 else "")
        raw_id = str(item.get("id") or f"s{section_index}-a{idx}").strip()
        anno_id = raw_id or f"s{section_index}-a{idx}"
        while anno_id in seen_ids:
            anno_id = f"{anno_id}_{idx}"
        seen_ids.add(anno_id)
        raw_kind = str(item.get("kind") or item.get("type") or "why").strip().lower()
        kind = kind_alias.get(raw_kind, "why")
        ts = parse_timecode_seconds(item.get("timestamp") if item.get("timestamp") is not None else item.get("time"))
        annotations.append({
            "id": anno_id,
            "kind": kind,
            "short_hint": hint,
            "full_detail": full,
            "timestamp": ts,
            "timestamp_label": f"原片 {format_timecode(ts)}" if ts is not None else "",
        })
    return annotations


def _infer_column_modes(columns: list[str], rows: list[list[list[dict[str, Any]]]]) -> list[str]:
    modes: list[str] = []
    for col_idx, header in enumerate(columns):
        if any(keyword in header for keyword in _WRAP_HEADER_KEYWORDS):
            modes.append("wrap")
            continue
        col_cells = [row[col_idx] for row in rows if col_idx < len(row)]
        texts = [_spans_plain_text(cell) for cell in col_cells if _spans_plain_text(cell)]
        if not texts:
            modes.append("nowrap" if col_idx == 0 and len(header) <= 16 else "wrap")
            continue
        avg_len = sum(len(t) for t in texts) / len(texts)
        max_len = max(len(t) for t in texts)
        all_code_or_unit = all(
            (all(span.get("emphasis") == "code" for span in cell if span.get("text"))
             or bool(_NUMERIC_UNIT_RE.match(_spans_plain_text(cell))))
            for cell in col_cells if _spans_plain_text(cell)
        )
        if all_code_or_unit or (col_idx == 0 and max_len <= 24) or avg_len <= 12:
            modes.append("nowrap")
        else:
            modes.append("wrap")
    return modes


def _normalize_table(raw: dict[str, Any], valid_anno_ids: set[str]) -> dict[str, Any] | None:
    raw_cols = raw.get("columns") or raw.get("headers") or []
    if not isinstance(raw_cols, list) or not raw_cols:
        return None
    # Hard guardrail: max 4 columns to keep side-by-side layout readable.
    columns = [str(col).strip() for col in raw_cols[:4] if str(col).strip()]
    if not columns:
        return None
    col_count = len(columns)

    raw_rows = raw.get("rows") or []
    if not isinstance(raw_rows, list) or not raw_rows:
        return None
    rows: list[list[list[dict[str, Any]]]] = []
    for raw_row in raw_rows:
        if not isinstance(raw_row, list):
            continue
        cells: list[list[dict[str, Any]]] = []
        for idx in range(col_count):
            cell_raw = raw_row[idx] if idx < len(raw_row) else ""
            spans = _normalize_spans(cell_raw, valid_anno_ids)
            if not spans:
                spans = [{"text": "—", "emphasis": "plain", "annotation_id": None}]
            cells.append(spans)
        rows.append(cells)
    if not rows:
        return None

    kind = raw.get("table_kind")
    if kind not in VALID_TABLE_KINDS:
        kind = "params"
    raw_modes = raw.get("column_modes")
    if isinstance(raw_modes, list) and len(raw_modes) >= col_count and all(m in ("nowrap", "wrap") for m in raw_modes[:col_count]):
        column_modes = list(raw_modes[:col_count])
    else:
        column_modes = _infer_column_modes(columns, rows)
    return {
        "type": "table",
        "table_kind": kind,
        "columns": columns,
        "column_modes": column_modes,
        "rows": rows,
    }


def _normalize_checklist(raw: dict[str, Any], valid_anno_ids: set[str]) -> dict[str, Any] | None:
    raw_items = raw.get("items") or raw.get("checks") or []
    if not isinstance(raw_items, list) or not raw_items:
        return None
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, raw_item in enumerate(raw_items, 1):
        checked = False
        raw_id = ""
        if isinstance(raw_item, dict):
            spans = _normalize_spans(
                raw_item.get("spans") if raw_item.get("spans") is not None else (raw_item.get("text") or raw_item.get("label") or raw_item.get("content")),
                valid_anno_ids,
            )
            checked = bool(raw_item.get("checked"))
            raw_id = str(raw_item.get("id") or "").strip()
        else:
            spans = _normalize_spans(raw_item, valid_anno_ids)
        if not spans or not _spans_plain_text(spans):
            continue
        item_id = raw_id or f"c{idx}"
        while item_id in seen_ids:
            item_id = f"{item_id}_{idx}"
        seen_ids.add(item_id)
        items.append({"id": item_id, "spans": spans, "checked": checked})
    if not items:
        return None
    title = _strip_inline_time_markers(str(raw.get("title") or "").strip())
    return {
        "type": "checklist",
        "title": title,
        "items": items,
    }


_INLINE_MARK_RE = re.compile(r"`([^`\n]+)`|\*\*([^*\n]+)\*\*")
_OPTIONAL_HEAD_RE = re.compile(r"^\s*(?:[（(]\s*可选\s*[)）]|可选\s*[：:])\s*")
_OPTIONAL_TAIL_RE = re.compile(r"\s*[（(]\s*可选\s*[)）]\s*$")
_ACTION_NUMBER_RE = re.compile(r"^\s*(?:第\s*[一二三四五六七八九十\d]+\s*步\s*[：:，,、.]?|\d{1,3}\s*[.、)）](?!\d))\s*")
STEP_TEXT_FIELDS = ("caution", "expect", "fallback")
STEP_LABELS = {"caution": "注意", "expect": "应看到", "fallback": "没成功", "unclear": "待核对"}


def _normalize_step_spans(raw: Any, valid_anno_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """步骤文字允许模型用反引号和 ** 写强调，比逐段写 spans 省一半以上输出。"""
    spans: list[dict[str, Any]] = []
    for span in _normalize_spans(raw, valid_anno_ids):
        text = span["text"]
        if span["emphasis"] != "plain" or not _INLINE_MARK_RE.search(text):
            spans.append(span)
            continue
        pos = 0
        pieces: list[tuple[str, str]] = []
        for match in _INLINE_MARK_RE.finditer(text):
            if match.start() > pos:
                pieces.append((text[pos:match.start()], "plain"))
            pieces.append((match.group(1), "code") if match.group(1) else (match.group(2), "hl"))
            pos = match.end()
        if pos < len(text):
            pieces.append((text[pos:], "plain"))
        for index, (piece, emphasis) in enumerate(pieces):
            spans.append({"text": piece, "emphasis": emphasis,
                          "annotation_id": span["annotation_id"] if index == len(pieces) - 1 else None})
    return spans


def _normalize_params(raw: Any) -> list[dict[str, str]]:
    if isinstance(raw, dict):
        raw = [raw] if "name" in raw or "value" in raw else [{"name": k, "value": v} for k, v in raw.items()]
    if isinstance(raw, str):
        raw = [raw]
    params: list[dict[str, str]] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            name, value = item.get("name") or item.get("label"), item.get("value")
        elif isinstance(item, (list, tuple)) and item:
            name, value = item[0], item[1] if len(item) > 1 else ""
        elif isinstance(item, str):
            name, _, value = re.sub(r"^([^=：:]{1,40})\s*[=：:]\s*", r"\1\0", item, count=1).partition("\0")
        else:
            continue
        clean = lambda v: _strip_inline_time_markers("" if v is None else str(v)).replace("`", "").strip()
        name, value = clean(name), clean(value)
        if name or value:
            params.append({"name": name if value else "", "value": value or name})
    return params


def _normalize_shot(raw: Any, fallback_ts: int | None) -> dict[str, Any] | None:
    """true 表示这一步要配图，具体画面由程序在步骤的时间范围内选。"""
    if raw is True:
        raw = {}
    elif isinstance(raw, str):
        raw = {"timestamp": raw} if parse_timecode_seconds(raw) is not None else {"caption": raw}
    if not isinstance(raw, dict):
        return None
    ts = parse_timecode_seconds(raw.get("timestamp") if raw.get("timestamp") is not None else raw.get("time"))
    image_url = str(raw.get("image_url") or "").strip()
    if ts is None:
        ts = fallback_ts
    if ts is None and not image_url:
        return None
    ts = ts or 0
    return {"timestamp": ts, "label": str(raw.get("label") or format_timecode(ts)),
            "caption": str(raw.get("caption") or "").strip(), "image_url": image_url}


def _normalize_step(raw: Any, valid_anno_ids: set[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        raw = {"action": raw}
    action = _normalize_step_spans(raw.get("action") or raw.get("spans") or raw.get("text"), valid_anno_ids)
    marked_optional = False
    if action:
        action[0]["text"] = _ACTION_NUMBER_RE.sub("", action[0]["text"], count=1)
        # 界面会给可选步骤加标记，正文里再写一遍就重复了。
        for span, pattern in ((action[0], _OPTIONAL_HEAD_RE), (action[-1], _OPTIONAL_TAIL_RE)):
            span["text"], hits = pattern.subn("", span["text"], count=1)
            marked_optional = marked_optional or hits > 0
        action = [span for span in action if span["text"] or span["annotation_id"]]
    if not _spans_plain_text(action):
        return None
    start = parse_timecode_seconds(raw.get("start") if raw.get("start") is not None else raw.get("timestamp"))
    end = parse_timecode_seconds(raw.get("end"))
    if start is None:
        start, end = end, None
    if start is not None and (end is None or end < start):
        end = start
    step: dict[str, Any] = {"id": str(raw.get("id") or "").strip(), "action": action, "start": start, "end": end}
    params = _normalize_params(raw.get("params"))
    if params:
        step["params"] = params
    code = raw.get("code")
    if isinstance(code, str):
        code = {"code": code}
    if isinstance(code, dict) and str(code.get("code") or "").strip():
        step["code"] = {"language": str(code.get("language") or raw.get("language") or "").strip(),
                        "code": str(code["code"]).strip("\n")}
    for field in STEP_TEXT_FIELDS:
        spans = _normalize_step_spans(raw.get(field), valid_anno_ids)
        if _spans_plain_text(spans):
            step[field] = spans
    shot = _normalize_shot(raw.get("screenshot"), end)
    if shot:
        step["screenshot"] = shot
    if raw.get("optional") is True or marked_optional:
        step["optional"] = True
    unclear = raw.get("unclear")
    if isinstance(unclear, str) and _strip_inline_time_markers(unclear).strip():
        step["unclear"] = _strip_inline_time_markers(unclear).strip()[:200]
    return step


def _normalize_steps_block(raw: dict[str, Any], valid_anno_ids: set[str]) -> dict[str, Any] | None:
    raw_items = raw.get("items") or raw.get("steps") or []
    items = [step for step in (_normalize_step(item, valid_anno_ids)
                               for item in (raw_items if isinstance(raw_items, list) else [])) if step]
    if not items:
        return None
    block: dict[str, Any] = {"type": "steps", "items": items}
    variant = _strip_inline_time_markers(str(raw.get("variant") or raw.get("title") or "")).strip()
    if variant:
        block["variant"] = variant
    return block


def _normalize_task(raw: Any) -> dict[str, Any] | None:
    """开工卡：做出来是什么、要准备什么、成品图。"""
    if not isinstance(raw, dict):
        return None
    goal = _strip_inline_time_markers(str(raw.get("goal") or "")).strip()
    raw_needs = raw.get("needs")
    needs: list[str] = []
    for item in raw_needs if isinstance(raw_needs, list) else ([raw_needs] if raw_needs else []):
        text = item if isinstance(item, str) else (_spans_plain_text(_normalize_spans(item)) if item else "")
        text = _strip_inline_time_markers(text).replace("`", "").strip()
        if text and text not in needs:
            needs.append(text)
    image = _normalize_shot(raw.get("image"), None)
    task: dict[str, Any] = {}
    if goal:
        task["goal"] = goal
    if needs:
        task["needs"] = needs
    if image:
        task["image"] = image
    return task or None


def _normalize_gaps(raw: Any) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        start, end = parse_timecode_seconds(item.get("start")), parse_timecode_seconds(item.get("end"))
        if start is None or end is None or end <= start:
            continue
        gaps.append({"id": f"gap-{start}", "start": start, "end": end, "text": str(item.get("text") or "").strip()[:200]})
    return gaps


def iter_steps(doc: dict[str, Any]):
    """按阅读顺序给出 (章节, 步骤块, 步骤)。"""
    for section in doc.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for block in section.get("blocks") or []:
            if isinstance(block, dict) and block.get("type") == "steps":
                for step in block.get("items") or []:
                    if isinstance(step, dict):
                        yield section, block, step


def _assign_step_ids(sections: list[dict[str, Any]]) -> None:
    """勾选进度按步骤编号保存，编号必须全篇唯一且重新保存后不变。"""
    used: set[str] = set()
    steps = [step for _, _, step in iter_steps({"sections": sections})]
    for step in steps:
        if step["id"] in used:
            step["id"] = ""
        used.add(step["id"])
    number = 0
    for step in steps:
        while not step["id"]:
            number += 1
            if f"st-{number}" not in used:
                step["id"] = f"st-{number}"
                used.add(step["id"])


def step_plain_lines(step: dict[str, Any]) -> list[str]:
    """一步的纯文本，供搜索、问答和朗读共用。"""
    lines = [_spans_plain_text(step.get("action") or [])]
    params = [f"{p['name']}：{p['value']}" if p.get("name") else str(p.get("value") or "")
              for p in step.get("params") or [] if isinstance(p, dict)]
    if params:
        lines.append("；".join(params))
    for field in STEP_TEXT_FIELDS:
        text = _spans_plain_text(step.get(field) or [])
        if text:
            lines.append(f"{STEP_LABELS[field]}：{text}")
    code = step.get("code")
    if isinstance(code, dict) and code.get("code"):
        lines.append(str(code["code"]))
    return [line for line in lines if line]


def steps_plain_text(block: dict[str, Any]) -> str:
    parts = [str(block.get("variant") or "").strip()]
    parts += ["\n".join(step_plain_lines(step)) for step in block.get("items") or [] if isinstance(step, dict)]
    return "\n".join(part for part in parts if part)


def structured_image_slots(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """笔记里所有带 image_url 的位置：章节截图、步骤截图、成品图。"""
    slots: list[dict[str, Any]] = []
    task = doc.get("task")
    if isinstance(task, dict) and isinstance(task.get("image"), dict):
        slots.append(task["image"])
    for section in doc.get("sections") or []:
        for block in (section.get("blocks") or []) if isinstance(section, dict) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "screenshot":
                slots.append(block)
            elif block.get("type") == "steps":
                slots.extend(step["screenshot"] for step in block.get("items") or []
                             if isinstance(step, dict) and isinstance(step.get("screenshot"), dict))
    return slots


def _normalize_block(raw: Any, valid_anno_ids: set[str]) -> dict[str, Any] | None:
    if isinstance(raw, str):
        spans = _normalize_spans(raw, valid_anno_ids)
        return {"type": "paragraph", "spans": spans} if spans else None
    if not isinstance(raw, dict):
        return None
    btype = str(raw.get("type") or "paragraph").strip().lower()
    if btype == "paragraph":
        spans = _normalize_spans(raw.get("spans") or raw.get("text") or raw.get("content"), valid_anno_ids)
        return {"type": "paragraph", "spans": spans} if spans else None
    if btype == "table":
        return _normalize_table(raw, valid_anno_ids)
    if btype in ("checklist", "task_list", "check_list", "env_checklist"):
        return _normalize_checklist(raw, valid_anno_ids)
    if btype in ("steps", "step_list", "procedure"):
        return _normalize_steps_block(raw, valid_anno_ids)
    if btype in ("flow_chain", "chain", "flow"):
        raw_steps = raw.get("steps") or raw.get("items") or []
        if isinstance(raw_steps, str):
            raw_steps = [raw_steps]
        steps = [s for s in (_normalize_spans(step, valid_anno_ids) for step in raw_steps) if s]
        if len(steps) == 1:
            plain_step = _spans_plain_text(steps[0])
            split_parts = [p.strip() for p in re.split(r"\s*(?:->|→|➡|=>)\s*", plain_step) if p.strip()]
            if len(split_parts) >= 2:
                steps = [[{"text": part, "emphasis": "plain", "annotation_id": None}] for part in split_parts]
        if len(steps) >= 2:
            return {"type": "flow_chain", "steps": steps}
        if len(steps) == 1:
            return {"type": "paragraph", "spans": steps[0]}
        return None
    if btype in ("list", "ordered_list", "bullet_list"):
        raw_items = raw.get("items") or []
        items = [s for s in (_normalize_spans(item, valid_anno_ids) for item in raw_items) if s]
        if not items:
            return None
        ordered = bool(raw.get("ordered")) or btype == "ordered_list"
        return {"type": "list", "ordered": ordered, "items": items}
    if btype in ("code_block", "code"):
        code = str(raw.get("code") or raw.get("content") or "").strip("\n")
        if not code.strip():
            return None
        return {"type": "code_block", "language": str(raw.get("language") or raw.get("lang") or "").strip(), "code": code}
    if btype == "screenshot":
        ts = parse_timecode_seconds(raw.get("timestamp") if raw.get("timestamp") is not None else raw.get("time"))
        if ts is None:
            ts = parse_timecode_seconds(raw.get("marker"))
        if ts is None and not raw.get("image_url"):
            return None
        ts_val = ts if ts is not None else 0
        return {
            "type": "screenshot",
            "timestamp": ts_val,
            "label": str(raw.get("label") or format_timecode(ts_val)),
            "caption": str(raw.get("caption") or "").strip(),
            "image_url": str(raw.get("image_url") or "").strip(),
        }
    return None


def _normalize_quiz(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, list):
        for candidate in raw:
            normalized = _normalize_quiz(candidate)
            if normalized is not None:
                return normalized
        return None
    if not isinstance(raw, dict):
        return None
    full_q = str(raw.get("full_question") or raw.get("question") or "").strip()
    short_q = str(raw.get("short_prompt") or raw.get("short") or "").strip()
    explanation = str(raw.get("explanation") or raw.get("answer_explanation") or "").strip()
    raw_opts = raw.get("options") or []
    if not isinstance(raw_opts, list) or len(raw_opts) < 2 or not full_q or not explanation:
        return None
    options: list[dict[str, str]] = []
    keys = ("A", "B", "C", "D")
    for idx, opt in enumerate(raw_opts[:4]):
        if isinstance(opt, dict):
            key = str(opt.get("key") or keys[idx]).strip().upper()[:1] or keys[idx]
            text = _strip_inline_time_markers(str(opt.get("text") or opt.get("label") or "").strip())
        elif isinstance(opt, str):
            key = keys[idx]
            text = _strip_inline_time_markers(opt.strip())
        else:
            continue
        if text:
            options.append({"key": key, "text": text})
    if len(options) < 2:
        return None
    valid_keys = {opt["key"] for opt in options}
    raw_answer = str(raw.get("correct_key") or raw.get("answer") or "").strip()
    cleaned_answer = _strip_inline_time_markers(raw_answer)
    correct_key = ""
    # 1. 优先精确匹配完整选项正文，避免以 A/B/C/D 开头的正文（如 "API 批量合并"）与选项标号碰撞。
    for opt in options:
        if cleaned_answer and opt["text"] == cleaned_answer:
            correct_key = opt["key"]
            break
    # 2. 仅当 answer 明确为独立标号或带分隔符标号（如 "B"、"B."、"B、"）时按标号解析。
    if not correct_key and raw_answer:
        key_match = re.match(r"^([A-Da-d])(?:\s*$|\s*[.:：、\)）])", raw_answer)
        if key_match and key_match.group(1).upper() in valid_keys:
            correct_key = key_match.group(1).upper()
    # 3. 仍未命中时仅在唯一子串匹配时采纳，存在多个候选（歧义）则放弃。
    if not correct_key and cleaned_answer:
        partial_hits = [
            opt["key"]
            for opt in options
            if cleaned_answer in opt["text"] or opt["text"] in cleaned_answer
        ]
        if len(partial_hits) == 1:
            correct_key = partial_hits[0]
    if not correct_key:
        return None
    if not short_q:
        short_q = full_q[:24] + ("…" if len(full_q) > 24 else "")
    elif len(short_q) > 30:
        short_q = short_q[:29] + "…"
    return {
        "short_prompt": short_q,
        "full_question": _strip_inline_time_markers(full_q),
        "options": options,
        "correct_key": correct_key,
        "explanation": _strip_inline_time_markers(explanation),
    }


def _reconcile_section_annotations(section: dict[str, Any]) -> None:
    annotations = section.get("annotations") or []
    if not annotations:
        return
    valid_ids = {anno["id"] for anno in annotations}
    referenced: set[str] = set()

    def scan_spans(spans: list[dict[str, Any]]) -> None:
        for span in spans:
            anno_id = span.get("annotation_id")
            if anno_id in valid_ids:
                referenced.add(anno_id)
            else:
                span["annotation_id"] = None

    for item in section.get("core_takeaways") or []:
        scan_spans(item.get("spans") or [])
    for block in section.get("blocks") or []:
        if block["type"] == "paragraph":
            scan_spans(block["spans"])
        elif block["type"] == "list":
            for item in block["items"]:
                scan_spans(item)
        elif block["type"] == "checklist":
            for item in block["items"]:
                scan_spans(item.get("spans") or [])
        elif block["type"] == "flow_chain":
            for step in block["steps"]:
                scan_spans(step)
        elif block["type"] == "steps":
            for step in block["items"]:
                for field in ("action", *STEP_TEXT_FIELDS):
                    scan_spans(step.get(field) or [])
        elif block["type"] == "table":
            for row in block["rows"]:
                for cell in row:
                    scan_spans(cell)

    unreferenced = [anno for anno in annotations if anno["id"] not in referenced]
    if not unreferenced:
        return

    # Attach dangling annotations to the last textual block rather than dropping valid evidence.
    target_spans: list[dict[str, Any]] | None = None
    for block in reversed(section.get("blocks") or []):
        if block["type"] == "paragraph" and block.get("spans"):
            target_spans = block["spans"]
            break
        if block["type"] == "steps":
            target_spans = block["items"][-1]["action"]
            break
    if target_spans is None:
        takeaways = section.get("core_takeaways") or []
        if takeaways and takeaways[-1].get("spans"):
            target_spans = takeaways[-1]["spans"]
    if target_spans is None:
        fallback_spans: list[dict[str, Any]] = []
        section["blocks"].append({"type": "paragraph", "spans": fallback_spans})
        target_spans = fallback_spans

    for anno in unreferenced:
        if target_spans and not target_spans[-1].get("annotation_id"):
            target_spans[-1]["annotation_id"] = anno["id"]
        else:
            target_spans.append({"text": "", "emphasis": "plain", "annotation_id": anno["id"]})


def normalize_structured_note(
    raw: dict[str, Any],
    *,
    fallback_title: str = "",
    default_style: str = "tutorial",
    source_url: str = "",
    platform: str = "",
    video_id: str = "",
) -> dict[str, Any]:
    raw_sections = raw.get("sections") if isinstance(raw, dict) else None
    if not isinstance(raw_sections, list):
        raw_sections = []

    sections: list[dict[str, Any]] = []
    for idx, sec in enumerate(raw_sections, 1):
        if not isinstance(sec, dict):
            continue
        raw_title = _HEADING_PREFIX_RE.sub("", _strip_inline_time_markers(str(sec.get("title") or "").strip())).strip()
        title = raw_title or f"要点 {idx}"
        level = 3 if sec.get("level") == 3 else 2
        annotations = _normalize_annotations(sec.get("annotations"), idx)
        valid_anno_ids = {anno["id"] for anno in annotations}
        time_ranges = _normalize_time_ranges(sec.get("time_ranges") or sec.get("timestamps"), annotations)

        takeaways: list[dict[str, Any]] = []
        raw_takeaways = sec.get("core_takeaways") or []
        if isinstance(raw_takeaways, list):
            for tk in raw_takeaways[:2]:
                spans = _normalize_spans(tk.get("spans") if isinstance(tk, dict) else tk, valid_anno_ids)
                if spans:
                    takeaways.append({"spans": spans})

        blocks: list[dict[str, Any]] = []
        for raw_block in sec.get("blocks") or []:
            block = _normalize_block(raw_block, valid_anno_ids)
            if block is not None:
                blocks.append(block)

        outcome = _strip_inline_time_markers(str(sec.get("outcome") or "")).replace("`", "").strip()
        if not takeaways and not blocks:
            continue

        sec_id = str(sec.get("id") or f"sec-{idx}").strip() or f"sec-{idx}"
        section_obj: dict[str, Any] = {
            "id": sec_id,
            "title": title,
            "level": level,
            "time_ranges": time_ranges,
            "core_takeaways": takeaways,
            "blocks": blocks,
            "annotations": annotations,
            "quiz": _normalize_quiz(sec.get("quiz")),
        }
        if outcome:
            section_obj["outcome"] = outcome
        _reconcile_section_annotations(section_obj)
        sections.append(section_obj)

    _assign_step_ids(sections)
    title = str(raw.get("title") or fallback_title or "视频笔记").strip()
    doc = {
        "schema_version": SCHEMA_VERSION,
        "note_style": _normalize_style(raw.get("note_style") or raw.get("style"), default_style),
        "title": title,
        "source_url": str(raw.get("source_url") or source_url or "").strip(),
        "platform": str(raw.get("platform") or platform or "").strip(),
        "video_id": str(raw.get("video_id") or video_id or "").strip(),
        "sections": sections,
    }
    # 以下字段只有步骤版教程才有；为空时不写，旧笔记重新保存后内容不变。
    task = _normalize_task(raw.get("task")) if isinstance(raw, dict) else None
    if task:
        doc["task"] = task
    gaps = _normalize_gaps(raw.get("gaps")) if isinstance(raw, dict) else []
    if gaps:
        doc["gaps"] = gaps
    return doc


_REASONING_BLOCK_RE = re.compile(
    r"<(?:think|thinking|thought|reasoning|analysis)\b[^>]*>[\s\S]*?</(?:think|thinking|thought|reasoning|analysis)>",
    re.IGNORECASE,
)
_DANGLING_REASONING_OPEN_RE = re.compile(
    r"^\s*<(?:think|thinking|thought|reasoning)\b[^>]*>[\s\S]*$",
    re.IGNORECASE,
)
_FENCED_BLOCK_RE = re.compile(r"```(?:json|jsonc|javascript|js)?\s*\n([\s\S]*?)\n?```", re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def strip_reasoning_and_fences(text: str) -> str:
    """剥离思考模型残留推理标签与异常 Markdown 代码块围栏。"""
    if not isinstance(text, str):
        return ""
    cleaned = _REASONING_BLOCK_RE.sub("", text).strip()
    # 处理仅有闭合标签 </think> 前缀的思考残留
    closing = re.search(r"</(?:think|thinking|thought|reasoning)>", cleaned, re.IGNORECASE)
    if closing:
        cleaned = cleaned[closing.end():].strip()
    # 处理整段外层围栏
    fenced = re.match(r"^```(?:json|jsonc|markdown|md)?\s*\n([\s\S]*?)\n?```\s*$", cleaned, re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    return cleaned


def _strip_code_fence(text: str) -> str:
    return strip_reasoning_and_fences(text)


def _extract_balanced_json_slices(text: str) -> list[str]:
    slices: list[str] = []
    depth = 0
    in_string = False
    escaped = False
    start = -1
    for idx, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = idx
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start >= 0:
                    slices.append(text[start:idx + 1])
                    start = -1
    return slices


def _loads_json_dict(candidate: str) -> dict[str, Any] | None:
    if not candidate:
        return None
    for attempt in (candidate, _TRAILING_COMMA_RE.sub(r"\1", candidate)):
        try:
            parsed = json.loads(attempt)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue
    return None


# 只会直接写在章节对象里的字段；出现在更深一层时，说明前面漏了收尾括号。
_SECTION_ONLY_KEYS = frozenset({"core_takeaways", "annotations", "quiz"})


def insert_missing_brackets(text: str) -> str | None:
    """补上模型漏写的中间括号；只插入不删改。内容被截断或无法判断时返回 None，仍走模型修复。"""
    begin = text.find("{")
    if begin < 0:
        return None
    out: list[str] = []
    # 每层：括号、所属字段名、这一层最后一个逗号在 out 里的位置
    stack: list[dict[str, Any]] = []
    pos, inserted, last_string, field = begin, 0, -1, None
    while pos < len(text):
        char = text[pos]
        if char == '"':
            try:
                _, end = json.decoder.scanstring(text, pos + 1, False)
            except ValueError:
                return None
            last_string = len(out)
            out.append(text[pos:end])
            pos = end
            continue
        if char in "{[":
            stack.append({"open": char, "field": field, "comma": None})
            field = None
        elif char in "}]":
            opener = "{" if char == "}" else "["
            if not any(level["open"] == opener for level in stack):
                return None
            while stack[-1]["open"] != opener:
                out.append("}" if stack.pop()["open"] == "{" else "]")
                inserted += 1
            stack.pop()
        elif char == "," and stack:
            stack[-1]["comma"], field = len(out), None
        elif char == ":" and stack:
            field = out[last_string].strip('"') if last_string >= 0 else None
            keep = None
            if field in _SECTION_ONLY_KEYS:
                keep = next((i + 2 for i, level in enumerate(stack[:-1])
                             if level["field"] == "sections" and stack[i + 1]["open"] == "{"), None)
            elif stack[-1]["open"] == "[":
                # 数组里冒出“键: 值”：前面漏了 ]。
                keep = len(stack) - 1
            if stack[-1]["open"] == "[" and keep is None:
                return None
            if keep is not None and keep < len(stack):
                comma = stack[-1]["comma"]
                if comma is None or "".join(out[comma + 1:last_string]).strip() or stack[keep - 1]["open"] != "{":
                    return None
                closers = ["}" if level["open"] == "{" else "]" for level in reversed(stack[keep:])]
                out[comma:comma] = closers
                inserted += len(closers)
                last_string += len(closers)
                del stack[keep:]
                stack[-1]["comma"] = comma + len(closers)
        out.append(char)
        pos += 1
        if not stack:
            return "".join(out) if inserted else None
    return None


def extract_json_object(text: str) -> dict[str, Any] | None:
    if not isinstance(text, str):
        return None
    candidate = strip_reasoning_and_fences(text)
    if not candidate:
        return None

    direct = _loads_json_dict(candidate)
    if direct is not None:
        return direct

    # 提取嵌套在说明文字后的 ```json ... ``` 围栏内容
    for match in _FENCED_BLOCK_RE.finditer(candidate):
        parsed = _loads_json_dict(match.group(1).strip())
        if parsed is not None:
            return parsed

    # 按平衡大括号优先扫描合法顶层对象（优先取包含 sections/chapters/cards 或最长的对象）
    balanced = _extract_balanced_json_slices(candidate)
    balanced.sort(key=lambda s: (('"sections"' in s or '"chapters"' in s or '"cards"' in s), len(s)), reverse=True)
    for fragment in balanced:
        parsed = _loads_json_dict(fragment)
        if parsed is not None:
            return parsed

    start = candidate.find("{")
    end = candidate.rfind("}")
    if start >= 0 and end > start:
        return _loads_json_dict(candidate[start:end + 1])
    return None


_VARIANT_TABLE_FIELDS = (
    ("comparison_table", "comparison"),
    ("param_table", "params"),
    ("params_table", "params"),
    ("troubleshooting_table", "troubleshooting"),
    ("table", None),
)


def _coerce_variant_section(sec: dict[str, Any], section_index: int) -> dict[str, Any]:
    """将模型偶发偏航的 chapter/concept_block/comparison_table 等结构无损规整为 Schema v1 section。"""
    if not isinstance(sec, dict):
        return {}
    has_variant_fields = any(
        key in sec for key in (
            "summary", "body", "comparison_table", "param_table", "params_table",
            "troubleshooting_table", "table", "tables", "flow_chain", "sections", "steps",
        )
    )
    if not has_variant_fields:
        return sec

    out = dict(sec)
    annotations: list[Any] = list(out.get("annotations") or []) if isinstance(out.get("annotations"), list) else []
    used_anno_ids: set[str] = {
        str(item.get("id")).strip()
        for item in annotations
        if isinstance(item, dict) and str(item.get("id") or "").strip()
    }
    blocks: list[Any] = list(out.get("blocks") or []) if isinstance(out.get("blocks"), list) else []
    takeaways: list[Any] = list(out.get("core_takeaways") or []) if isinstance(out.get("core_takeaways"), list) else []

    def _normalize_variant_flow_chain(fc: Any) -> dict[str, Any]:
        if isinstance(fc, dict):
            fc_block = dict(fc)
            fc_block.setdefault("type", "flow_chain")
            return fc_block
        return {"type": "flow_chain", "steps": fc}

    if not takeaways and out.get("summary"):
        summary_val = out.get("summary")
        if isinstance(summary_val, str) and summary_val.strip():
            takeaways.append({"spans": [{"text": summary_val.strip(), "emphasis": "hl"}]})
        elif isinstance(summary_val, list):
            for item in summary_val[:2]:
                if isinstance(item, str) and item.strip():
                    takeaways.append({"spans": [{"text": item.strip(), "emphasis": "hl"}]})

    sec_title = str(out.get("title") or "").strip()
    if isinstance(out.get("body"), str) and out["body"].strip():
        blocks.append({"type": "paragraph", "spans": [{"text": out["body"].strip(), "emphasis": "plain"}]})

    # 兼容嵌套 sections（如 concept_block）
    nested_sections = out.get("sections")
    if isinstance(nested_sections, list):
        for sub_idx, sub in enumerate(nested_sections, 1):
            if not isinstance(sub, dict):
                continue
            sub_anno_ids: list[str] = []
            if isinstance(sub.get("annotations"), list):
                for a_idx, raw_anno in enumerate(sub["annotations"], 1):
                    if not isinstance(raw_anno, dict):
                        continue
                    anno_copy = dict(raw_anno)
                    candidate_id = str(anno_copy.get("id") or "").strip()
                    if not candidate_id or candidate_id in used_anno_ids:
                        candidate_id = f"s{section_index}-sub{sub_idx}-a{a_idx}"
                        suffix = 1
                        while candidate_id in used_anno_ids:
                            suffix += 1
                            candidate_id = f"s{section_index}-sub{sub_idx}-a{a_idx}_{suffix}"
                    used_anno_ids.add(candidate_id)
                    anno_copy["id"] = candidate_id
                    sub_anno_ids.append(candidate_id)
                    annotations.append(anno_copy)

            sub_title = str(sub.get("title") or "").strip()
            sub_body = str(sub.get("body") or sub.get("content") or sub.get("text") or "").strip()
            if sub_body:
                spans: list[dict[str, Any]] = []
                if sub_title and sub_title != sec_title:
                    spans.append({"text": f"{sub_title}：", "emphasis": "ul", "annotation_id": None})
                first_anno = sub_anno_ids[0] if sub_anno_ids else None
                spans.append({"text": sub_body, "emphasis": "plain", "annotation_id": first_anno})
                for extra_anno in sub_anno_ids[1:]:
                    spans.append({"text": "", "emphasis": "plain", "annotation_id": extra_anno})
                blocks.append({"type": "paragraph", "spans": spans})
            if isinstance(sub.get("blocks"), list):
                blocks.extend(sub["blocks"])
            elif not sub_body and sub.get("type"):
                blocks.append(sub)

            for field_name, table_kind in _VARIANT_TABLE_FIELDS:
                tbl = sub.get(field_name)
                if isinstance(tbl, dict):
                    tbl_block = dict(tbl)
                    tbl_block["type"] = "table"
                    if table_kind and not tbl_block.get("table_kind"):
                        tbl_block["table_kind"] = table_kind
                    blocks.append(tbl_block)
            if sub.get("flow_chain"):
                blocks.append(_normalize_variant_flow_chain(sub.get("flow_chain")))

    for field_name, table_kind in _VARIANT_TABLE_FIELDS:
        tbl = out.get(field_name)
        if isinstance(tbl, dict):
            tbl_block = dict(tbl)
            tbl_block["type"] = "table"
            if table_kind and not tbl_block.get("table_kind"):
                tbl_block["table_kind"] = table_kind
            blocks.append(tbl_block)
    if isinstance(out.get("tables"), list):
        for tbl in out["tables"]:
            if isinstance(tbl, dict):
                tbl_block = dict(tbl)
                tbl_block["type"] = "table"
                blocks.append(tbl_block)
    if out.get("flow_chain"):
        blocks.append(_normalize_variant_flow_chain(out.get("flow_chain")))
    if isinstance(out.get("steps"), list):
        blocks.append({"type": "steps", "items": out["steps"]})

    out["core_takeaways"] = takeaways
    out["blocks"] = blocks
    out["annotations"] = annotations
    for consumed in (
        "summary", "body", "sections", "comparison_table", "param_table",
        "params_table", "troubleshooting_table", "table", "tables", "flow_chain", "steps",
    ):
        out.pop(consumed, None)
    return out


def _coerce_variant_document(obj: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(obj, dict):
        return obj
    coerced = dict(obj)
    raw_sections = coerced.get("sections")
    if isinstance(raw_sections, list) and raw_sections:
        coerced_sections = [dict(s) if isinstance(s, dict) else s for s in raw_sections]
    else:
        chapters = coerced.get("chapters")
        if not isinstance(chapters, list) or not chapters:
            return obj
        coerced_sections = [dict(ch) for ch in chapters if isinstance(ch, dict)]

    top_quiz = coerced.get("quiz")
    if coerced_sections and top_quiz:
        quizzes = [q for q in (top_quiz if isinstance(top_quiz, list) else [top_quiz]) if isinstance(q, dict)]
        empty_slots = [s for s in coerced_sections if isinstance(s, dict) and not s.get("quiz")]
        if quizzes and empty_slots:
            # 保持多道顶层 quiz 的原有顺序，依次挂载到靠后的空槽章节。
            chosen_slots = empty_slots[-len(quizzes):]
            for slot, q in zip(chosen_slots, quizzes):
                slot["quiz"] = q
    coerced["sections"] = coerced_sections
    return coerced


def extract_structured_note_json(
    text: str,
    *,
    fallback_title: str = "",
    default_style: str = "tutorial",
    source_url: str = "",
    platform: str = "",
    video_id: str = "",
) -> dict[str, Any] | None:
    obj = extract_json_object(text)
    if not isinstance(obj, dict):
        return None
    obj = _coerce_variant_document(obj)
    if not isinstance(obj.get("sections"), list):
        return None
    obj = dict(obj)
    obj["sections"] = [
        _coerce_variant_section(sec, idx) if isinstance(sec, dict) else sec
        for idx, sec in enumerate(obj["sections"], 1)
    ]
    normalized = normalize_structured_note(
        obj,
        fallback_title=fallback_title,
        default_style=default_style,
        source_url=source_url,
        platform=platform,
        video_id=video_id,
    )
    return normalized if normalized["sections"] else None


def is_structured_note_text(text: Any) -> bool:
    return isinstance(text, str) and extract_structured_note_json(text) is not None


def _origin_time_markdown(seconds: int, label: str, video_id: str, platform: str) -> str:
    if platform == "bilibili" and video_id:
        part = re.fullmatch(r"(.+)_p([1-9]\d*)", video_id)
        base_id = part.group(1) if part else video_id
        query = {"p": part.group(2), "t": seconds} if part else {"t": seconds}
        return f"[原片 @ {label}](https://www.bilibili.com/video/{quote(base_id, safe='')}?{urlencode(query)})"
    if platform == "youtube" and video_id:
        return f"[原片 @ {label}](https://www.youtube.com/watch?{urlencode({'v': video_id, 't': f'{seconds}s'})})"
    return f"({label})"


def _serialize_spans_md(spans: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for span in spans:
        text = str(span.get("text") or "")
        if not text:
            continue
        emp = span.get("emphasis") or "plain"
        if emp == "code":
            parts.append(f"`{text.replace('`', '')}`")
        elif emp in ("hl", "ul", "wave"):
            parts.append(f"**{text}**")
        else:
            parts.append(text)
    return "".join(parts)


def _collect_span_annotations(spans: list[dict[str, Any]], anno_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for span in spans:
        anno_id = span.get("annotation_id")
        if anno_id and anno_id in anno_map and anno_id not in seen:
            seen.add(anno_id)
            collected.append(anno_map[anno_id])
    return collected


def _annotation_blockquote(anno: dict[str, Any]) -> str:
    label = ANNOTATION_LABELS.get(anno.get("kind") or "why", "底层原理")
    ts = anno.get("timestamp_label")
    prefix = f"**[{label} · {ts}]**" if ts else f"**[{label}]**"
    return f"> {prefix} {anno.get('full_detail', '').strip()}"


def step_numbers(sections: list[dict[str, Any]]) -> dict[str, int]:
    """全篇连续编号；同一处的方案 A、方案 B 从同一个数开始。前端 stepNumbers 用同样的规则。"""
    numbers: dict[str, int] = {}
    last = 0
    for section in sections or []:
        base: int | None = None
        for block in section.get("blocks") or []:
            if block.get("type") != "steps":
                continue
            if block.get("variant"):
                base = last if base is None else base
                current = base
            else:
                base, current = None, last
            for step in block.get("items") or []:
                current += 1
                numbers[step["id"]] = current
            last = max(last, current)
    return numbers


def _steps_markdown(block: dict[str, Any], numbers: dict[str, int], anno_map: dict[str, dict[str, Any]],
                    emitted: set[str], platform: str, video_id: str) -> list[str]:
    lines: list[str] = []
    if block.get("variant"):
        lines += [f"**{block['variant']}**", ""]
    for index, step in enumerate(block.get("items") or [], 1):
        marker = f"{numbers.get(step.get('id'), index)}. "
        pad = " " * len(marker)
        head = _serialize_spans_md(step.get("action") or []).strip()
        if step.get("optional"):
            head = f"（可选）{head}"
        if step.get("start") is not None:
            head += " " + _origin_time_markdown(int(step["start"]), format_timecode(step["start"]), video_id, platform)
        lines.append(marker + head)
        details: list[str] = []
        if step.get("caution"):
            details.append(f"**注意**：{_serialize_spans_md(step['caution']).strip()}")
        for param in step.get("params") or []:
            details.append(f"{param['name']}：`{param['value']}`" if param.get("name") else f"`{param['value']}`")
        for field in ("expect", "fallback"):
            if step.get(field):
                details.append(f"{STEP_LABELS[field]}：{_serialize_spans_md(step[field]).strip()}")
        if step.get("unclear"):
            details.append(f"待核对：{step['unclear']}")
        lines += [f"{pad}- {text}" for text in details]
        code = step.get("code")
        if isinstance(code, dict) and code.get("code"):
            lines += ["", f"{pad}```{code.get('language') or ''}",
                      *(pad + line for line in str(code["code"]).split("\n")), f"{pad}```"]
        shot = step.get("screenshot")
        if isinstance(shot, dict) and shot.get("image_url"):
            alt = str(shot.get("caption") or f"视频截图 {shot.get('label') or ''}").strip()
            lines += ["", f"{pad}![{alt}]({shot['image_url']})"]
        spans = [span for field in ("action", *STEP_TEXT_FIELDS) for span in step.get(field) or []]
        for anno in _collect_span_annotations(spans, anno_map):
            if anno["id"] not in emitted:
                emitted.add(anno["id"])
                lines += ["", pad + _annotation_blockquote(anno).replace("\n", f"\n{pad}> ")]
        lines.append("")
    return lines


def serialize_sections_to_markdown(
    sections: list[dict[str, Any]],
    *,
    platform: str = "",
    video_id: str = "",
) -> str:
    lines: list[str] = []
    numbers = step_numbers(sections or [])
    for section in sections or []:
        hashes = "###" if section.get("level") == 3 else "##"
        ranges = section.get("time_ranges") or []
        anchors = [
            _origin_time_markdown(int(r.get("start") or 0), str(r.get("label") or format_timecode(r.get("start"))), video_id, platform)
            for r in ranges
        ]
        heading = f"{hashes} {section.get('title', '').strip()}"
        if anchors:
            heading += " " + " · ".join(anchors)
        lines.append(heading)
        lines.append("")

        anno_map = {a["id"]: a for a in section.get("annotations") or [] if isinstance(a, dict) and a.get("id")}
        emitted_annos: set[str] = set()

        if section.get("outcome"):
            lines += [f"做完后：{section['outcome']}", ""]

        for tk in section.get("core_takeaways") or []:
            spans = tk.get("spans") or []
            text = _serialize_spans_md(spans).strip()
            if text:
                lines.append(text)
                for anno in _collect_span_annotations(spans, anno_map):
                    if anno["id"] not in emitted_annos:
                        emitted_annos.add(anno["id"])
                        lines.append(_annotation_blockquote(anno))
                lines.append("")

        for block in section.get("blocks") or []:
            btype = block.get("type")
            if btype == "paragraph":
                spans = block.get("spans") or []
                text = _serialize_spans_md(spans).strip()
                if text:
                    lines.append(text)
                    for anno in _collect_span_annotations(spans, anno_map):
                        if anno["id"] not in emitted_annos:
                            emitted_annos.add(anno["id"])
                            lines.append(_annotation_blockquote(anno))
                    lines.append("")
            elif btype == "table":
                cols = block.get("columns") or []
                rows = block.get("rows") or []
                if cols and rows:
                    esc = lambda s: s.replace("|", "\\|").replace("\n", " ").strip()
                    lines.append("| " + " | ".join(esc(c) for c in cols) + " |")
                    lines.append("| " + " | ".join("---" for _ in cols) + " |")
                    for row in rows:
                        lines.append("| " + " | ".join(esc(_serialize_spans_md(cell)) for cell in row) + " |")
                    lines.append("")
            elif btype == "flow_chain":
                steps = [_serialize_spans_md(step).strip() for step in block.get("steps") or []]
                steps = [s for s in steps if s]
                if steps:
                    lines.append(" → ".join(steps))
                    lines.append("")
            elif btype == "list":
                ordered = bool(block.get("ordered"))
                for idx, item_spans in enumerate(block.get("items") or [], 1):
                    text = _serialize_spans_md(item_spans).strip()
                    if text:
                        prefix = f"{idx}." if ordered else "-"
                        lines.append(f"{prefix} {text}")
                lines.append("")
            elif btype == "checklist":
                title = str(block.get("title") or "").strip()
                check_lines: list[str] = []
                block_annos: list[dict[str, Any]] = []
                for item in block.get("items") or []:
                    if not isinstance(item, dict):
                        continue
                    spans = item.get("spans") or []
                    text = _serialize_spans_md(spans).strip()
                    if not text:
                        continue
                    mark = "x" if item.get("checked") else " "
                    check_lines.append(f"- [{mark}] {text}")
                    for anno in _collect_span_annotations(spans, anno_map):
                        if anno["id"] not in emitted_annos:
                            emitted_annos.add(anno["id"])
                            block_annos.append(anno)
                if check_lines:
                    if title:
                        lines.append(f"**{title}**")
                    lines.extend(check_lines)
                    for anno in block_annos:
                        lines.append(_annotation_blockquote(anno))
                    lines.append("")
            elif btype == "steps":
                lines += _steps_markdown(block, numbers, anno_map, emitted_annos, platform, video_id)
            elif btype == "code_block":
                lang = str(block.get("language") or "").strip()
                code = str(block.get("code") or "")
                lines.append(f"```{lang}")
                lines.append(code)
                lines.append("```")
                lines.append("")
            elif btype == "screenshot":
                url = str(block.get("image_url") or "").strip()
                if url:
                    alt = str(block.get("caption") or f"视频截图 {block.get('label') or format_timecode(block.get('timestamp'))}").strip()
                    lines.append(f"![{alt}]({url})")
                    lines.append("")

        for anno in section.get("annotations") or []:
            if anno.get("id") and anno["id"] not in emitted_annos:
                emitted_annos.add(anno["id"])
                lines.append(_annotation_blockquote(anno))
                lines.append("")

        quiz = section.get("quiz")
        if isinstance(quiz, dict) and quiz.get("full_question"):
            lines.append(f"> **[自测]** {quiz['full_question']}")
            for opt in quiz.get("options") or []:
                lines.append(f"> - {opt['key']}. {opt['text']}")
            lines.append(f"> - **参考答案**：{quiz['correct_key']} — {quiz['explanation']}")
            lines.append("")

    return "\n".join(lines).strip() + ("\n" if lines else "")


def serialize_structured_note_to_markdown(doc: dict[str, Any], *, include_source_link: bool = True) -> str:
    prefix_lines: list[str] = []
    source_url = str(doc.get("source_url") or "").strip()
    if include_source_link and source_url:
        prefix_lines.append(f"> 来源链接：{source_url}")
        prefix_lines.append("")

    platform = str(doc.get("platform") or "").strip()
    video_id = str(doc.get("video_id") or "").strip()
    task = doc.get("task") if isinstance(doc.get("task"), dict) else {}
    if task.get("goal"):
        prefix_lines += [f"**做出来**：{task['goal']}", ""]
    if task.get("needs"):
        prefix_lines += ["**要准备**：", *(f"- {item}" for item in task["needs"]), ""]
    image = task.get("image") if isinstance(task.get("image"), dict) else {}
    if image.get("image_url"):
        prefix_lines += [f"![{image.get('caption') or '成品'}]({image['image_url']})", ""]

    body = serialize_sections_to_markdown(doc.get("sections") or [], platform=platform, video_id=video_id)
    if doc.get("gaps"):
        gap_lines = ["", "> **可能漏了这些操作**"]
        for gap in doc["gaps"]:
            origin = _origin_time_markdown(int(gap["start"]), format_timecode(gap["start"]), video_id, platform)
            gap_lines.append(f"> - {origin} {gap.get('text') or ''}".rstrip())
        body = body.rstrip() + "\n" + "\n".join(gap_lines) + "\n"
    if prefix_lines and body:
        return "\n".join(prefix_lines) + "\n" + body
    if prefix_lines:
        return "\n".join(prefix_lines).strip() + "\n"
    return body
