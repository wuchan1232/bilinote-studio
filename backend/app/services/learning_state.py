"""Atomic per-note learning state (quiz attempts, user annotations, SRS review, checklist) and library review bank."""
from __future__ import annotations

import json
import math
import re
import uuid
from urllib.parse import unquote, urlsplit
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.services import fsrs, note_storage

SCHEMA_VERSION = 1


class LearningStateError(RuntimeError):
    """学习记录存在但读不出来：不能当作空记录，更不能据此写回。"""


SRS_INTERVALS = (1, 3, 7, 21)
DEFAULT_SRS_EASE = 2.0


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_dt().isoformat()


def _parse_iso(raw: Any) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _compute_srs(prev: dict | None, *, passed: bool = True, rating: int | None = None,
                 now_dt: datetime | None = None, immediate_due: bool = False) -> dict:
    effective = rating if rating is not None else (3 if passed else 1)
    return fsrs.schedule_fsrs(prev, effective, now_dt=now_dt, immediate_due=immediate_due)


def _count(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _schedule_fields(entry):
    memory = fsrs.migrate_legacy_srs(entry)
    rating = entry.get("last_rating")
    try:
        ease = float(entry.get("ease"))
    except (TypeError, ValueError, OverflowError):
        ease = DEFAULT_SRS_EASE
    return {
        **memory, "scheduler": "fsrs-v5",
        "interval_days": min(36500, max(1, _count(entry.get("interval_days")))),
        "ease": min(2.6, max(1.3, ease)) if math.isfinite(ease) else DEFAULT_SRS_EASE,
        "last_rating": rating if type(rating) is int and 1 <= rating <= 4 else None,
        "review_count": _count(entry.get("review_count")),
        **{key: entry.get(key) if _parse_iso(entry.get(key)) else None
           for key in ("last_reviewed_at", "next_review_at")},
    }


def _fsrs_view(entry, now):
    fields = _schedule_fields(entry)
    return {**fields, "rating_previews": fsrs.preview_ratings(fields, now_dt=now)}


def _is_entry_due(entry: dict[str, Any] | None, *, mastered: bool, now_dt: datetime | None = None) -> bool:
    if mastered:
        return False
    if not isinstance(entry, dict):
        return True
    next_dt = _parse_iso(entry.get("next_review_at"))
    if next_dt is None:
        return True
    current = now_dt or _now_dt()
    return next_dt <= current


def _default_state() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "quiz_attempts": {},
        "pinned_annotations": {},
        "pit_statuses": {},
        "checklist_states": {},
        "user_annotations": [],
        "flashcards": [],
        "updated_at": None,
    }


def _state_path(task_id: str) -> Path:
    note_storage.valid_id(task_id)
    folder = note_storage._note_dir(task_id)
    if not folder or not folder.exists():
        raise FileNotFoundError("笔记不存在")
    note_storage._owned(folder)
    path = folder / "_meta" / "learning_state.json"
    note_storage._inside(path, note_storage.ROOT)
    return path


def _read_state_file(path: Path, *, for_write=False) -> dict[str, Any]:
    base = _default_state()
    try:
        if path.is_symlink():
            raise ValueError("linked")
        raw = json.loads(note_storage.read_text(path))
        if not isinstance(raw, dict):
            raise ValueError("schema")
        if for_write:
            types = {"quiz_attempts": dict, "pinned_annotations": dict, "pit_statuses": dict,
                     "checklist_states": dict, "user_annotations": list, "flashcards": list,
                     "updated_at": (str, type(None))}
            if any(key in raw and not isinstance(raw[key], cls) for key, cls in types.items()):
                raise ValueError("schema")
            if any(not isinstance(value, dict) for key in ("quiz_attempts", "pinned_annotations", "pit_statuses")
                   for value in raw.get(key, {}).values()):
                raise ValueError("entry")
            if any(type(value) is not bool for value in raw.get("checklist_states", {}).values()):
                raise ValueError("checklist")
            seen_annotations = set()
            for item in raw.get("user_annotations", []):
                if (not isinstance(item, dict)
                        or any(not isinstance(item.get(k), str) or not item[k].strip() for k in ("id", "detail"))
                        or any(k in item and not isinstance(item[k], str) for k in (
                            "section_id", "section_title", "block_id", "anchor_text", "title", "created_at", "updated_at"))
                        or item.get("source", "manual") not in ("manual", "assistant")
                        or item["id"].strip()[:64] in seen_annotations):
                    raise ValueError("annotation")
                seen_annotations.add(item["id"].strip()[:64])
    except FileNotFoundError:
        return base
    except (OSError, ValueError, RecursionError) as exc:
        raise LearningStateError("学习记录读取失败，原文件已保留") from exc
    if isinstance(raw.get("quiz_attempts"), dict):
        base["quiz_attempts"] = dict(raw["quiz_attempts"])
    if isinstance(raw.get("pinned_annotations"), dict):
        base["pinned_annotations"] = dict(raw["pinned_annotations"])
    if isinstance(raw.get("pit_statuses"), dict):
        base["pit_statuses"] = dict(raw["pit_statuses"])
    if isinstance(raw.get("checklist_states"), dict):
        base["checklist_states"] = {str(k): bool(v) for k, v in raw["checklist_states"].items()}
    if isinstance(raw.get("user_annotations"), list):
        valid_notes: list[dict[str, Any]] = []
        for item in raw["user_annotations"]:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or "").strip()
            detail = str(item.get("detail") or "").strip()
            if not item_id or not detail:
                continue
            source = str(item.get("source") or "manual").strip()
            if source not in ("manual", "assistant"):
                source = "manual"
            valid_notes.append({
                "id": item_id[:64],
                "section_id": str(item.get("section_id") or "").strip()[:80],
                "section_title": str(item.get("section_title") or "").strip()[:160],
                "block_id": str(item.get("block_id") or "").strip()[:80],
                "anchor_text": str(item.get("anchor_text") or "").strip()[:240],
                "title": str(item.get("title") or "").strip()[:80],
                "detail": detail[:4000],
                "source": source,
                "created_at": item.get("created_at") or raw.get("updated_at") or "",
                "updated_at": item.get("updated_at") or item.get("created_at") or "",
            })
        base["user_annotations"] = valid_notes
    seen = set()
    if isinstance(raw.get("flashcards"), list):
        for row in raw["flashcards"]:
            if not isinstance(row, dict):
                if for_write:
                    raise LearningStateError("学习记录读取失败，原文件已保留")
                continue
            try:
                card = _clean_card(row)
            except (TypeError, ValueError, OverflowError) as exc:
                if for_write:
                    raise LearningStateError("学习记录读取失败，原文件已保留") from exc
                continue
            if for_write and card["id"] in seen:
                raise LearningStateError("学习记录读取失败，原文件已保留")
            if card["id"] not in seen:
                seen.add(card["id"])
                base["flashcards"].append(card)
    base["updated_at"] = raw.get("updated_at")
    return base


def get_learning_state(task_id: str) -> dict[str, Any]:
    with note_storage.LOCK:
        path = _state_path(task_id)
        return _read_state_file(path)


def update_learning_state(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("学习状态载荷必须是对象")
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        now = _now_iso()

        # 1. Merge quiz attempts
        now_dt = _now_dt()
        quiz_updates = payload.get("quiz_attempts")
        if isinstance(quiz_updates, dict):
            for raw_sec_id, entry in quiz_updates.items():
                sec_id = str(raw_sec_id or "").strip()
                if not sec_id:
                    continue
                if entry is None:
                    state["quiz_attempts"].pop(sec_id, None)
                    continue
                if not isinstance(entry, dict):
                    continue
                selected = str(entry.get("selected_key") or entry.get("picked_key") or "").strip().upper()[:2]
                correct = str(entry.get("correct_key") or "").strip().upper()[:2]
                if not selected:
                    state["quiz_attempts"].pop(sec_id, None)
                    continue
                prev = state["quiz_attempts"].get(sec_id) or {}
                prev_count = int(prev.get("attempt_count") or 0)
                is_correct = bool(entry["is_correct"]) if "is_correct" in entry else (bool(correct) and selected == correct)
                ever_wrong = bool(prev.get("ever_wrong")) or (not is_correct)
                mastered = bool(entry["mastered"]) if "mastered" in entry else (False if not is_correct else bool(prev.get("mastered", False)))
                srs = _compute_srs(
                    prev,
                    passed=is_correct,
                    now_dt=now_dt,
                    immediate_due=(not is_correct),
                ) if ever_wrong else {
                    "interval_days": prev.get("interval_days"),
                    "ease": prev.get("ease"),
                    "next_review_at": prev.get("next_review_at"),
                }
                state["quiz_attempts"][sec_id] = {
                    "section_id": sec_id,
                    "selected_key": selected,
                    "correct_key": correct,
                    "is_correct": is_correct,
                    "ever_wrong": ever_wrong,
                    "mastered": mastered,
                    "attempt_count": prev_count + 1,
                    "review_count": int(prev.get("review_count") or 0),
                    "last_reviewed_at": prev.get("last_reviewed_at"),
                    **srs,
                    "short_prompt": str(entry.get("short_prompt") or entry.get("question") or prev.get("short_prompt") or "")[:200],
                    "updated_at": now,
                }

        # 2. Merge pinned / highlighted annotations
        anno_updates = payload.get("pinned_annotations")
        if isinstance(anno_updates, dict):
            for raw_key, entry in anno_updates.items():
                key = str(raw_key or "").strip()
                if not key:
                    continue
                if entry is None or (isinstance(entry, dict) and entry.get("pinned") is False):
                    state["pinned_annotations"].pop(key, None)
                    continue
                if isinstance(entry, bool):
                    if not entry:
                        state["pinned_annotations"].pop(key, None)
                    else:
                        sec_id, _, anno_id = key.partition(":")
                        state["pinned_annotations"][key] = {
                            "section_id": sec_id,
                            "annotation_id": anno_id or key,
                            "kind": "why",
                            "pinned": True,
                            "updated_at": now,
                        }
                elif isinstance(entry, dict):
                    sec_id = str(entry.get("section_id") or key.partition(":")[0]).strip()
                    anno_id = str(entry.get("annotation_id") or key.partition(":")[2] or key).strip()
                    state["pinned_annotations"][key] = {
                        "section_id": sec_id,
                        "annotation_id": anno_id,
                        "kind": str(entry.get("kind") or "why").strip() or "why",
                        "pinned": True,
                        "note": str(entry.get("note") or "")[:500],
                        "updated_at": now,
                    }

        # 3. Merge checklist states
        checklist_updates = payload.get("checklist_states")
        if isinstance(checklist_updates, dict):
            for item_key, checked in checklist_updates.items():
                k = str(item_key or "").strip()
                if not k:
                    continue
                if checked is None:
                    state["checklist_states"].pop(k, None)
                else:
                    state["checklist_states"][k] = bool(checked)

        state["updated_at"] = now
        path.parent.mkdir(parents=True, exist_ok=True)
        note_storage._atomic_json(path, state)
        return state


def _load_latest_structured(folder: Path, task: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    versions = task.get("markdown")
    if not isinstance(versions, list) or not versions:
        return None, None
    latest = versions[0]
    if not isinstance(latest, dict):
        return None, None
    ver_id = latest.get("ver_id")
    if isinstance(latest.get("structured"), dict) and isinstance(latest["structured"].get("sections"), list):
        return ver_id, latest["structured"]
    if isinstance(ver_id, str) and re.fullmatch(r"[\w.-]+", ver_id) and not (folder / "versions").is_symlink():
        json_path = folder / "versions" / f"{ver_id}.json"
        if json_path.is_file() and not json_path.is_symlink():
            try:
                parsed = json.loads(json_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict) and isinstance(parsed.get("sections"), list):
                    return ver_id, parsed
            except (OSError, ValueError):
                pass
    return ver_id, None


def _load_note_manifest_and_structured(task_id: str) -> tuple[Path, dict[str, Any] | None]:
    folder = note_storage._note_dir(task_id)
    manifest_path = folder / "_meta" / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return folder, None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        task = manifest.get("task") or {}
        _, structured = _load_latest_structured(folder, task)
        return folder, structured
    except (OSError, ValueError, TypeError):
        return folder, None


def add_user_annotation(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """新增一条用户自建批注或助手沉淀批注，持久化在 _meta/learning_state.json。"""
    if not isinstance(payload, dict):
        raise ValueError("批注载荷必须是对象")
    detail = str(payload.get("detail") or "").strip()
    if not detail:
        raise ValueError("批注内容不能为空")
    source = str(payload.get("source") or "manual").strip()
    if source not in ("manual", "assistant"):
        raise ValueError("批注来源须为 manual 或 assistant")
    anchor_text = str(payload.get("anchor_text") or "").strip()[:240]
    raw_title = str(payload.get("title") or "").strip()
    if not raw_title:
        fallback = anchor_text or detail.splitlines()[0]
        raw_title = fallback[:28] + ("…" if len(fallback) > 28 else "")

    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        now = _now_iso()
        entry = {
            "id": f"ua_{uuid.uuid4().hex[:12]}",
            "section_id": str(payload.get("section_id") or "").strip()[:80],
            "section_title": str(payload.get("section_title") or "").strip()[:160],
            "block_id": str(payload.get("block_id") or "").strip()[:80],
            "anchor_text": anchor_text,
            "title": raw_title[:80],
            "detail": detail[:4000],
            "source": source,
            "created_at": now,
            "updated_at": now,
        }
        state.setdefault("user_annotations", []).append(entry)
        state["updated_at"] = now
        path.parent.mkdir(parents=True, exist_ok=True)
        note_storage._atomic_json(path, state)
        return entry


def update_user_annotation(task_id: str, annotation_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """更新指定用户批注内容或定位信息。"""
    anno_id = str(annotation_id or "").strip()
    if not anno_id:
        raise ValueError("annotation_id 不能为空")
    if not isinstance(payload, dict):
        raise ValueError("批注更新载荷必须是对象")
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        items = state.get("user_annotations") or []
        target = next((item for item in items if item.get("id") == anno_id), None)
        if target is None:
            raise FileNotFoundError("批注不存在")
        if "detail" in payload and payload["detail"] is not None:
            detail = str(payload["detail"]).strip()
            if not detail:
                raise ValueError("批注内容不能为空")
            target["detail"] = detail[:4000]
        if "title" in payload and payload["title"] is not None:
            title = str(payload["title"]).strip()
            target["title"] = (title or target["detail"][:28])[:80]
        if "section_id" in payload and payload["section_id"] is not None:
            target["section_id"] = str(payload["section_id"]).strip()[:80]
        if "section_title" in payload and payload["section_title"] is not None:
            target["section_title"] = str(payload["section_title"]).strip()[:160]
        if "block_id" in payload and payload["block_id"] is not None:
            target["block_id"] = str(payload["block_id"]).strip()[:80]
        if "anchor_text" in payload and payload["anchor_text"] is not None:
            target["anchor_text"] = str(payload["anchor_text"]).strip()[:240]
        now = _now_iso()
        target["updated_at"] = now
        state["updated_at"] = now
        path.parent.mkdir(parents=True, exist_ok=True)
        note_storage._atomic_json(path, state)
        return dict(target)


def delete_user_annotation(task_id: str, annotation_id: str) -> dict[str, Any]:
    """删除指定用户批注。"""
    anno_id = str(annotation_id or "").strip()
    if not anno_id:
        raise ValueError("annotation_id 不能为空")
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        items = state.get("user_annotations") or []
        remaining = [item for item in items if item.get("id") != anno_id]
        if len(remaining) == len(items):
            raise FileNotFoundError("批注不存在")
        state["user_annotations"] = remaining
        state["updated_at"] = _now_iso()
        path.parent.mkdir(parents=True, exist_ok=True)
        note_storage._atomic_json(path, state)
        return {"deleted": True, "id": anno_id}


def record_quiz_practice(
    task_id: str,
    section_id: str,
    *,
    selected_key: str | None = None,
    mastered: bool | None = None,
    rating: int | None = None,
) -> dict[str, Any]:
    """在复习库或专题自测中原位重练错题、推进 SRS 或切换掌握状态。"""
    with note_storage.LOCK:
        return _record_quiz_practice_locked(task_id, section_id, selected_key=selected_key, mastered=mastered, rating=rating)


def _record_quiz_practice_locked(
    task_id: str,
    section_id: str,
    *,
    selected_key: str | None = None,
    mastered: bool | None = None,
    rating: int | None = None,
) -> dict[str, Any]:
    sec_id = str(section_id or "").strip()
    if not sec_id:
        raise ValueError("section_id 不能为空")
    path = _state_path(task_id)
    state = _read_state_file(path, for_write=True)
    _, structured = _load_note_manifest_and_structured(task_id)
    quiz_meta: dict[str, Any] = {}
    if structured:
        for sec in structured.get("sections") or []:
            if isinstance(sec, dict) and str(sec.get("id") or "") == sec_id:
                if isinstance(sec.get("quiz"), dict):
                    quiz_meta = sec["quiz"]
                break

    prev = state["quiz_attempts"].get(sec_id) or {}
    now_dt = _now_dt()
    now = now_dt.isoformat()
    correct_key = str(quiz_meta.get("correct_key") or prev.get("correct_key") or "").strip().upper()[:2]
    picked = str(selected_key).strip().upper()[:2] if selected_key is not None and str(selected_key).strip() else str(prev.get("selected_key") or "").strip().upper()[:2]
    is_correct = bool(correct_key) and picked == correct_key if selected_key is not None else bool(prev.get("is_correct", False))
    ever_wrong = bool(prev.get("ever_wrong")) or (prev.get("is_correct") is False) or (selected_key is not None and not is_correct)
    if mastered is not None:
        next_mastered = bool(mastered)
    elif selected_key is not None and not is_correct:
        next_mastered = False
    else:
        next_mastered = bool(prev.get("mastered", False))

    if rating is not None or selected_key is not None:
        srs = _compute_srs(prev, passed=is_correct, rating=rating, now_dt=now_dt, immediate_due=True)
        if srs["last_rating"] == 1:
            next_mastered = False
    else:
        srs = _schedule_fields(prev)
        if mastered is False:
            srs["next_review_at"] = now

    updated_entry = {
        "section_id": sec_id,
        "selected_key": picked,
        "correct_key": correct_key,
        "is_correct": is_correct,
        "ever_wrong": ever_wrong,
        "mastered": next_mastered,
        "attempt_count": int(prev.get("attempt_count") or 0) + (1 if selected_key is not None else 0),
        **srs,
        "review_count": _count(prev.get("review_count")) + int(rating is not None or selected_key is not None),
        "last_reviewed_at": srs.get("last_reviewed_at"),
        "short_prompt": str(quiz_meta.get("short_prompt") or prev.get("short_prompt") or "")[:200],
        "updated_at": now,
    }
    state["quiz_attempts"][sec_id] = updated_entry
    state["updated_at"] = now
    path.parent.mkdir(parents=True, exist_ok=True)
    note_storage._atomic_json(path, state)

    return {
        "task_id": task_id,
        "section_id": sec_id,
        "quiz_id": sec_id,
        "selected_key": picked,
        "correct_key": correct_key,
        "is_correct": is_correct,
        "mastered": next_mastered,
        **_fsrs_view(updated_entry, now_dt),
        "is_due": _is_entry_due(updated_entry, mastered=next_mastered, now_dt=now_dt),
        "explanation": str(quiz_meta.get("explanation") or ""),
    }


def set_pit_mastered(
    task_id: str,
    section_id: str,
    annotation_id: str,
    *,
    mastered: bool | None = None,
    remembered: bool | None = None,
    rating: int | None = None,
) -> dict[str, Any]:
    """切换高频避坑条目的掌握状态或推进轻量 SRS 复习日期。"""
    with note_storage.LOCK:
        return _set_pit_mastered_locked(task_id, section_id, annotation_id, mastered=mastered, remembered=remembered, rating=rating)


def _set_pit_mastered_locked(
    task_id: str,
    section_id: str,
    annotation_id: str,
    *,
    mastered: bool | None = None,
    remembered: bool | None = None,
    rating: int | None = None,
) -> dict[str, Any]:
    sec_id = str(section_id or "").strip()
    anno_id = str(annotation_id or "").strip()
    if not sec_id or not anno_id:
        raise ValueError("section_id 和 annotation_id 不能为空")
    if mastered is None and remembered is None and rating is None:
        raise ValueError("请提供 mastered 或 remembered 状态")
    key = f"{sec_id}:{anno_id}"
    path = _state_path(task_id)
    state = _read_state_file(path, for_write=True)
    prev = (state.get("pit_statuses") or {}).get(key) or {}
    now_dt = _now_dt()
    now = now_dt.isoformat()
    next_mastered = bool(mastered) if mastered is not None else bool(prev.get("mastered", False))
    if rating is not None or remembered is not None:
        srs = _compute_srs(prev, passed=bool(remembered), rating=rating, now_dt=now_dt, immediate_due=True)
        if srs["last_rating"] == 1:
            next_mastered = False
    else:
        srs = _schedule_fields(prev)
        if mastered is False:
            srs["next_review_at"] = now

    entry = {
        "section_id": sec_id,
        "annotation_id": anno_id,
        "mastered": next_mastered,
        **srs,
        "review_count": _count(prev.get("review_count")) + int(rating is not None or remembered is not None),
        "last_reviewed_at": srs.get("last_reviewed_at"),
        "updated_at": now,
    }
    state.setdefault("pit_statuses", {})[key] = entry
    state["updated_at"] = now
    path.parent.mkdir(parents=True, exist_ok=True)
    note_storage._atomic_json(path, state)
    return {
        "task_id": task_id,
        "section_id": sec_id,
        "annotation_id": anno_id,
        "annotation_key": key,
        "is_due": _is_entry_due(entry, mastered=next_mastered, now_dt=now_dt),
        **entry,
        **_fsrs_view(entry, now_dt),
    }


def query_review_bank(
    *,
    kind: str = "all",
    status: str = "pending",
    limit: int = 100,
    include_archived: bool = False,
) -> dict[str, Any]:
    """Aggregate wrong quiz attempts and pinned/pit annotations across the entire library with lightweight SRS."""
    if kind not in ("all", "wrong_quiz", "pit", "pinned"):
        raise ValueError("kind 须为 all / wrong_quiz / pit / pinned")
    if status not in ("due", "pending", "mastered", "all"):
        raise ValueError("status 须为 due / pending / mastered / all")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("limit 须为 1 到 500 的整数")

    now_dt = _now_dt()
    wrong_quizzes: list[dict[str, Any]] = []
    pit_annotations: list[dict[str, Any]] = []
    due_total = 0
    due_wrong_quizzes = 0
    due_pit_annotations = 0
    due_flashcards = 0
    pending_total = 0
    mastered_total = 0
    root = note_storage.ROOT
    if not root.exists():
        return {
            "wrong_quizzes": [],
            "pit_annotations": [],
            "counts": {
                "wrong_quizzes": 0,
                "pit_annotations": 0,
                "due_total": 0,
                "due_wrong_quizzes": 0,
                "due_pit_annotations": 0,
                "due_flashcards": 0,
                "pending_total": 0,
                "mastered_total": 0,
            },
        }

    for task_id, folder, manifest in note_storage.library_manifests():
        try:
            if manifest.get("deletion_pending"):
                continue
            task = manifest.get("task") or {}
            if task.get("id") != task_id:
                continue
            if not include_archived and task.get("archived_at"):
                continue
            note_title = str((task.get("audioMeta") or {}).get("title") or task_id)[:300]
            version_id, structured = _load_latest_structured(folder, task)
            state = _read_state_file(folder / "_meta" / "learning_state.json")
        except (*note_storage.NOTE_READ_ERRORS, LearningStateError) as exc:
            note_storage.log_skipped(task_id, exc)
            continue

        sections_by_id: dict[str, dict[str, Any]] = {}
        if structured:
            for sec in structured.get("sections") or []:
                if isinstance(sec, dict) and sec.get("id"):
                    sections_by_id[str(sec["id"])] = sec

        if kind == "all":
            due_flashcards += sum(_is_entry_due(card, mastered=card["mastered"], now_dt=now_dt)
                                  for card in state["flashcards"])
        # Collect wrong quizzes
        if kind in ("all", "wrong_quiz"):
            for sec_id, attempt in (state.get("quiz_attempts") or {}).items():
                if not isinstance(attempt, dict):
                    continue
                ever_wrong = bool(attempt.get("ever_wrong")) or attempt.get("is_correct") is False
                if not ever_wrong:
                    continue
                is_mastered = bool(attempt.get("mastered", False))
                is_due = _is_entry_due(attempt, mastered=is_mastered, now_dt=now_dt)
                if is_mastered:
                    mastered_total += 1
                else:
                    pending_total += 1
                    if is_due:
                        due_total += 1
                        due_wrong_quizzes += 1
                if status == "due" and not is_due:
                    continue
                if status == "pending" and is_mastered:
                    continue
                if status == "mastered" and not is_mastered:
                    continue
                sec = sections_by_id.get(sec_id) or {}
                quiz = sec.get("quiz") if isinstance(sec.get("quiz"), dict) else {}
                wrong_quizzes.append({
                    "task_id": task_id,
                    "version_id": version_id,
                    "note_title": note_title,
                    "section_id": sec_id,
                    "quiz_id": sec_id,
                    "section_title": str(sec.get("title") or sec_id),
                    "time_ranges": sec.get("time_ranges") or [],
                    "short_prompt": str(quiz.get("short_prompt") or attempt.get("short_prompt") or ""),
                    "full_question": str(quiz.get("full_question") or ""),
                    "options": quiz.get("options") or [],
                    "selected_key": attempt.get("selected_key"),
                    "correct_key": quiz.get("correct_key") or attempt.get("correct_key"),
                    "explanation": str(quiz.get("explanation") or ""),
                    "attempt_count": int(attempt.get("attempt_count") or 1),
                    "mastered": is_mastered,
                    "review_count": int(attempt.get("review_count") or 0),
                    "last_reviewed_at": attempt.get("last_reviewed_at"),
                    "next_review_at": attempt.get("next_review_at"),
                    "interval_days": int(attempt.get("interval_days") or 1),
                    "ease": float(attempt.get("ease") or DEFAULT_SRS_EASE),
                    "is_due": is_due,
                    "updated_at": attempt.get("updated_at") or state.get("updated_at") or "",
                })

        # Collect pit annotations & pinned annotations
        if kind in ("all", "pit", "pinned"):
            pinned_map = state.get("pinned_annotations") or {}
            pit_status_map = state.get("pit_statuses") or {}
            if structured:
                for sec in structured.get("sections") or []:
                    if not isinstance(sec, dict):
                        continue
                    sec_id = str(sec.get("id") or "")
                    sec_title = str(sec.get("title") or sec_id)
                    for anno in sec.get("annotations") or []:
                        if not isinstance(anno, dict) or not anno.get("id"):
                            continue
                        anno_id = str(anno["id"])
                        key = f"{sec_id}:{anno_id}"
                        pinned_entry = pinned_map.get(key)
                        pit_status = pit_status_map.get(key) or {}
                        is_pinned = bool(pinned_entry)
                        is_pit = str(anno.get("kind") or "") == "pit"
                        if kind == "pinned" and not is_pinned:
                            continue
                        if kind == "pit" and not is_pit:
                            continue
                        if kind == "all" and not (is_pinned or is_pit):
                            continue
                        is_mastered = bool(pit_status.get("mastered", False))
                        is_due = _is_entry_due(pit_status, mastered=is_mastered, now_dt=now_dt)
                        if is_mastered:
                            mastered_total += 1
                        else:
                            pending_total += 1
                            if is_due:
                                due_total += 1
                                due_pit_annotations += 1
                        if status == "due" and not is_due:
                            continue
                        if status == "pending" and is_mastered:
                            continue
                        if status == "mastered" and not is_mastered:
                            continue
                        pit_annotations.append({
                            "task_id": task_id,
                            "version_id": version_id,
                            "note_title": note_title,
                            "section_id": sec_id,
                            "section_title": sec_title,
                            "annotation_id": anno_id,
                            "annotation_key": key,
                            "kind": str(anno.get("kind") or "why"),
                            "short_hint": str(anno.get("short_hint") or ""),
                            "full_detail": str(anno.get("full_detail") or ""),
                            "timestamp": anno.get("timestamp"),
                            "timestamp_label": str(anno.get("timestamp_label") or ""),
                            "pinned": is_pinned,
                            "mastered": is_mastered,
                            "review_count": int(pit_status.get("review_count") or 0),
                            "last_reviewed_at": pit_status.get("last_reviewed_at"),
                            "next_review_at": pit_status.get("next_review_at"),
                            "interval_days": int(pit_status.get("interval_days") or 1),
                            "ease": float(pit_status.get("ease") or DEFAULT_SRS_EASE),
                            "is_due": is_due,
                            "note": str((pinned_entry or {}).get("note") or ""),
                            "updated_at": pit_status.get("updated_at") or (pinned_entry or {}).get("updated_at") or task.get("createdAt") or "",
                        })

    wrong_quizzes.sort(
        key=lambda item: (
            0 if item.get("is_due") else 1,
            str(item.get("next_review_at") or ""),
            str(item.get("updated_at") or ""),
        ),
    )
    pit_annotations.sort(
        key=lambda item: (
            0 if item.get("is_due") else 1,
            0 if item.get("pinned") else 1,
            str(item.get("next_review_at") or ""),
        ),
    )
    return {
        "wrong_quizzes": wrong_quizzes[:limit],
        "pit_annotations": pit_annotations[:limit],
        "counts": {
            "wrong_quizzes": len(wrong_quizzes),
            "pit_annotations": len(pit_annotations),
            "due_total": due_total + due_flashcards,
            "due_flashcards": due_flashcards,
            "due_wrong_quizzes": due_wrong_quizzes,
            "due_pit_annotations": due_pit_annotations,
            "pending_total": pending_total,
            "mastered_total": mastered_total,
        },
    }


def collect_topic_quizzes(
    *,
    folder_id: str | None = None,
    task_ids: list[str] | None = None,
    limit: int = 20,
    include_archived: bool = False,
) -> dict[str, Any]:
    """按文件夹或多选笔记抽取章节自测题，组成专题综合自测卷。"""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit 须为 1 到 100 的整数")

    allowed_ids: set[str] | None = None
    if task_ids is not None:
        allowed_ids = set()
        for raw_id in task_ids:
            tid = str(raw_id or "").strip()
            if tid:
                note_storage.valid_id(tid)
                allowed_ids.add(tid)

    assignments: dict[str, str] = {}
    target_folder = str(folder_id or "").strip()
    if target_folder and target_folder != "all":
        from app.services import note_folders

        folder_state = note_folders.list_folders()
        assignments = folder_state.get("assignments") or {}

    root = note_storage.ROOT
    if not root.exists():
        return {"questions": [], "total_available": 0, "note_count": 0}

    candidates: list[dict[str, Any]] = []
    matched_note_ids: set[str] = set()

    for task_id, folder, manifest in note_storage.library_manifests():
        if allowed_ids is not None and task_id not in allowed_ids:
            continue
        if target_folder and target_folder != "all":
            assigned = assignments.get(task_id) or "default"
            if assigned != target_folder:
                continue
        try:
            if manifest.get("deletion_pending"):
                continue
            task = manifest.get("task") or {}
            if task.get("id") != task_id:
                continue
            if not include_archived and task.get("archived_at"):
                continue
            note_title = str((task.get("audioMeta") or {}).get("title") or task_id)[:300]
            version_id, structured = _load_latest_structured(folder, task)
            if not structured:
                continue
            state = _read_state_file(folder / "_meta" / "learning_state.json")
        except (*note_storage.NOTE_READ_ERRORS, LearningStateError) as exc:
            note_storage.log_skipped(task_id, exc)
            continue

        attempts = state.get("quiz_attempts") or {}
        for sec in structured.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            sec_id = str(sec.get("id") or "").strip()
            quiz = sec.get("quiz")
            if not sec_id or not isinstance(quiz, dict):
                continue
            options = [o for o in (quiz.get("options") or []) if isinstance(o, dict) and o.get("key") and o.get("text")]
            full_q = str(quiz.get("full_question") or quiz.get("short_prompt") or "").strip()
            correct_key = str(quiz.get("correct_key") or "").strip().upper()[:2]
            if not full_q or len(options) < 2 or not correct_key:
                continue

            prev = attempts.get(sec_id) if isinstance(attempts.get(sec_id), dict) else {}
            ever_wrong = bool(prev.get("ever_wrong")) or prev.get("is_correct") is False
            has_attempted = bool(prev.get("selected_key"))
            priority = 0 if (ever_wrong and not prev.get("mastered")) else (1 if not has_attempted else 2)
            matched_note_ids.add(task_id)
            candidates.append({
                "task_id": task_id,
                "version_id": version_id,
                "note_title": note_title,
                "section_id": sec_id,
                "section_title": str(sec.get("title") or sec_id),
                "short_prompt": str(quiz.get("short_prompt") or ""),
                "full_question": full_q,
                "options": options,
                "correct_key": correct_key,
                "explanation": str(quiz.get("explanation") or ""),
                "ever_wrong": ever_wrong,
                "attempt_count": int(prev.get("attempt_count") or 0),
                "_priority": priority,
            })

    candidates.sort(key=lambda item: (item["_priority"], item["attempt_count"], item["note_title"], item["section_id"]))
    selected = []
    for item in candidates[:limit]:
        cleaned = dict(item)
        cleaned.pop("_priority", None)
        selected.append(cleaned)

    return {
        "questions": selected,
        "total_available": len(candidates),
        "note_count": len(matched_note_ids),
    }


_CARD_FIELDS = ("card_type", "section_id", "section_title", "front", "back", "image_url",
                "occlusions", "timestamp", "timestamp_label")
_SOURCES = ("wrong_quiz", "pit", "qa", "image_occlusion")


def _text(value, limit):
    if value is None:
        return ""
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(f"文字须为不超过 {limit} 字的字符串")
    return value.strip()


def _number(value):
    if type(value) not in (float, int):
        raise ValueError("坐标或时间须为数值")
    try:
        n = float(value)
    except OverflowError as exc:
        raise ValueError("数值过大") from exc
    if not math.isfinite(n):
        raise ValueError("数值须为有限值")
    return n


def _image_url(value):
    url = _text(value, 500)
    decoded = url
    for _ in range(4):
        unescaped = unquote(decoded)
        if unescaped == decoded:
            break
        decoded = unescaped
    if unquote(decoded) != decoded or "\\" in decoded or ".." in decoded or decoded.startswith("//"):
        raise ValueError("图片路径无效")
    if any(ord(ch) < 32 for ch in decoded) or re.match(r"^[a-zA-Z]:", decoded):
        raise ValueError("图片路径无效")
    parts = urlsplit(decoded)
    if parts.scheme and (parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None):
        raise ValueError("图片地址无效")
    return url


def _clean_card(item):
    cid = _text(item.get("id"), 128)
    kind = item.get("card_type")
    if not re.fullmatch(r"[\w.-]+", cid) or cid in (".", "..") or kind not in ("qa", "image_occlusion"):
        raise ValueError("闪卡标识或类型无效")
    card = {key: _text(item.get(key), limit) for key, limit in (
        ("section_id", 80), ("section_title", 160), ("front", 1000), ("back", 4000),
        ("timestamp_label", 80), ("created_at", 80), ("updated_at", 80))}
    if kind == "qa" and not (card["front"] and card["back"]):
        raise ValueError("问题和答案不能为空")
    image = _image_url(item.get("image_url"))
    rects = item.get("occlusions", [])
    if not isinstance(rects, list) or len(rects) > 20:
        raise ValueError("遮挡区域最多 20 个")
    if kind == "image_occlusion" and not (image and rects):
        raise ValueError("请提供图片与遮挡区域")
    boxes = []
    seen = set()
    for i, rect in enumerate(rects):
        if not isinstance(rect, dict):
            raise ValueError("遮挡区域格式无效")
        x, y, w, h = (_number(rect.get(k)) for k in ("x", "y", "w", "h"))
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0.01 <= w <= 1 and 0.01 <= h <= 1
                and x + w <= 1.001 and y + h <= 1.001):
            raise ValueError("遮挡区域越界")
        rid = _text(rect.get("id"), 80) or f"mask-{i+1}"
        if rid in seen:
            raise ValueError("遮挡区域标识重复")
        seen.add(rid)
        boxes.append(dict(id=rid, x=x, y=y, w=w, h=h, label=_text(rect.get("label"), 200)))
    stamp = None if item.get("timestamp") is None else _number(item["timestamp"])
    if stamp is not None and stamp < 0:
        raise ValueError("时间不能为负数")
    return {**card, "id": cid, "card_type": kind, "image_url": image, "occlusions": boxes,
            "timestamp": stamp, "mastered": item.get("mastered") is True, **_schedule_fields(item)}


def _save_cards(path, state, now):
    state["updated_at"] = now
    path.parent.mkdir(parents=True, exist_ok=True)
    note_storage._atomic_json(path, state)


def list_note_flashcards(task_id: str) -> list[dict]:
    return get_learning_state(task_id)["flashcards"]


def create_flashcard(task_id: str, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("闪卡载荷必须是对象")
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        now = _now_iso()
        card = _clean_card({**{k: payload[k] for k in _CARD_FIELDS if k in payload},
                            "id": f"fc-{uuid.uuid4().hex[:12]}", "created_at": now, "updated_at": now})
        state["flashcards"].append(card)
        _save_cards(path, state, now)
        return card


def _find_card(state, cid):
    for index, item in enumerate(state["flashcards"]):
        if item["id"] == cid:
            return index, item
    raise FileNotFoundError("闪卡不存在")


def update_flashcard(task_id: str, card_id: str, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("闪卡载荷必须是对象")
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        i, prev = _find_card(state, card_id)
        now = _now_iso()
        card = _clean_card({**prev, **{k: payload[k] for k in _CARD_FIELDS if k in payload}, "updated_at": now})
        state["flashcards"][i] = card
        _save_cards(path, state, now)
        return card


def delete_flashcard(task_id: str, card_id: str) -> dict:
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        i, _ = _find_card(state, card_id)
        state["flashcards"].pop(i)
        _save_cards(path, state, _now_iso())
        return {"deleted": True, "id": card_id}


def _deck_sources(state, structured):
    sections = {str(s["id"]): s for s in (structured or {}).get("sections") or []
                if isinstance(s, dict) and s.get("id")}
    for sid, attempt in state["quiz_attempts"].items():
        if not isinstance(attempt, dict) or not (attempt.get("ever_wrong") or attempt.get("is_correct") is False):
            continue
        section = sections.get(sid, {})
        quiz = section.get("quiz")
        quiz = quiz if isinstance(quiz, dict) else {}
        ranges = section.get("time_ranges")
        span = ranges[0] if isinstance(ranges, list) and ranges and isinstance(ranges[0], dict) else {}
        yield "wrong_quiz", sid, "", attempt, {
            "front": str(quiz.get("full_question") or quiz.get("short_prompt") or attempt.get("short_prompt") or ""),
            "back": str(quiz.get("explanation") or quiz.get("correct_key") or attempt.get("correct_key") or ""),
            "options": [{"key": str(o["key"]), "text": str(o["text"])}
                        for o in (quiz.get("options") if isinstance(quiz.get("options"), list) else [])
                        if isinstance(o, dict) and o.get("key") and o.get("text")],
            "correct_key": str(quiz.get("correct_key") or attempt.get("correct_key") or ""),
            "selected_key": str(attempt.get("selected_key") or ""),
            "section_title": str(section.get("title") or sid),
            "timestamp": span.get("start"), "timestamp_label": str(span.get("label") or ""),
        }
    for sid, section in sections.items():
        annotations = section.get("annotations")
        for a in annotations if isinstance(annotations, list) else []:
            if not isinstance(a, dict) or not a.get("id"):
                continue
            aid = str(a["id"])
            key = f"{sid}:{aid}"
            if a.get("kind") != "pit" and not state["pinned_annotations"].get(key):
                continue
            entry = state["pit_statuses"].get(key)
            yield "pit", sid, aid, entry if isinstance(entry, dict) else {}, {
                "annotation_id": aid, "section_title": str(section.get("title") or sid),
                "front": str(a.get("short_hint") or ""), "back": str(a.get("full_detail") or ""),
                "timestamp": a.get("timestamp"), "timestamp_label": str(a.get("timestamp_label") or ""),
            }
    for card in state["flashcards"]:
        yield card["card_type"], card["section_id"], card["id"], card, {
            "card_id": card["id"], **{key: card[key] for key in _CARD_FIELDS if key not in ("card_type", "section_id")}}


def _key(kind, tid, sid, local_id):
    if kind == "wrong_quiz":
        return f"quiz:{tid}:{sid}"
    if kind == "pit":
        return f"pit:{tid}:{sid}:{local_id}"
    return f"card:{tid}:{local_id}"


def _deck_notes(target, include_archived):
    for tid, folder, raw in note_storage.library_manifests():
        if target is not None and tid != target:
            continue
        meta = folder / "_meta"
        try:
            if not isinstance(raw, dict) or raw.get("deletion_pending"):
                continue
            task = raw.get("task")
            if not isinstance(task, dict) or task.get("id") != tid or (not include_archived and task.get("archived_at")):
                continue
            version, structured = _load_latest_structured(folder, task)
            state = _read_state_file(meta / "learning_state.json")
            audio = task.get("audioMeta")
            title = audio.get("title") if isinstance(audio, dict) else None
            yield tid, str(title or tid)[:300], str(version or ""), structured, state
        except LearningStateError as exc:
            if target is not None:
                raise
            note_storage.log_skipped(tid, exc)
        except note_storage.NOTE_READ_ERRORS as exc:
            note_storage.log_skipped(tid, exc)


def query_flashcard_deck(*, status: str = "due", source: str = "all", task_id: str | None = None,
                         limit: int = 100, include_archived: bool = False) -> dict:
    if status not in ("due", "pending", "mastered", "all") or source not in ("all", *_SOURCES):
        raise ValueError("闪卡状态或来源无效")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("limit 须为 1 到 500 的整数")
    if task_id is not None:
        note_storage.valid_id(task_id)
    now = _now_dt()
    counts = dict.fromkeys(("total", "due_total", "pending_total", "mastered_total", *_SOURCES), 0)
    cards = []
    for tid, title, ver, structured, state in _deck_notes(task_id, include_archived):
        for kind, sid, local, entry, content in _deck_sources(state, structured):
            if source not in ("all", kind):
                continue
            mastered = bool(entry.get("mastered"))
            due = _is_entry_due(entry, mastered=mastered, now_dt=now)
            counts["total"] += 1
            counts[kind] += 1
            counts["mastered_total" if mastered else "pending_total"] += 1
            counts["due_total"] += int(due)
            if (status == "due" and not due) or (status == "pending" and mastered) or (status == "mastered" and not mastered):
                continue
            try:
                stamp = _number(content.get("timestamp"))
            except ValueError:
                stamp = None
            cards.append({
                "card_key": _key(kind, tid, sid, local), "source_kind": kind, "task_id": tid,
                "version_id": ver, "note_title": title, "section_id": sid,
                "options": [], "correct_key": "", "selected_key": "", "image_url": "", "occlusions": [],
                **content, "timestamp": stamp, "mastered": mastered, "is_due": due,
                "updated_at": str(entry.get("updated_at") or state.get("updated_at") or ""),
                "fsrs": _schedule_fields(entry),
            })
    cards.sort(key=lambda c: (not c["is_due"], c["fsrs"]["next_review_at"] or "", c["card_key"]))
    selected = cards[:limit]
    for card in selected:
        card["fsrs"] = _fsrs_view(card["fsrs"], now)
    return {"cards": selected, "counts": counts}


def rate_flashcard(*, task_id: str, source_kind: str, rating: int | None = None, section_id: str = "",
                   annotation_id: str = "", card_id: str = "", selected_key: str | None = None,
                   mastered: bool | None = None) -> dict:
    if source_kind not in _SOURCES:
        raise ValueError("闪卡来源无效")
    if rating is not None and (type(rating) is not int or not 1 <= rating <= 4):
        raise ValueError("rating 须为 1 到 4 的整数")
    if mastered is not None and type(mastered) is not bool:
        raise ValueError("mastered 须为布尔值")
    if rating is None and mastered is None and not (source_kind == "wrong_quiz" and selected_key):
        raise ValueError("请提供评分、掌握状态或选项")
    local = annotation_id if source_kind == "pit" else card_id
    with note_storage.LOCK:
        path = _state_path(task_id)
        state = _read_state_file(path, for_write=True)
        if source_kind in ("qa", "image_occlusion"):
            _, entry = _find_card(state, card_id)
            if entry["card_type"] != source_kind:
                raise ValueError("闪卡类型不匹配")
            now = _now_dt()
            if rating is not None:
                entry.update(_compute_srs(entry, rating=rating, now_dt=now, immediate_due=True))
                entry["review_count"] += 1
            if mastered is not None:
                entry["mastered"] = mastered
            if rating == 1:
                entry["mastered"] = False
            entry["updated_at"] = now.isoformat()
            _save_cards(path, state, entry["updated_at"])
        else:
            _, structured = _load_note_manifest_and_structured(task_id)
            if not any(k == source_kind and sid == section_id and (k == "wrong_quiz" or aid == annotation_id)
                       for k, sid, aid, _, _ in _deck_sources(state, structured)):
                raise FileNotFoundError("复习条目不存在")
            if source_kind == "wrong_quiz":
                entry = _record_quiz_practice_locked(task_id, section_id, selected_key=selected_key,
                                             mastered=mastered, rating=rating)
            else:
                entry = _set_pit_mastered_locked(task_id, section_id, annotation_id, mastered=mastered, rating=rating)
            now = _now_dt()
        return {"card_key": _key(source_kind, task_id, section_id, local), "source_kind": source_kind,
                "task_id": task_id, "mastered": entry["mastered"],
                "is_due": _is_entry_due(entry, mastered=entry["mastered"], now_dt=now),
                "fsrs": _fsrs_view(entry, now)}
