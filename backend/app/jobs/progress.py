"""Progress inside a stage (transcription %, summary chunk x/N) for the queue.

``NoteGenerator._update_status`` marks which task and stage the current
thread is working on (``set_current_stage``). Code deep inside a stage, such
as a transcriber or the chunked summarizer, then calls
``report_stage_progress(fraction, message)`` without knowing the task id.

The fraction is mapped into the stage's band of the overall progress bar
(for example TRANSCRIBING 48 -> SUMMARIZING 74), so the bar keeps moving
instead of sitting at the stage's fixed value. Updates are throttled, because
every update rewrites the job state file and goes out over SSE.
"""
from __future__ import annotations

import math
import threading
import time
from contextvars import ContextVar
from typing import Callable, Optional

from app.jobs.models import STAGE_DEFAULT_PROGRESS, TERMINAL_JOB_STATUSES, JobStatus

MIN_INTERVAL_SECONDS = 1.0

_current_stage: ContextVar[Optional[tuple[str, JobStatus]]] = ContextVar("job_current_stage", default=None)
# task_id -> (time, value, message, stage) of the last update that went out
_last_sent: dict[str, tuple[float, int, str, JobStatus]] = {}
_last_lock = threading.Lock()
_clock: Callable[[], float] = time.monotonic


def _coerce(status) -> Optional[JobStatus]:
    raw = str(getattr(status, "value", status) or "").strip().upper()
    if raw in ("PENDING", "QUEUE"):
        return JobStatus.QUEUED
    try:
        return JobStatus(raw)
    except ValueError:
        return None


def set_current_stage(task_id: Optional[str], status) -> None:
    """Remember the task/stage this thread is in; terminal states clear it."""
    coerced = _coerce(status)
    if not task_id or coerced is None or coerced in TERMINAL_JOB_STATUSES:
        if task_id:
            with _last_lock:
                _last_sent.pop(task_id, None)
        _current_stage.set(None)
        return
    _current_stage.set((task_id, coerced))


def stage_band(status: JobStatus) -> tuple[int, int]:
    """Overall progress range for a stage: its default up to just below the next stage."""
    low = STAGE_DEFAULT_PROGRESS.get(status, 0)
    higher = [v for s, v in STAGE_DEFAULT_PROGRESS.items() if v > low and s not in TERMINAL_JOB_STATUSES]
    high = min(higher) - 1 if higher else 99
    return low, max(low, high)


def report_stage_progress(fraction: float, message: Optional[str] = None, *, force: bool = False) -> bool:
    """Report progress within the current stage. Returns True if an update went out.

    Never raises: progress is cosmetic and must not break a running task.
    """
    stage = _current_stage.get()
    if stage is None:
        return False
    task_id, status = stage
    try:
        raw_fraction = float(fraction)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(raw_fraction):
        return False
    fraction = min(1.0, max(0.0, raw_fraction))
    low, high = stage_band(status)
    value = low + int(round((high - low) * fraction))
    text = message or ""
    now = _clock()
    with _last_lock:
        last = _last_sent.get(task_id)
        if last and last[3] == status:
            last_time, last_value, last_text, _ = last
            # A stage can contain several passes (audio, then video download):
            # never move the bar backwards, only update the message.
            value = max(value, last_value)
            if not force and ((value, text) == (last_value, last_text) or now - last_time < MIN_INTERVAL_SECONDS):
                return False
    try:
        from app.jobs.manager import get_job_manager

        manager = get_job_manager()
        record = manager.get_active_job_for_task(task_id)
        # Only move a job that is still in the stage we were told about.
        if record is None or record.status != status:
            return False
        updated = manager.update_job(record.job_id, progress=value, stage_message=message)
        if updated is None:
            return False
        with _last_lock:
            _last_sent[task_id] = (now, value, text, status)
        return True
    except Exception:
        return False


def ydl_progress_hook(info: dict) -> None:
    """yt-dlp ``progress_hooks`` entry: download percentage while DOWNLOADING."""
    if not isinstance(info, dict) or info.get("status") != "downloading":
        return
    total = info.get("total_bytes") or info.get("total_bytes_estimate")
    done = info.get("downloaded_bytes")
    if not total or done is None:
        return
    fraction = done / total
    report_stage_progress(
        fraction,
        f"下载中 {min(100, int(fraction * 100))}%（{done / 1048576:.1f} / {total / 1048576:.1f} MB）",
    )


def format_clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
