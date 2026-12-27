"""One-click upgrade of legacy notes to structured Schema v1 using cached transcripts."""
from __future__ import annotations

import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from app.gpt.prompt_builder import normalize_note_style
from app.models.generation_options import GenerationOptions
from app.models.gpt_model import GPTSource
from app.models.structured_note import (
    extract_json_object,
    extract_structured_note_json,
    format_timecode,
    insert_missing_brackets,
    iter_steps,
    normalize_structured_note,
    parse_timecode_seconds,
    serialize_structured_note_to_markdown,
    structured_image_slots,
)
from app.models.transcriber_model import TranscriptSegment
from app.services import note_storage as notes
from app.services.ai_client import close_client, get_client
from app.utils.tutorial_checks import check_tutorial


def load_cached_transcript(task_id: str, task: dict[str, Any] | None = None) -> list[TranscriptSegment]:
    task_obj = task if task is not None else notes.get_task(task_id)
    raw_transcript = (task_obj or {}).get("transcript") or {}
    raw_segments = raw_transcript.get("segments") if isinstance(raw_transcript, dict) else None

    if not raw_segments:
        cache_path = notes.cache_path(task_id, "transcript")
        if cache_path.is_file():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                raw_segments = cached.get("segments") if isinstance(cached, dict) else None
            except (OSError, ValueError):
                raw_segments = None

    segments: list[TranscriptSegment] = []
    for item in raw_segments or []:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item["start"])
            end = float(item["end"])
            text = str(item["text"]).strip()
            if text and math.isfinite(start) and math.isfinite(end) and 0 <= start <= end:
                segments.append(TranscriptSegment(start=start, end=end, text=text))
        except (KeyError, TypeError, ValueError):
            continue

    if not segments:
        versions = (task_obj or {}).get("markdown") if isinstance((task_obj or {}).get("markdown"), list) else []
        latest_md = str((versions[0] or {}).get("content") or "").strip() if versions and isinstance(versions[0], dict) else ""
        if latest_md:
            paragraphs = [part.strip() for part in latest_md.split("\n\n") if part.strip()]
            return [TranscriptSegment(start=0.0, end=0.0, text=part) for part in paragraphs]
        raise ValueError("该笔记缺少可用的缓存转写字幕或历史正文，无法升级结构化版本")
    return sorted(segments, key=lambda s: s.start)


_MARKDOWN_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")


def _saved_images(versions: list[Any]) -> list[dict[str, Any]]:
    """本笔记已经保存过的画面。先列正文里的配图，再列只作证据保存的候选画面。"""
    placed: list[dict[str, Any]] = []
    frames: list[dict[str, Any]] = []
    for version in versions:
        if not isinstance(version, dict):
            continue
        if not placed:
            structured = version.get("structured")
            if isinstance(structured, dict):
                placed = [{"time": slot.get("timestamp"), "url": slot["image_url"], "caption": slot.get("caption") or "", "placed": True}
                          for slot in structured_image_slots(structured) if slot.get("image_url")]
            else:
                placed = [{"time": parse_timecode_seconds(alt), "url": url, "caption": "", "placed": True}
                          for alt, url in _MARKDOWN_IMAGE.findall(str(version.get("content") or ""))
                          if parse_timecode_seconds(alt) is not None]
        evidence = version.get("evidence")
        if not frames and isinstance(evidence, dict):
            frames = [{"time": frame.get("time"), "url": frame["path"], "caption": "", "placed": False}
                      for frame in evidence.get("frames") or [] if isinstance(frame, dict) and frame.get("path")]
    return [image for image in [*placed, *frames] if isinstance(image["time"], (int, float))]


def place_saved_images(doc: dict[str, Any], images: list[dict[str, Any]]) -> None:
    """按时间把已有画面放回新笔记，不重新下载视频；对不上的位置不配图。"""
    used: set[str] = set()

    def fill(slot: dict[str, Any], candidates: list[dict[str, Any]], target: float) -> bool:
        free = [image for image in candidates if image["url"] not in used]
        if not free:
            return False
        image = min(free, key=lambda item: (not item["placed"], abs(item["time"] - target)))
        used.add(image["url"])
        slot.update(timestamp=int(round(image["time"])), label=format_timecode(image["time"]), image_url=image["url"],
                    caption=slot.get("caption") or image["caption"])
        return True

    steps = [step for _, _, step in iter_steps(doc)]
    starts = sorted({step["start"] for step in steps if step.get("start") is not None})

    def window(step: dict[str, Any]) -> list[dict[str, Any]]:
        if step.get("start") is None:
            return []
        following = next((value for value in starts if value > step["start"]), None)
        limit = step["end"] + 15 if following is None else max(min(step["end"] + 15, following), step["end"] + 1)
        return [image for image in images if step["start"] <= image["time"] < limit]

    cover = (doc.get("task") or {}).get("image")
    if cover and not cover.get("image_url") and not fill(
            cover, [image for image in images if abs(image["time"] - cover["timestamp"]) <= 8], cover["timestamp"]):
        doc["task"].pop("image")
    for step in steps:
        shot = step.get("screenshot")
        if shot and not shot.get("image_url") and not fill(shot, window(step), step["end"] if step.get("end") is not None else shot["timestamp"]):
            step.pop("screenshot")
    for section in doc.get("sections") or []:
        kept = []
        for block in section.get("blocks") or []:
            if block.get("type") == "screenshot" and not block.get("image_url") and not fill(
                    block, [image for image in images if abs(image["time"] - block["timestamp"]) <= 8], block["timestamp"]):
                continue
            kept.append(block)
        section["blocks"] = kept
    # 原来就配在正文里的图尽量不丢：没有图的步骤先接收，其次放到所在章节末尾。
    for image in [image for image in images if image["placed"] and image["url"] not in used]:
        step = next((step for step in steps if not step.get("screenshot") and image in window(step)), None)
        shot = {"timestamp": int(round(image["time"])), "label": format_timecode(image["time"]),
                "caption": image["caption"], "image_url": image["url"]}
        if step is not None:
            step["screenshot"] = shot
        else:
            section = next((sec for sec in doc.get("sections") or [] if any(
                item["start"] <= image["time"] <= max(item["end"], item["start"]) for item in sec.get("time_ranges") or [])), None)
            if section is None:
                continue
            section["blocks"].append({"type": "screenshot", **shot})
        used.add(image["url"])


def _source_context(title: str, audio_meta: dict[str, Any]) -> str:
    raw_info = audio_meta.get("raw_info") if isinstance(audio_meta.get("raw_info"), dict) else {}
    return "\n".join(str(value) for value in (title, raw_info.get("tags"), raw_info.get("post_context")) if value)


def upgrade_note_to_structured(
    task_id: str,
    *,
    provider_id: str,
    model_name: str,
    protocol: str | None = None,
    style: str | None = None,
    extras: str | None = None,
    generation_options: GenerationOptions | dict[str, Any] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Re-distill an existing note into a new structured Schema v1 version while preserving all old versions."""
    notes.valid_id(task_id)
    task = notes.get_task(task_id)
    if not task or task.get("archived_at"):
        raise ValueError("笔记不存在或已归档，请先恢复后再升级")

    segments = load_cached_transcript(task_id, task)
    versions = task.get("markdown") if isinstance(task.get("markdown"), list) else []
    latest = versions[0] if versions and isinstance(versions[0], dict) else {}
    form_data = task.get("formData") or {}
    audio_meta = task.get("audioMeta") or {}

    resolved_style = normalize_note_style(style or latest.get("style") or form_data.get("style") or "tutorial")
    timed = any(segment.end > 0 for segment in segments)
    # 已是结构化笔记时，重做只为换成步骤版；没有时间就没有步骤的起止和原片定位，不该白花这笔钱。
    if resolved_style == "tutorial" and isinstance(latest.get("structured"), dict) and not timed:
        raise ValueError("这篇笔记没有带时间的字幕，不能换成步骤版")
    images = _saved_images(versions)
    resolved_extras = extras if extras is not None else (form_data.get("extras") or "")
    title = str(audio_meta.get("title") or task_id)
    platform = str(audio_meta.get("platform") or form_data.get("platform") or "")
    video_id = str(audio_meta.get("video_id") or "")
    source_url = str(form_data.get("video_url") or "")

    source = GPTSource(
        title=title,
        segment=segments,
        tags="",
        style=resolved_style,
        extras=resolved_extras,
        _format=["link", "screenshot"] if images else ["link"],
        checkpoint_key=None,
        structured=True,
    )

    gpt = get_client(provider_id, model_name, protocol)
    try:
        if hasattr(gpt, "configure_generation"):
            # 与新建笔记同一套规则：超时不自动重发，避免重复计费。
            gpt.configure_generation(generation_options, enable_503_retry_default=True)
        gpt.generation_cancel_check = cancel_check
        raw_output = gpt.summarize(source)
    finally:
        close_client(gpt.client)
    if cancel_check:
        cancel_check()

    structured_doc = extract_structured_note_json(
        raw_output,
        fallback_title=title,
        default_style=resolved_style,
        source_url=source_url,
        platform=platform,
        video_id=video_id,
    )
    if structured_doc is None:
        raise ValueError("模型未返回有效的结构化笔记内容，原笔记未修改")
    place_saved_images(structured_doc, images)
    if timed:
        check_tutorial(structured_doc, segments, context=_source_context(title, audio_meta))

    markdown_text = serialize_structured_note_to_markdown(structured_doc)
    new_ver_id = uuid.uuid4().hex
    ver: dict[str, Any] = {
        "ver_id": new_ver_id,
        "content": markdown_text,
        "structured": structured_doc,
        "style": resolved_style,
        "model_name": model_name,
        "provider_id": provider_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "upgraded_from_version": latest.get("ver_id") or None,
    }
    if protocol:
        ver["protocol"] = protocol

    updated_task = notes.save_task({"id": task_id, "status": "SUCCESS", "markdown": [ver]})
    try:
        from app.services.vector_store import VectorStoreManager
        VectorStoreManager().index_task(task_id)
    except Exception:
        pass
    return updated_task


GAP_MARGIN = 15


def fill_gap(task_id: str, *, version_id: str, gap_id: str, provider_id: str, model_name: str,
             protocol: str | None = None) -> dict[str, Any]:
    """请求一次模型，只补一个漏掉的时间段；已有步骤一字不改，结果存成新版本。"""
    from app.gpt.prompt import TUTORIAL_FILL_GAP_INSTRUCTIONS
    from app.services.ai_runtime import complete, visible_answer

    notes.valid_id(task_id)
    task = notes.get_task(task_id)
    if not task or task.get("archived_at"):
        raise ValueError("笔记不存在或已归档")
    versions = task.get("markdown") if isinstance(task.get("markdown"), list) else []
    latest = versions[0] if versions and isinstance(versions[0], dict) else {}
    doc = latest.get("structured")
    if latest.get("ver_id") != version_id or not isinstance(doc, dict):
        raise ValueError("笔记已有更新的版本，请刷新后重试")
    gap = next((item for item in doc.get("gaps") or [] if item.get("id") == gap_id), None)
    if gap is None:
        raise ValueError("这一段已经处理过，请刷新后重试")
    low, high = gap["start"] - GAP_MARGIN, gap["end"] + GAP_MARGIN
    segments = [segment for segment in load_cached_transcript(task_id, task) if segment.end > low and segment.start < high]
    if not segments:
        raise ValueError("这一段没有原始字幕，无法补写")

    doc = json.loads(json.dumps(doc))
    audio_meta = task.get("audioMeta") or {}
    title = str(audio_meta.get("title") or doc.get("title") or task_id)
    plain = lambda step: "".join(span.get("text") or "" for span in step.get("action") or [])
    nearby = [{"start": format_timecode(step["start"]), "action": plain(step)} for _, _, step in iter_steps(doc)
              if step.get("start") is not None and low - 60 <= step["start"] <= high + 60]
    payload = {"title": title, "range": [format_timecode(gap["start"]), format_timecode(gap["end"])],
               "existing_steps": nearby,
               "transcript": [{"start": format_timecode(s.start), "end": format_timecode(s.end), "text": s.text} for s in segments]}
    gpt = get_client(provider_id, model_name, protocol)
    try:
        response, _ = complete(gpt.client, model_name, [
            {"role": "system", "content": TUTORIAL_FILL_GAP_INSTRUCTIONS},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], max_output_tokens=4096)
        answer = visible_answer(response)
        if getattr(response.choices[0], "finish_reason", None) in ("length", "content_filter"):
            raise ValueError("模型没有写完这一段，原笔记没有修改，请重试或换一个模型")
    finally:
        close_client(gpt.client)
    parsed = extract_json_object(answer)
    if not isinstance((parsed or {}).get("steps"), list):
        parsed = extract_json_object(insert_missing_brackets(answer) or "")
    if not isinstance(parsed, dict) or not isinstance(parsed.get("steps"), list):
        raise ValueError("模型没有返回可用的步骤，原笔记没有修改，请重试或换一个模型")
    extra = normalize_structured_note({"note_style": "tutorial", "sections": [{"title": "补充", "blocks": [
        {"type": "steps", "items": [{k: v for k, v in item.items() if k not in ("id", "screenshot")}
                                     for item in parsed["steps"] if isinstance(item, dict)]}]}]})
    added = [step for _, _, step in iter_steps(extra)
             if step["start"] is not None and low <= step["start"] <= high]
    doc["gaps"] = [item for item in doc["gaps"] if item.get("id") != gap_id]
    if added:
        check_steps = {"note_style": "tutorial", "sections": [{"blocks": [{"type": "steps", "items": added}]}]}
        check_tutorial(check_steps, segments, context=_source_context(title, audio_meta))
        for step in added:
            step["id"] = ""
        # 插在时间上紧邻的前一步之后；整段都在第一步之前时放到最前面。
        before = [(step["start"], section_no, block, step) for section_no, section in enumerate(doc["sections"])
                  for block in section.get("blocks") or [] if block.get("type") == "steps"
                  for step in block["items"] if step.get("start") is not None and step["start"] <= added[0]["start"]]
        if before:
            _, _, block, anchor = max(before, key=lambda row: row[0])
            position = block["items"].index(anchor) + 1
        else:
            block, position = next(block for _, block, _ in iter_steps(doc)), 0
        block["items"][position:position] = added

    normalized = normalize_structured_note(doc)
    ver = {
        "ver_id": uuid.uuid4().hex,
        "content": serialize_structured_note_to_markdown(normalized),
        "structured": normalized,
        "style": latest.get("style") or "tutorial",
        "model_name": model_name,
        "provider_id": provider_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "filled_gap": {"parent_version": version_id, "start": gap["start"], "end": gap["end"], "added": len(added)},
    }
    if protocol:
        ver["protocol"] = protocol
    updated = notes.save_task({"id": task_id, "markdown": [ver]})
    try:
        from app.services.vector_store import VectorStoreManager
        VectorStoreManager().index_task(task_id)
    except Exception:
        pass
    return {"task": updated, "added": len(added)}
