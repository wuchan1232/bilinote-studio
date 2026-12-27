"""字幕翻译的后台执行、进度、续译与设置。

每译完一批就写回笔记，进度记在 transcript["translation"]。停止、出错或应用重启后，
从 pending 里还没译的句子继续，已经付费得到的译文不会丢，也不会重复请求。
"""

from __future__ import annotations

import json
import logging
import os
import queue
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.services import note_storage
from app.services import transcript_translator as translator

logger = logging.getLogger(__name__)

AUTO_MODES = ("off", "short", "all")
AUTO_SHORT_LIMIT = 260
PARALLEL = 3
RETRY_LINES = 12
_SETTINGS_LOCK = threading.RLock()


# ---------------------------------------------------------------- 设置

def _settings_path() -> Path:
    explicit = os.getenv("CAPTION_TRANSLATION_FILE")
    return Path(explicit) if explicit else note_storage.ROOT.parent / "data" / "caption_translation.json"


def read_settings() -> dict:
    with _SETTINGS_LOCK:
        try:
            raw = json.loads(_settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        return {
            "auto": raw.get("auto") if raw.get("auto") in AUTO_MODES else "short",
            "target_lang": raw.get("target_lang") if raw.get("target_lang") in translator.TARGET_LANGS else translator.DEFAULT_TARGET,
            "short_limit": AUTO_SHORT_LIMIT,
        }


def write_settings(changes: dict) -> dict:
    if changes.get("auto") not in (None, *AUTO_MODES):
        raise ValueError("自动翻译方式无效")
    if changes.get("target_lang") not in (None, *translator.TARGET_LANGS):
        raise ValueError("不支持这种译文语言")
    with _SETTINGS_LOCK:
        current = read_settings()
        data = {key: changes.get(key) or current[key] for key in ("auto", "target_lang")}
        path = _settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        note_storage._atomic_json(path, data)
        return read_settings()


# ---------------------------------------------------------------- 进度

def _pack(indices: list[int]) -> list[list[int]]:
    """连续序号合并成 [起, 止]，长字幕的剩余列表不会写得很大。"""
    ranges: list[list[int]] = []
    for index in sorted(indices):
        if ranges and index == ranges[-1][1] + 1:
            ranges[-1][1] = index
        else:
            ranges.append([index, index])
    return ranges


def _unpack(ranges: Any) -> Optional[list[int]]:
    try:
        return [index for start, end in ranges for index in range(int(start), int(end) + 1)]
    except (TypeError, ValueError):
        return None


def _parts(task: Optional[dict]) -> tuple[dict, list, dict]:
    transcript = (task or {}).get("transcript")
    transcript = transcript if isinstance(transcript, dict) else {}
    segments = transcript.get("segments")
    meta = transcript.get("translation")
    return transcript, segments if isinstance(segments, list) else [], meta if isinstance(meta, dict) else {}


def _remaining(segments: list, meta: dict) -> list[int]:
    """还没译的句子。整篇重译时旧译文还在，所以以 pending 为准。"""
    texts = [index for index, item in enumerate(segments) if translator.segment_text(item)]
    pending = _unpack(meta.get("pending")) if meta.get("pending") is not None else None
    if pending is None:
        return [index for index in texts if not translator.segment_translation(segments[index])]
    wanted = set(pending)
    return [index for index in texts if index in wanted or not translator.segment_translation(segments[index])]


def _state(task_id: str, task: Optional[dict], rev: Optional[int] = None) -> dict:
    if not task:
        raise FileNotFoundError("笔记不存在")
    transcript, segments, meta = _parts(task)
    settings = read_settings()
    total = sum(1 for item in segments if translator.segment_text(item))
    left = len(_remaining(segments, meta))
    job = _jobs.get(task_id)
    status, message = meta.get("status"), meta.get("message") or ""
    if job:
        status, message = job.status, job.message
    elif status == "running":
        status, message = "paused", "应用重启，翻译中断"
    elif status not in ("paused", "skipped") or not left:
        has_translation = any(translator.segment_translation(item) for item in segments)
        status = "done" if total and not left else "paused" if has_translation else "idle"
        message = ""
    state = {
        "status": status,
        "message": message,
        "stopping": bool(job and job.stop.is_set()),
        "done": total - left,
        "total": total,
        "target_lang": (meta.get("target_lang") or translator.DEFAULT_TARGET) if status in ("done", "paused", "running", "queued") else settings["target_lang"],
        "next_target_lang": settings["target_lang"],
        "needed": status in ("idle", "skipped") and translator.needs_translation(segments, transcript.get("language"), settings["target_lang"]),
        "rev": int(meta.get("rev") or 0),
    }
    if rev is None or rev != state["rev"]:
        state["texts"] = {str(index): text for index, item in enumerate(segments) if (text := translator.segment_translation(item))}
    return state


def get_state(task_id: str, rev: Optional[int] = None) -> dict:
    return _state(task_id, note_storage.get_task_state(note_storage.valid_id(task_id)), rev)


class _SourceChanged(RuntimeError):
    pass


def _save(task_id: str, sources: dict[int, str], texts: dict[int, str], **meta: Any) -> None:
    """在存储锁内合并译文，不覆盖同时发生的重新生成；原句变了就停下。"""
    def change(transcript: dict) -> dict:
        segments = [dict(item) for item in transcript.get("segments") or []]
        for index in sources:
            if index >= len(segments) or translator.segment_text(segments[index]) != sources[index]:
                raise _SourceChanged("字幕已经更新")
        for index, text in texts.items():
            segments[index]["translated_text"] = text
        current = transcript.get("translation") if isinstance(transcript.get("translation"), dict) else {}
        return {**transcript, "segments": segments, "translation": {
            **current, **meta,
            "rev": int(current.get("rev") or 0) + 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }}

    note_storage.update_transcript(task_id, change)


# ---------------------------------------------------------------- 执行

class _Stopped(RuntimeError):
    cancelled = True


class _Job:
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.status = "queued"
        self.message = ""
        self.stop = threading.Event()
        self.stop_reason = "已停止"

    def check(self) -> None:
        if self.stop.is_set():
            raise _Stopped(self.stop_reason)

    def notify(self, seconds: float, reason: str) -> None:
        from app.utils.rate_limit import wait_message

        self.message = wait_message(seconds, reason) if seconds > 0 else ""


_lock = threading.RLock()
_jobs: dict[str, _Job] = {}
_queue: "queue.SimpleQueue[_Job]" = queue.SimpleQueue()
_worker: Optional[threading.Thread] = None


def start(task_id: str, *, restart: bool = False) -> dict:
    """开始、继续或整篇重译。同一篇只有一个任务，重复点击返回当前进度。"""
    global _worker
    note_storage.valid_id(task_id)
    with _lock:
        task = note_storage.get_task_state(task_id)
        if task_id in _jobs:
            return _state(task_id, task)
        _, segments, meta = _parts(task)
        if not task:
            raise FileNotFoundError("笔记不存在")
        texts = [index for index, item in enumerate(segments) if translator.segment_text(item)]
        if not texts:
            raise ValueError("这篇笔记没有字幕")
        pending = texts if restart else _remaining(segments, meta)
        # 继续时沿用这篇已有译文的语言，免得改了设置就把整篇重译一遍；没有标记的旧译文都是中文
        resuming = not restart and any(translator.segment_translation(item) for item in segments)
        target = (meta.get("target_lang") or translator.DEFAULT_TARGET) if resuming else read_settings()["target_lang"]
        if not pending:
            return _state(task_id, task)
        provider_id, model_name = translator.translation_model(task)
        _save(task_id, {}, {}, status="running", message="", target_lang=target, pending=_pack(pending),
              provider_id=provider_id, model_name=model_name,
              usage={"requests": 0, "input_tokens": 0, "output_tokens": 0} if not resuming or not meta.get("usage") else meta["usage"])
        job = _jobs[task_id] = _Job(task_id)
        _queue.put(job)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="caption-translation", daemon=True)
            _worker.start()
        return get_state(task_id)


def stop(task_id: str) -> dict:
    with _lock:
        job = _jobs.get(note_storage.valid_id(task_id))
        if job:
            # 已发出的请求已经计费，等它们返回并保存
            job.stop.set()
    return get_state(task_id)


def shutdown() -> None:
    with _lock:
        for job in _jobs.values():
            job.stop_reason = "应用已退出，翻译中断"
            job.stop.set()


def auto_start(task_id: str, output_language: str = "zh-CN") -> None:
    """笔记生成完成后调用。没有自动翻译时把原因留在原文区，不影响笔记。"""
    try:
        mode = read_settings()["auto"]
        if mode == "off" or str(output_language or "").strip().lower() == "source":
            return
        task = note_storage.get_task_state(task_id)
        transcript, segments, meta = _parts(task)
        raw = ((task or {}).get("audioMeta") or {}).get("raw_info")
        if not segments or (isinstance(raw, dict) and raw.get("media_kind") == "text_post"):
            return
        if not translator.needs_translation(segments, transcript.get("language"), read_settings()["target_lang"]):
            return
        # 重新生成时沿用已有译文；用户停下的翻译也不自动继续
        if meta or any(translator.segment_translation(item) for item in segments):
            return
        total = sum(1 for item in segments if translator.segment_text(item))
        if mode == "short" and total > AUTO_SHORT_LIMIT:
            _save(task_id, {}, {}, status="skipped", message=f"字幕有 {total} 句，较长，没有自动翻译")
            return
        try:
            start(task_id)
        except translator.NoModelError as exc:
            _save(task_id, {}, {}, status="skipped", message=str(exc))
    except Exception as exc:
        logger.warning("字幕自动翻译没有开始：%s", type(exc).__name__)


def _work() -> None:
    while True:
        job = _queue.get()
        try:
            _run(job)
        except Exception:
            logger.exception("字幕翻译任务异常 task_id=%s", job.task_id)
        finally:
            with _lock:
                _jobs.pop(job.task_id, None)


def _failure(exc: Exception) -> tuple[str, bool]:
    """返回给用户看的原因和下一步，以及是否值得再试下一批。"""
    from app.utils.ai_errors import error_details
    from app.utils.rate_limit import is_quota_error, is_rate_limit_error

    if isinstance(exc, translator.NoModelError) or getattr(exc, "rate_limit_exhausted", False):
        return str(exc), False
    details = error_details(exc)
    status = details.get("http_status")
    if is_quota_error(exc) or status == 402:
        return "模型额度不足，充值或换模型后可继续", False
    if status in (401, 403):
        return "模型拒绝了请求，请检查 API Key 和模型权限", False
    if status == 404:
        return "模型不存在，请在“设置 → 模型与 API”里检查", False
    if is_rate_limit_error(exc):
        return "模型请求过于频繁，稍后可继续", True
    if details["kind"] in ("timeout", "connection"):
        return "连不上模型，请检查网络后继续", True
    if status and status >= 500:
        return "模型服务暂时不可用，稍后可继续", True
    return f"模型返回错误：{details['detail'][:120]}", True


def _run(job: _Job) -> None:
    task_id = job.task_id
    try:
        task = note_storage.get_task_state(task_id)
        if not task:
            return
        _, segments, meta = _parts(task)
        left = _remaining(segments, meta)
        texts = {index: translator.segment_text(segments[index]) for index in left}
        context = [translator.segment_text(item) for item in segments]
        target, provider_id, model_name = meta["target_lang"], meta["provider_id"], meta["model_name"]
        title = str(((task.get("audioMeta") or {}).get("title")) or "")[:120]
        usage = {key: int((meta.get("usage") or {}).get(key) or 0) for key in ("requests", "input_tokens", "output_tokens")}
        job.status = "running"
        message = ""
        gpts: "queue.SimpleQueue[Any]" = queue.SimpleQueue()

        def request(batch: list[tuple[int, str]]) -> tuple[dict[int, str], dict]:
            job.check()
            # UniversalGPT 记着重试次数，不能同时给两个请求用
            try:
                gpt = gpts.get_nowait()
            except queue.Empty:
                gpt = translator.create_gpt(provider_id, model_name, cancel_check=job.check, notify=job.notify)
            try:
                first = batch[0][0]
                before = [line for line in context[max(0, first - translator.CONTEXT_LINES):first] if line]
                return translator.translate_batch(gpt, batch, target, title=title, before=before)
            finally:
                gpts.put(gpt)

        with ThreadPoolExecutor(max_workers=PARALLEL, thread_name_prefix="caption-batch") as pool:
            for lines in (translator.BATCH_LINES, RETRY_LINES):
                # 第二轮只补模型漏掉的句子
                batches = translator.split_batches([(index, texts[index]) for index in left], lines)
                if not batches or message:
                    break
                running: dict = {}
                failures = 0
                while batches or running:
                    while batches and len(running) < PARALLEL and not message:
                        batch = batches.pop(0)
                        running[pool.submit(request, batch)] = batch
                    if not running:
                        break
                    for future in wait(running, return_when=FIRST_COMPLETED).done:
                        batch = running.pop(future)
                        try:
                            translated, used = future.result()
                        except _Stopped as exc:
                            message = message or str(exc)
                            continue
                        except Exception as exc:
                            failures += 1
                            reason, worth_trying = _failure(exc)
                            logger.warning("一批字幕翻译失败 task_id=%s：%s", task_id, type(exc).__name__)
                            # 连续失败多半是额度或网络问题，不再逐批尝试
                            if not worth_trying or failures >= 2 or not (batches or running):
                                message = message or reason
                            continue
                        failures = 0
                        job.message = ""
                        usage["requests"] += 1
                        usage["input_tokens"] += used.get("prompt_tokens") or 0
                        usage["output_tokens"] += used.get("completion_tokens") or 0
                        left = [index for index in left if index not in translated]
                        _save(task_id, {index: text for index, text in batch}, translated, pending=_pack(left), usage=usage)
        if left and not message:
            message = f"还有 {len(left)} 句没有译出，可继续"
        _save(task_id, {}, {}, status="paused" if left else "done", message=message if left else "", pending=_pack(left), usage=usage)
    except FileNotFoundError:
        # 翻译途中笔记被删除
        return
    except _SourceChanged as exc:
        _save(task_id, {}, {}, status="paused", message=f"{exc}，请重新翻译", pending=None)
    except Exception as exc:
        reason, _ = _failure(exc)
        try:
            _save(task_id, {}, {}, status="paused", message=reason)
        except (OSError, ValueError):
            pass
        raise
