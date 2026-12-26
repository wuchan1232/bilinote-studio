"""统一蒸馏任务队列管理器。

职责：
1. 管理有并发上限的任务执行（默认并发 2，支持环境变量 BILINOTE_JOB_CONCURRENCY）；
2. 支持排队取消、运行中协作取消与失败/取消后单项重试；
3. 支持外部既有任务（如 generate_note / upgrade-structured）桥接追踪，实时推送 SSE；
4. 轻量持久化近期状态至 data/jobs_state.json，不改动既有 bili_note.db 表结构；
5. 重启后把中断任务标记为可继续，并通过 app.jobs.recovery 从落盘数据重建执行函数。
"""

from __future__ import annotations

from collections import deque
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import threading
import uuid
from typing import Any, Callable

from app.core.runtime import get_runtime
from app.jobs.events import JobEventBus
from app.jobs.recovery import RecoveryUnavailable, build_recovery, has_recovery
from app.jobs.models import (
    ACTIVE_JOB_STATUSES,
    STAGE_DEFAULT_PROGRESS,
    TERMINAL_JOB_STATUSES,
    CancellationToken,
    JobCancelledError,
    JobKind,
    JobRecord,
    JobSnapshot,
    JobSpec,
    JobStatus,
    utc_now_iso,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

ProgressUpdater = Callable[..., None]
JobRunner = Callable[[JobRecord, CancellationToken, ProgressUpdater], Any]

_MAX_RECENT_JOBS = 50
_NOTE_GENERATION_KINDS = frozenset({JobKind.GENERATE, JobKind.REGENERATE, JobKind.BATCH_ITEM})


_UNREAD = object()


def _read_note(task_id: str) -> Any:
    """已保存的笔记状态；读取失败时返回异常对象，由调用方决定如何处理。"""
    try:
        from app.services import note_storage

        return note_storage.get_task_state(note_storage.valid_id(task_id))
    except Exception as exc:
        return exc


def _has_nonempty_markdown(task: dict) -> bool:
    versions = task.get("markdown")
    if isinstance(versions, str):
        return bool(versions.strip())
    return isinstance(versions, list) and any(
        isinstance(v, dict) and isinstance(v.get("content"), str) and v["content"].strip()
        for v in versions
    )


def _parse_route_response(response: Any) -> dict:
    if isinstance(response, dict):
        return response
    try:
        body = json.loads(response.body)
    except (AttributeError, ValueError, TypeError):
        return {}
    return body if isinstance(body, dict) else {}


def _coerce_status(raw: JobStatus | str) -> JobStatus:
    if isinstance(raw, JobStatus):
        return raw
    text = str(raw or "").strip().upper()
    aliases = {
        "PENDING": JobStatus.QUEUED,
        "QUEUE": JobStatus.QUEUED,
        "QUEUED": JobStatus.QUEUED,
        "PARSING": JobStatus.PARSING,
        "DOWNLOADING": JobStatus.DOWNLOADING,
        "TRANSCRIBING": JobStatus.TRANSCRIBING,
        "SUMMARIZING": JobStatus.SUMMARIZING,
        "FORMATTING": JobStatus.FORMATTING,
        "SAVING": JobStatus.SAVING,
        "SUCCESS": JobStatus.SUCCESS,
        "FAILED": JobStatus.FAILED,
        "CANCELLED": JobStatus.CANCELLED,
    }
    return aliases.get(text, JobStatus.SUMMARIZING)


class _QueuedEntry:
    def __init__(
        self,
        record: JobRecord,
        spec: JobSpec,
        runner: JobRunner | None,
        token: CancellationToken,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.record = record
        self.spec = spec
        self.runner = runner
        self.token = token
        self.on_cancel = on_cancel


class JobManager:
    def __init__(
        self,
        *,
        max_concurrency: int | None = None,
        state_file: Path | None = None,
    ) -> None:
        raw_conc = max_concurrency or int(os.getenv("BILINOTE_JOB_CONCURRENCY", "2"))
        self._max_concurrency = max(1, raw_conc)
        self._state_file = state_file or (get_runtime().data_dir / "jobs_state.json")
        self._lock = threading.RLock()
        self._entries: dict[str, _QueuedEntry] = {}
        self._task_to_active_job: dict[str, str] = {}
        self._pending_queue: deque[str] = deque()
        self._running_ids: set[str] = set()
        self._resuming_tasks: set[str] = set()
        self._pool = ThreadPoolExecutor(max_workers=self._max_concurrency, thread_name_prefix="bilinote-job")
        self.event_bus = JobEventBus()
        self._load_state()

    # ---------------- 持久化与启动恢复 ----------------

    def _load_state(self) -> None:
        if not self._state_file.is_file():
            return
        try:
            raw = json.loads(self._state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        items = raw.get("jobs") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return
        changed = False
        records: list[tuple[JobRecord, dict[str, Any]]] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("job_id"):
                continue
            records.append((JobRecord.from_dict(item), item))
        # 中断的任务一个都不能丢（批量导入可能一次几十条）；普通历史只保留最近若干条。
        keep = [pair for pair in records if pair[0].is_active or pair[0].interrupted]
        history = [pair for pair in records if not (pair[0].is_active or pair[0].interrupted)]
        history.sort(key=lambda pair: pair[0].finished_at or pair[0].updated_at, reverse=True)
        if len(history) > _MAX_RECENT_JOBS:
            changed = True
        for record, item in keep + history[:_MAX_RECENT_JOBS]:
            payload_dict = dict(item["payload"]) if isinstance(item.get("payload"), dict) else {}
            if record.status in ACTIVE_JOB_STATUSES:
                if record.status == JobStatus.SAVING and record.kind in _NOTE_GENERATION_KINDS:
                    payload_dict["interrupted_stage"] = JobStatus.SAVING.value
                # 进程重启后，上次遗留的活跃任务收敛为“已中断”，等待用户继续
                was_summarizing = record.status == JobStatus.SUMMARIZING
                record.status = JobStatus.FAILED
                record.progress = 100
                if was_summarizing:
                    record.stage_message = "上次在生成阶段中断，外部请求状态未知，可继续"
                    record.error_summary = (
                        "应用在模型生成阶段重启导致任务中断；"
                        "若上次已发出外部模型请求，其结果状态未知，继续可能产生额外调用费用"
                    )
                else:
                    record.stage_message = "上次运行已中断，可继续"
                    record.error_summary = "应用重启导致任务中断"
                record.finished_at = record.finished_at or utc_now_iso()
                record.updated_at = utc_now_iso()
                record.interrupted = True
                changed = True
            _, is_deleted = self._note_state(record.task_id)
            if is_deleted and not record.is_active:
                changed = True
                continue
            spec = JobSpec(
                task_id=record.task_id,
                kind=record.kind,
                title=record.title,
                model_name=record.model_name,
                provider_id=record.provider_id,
                batch_id=record.batch_id,
                payload=payload_dict,
            )
            if record.status in (JobStatus.FAILED, JobStatus.CANCELLED) and has_recovery(record.kind):
                record.retryable = True
            entry = _QueuedEntry(record, spec, None, CancellationToken())
            self._entries[record.job_id] = entry
        for entry in self._entries.values():
            category, reason = self._classify_note_entry_locked(entry)
            changed |= self._apply_note_classification_locked(entry, category, reason)
        if changed:
            self._persist_state_locked()

    def _persist_state_locked(self) -> None:
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            records = self._ordered_records_locked()
            kept = [r for r in records if r.is_active or r.interrupted]
            recent = [r for r in records if not (r.is_active or r.interrupted)][:_MAX_RECENT_JOBS]
            jobs: list[dict[str, Any]] = []
            for rec in kept + recent:
                item = rec.to_public_dict()
                entry = self._entries.get(rec.job_id)
                # payload 只落盘供重启后重建任务，不进入 SSE / 列表接口
                if entry is not None and entry.spec.payload:
                    item["payload"] = entry.spec.payload
                jobs.append(item)
            payload = {"schema_version": 1, "jobs": jobs}
            tmp = self._state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._state_file)
        except Exception as exc:
            logger.debug("保存任务队列状态失败（不影响运行）: %s", exc)

    def _ordered_records_locked(self) -> list[JobRecord]:
        return sorted(
            (entry.record for entry in self._entries.values()),
            key=lambda r: r.created_at,
            reverse=True,
        )

    def _active_count_locked(self) -> int:
        return sum(1 for entry in self._entries.values() if entry.record.is_active)

    def _prune_recent_locked(self) -> None:
        terminals = [
            entry.record
            for entry in self._entries.values()
            if not entry.record.is_active and not entry.record.interrupted
        ]
        if len(terminals) <= _MAX_RECENT_JOBS:
            return
        terminals.sort(key=lambda r: r.finished_at or r.updated_at, reverse=True)
        for obsolete in terminals[_MAX_RECENT_JOBS:]:
            self._entries.pop(obsolete.job_id, None)

    # ---------------- 核心队列调度 ----------------

    def enqueue(
        self,
        spec: JobSpec,
        runner: JobRunner,
        *,
        job_id: str | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> JobRecord:
        jid = job_id or uuid.uuid4().hex
        record = JobRecord(
            job_id=jid,
            task_id=spec.task_id,
            kind=spec.kind,
            title=spec.title or spec.task_id,
            status=JobStatus.QUEUED,
            progress=STAGE_DEFAULT_PROGRESS[JobStatus.QUEUED],
            stage_message="排队等待中",
            model_name=spec.model_name,
            provider_id=spec.provider_id,
            batch_id=spec.batch_id,
            retryable=True,
        )
        token = CancellationToken()
        entry = _QueuedEntry(record, spec, runner, token, on_cancel=on_cancel)
        with self._lock:
            self._entries[jid] = entry
            self._task_to_active_job[spec.task_id] = jid
            self._pending_queue.append(jid)
            self._persist_state_locked()
            public = record.to_public_dict()
            active_count = self._active_count_locked()
        self.event_bus.publish("job.updated", {"job": public, "active_count": active_count})
        self._dispatch_locked_wrapper()
        return record

    def register_external_job(
        self,
        spec: JobSpec,
        *,
        job_id: str | None = None,
        on_cancel: Callable[[], None] | None = None,
        retry_runner: JobRunner | None = None,
    ) -> JobRecord:
        """为既有外部执行流（如 FastAPI BackgroundTasks）注册追踪记录。"""
        jid = job_id or uuid.uuid4().hex
        record = JobRecord(
            job_id=jid,
            task_id=spec.task_id,
            kind=spec.kind,
            title=spec.title or spec.task_id,
            status=JobStatus.QUEUED,
            progress=STAGE_DEFAULT_PROGRESS[JobStatus.QUEUED],
            stage_message="已入队，等待执行",
            model_name=spec.model_name,
            provider_id=spec.provider_id,
            batch_id=spec.batch_id,
            retryable=callable(retry_runner) or has_recovery(spec.kind),
        )
        entry = _QueuedEntry(record, spec, retry_runner, CancellationToken(), on_cancel=on_cancel)
        with self._lock:
            self._entries[jid] = entry
            self._task_to_active_job[spec.task_id] = jid
            self._persist_state_locked()
            public = record.to_public_dict()
            active_count = self._active_count_locked()
        self.event_bus.publish("job.updated", {"job": public, "active_count": active_count})
        return record

    def _dispatch_locked_wrapper(self) -> None:
        to_start: list[str] = []
        notifications = []
        with self._lock:
            while len(self._running_ids) < self._max_concurrency and self._pending_queue:
                jid = self._pending_queue.popleft()
                entry = self._entries.get(jid)
                if entry is None or not entry.record.is_active or entry.token.is_cancelled:
                    continue
                self._running_ids.add(jid)
                entry.record.started_at = entry.record.started_at or utc_now_iso()
                entry.record.status = JobStatus.PARSING
                entry.record.progress = STAGE_DEFAULT_PROGRESS[JobStatus.PARSING]
                entry.record.stage_message = "正在启动任务"
                entry.record.updated_at = utc_now_iso()
                self._persist_state_locked()
                to_start.append(jid)
                notifications.append({"job": entry.record.to_public_dict(), "active_count": self._active_count_locked()})
        for event in notifications:
            self.event_bus.publish("job.updated", event)
        for jid in to_start:
            self._pool.submit(self._execute_entry, jid)

    def _execute_entry(self, job_id: str) -> None:
        with self._lock:
            entry = self._entries.get(job_id)
        if entry is None or entry.runner is None:
            return

        def _updater(
            *,
            status: JobStatus | str | None = None,
            progress: int | None = None,
            stage_message: str | None = None,
            title: str | None = None,
        ) -> None:
            self.update_job(
                job_id,
                status=status,
                progress=progress,
                stage_message=stage_message,
                title=title,
            )

        try:
            entry.token.raise_if_cancelled()
            entry.runner(entry.record, entry.token, _updater)
            entry.token.raise_if_cancelled()
            self.complete_job(job_id)
        except Exception as exc:
            if isinstance(exc, JobCancelledError) or getattr(exc, "cancelled", False) or entry.token.is_cancelled:
                self.mark_cancelled(job_id, message=str(exc) or "任务已取消")
            else:
                self.fail_job(job_id, error_summary=str(exc) or exc.__class__.__name__)
        finally:
            with self._lock:
                self._running_ids.discard(job_id)
            self._dispatch_locked_wrapper()

    # ---------------- 状态更新与终态收敛 ----------------

    def update_job(
        self,
        job_id: str,
        *,
        status: JobStatus | str | None = None,
        progress: int | None = None,
        stage_message: str | None = None,
        title: str | None = None,
    ) -> JobRecord | None:
        coerced = _coerce_status(status) if status is not None else None
        if coerced in TERMINAL_JOB_STATUSES:
            if coerced == JobStatus.SUCCESS:
                return self.complete_job(job_id, stage_message=stage_message)
            if coerced == JobStatus.CANCELLED:
                return self.mark_cancelled(job_id, message=stage_message or "任务已取消")
            return self.fail_job(job_id, error_summary=stage_message or "任务失败")
        with self._lock:
            entry = self._entries.get(job_id)
            if entry is None or not entry.record.is_active:
                return None
            rec = entry.record
            if coerced is not None:
                rec.status = coerced
                if rec.started_at is None and coerced != JobStatus.QUEUED:
                    rec.started_at = utc_now_iso()
                if progress is None:
                    rec.progress = max(rec.progress, STAGE_DEFAULT_PROGRESS.get(coerced, rec.progress))
            if progress is not None:
                rec.progress = max(0, min(99, int(progress)))
            if stage_message is not None:
                rec.stage_message = stage_message
            if title:
                rec.title = title
            rec.updated_at = utc_now_iso()
            self._persist_state_locked()
            public = rec.to_public_dict()
            active_count = self._active_count_locked()
        self.event_bus.publish("job.updated", {"job": public, "active_count": active_count})
        return rec

    def sync_task_status(
        self,
        task_id: str,
        status: JobStatus | str,
        *,
        stage_message: str | None = None,
        title: str | None = None,
        cancelled: bool = False,
    ) -> JobRecord | None:
        """供 NoteGenerator._update_status 等既有代码按 task_id 同步当前活跃任务进度。"""
        with self._lock:
            job_id = self._task_to_active_job.get(task_id)
        if not job_id:
            return None
        if cancelled:
            return self.mark_cancelled(job_id, message=stage_message or "任务已取消")
        coerced = _coerce_status(status)
        if coerced == JobStatus.SUCCESS:
            return self.complete_job(job_id, stage_message=stage_message or "生成完成", title=title)
        if coerced == JobStatus.FAILED:
            return self.fail_job(job_id, error_summary=stage_message or "任务执行失败")
        if coerced == JobStatus.CANCELLED:
            return self.mark_cancelled(job_id, message=stage_message or "任务已取消")
        return self.update_job(job_id, status=coerced, stage_message=stage_message, title=title)

    def _finish_locked(
        self,
        job_id: str,
        *,
        final_status: JobStatus,
        event_name: str,
        stage_message: str,
        error_summary: str | None = None,
        title: str | None = None,
    ) -> tuple[JobRecord | None, dict[str, Any] | None, int, bool]:
        entry = self._entries.get(job_id)
        if entry is None:
            return None, None, self._active_count_locked(), False
        rec = entry.record
        if not rec.is_active:
            return rec, None, self._active_count_locked(), False
        prev_active = self._active_count_locked()
        if final_status == JobStatus.FAILED and rec.status == JobStatus.SAVING:
            entry.spec.payload["interrupted_stage"] = JobStatus.SAVING.value
        rec.status = final_status
        rec.progress = 100
        rec.stage_message = stage_message
        rec.error_summary = error_summary
        if title:
            rec.title = title
        now = utc_now_iso()
        rec.finished_at = now
        rec.updated_at = now
        if self._task_to_active_job.get(rec.task_id) == job_id:
            self._task_to_active_job.pop(rec.task_id, None)
        try:
            self._pending_queue.remove(job_id)
        except ValueError:
            pass
        self._prune_recent_locked()
        self._persist_state_locked()
        new_active = self._active_count_locked()
        drained = prev_active > 0 and new_active == 0
        return rec, rec.to_public_dict(), new_active, drained

    def complete_job(self, job_id: str, *, stage_message: str = "生成完成", title: str | None = None) -> JobRecord | None:
        with self._lock:
            rec, public, active_count, drained = self._finish_locked(
                job_id,
                final_status=JobStatus.SUCCESS,
                event_name="job.completed",
                stage_message=stage_message,
                error_summary=None,
                title=title,
            )
        if public is not None:
            self.event_bus.publish("job.completed", {"job": public, "active_count": active_count})
            if drained:
                self.event_bus.publish("queue.drained", {"active_count": 0, "last_job": public})
        return rec

    def fail_job(self, job_id: str, *, error_summary: str) -> JobRecord | None:
        with self._lock:
            rec, public, active_count, drained = self._finish_locked(
                job_id,
                final_status=JobStatus.FAILED,
                event_name="job.failed",
                stage_message="执行失败",
                error_summary=error_summary,
            )
        if public is not None:
            self.event_bus.publish("job.failed", {"job": public, "active_count": active_count})
            if drained:
                self.event_bus.publish("queue.drained", {"active_count": 0, "last_job": public})
        return rec

    def mark_cancelled(self, job_id: str, *, message: str = "任务已取消") -> JobRecord | None:
        with self._lock:
            rec, public, active_count, drained = self._finish_locked(
                job_id,
                final_status=JobStatus.CANCELLED,
                event_name="job.cancelled",
                stage_message=message,
                error_summary=None,
            )
        if public is not None:
            self.event_bus.publish("job.cancelled", {"job": public, "active_count": active_count})
            if drained:
                self.event_bus.publish("queue.drained", {"active_count": 0, "last_job": public})
        return rec

    # ---------------- 用户控制操作 ----------------

    def _mark_queued_note_cancelled(self, task_id: str, request_id: str | None) -> None:
        """队列等待期间取消时清理接续指针并同步取消终态，避免重启后旧记录被继续执行。"""
        if not task_id:
            return
        try:
            from app.services import note_storage

            note_storage.valid_id(task_id)
            task = note_storage.get_task(task_id)
            if not task:
                return
            form = dict(task.get("formData") or {})
            if form.get("continued_from_request_id") and (not request_id or form.get("request_id") == request_id):
                form.pop("continued_from_request_id", None)
                note_storage.save_task({"id": task_id, "formData": form})
            if task.get("status") not in ("SUCCESS", "FAILED"):
                note_storage.write_status(task_id, "FAILED", "已从队列取消", cancelled=True)
        except Exception as exc:
            logger.debug("排队取消同步 note_storage 状态失败 task_id=%s: %s", task_id, exc)

    def cancel(self, job_id: str) -> bool:
        callback: Callable[[], None] | None = None
        cancelled_immediately = False
        cancelled_task_id = ""
        cancelled_kind: JobKind | None = None
        cancelled_request_id: str | None = None
        with self._lock:
            entry = self._entries.get(job_id)
            if entry is None or not entry.record.is_active:
                return False
            entry.token.cancel("用户主动取消")
            callback = entry.on_cancel
            cancelled_task_id = entry.record.task_id
            cancelled_kind = entry.record.kind
            cancelled_request_id = (entry.spec.payload or {}).get("request_id")
            if job_id in self._pending_queue:
                try:
                    self._pending_queue.remove(job_id)
                except ValueError:
                    pass
                cancelled_immediately = True
            elif entry.runner is None and job_id not in self._running_ids:
                # 外部追踪任务：标记取消并触发外部回调
                cancelled_immediately = False
        if callable(callback):
            try:
                callback()
            except Exception as exc:
                logger.warning("执行任务取消回调失败 job_id=%s: %s", job_id, exc)
        if cancelled_immediately and cancelled_kind in _NOTE_GENERATION_KINDS:
            self._mark_queued_note_cancelled(cancelled_task_id, cancelled_request_id)
        if cancelled_immediately:
            self.mark_cancelled(job_id, message="已从队列取消")
        return True

    def _reset_note_storage_for_retry(self, task_id: str) -> None:
        """重试重新入队前重置 note_storage 终态，避免并发满排队期间读取到旧 FAILED 状态。"""
        if not task_id:
            return
        try:
            from app.services import note_storage

            note_storage.valid_id(task_id)
            has_stored_note = (
                note_storage.get_task(task_id) is not None
                or note_storage.status_path(task_id).is_file()
            )
            if not has_stored_note:
                return
            note_storage.clear_cancellation(task_id)
            note_storage.write_status(task_id, "PENDING", "已重新排队，等待执行")
        except Exception as exc:
            logger.debug("重试前同步重置 note_storage 状态失败 task_id=%s: %s", task_id, exc)

    def _sync_note_storage_for_retry(
        self,
        task_id: str,
        *,
        new_request_id: str,
        expected_request_id: str | None = None,
        expected_batch_id: str | None = None,
    ) -> bool:
        """重试重新入队前同步接续请求 ID 并重置终态，避免等待期间退出被误判为旧请求。"""
        if not task_id:
            return True
        from app.services import note_storage

        try:
            note_storage.valid_id(task_id)
            task = note_storage.get_task(task_id)
            has_stored_note = task is not None or note_storage.status_path(task_id).is_file()
        except Exception as exc:
            logger.debug("重试前读取 note_storage 状态失败 task_id=%s: %s", task_id, exc)
            return False
        if not has_stored_note:
            return True
        if task is not None:
            if task.get("archived_at"):
                raise RecoveryUnavailable("笔记已归档，请先恢复再继续")
            if task.get("status") == "SUCCESS" and _has_nonempty_markdown(task):
                raise RecoveryUnavailable("已有正文保存完成，不能重复执行")
            form = dict(task.get("formData") or {})
            current_req = form.get("request_id") or None
            current_prev_req = form.get("continued_from_request_id") or None
            current_batch = form.get("batch_id") or None
            if (expected_batch_id or None) != current_batch:
                raise RecoveryUnavailable("队列记录与当前批次或请求不符，不能重放")
            if (
                expected_request_id
                and expected_request_id not in {current_req, current_prev_req}
                and current_req != new_request_id
            ):
                raise RecoveryUnavailable("队列记录与当前批次或请求不符，不能重放")
            try:
                if current_req and current_req != new_request_id:
                    form["continued_from_request_id"] = current_req
                form["request_id"] = new_request_id
                note_storage.clear_cancellation(task_id)
                note_storage.save_task({"id": task_id, "status": "PENDING", "formData": form})
                note_storage.write_status(task_id, "PENDING", "已重新排队，等待执行")
                return True
            except Exception as exc:
                logger.warning("重试前同步接续请求 ID 失败 task_id=%s: %s", task_id, exc)
                try:
                    note_storage.write_status(task_id, "PENDING", "已重新排队，等待执行")
                except Exception:
                    pass
                return False
        self._reset_note_storage_for_retry(task_id)
        return True

    @staticmethod
    def _reconcile_entry_completed_locked(entry: _QueuedEntry) -> bool:
        rec = entry.record
        if rec.status == JobStatus.SUCCESS and not rec.interrupted and not rec.retryable:
            return False
        rec.status, rec.progress = JobStatus.SUCCESS, 100
        rec.retryable = rec.interrupted = False
        rec.stage_message, rec.error_summary = "已有正文保存完成", None
        rec.updated_at = utc_now_iso()
        rec.finished_at = rec.finished_at or rec.updated_at
        return True

    @staticmethod
    def _identity_matches(entry: _QueuedEntry, request_id, batch_id) -> bool:
        payload = entry.spec.payload or {}
        job_batch = entry.spec.batch_id or payload.get("batch_id")
        if (job_batch or None) != (batch_id or None):
            return False
        job_request = payload.get("request_id")
        if job_request:
            return job_request == request_id
        # 旧格式无 request_id，只允许确已中断或留有 SAVING 证据的记录。
        return entry.record.interrupted or payload.get("interrupted_stage") == "SAVING"

    def _has_request_entry_locked(self, task_id: str, request_id: str | None, exclude_job_id: str) -> bool:
        if not request_id:
            return False
        for jid, other in self._entries.items():
            if jid == exclude_job_id or other.record.task_id != task_id:
                continue
            if other.record.kind not in _NOTE_GENERATION_KINDS:
                continue
            if (other.spec.payload or {}).get("request_id") == request_id:
                return True
        return False

    def _classify_note_entry_locked(self, entry: _QueuedEntry, task: Any = _UNREAD) -> tuple[str, str]:
        rec, payload = entry.record, entry.spec.payload or {}
        if rec.kind not in _NOTE_GENERATION_KINDS or rec.is_active or rec.status == JobStatus.SUCCESS:
            return "normal", ""
        if payload.get("superseded_request"):
            return "stale", "旧请求已被替代，不能重复执行"
        from app.services import note_storage
        if task is _UNREAD:
            task = _read_note(rec.task_id)
        if isinstance(task, Exception):
            if payload.get("interrupted_stage") == "SAVING":
                return "save_blocked", "无法核验保存现场，请在笔记详情中检查"
            return "normal", ""
        if not task or task.get("archived_at"):
            return "normal", ""
        form = task.get("formData") or {}
        job_batch = entry.spec.batch_id or payload.get("batch_id")
        job_req = payload.get("request_id")
        form_req = form.get("request_id") or None
        job_prev_req = payload.get("continued_from_request_id") or None
        form_prev_req = form.get("continued_from_request_id") or None
        if (job_batch or None) != (form.get("batch_id") or None):
            return "stale", "队列记录与当前批次或请求不符，不能重放"
        saving = payload.get("interrupted_stage") == "SAVING" or task.get("last_active_status") == "SAVING"
        note_completed = task.get("status") == "SUCCESS" and _has_nonempty_markdown(task)
        note_cancelled = bool(task.get("cancelled")) or rec.status == JobStatus.CANCELLED
        if job_req and job_req != form_req:
            pending_manifest_gap = (
                bool(payload.get("continuation_pending"))
                and job_prev_req is not None
                and job_prev_req == form_req
            )
            pending_queue_gap = (
                form_prev_req is not None
                and job_req == form_prev_req
                and not self._has_request_entry_locked(rec.task_id, form_req, rec.job_id)
            )
            if (
                rec.interrupted
                and not saving
                and not note_completed
                and not note_cancelled
                and (pending_manifest_gap or pending_queue_gap)
            ):
                return "normal", ""
            return "stale", "队列记录与当前批次或请求不符，不能重放"
        matches = self._identity_matches(entry, form_req, form.get("batch_id"))
        if note_completed:
            if matches:
                return "completed", ""
            return "stale", "笔记已有完成结果，旧队列记录不能重放"
        if saving:
            if task.get("cancelled") or rec.status == JobStatus.CANCELLED:
                return "save_blocked", "本次保存已取消，请在笔记详情中确认"
            if not matches:
                return "save_blocked", "无法核验保存记录的请求归属，请在笔记详情中确认"
            try:
                folder = note_storage._note_dir(rec.task_id)
                journal = folder / "_meta" / "save-recovery.json" if folder else None
                if journal is not None and journal.exists() and not note_storage._read_json(journal):
                    return "save_blocked", "保存记录损坏，请在笔记详情中检查"
                summary = note_storage.save_recovery_summary(rec.task_id)
                if summary.get("available"):
                    return "save_only", ""
                return "save_blocked", summary.get("reason") or "无法恢复保存，请在笔记详情中确认"
            except Exception:
                return "save_blocked", "无法核验保存记录，请在笔记详情中检查"
        return "normal", ""

    def _apply_note_classification_locked(self, entry, category, reason):
        rec = entry.record
        if category == "completed":
            return self._reconcile_entry_completed_locked(entry)
        if category == "stale":
            if entry.spec.payload.get("superseded_request") and not rec.retryable and not rec.interrupted:
                return False
            entry.spec.payload["superseded_request"] = True
            rec.retryable = rec.interrupted = False
        elif category == "save_blocked":
            if not rec.retryable and rec.error_summary == reason:
                return False
            rec.retryable = False
        elif category == "save_only":
            if rec.retryable:
                return False
            rec.retryable = True
            rec.error_summary = None
            return True
        else:
            return False
        rec.error_summary, rec.updated_at = reason, utc_now_iso()
        return True

    def resolve_save_recovered_jobs(self, task_id, *, request_id=None, batch_id=None, target_job_id=None) -> list[str]:
        updated = []
        with self._lock:
            for jid, entry in self._entries.items():
                rec = entry.record
                if rec.task_id != task_id or rec.kind not in _NOTE_GENERATION_KINDS or rec.is_active:
                    continue
                if rec.status in (JobStatus.CANCELLED, JobStatus.SUCCESS) or entry.spec.payload.get("superseded_request"):
                    continue
                if target_job_id is not None and jid != target_job_id:
                    continue
                if not self._identity_matches(entry, request_id, batch_id):
                    continue
                if self._reconcile_entry_completed_locked(entry):
                    updated.append(jid)
            if updated:
                self._persist_state_locked()
        if updated:
            self._publish_snapshot()
        return updated

    def retry(self, job_id: str) -> JobRecord:
        with self._lock:
            entry = self._entries.get(job_id)
            if entry is None:
                raise KeyError("未找到指定任务")
            if entry.record.status == JobStatus.SUCCESS:
                raise ValueError("任务已经完成，不能重复执行")
            if entry.record.is_active:
                raise ValueError("任务正在运行，无需重复重试")
            spec = entry.spec
            active_jid = self._task_to_active_job.get(spec.task_id)
            active_entry = self._entries.get(active_jid) if active_jid else None
            if (active_entry is not None and active_entry.record.is_active) or spec.task_id in self._resuming_tasks:
                raise ValueError("该笔记已在队列中")
            self._resuming_tasks.add(spec.task_id)
            runner = entry.runner
            on_cancel = entry.on_cancel
            superseded = entry.record.interrupted
        try:
            with self._lock:
                category, reason = self._classify_note_entry_locked(entry)
                if self._apply_note_classification_locked(entry, category, reason):
                    self._persist_state_locked()
            if category in {"completed", "stale", "save_blocked"}:
                raise RecoveryUnavailable(reason or "已有正文保存完成，不能重复执行")
            if category == "save_only":
                from app.routers.note import retry_note_save
                from app.services import note_storage
                form = (note_storage.get_task(spec.task_id) or {}).get("formData") or {}
                if not self._identity_matches(entry, form.get("request_id"), form.get("batch_id")):
                    raise RecoveryUnavailable("保存记录已变化，请刷新队列")
                try:
                    response = _parse_route_response(retry_note_save(spec.task_id,
                        expected_request_id=form.get("request_id") or "", expected_batch_id=form.get("batch_id") or ""))
                except Exception:
                    response = {}
                if response.get("code") != 0:
                    reason = response.get("msg") or "保存仍未完成，请在详情页检查"
                    with self._lock:
                        if entry.record.status != JobStatus.SUCCESS:
                            entry.record.error_summary = reason
                            self._persist_state_locked()
                    raise RecoveryUnavailable(reason)
                self.resolve_save_recovered_jobs(spec.task_id, request_id=form.get("request_id"),
                    batch_id=form.get("batch_id"), target_job_id=job_id)
                with self._lock:
                    if entry.record.status != JobStatus.SUCCESS:
                        raise RecoveryUnavailable("保存已返回，请刷新并核对原队列记录")
                if spec.kind == JobKind.BATCH_ITEM:
                    from app.services.collection_overview import schedule_batch_check
                    schedule_batch_check(form.get("batch_id"))
                return entry.record
            spec = replace(spec, payload=dict(spec.payload or {}))
            prev_spec_req = spec.payload.get("request_id") or None
            spec.payload.pop("interrupted_stage", None)
            if runner is None:
                # 重启后或外部桥接任务没有内存中的 runner，从落盘数据重建
                try:
                    plan = build_recovery(spec)
                except RecoveryUnavailable:
                    raise
                except Exception as exc:
                    logger.warning("重建任务失败 job_id=%s: %s", job_id, exc)
                    raise RecoveryUnavailable("无法恢复该任务，请在笔记详情中重新生成") from exc
                runner = plan.runner
                on_cancel = plan.on_cancel
                spec.payload.update(getattr(plan, "payload_updates", None) or {})
            new_req = spec.payload.get("request_id") or None
            if spec.kind in _NOTE_GENERATION_KINDS and new_req:
                synced = self._sync_note_storage_for_retry(
                    spec.task_id,
                    new_request_id=new_req,
                    expected_request_id=spec.payload.get("continued_from_request_id") or prev_spec_req,
                    expected_batch_id=spec.batch_id or spec.payload.get("batch_id"),
                )
                if synced:
                    spec.payload.pop("continuation_pending", None)
                elif spec.payload.get("continued_from_request_id"):
                    spec.payload["continuation_pending"] = True
            else:
                self._reset_note_storage_for_retry(spec.task_id)
            new_record = self.enqueue(spec, runner, on_cancel=on_cancel)
            if superseded:
                # 已被新任务接续的中断记录不再保留，避免列表里同一篇出现两条
                with self._lock:
                    self._entries.pop(job_id, None)
                    self._persist_state_locked()
                self._publish_snapshot()
            return new_record
        finally:
            with self._lock:
                self._resuming_tasks.discard(spec.task_id)

    def _note_state(self, task_id: str, task: Any = _UNREAD) -> tuple[bool, bool]:
        """查询关联笔记状态，返回 (is_archived, is_deleted)。未落盘的虚构测试 ID 视为 (False, False)。"""
        if not task_id:
            return False, False
        if task is _UNREAD:
            task = _read_note(task_id)
        if isinstance(task, Exception):
            return False, False
        if task is not None:
            return bool(task.get("archived_at")), False
        from app.services import note_storage

        return False, (note_storage.ROOT / "_tombstones" / f"{task_id}.json").is_file()

    def resume_interrupted(self, job_ids: list[str] | None = None) -> dict[str, Any]:
        """继续因重启中断且支持恢复的任务，按原入队顺序重新排队；传入 job_ids 时仅恢复用户确认项。"""
        allowed_ids = (
            {str(jid).strip() for jid in job_ids if str(jid).strip()}
            if job_ids is not None
            else None
        )
        with self._lock:
            candidates = sorted(
                (
                    e for e in self._entries.values()
                    if e.record.interrupted
                    and not e.record.is_active
                    and (allowed_ids is None or e.record.job_id in allowed_ids)
                ),
                key=lambda e: e.record.created_at,
            )
            targets = []
            dirty = False
            for e in candidates:
                task = _read_note(e.record.task_id)
                category, reason = self._classify_note_entry_locked(e, task)
                dirty |= self._apply_note_classification_locked(e, category, reason)
                if category == "completed" or (allowed_ids is None and category in {"stale", "save_blocked"}):
                    continue
                is_archived, is_deleted = self._note_state(e.record.task_id, task)
                if allowed_ids is None and (is_archived or is_deleted):
                    continue
                targets.append((
                    e.record.job_id,
                    e.record.task_id,
                    e.record.title,
                    e.runner is not None or has_recovery(e.spec.kind),
                ))
            if dirty:
                self._persist_state_locked()
        resumed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        for job_id, task_id, title, recoverable in targets:
            if not recoverable:
                failed.append({"job_id": job_id, "task_id": task_id, "title": title, "reason": "该任务类型暂不支持从队列继续，请在笔记详情中重新生成"})
                continue
            try:
                new_record = self.retry(job_id)
            except (KeyError, ValueError) as exc:
                failed.append({"job_id": job_id, "task_id": task_id, "title": title, "reason": str(exc)})
                continue
            resumed.append(new_record.to_public_dict())
        return {"resumed": resumed, "failed": failed}

    def interrupted_count(self) -> int:
        with self._lock:
            count = 0
            dirty = False
            for e in self._entries.values():
                if not (e.record.interrupted and not e.record.is_active):
                    continue
                task = _read_note(e.record.task_id)
                category, reason = self._classify_note_entry_locked(e, task)
                dirty |= self._apply_note_classification_locked(e, category, reason)
                if category in {"completed", "stale", "save_blocked"}:
                    continue
                if not (e.runner is not None or has_recovery(e.spec.kind)):
                    continue
                is_archived, is_deleted = self._note_state(e.record.task_id, task)
                if is_archived or is_deleted:
                    continue
                count += 1
            if dirty:
                self._persist_state_locked()
            return count

    def clear_finished(self) -> int:
        """仅清空已成功完成的近期记录，保留失败、取消与中断任务以免丢失继续或排错入口。"""
        with self._lock:
            finished_ids = [
                jid for jid, entry in self._entries.items()
                if entry.record.status == JobStatus.SUCCESS
            ]
            for jid in finished_ids:
                self._entries.pop(jid, None)
            if finished_ids:
                self._persist_state_locked()
        if finished_ids:
            self._publish_snapshot()
        return len(finished_ids)

    def dismiss_job(self, job_id: str) -> bool:
        """移除单条已结束或已中断的队列记录（不影响笔记正文与缓存）。"""
        with self._lock:
            entry = self._entries.get(job_id)
            if entry is None:
                raise KeyError("未找到指定任务")
            if entry.record.is_active:
                raise ValueError("任务正在运行，请先取消")
            self._entries.pop(job_id, None)
            self._persist_state_locked()
        self._publish_snapshot()
        return True

    def sync_note_state(self, task_id: str, *, deleted: bool = False) -> None:
        """笔记归档、恢复或永久删除后同步刷新队列记录并推送快照。"""
        if not task_id:
            return
        with self._lock:
            matched_ids = [
                jid for jid, entry in self._entries.items()
                if entry.record.task_id == task_id and not entry.record.is_active
            ]
            if not matched_ids:
                return
            if deleted:
                for jid in matched_ids:
                    self._entries.pop(jid, None)
                self._persist_state_locked()
        self._publish_snapshot()

    # ---------------- 查询接口 ----------------

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._lock:
            entry = self._entries.get(job_id)
            return entry.record if entry else None

    def get_active_job_for_task(self, task_id: str) -> JobRecord | None:
        with self._lock:
            jid = self._task_to_active_job.get(task_id)
            if not jid:
                return None
            entry = self._entries.get(jid)
            return entry.record if entry and entry.record.is_active else None

    def get_queued_job_for_task(self, task_id: str) -> JobRecord | None:
        """由本队列负责执行、尚未结束的任务；不含只登记进度的外部任务。"""
        with self._lock:
            entry = self._entries.get(self._task_to_active_job.get(task_id) or "")
            return entry.record if entry and entry.runner is not None and entry.record.is_active else None

    def has_pending_job(self, task_ids: list[str]) -> bool:
        """这些笔记里是否还有排队、运行中，或因重启中断、等用户继续的任务。"""
        wanted = set(task_ids)
        with self._lock:
            for entry in self._entries.values():
                rec = entry.record
                if rec.task_id not in wanted:
                    continue
                if rec.is_active:
                    return True
                if rec.interrupted:
                    task = _read_note(rec.task_id)
                    if not any(self._note_state(rec.task_id, task)) \
                            and self._classify_note_entry_locked(entry, task)[0] not in {"completed", "stale"}:
                        return True
        return False

    def _publish_snapshot(self) -> None:
        self.event_bus.publish("snapshot", self.list_jobs().to_dict())

    def list_jobs(self) -> JobSnapshot:
        # 每条历史记录都要核对笔记文件。先在锁外读好，避免拖住任务进度更新；
        # 期间有变化的记录（updated_at 不同）在锁内重读，不用过期的笔记状态下结论。
        with self._lock:
            finished = [(r.job_id, r.updated_at, r.task_id) for r in self._ordered_records_locked() if not r.is_active]
        notes = {task_id: _read_note(task_id) for task_id in {item[2] for item in finished}}
        prepared = {job_id: (updated_at, notes[task_id]) for job_id, updated_at, task_id in finished}
        with self._lock:
            ordered = self._ordered_records_locked()
            active = [r.to_public_dict() for r in ordered if r.is_active]
            interrupted_items: list[dict[str, Any]] = []
            other_items: list[dict[str, Any]] = []
            dirty = False
            for rec in ordered:
                if rec.is_active:
                    continue
                seen_at, task = prepared.get(rec.job_id, (None, _UNREAD))
                if seen_at != rec.updated_at:
                    task = _read_note(rec.task_id)
                is_archived, is_deleted = self._note_state(rec.task_id, task)
                if is_deleted:
                    continue
                entry = self._entries[rec.job_id]
                category, reason = self._classify_note_entry_locked(entry, task)
                dirty |= self._apply_note_classification_locked(entry, category, reason)
                item = rec.to_public_dict()
                item["save_recovery_available"] = category == "save_only"
                effective_retryable = bool(rec.retryable) and (not is_archived)
                item["retryable"] = effective_retryable
                item["note_archived"] = is_archived
                if rec.interrupted and effective_retryable:
                    interrupted_items.append(item)
                elif len(other_items) < _MAX_RECENT_JOBS:
                    other_items.append(item)
            if dirty:
                self._persist_state_locked()
            return JobSnapshot(active=active, recent=interrupted_items + other_items, active_count=len(active))

    def shutdown(self, wait: bool = True) -> None:
        self._pool.shutdown(wait=wait)


_manager_lock = threading.Lock()
_manager_instance: JobManager | None = None


def get_job_manager() -> JobManager:
    global _manager_instance
    if _manager_instance is None:
        with _manager_lock:
            if _manager_instance is None:
                _manager_instance = JobManager()
    return _manager_instance


def set_job_manager(manager: JobManager) -> JobManager:
    global _manager_instance
    with _manager_lock:
        _manager_instance = manager
        return manager


def reset_job_manager() -> None:
    global _manager_instance
    with _manager_lock:
        _manager_instance = None
