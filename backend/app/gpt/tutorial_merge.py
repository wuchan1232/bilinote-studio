"""教程分段结果的拼接：模型只看提纲、返回处理办法，步骤原文不经过第二次改写。"""
from __future__ import annotations

import re
from typing import Any

from app.models.structured_note import STEP_TEXT_FIELDS, format_timecode, iter_steps

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _text(spans: Any) -> str:
    return "".join(str(span.get("text") or "") for span in spans or [] if isinstance(span, dict)).strip()


def _params_text(step: dict[str, Any]) -> str:
    return "，".join(f"{p['name']}={p['value']}" if p.get("name") else p["value"] for p in step.get("params") or [])


def outline(doc: dict[str, Any]) -> str:
    lines: list[str] = []
    number = 0
    for index, section in enumerate(doc.get("sections") or [], 1):
        ranges = section.get("time_ranges") or []
        time = f" [{format_timecode(ranges[0]['start'])}-{format_timecode(ranges[-1]['end'])}]" if ranges else ""
        lines.append(f"S{index}{time} {section.get('title') or ''}")
        for block in section.get("blocks") or []:
            if block.get("type") == "steps":
                if block.get("variant"):
                    lines.append(f"  （{block['variant']}）")
                for step in block["items"]:
                    number += 1
                    params = _params_text(step)
                    start = f" [{format_timecode(step['start'])}]" if step.get("start") is not None else ""
                    lines.append(f"  T{number}{start} {_text(step['action'])}" + (f"（{params}）" if params else ""))
            elif block.get("type") == "paragraph":
                lines.append(f"  · {_text(block.get('spans'))[:60]}")
            else:
                lines.append(f"  · [{block.get('type')}]")
    return "\n".join(lines)


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"[\W_]+", "", text).lower()
    return {compact[i:i + 2] for i in range(len(compact) - 1)}


def _same_operation(later: dict[str, Any], earlier: dict[str, Any]) -> bool:
    """模型说重复还不够：后一步带有前一步没有的数值，或文字几乎不沾边时，保留两步。"""
    full = lambda step: f"{_text(step['action'])} {_params_text(step)}"
    if not set(_NUMBER_RE.findall(full(later))) <= set(_NUMBER_RE.findall(full(earlier))):
        return False
    a, b = _bigrams(_text(later["action"])), _bigrams(_text(earlier["action"]))
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= .3


def _plain_spans(spans: Any) -> list[dict[str, Any]]:
    # 批注只在自己的章节里有效，跨章节搬动文字时去掉引用。
    return [{**span, "annotation_id": None} for span in spans or []]


def _append_section(target: dict[str, Any], extra: dict[str, Any]) -> None:
    used = {anno["id"] for anno in target.get("annotations") or []}
    renamed: dict[str, str] = {}
    for anno in extra.get("annotations") or []:
        fresh, suffix = anno["id"], 1
        while fresh in used:
            suffix += 1
            fresh = f"{anno['id']}-{suffix}"
        used.add(fresh)
        renamed[anno["id"]] = fresh
        anno["id"] = fresh

    def relink(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                relink(item)
        elif isinstance(value, dict):
            if value.get("annotation_id") in renamed:
                value["annotation_id"] = renamed[value["annotation_id"]]
            for item in value.values():
                relink(item)

    relink(extra.get("core_takeaways"))
    relink(extra.get("blocks"))
    for key in ("time_ranges", "core_takeaways", "annotations"):
        target[key] = [*(target.get(key) or []), *(extra.get(key) or [])]
    blocks = target.setdefault("blocks", [])
    for block in extra.get("blocks") or []:
        previous = blocks[-1] if blocks else {}
        if (block.get("type") == previous.get("type") == "steps"
                and not block.get("variant") and not previous.get("variant")):
            previous["items"].extend(block["items"])
        else:
            blocks.append(block)
    if extra.get("outcome"):
        target["outcome"] = extra["outcome"]
    target["quiz"] = target.get("quiz") or extra.get("quiz")


def apply_operations(doc: dict[str, Any], operations: dict[str, Any]) -> dict[str, int]:
    """就地执行模型返回的处理办法；不认识或不可信的条目直接跳过，返回各项实际执行数。"""
    done = {"merge": 0, "titles": 0, "duplicates": 0, "corrections": 0}
    sections = doc.get("sections") or []
    steps = [step for _, _, step in iter_steps(doc)]
    rows = lambda key: [row for row in operations.get(key) or [] if row] if isinstance(operations.get(key), list) else []

    def index(ref: Any, prefix: str, size: int) -> int | None:
        match = re.fullmatch(rf"{prefix}?(\d+)", str(ref).strip(), re.IGNORECASE)
        value = int(match.group(1)) - 1 if match else -1
        return value if 0 <= value < size else None

    for row in rows("corrections"):
        if not isinstance(row, dict):
            continue
        early, late = index(row.get("step"), "T", len(steps)), index(row.get("corrected_by"), "T", len(steps))
        if early is None or late is None or early >= late:
            continue
        params = _params_text(steps[late])
        note = [{"text": "作者后来更正：", "emphasis": "hl", "annotation_id": None}, *_plain_spans(steps[late]["action"])]
        if params:
            note.append({"text": f"（{params}）", "emphasis": "plain", "annotation_id": None})
        old = steps[early].get("caution") or []
        steps[early]["caution"] = [*old, *([{"text": "；", "emphasis": "plain", "annotation_id": None}] if old else []), *note]
        done["corrections"] += 1

    removed: set[int] = set()
    for row in rows("duplicates"):
        if not isinstance(row, dict):
            continue
        late, early = index(row.get("step"), "T", len(steps)), index(row.get("same_as"), "T", len(steps))
        if late is None or early is None or early >= late or {late, early} & removed:
            continue
        if not _same_operation(steps[late], steps[early]):
            continue
        for field in ("params", "code", "screenshot", *STEP_TEXT_FIELDS):
            if steps[late].get(field) and not steps[early].get(field):
                steps[early][field] = _plain_spans(steps[late][field]) if field in STEP_TEXT_FIELDS else steps[late][field]
        removed.add(late)
        done["duplicates"] += 1
    if removed:
        gone = {id(steps[i]) for i in removed}
        for section in sections:
            for block in section.get("blocks") or []:
                if block.get("type") == "steps":
                    block["items"] = [step for step in block["items"] if id(step) not in gone]
            section["blocks"] = [b for b in section.get("blocks") or [] if b.get("type") != "steps" or b["items"]]

    titles = operations.get("titles")
    for ref, title in (titles.items() if isinstance(titles, dict) else ()):
        position = index(ref, "S", len(sections))
        if position is not None and isinstance(title, str) and 0 < len(title.strip()) <= 60:
            sections[position]["title"] = title.strip()
            done["titles"] += 1

    absorbed: dict[int, int] = {}
    for row in rows("merge"):
        group = [index(ref, "S", len(sections)) for ref in row] if isinstance(row, list) else []
        if len(group) < 2 or None in group or group != list(range(group[0], group[0] + len(group))):
            continue
        head = absorbed.get(group[0], group[0])
        for position in group[1:]:
            if position in absorbed or sections[position].get("level") != sections[head].get("level"):
                break
            _append_section(sections[head], sections[position])
            absorbed[position] = head
            done["merge"] += 1
    doc["sections"] = [section for i, section in enumerate(sections) if i not in absorbed]

    goal = operations.get("goal")
    if isinstance(goal, str) and goal.strip():
        doc["task"] = {**(doc.get("task") or {}), "goal": goal.strip()[:120]}
    return done
