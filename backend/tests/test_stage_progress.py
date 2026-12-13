"""Progress inside a stage: band mapping, throttling, and the job queue update."""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from app.jobs import progress
from app.jobs.manager import JobManager, set_job_manager, reset_job_manager
from app.jobs.models import JobKind, JobSpec, JobStatus


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(progress, "_clock", fake)
    progress._last_sent.clear()
    yield fake
    progress._last_sent.clear()
    progress.set_current_stage(None, None)


@pytest.fixture
def manager(tmp_path):
    instance = JobManager(max_concurrency=1, state_file=tmp_path / "jobs_state.json")
    set_job_manager(instance)
    yield instance
    reset_job_manager()
    instance.shutdown(wait=False)


def _job(manager, task_id="task-1", status=JobStatus.TRANSCRIBING):
    record = manager.register_external_job(JobSpec(task_id=task_id, kind=JobKind.GENERATE, title="t"))
    manager.update_job(record.job_id, status=status)
    return record


def test_stage_bands_follow_the_default_stage_progress():
    assert progress.stage_band(JobStatus.DOWNLOADING) == (25, 47)
    assert progress.stage_band(JobStatus.TRANSCRIBING) == (48, 73)
    assert progress.stage_band(JobStatus.SUMMARIZING) == (74, 87)
    assert progress.stage_band(JobStatus.SAVING) == (95, 99)


def test_without_a_current_stage_nothing_is_reported(clock, manager):
    progress.set_current_stage(None, None)
    assert progress.report_stage_progress(0.5, "x") is False


def test_report_moves_the_job_inside_its_stage_band(clock, manager):
    record = _job(manager)
    progress.set_current_stage("task-1", "TRANSCRIBING")
    assert progress.report_stage_progress(0.5, "本地转写 50%") is True
    job = manager.get_job(record.job_id)
    assert job.progress == 48 + round(25 * 0.5)
    assert job.stage_message == "本地转写 50%"
    assert job.status == JobStatus.TRANSCRIBING


def test_updates_are_throttled_unless_forced(clock, manager):
    record = _job(manager)
    progress.set_current_stage("task-1", JobStatus.TRANSCRIBING)
    assert progress.report_stage_progress(0.1, "a") is True
    clock.now += 0.3
    assert progress.report_stage_progress(0.2, "b") is False
    assert progress.report_stage_progress(0.3, "c", force=True) is True
    clock.now += 1.5
    assert progress.report_stage_progress(0.3, "c") is False  # nothing changed
    assert progress.report_stage_progress(0.4, "d") is True
    assert manager.get_job(record.job_id).stage_message == "d"


def test_bar_never_moves_back_within_a_stage(clock, manager):
    record = _job(manager, status=JobStatus.DOWNLOADING)
    progress.set_current_stage("task-1", "DOWNLOADING")
    progress.report_stage_progress(0.9, "音频 90%")
    high = manager.get_job(record.job_id).progress
    clock.now += 2
    progress.report_stage_progress(0.1, "视频 10%")
    job = manager.get_job(record.job_id)
    assert job.progress == high
    assert job.stage_message == "视频 10%"


def test_stale_stage_does_not_touch_the_job(clock, manager):
    record = _job(manager, status=JobStatus.SUMMARIZING)
    before = manager.get_job(record.job_id).progress
    progress.set_current_stage("task-1", "TRANSCRIBING")
    assert progress.report_stage_progress(0.9, "late") is False
    assert manager.get_job(record.job_id).progress == before
    assert "task-1" not in progress._last_sent

    # After switching to the expected stage, the same value is not suppressed by the failed update.
    manager.update_job(record.job_id, status=JobStatus.TRANSCRIBING)
    assert progress.report_stage_progress(0.9, "late") is True


def test_non_finite_fraction_is_ignored(clock, manager):
    _job(manager)
    progress.set_current_stage("task-1", "TRANSCRIBING")
    assert progress.report_stage_progress(float("nan"), "bad") is False
    assert progress.report_stage_progress(float("inf"), "bad") is False


def test_terminal_status_clears_the_stage(clock, manager):
    _job(manager)
    progress.set_current_stage("task-1", "TRANSCRIBING")
    progress.set_current_stage("task-1", "SUCCESS")
    assert progress.report_stage_progress(0.5) is False
    assert "task-1" not in progress._last_sent


def test_stage_is_per_thread(clock, manager):
    progress.set_current_stage("task-1", "TRANSCRIBING")
    seen = {}
    worker = threading.Thread(target=lambda: seen.setdefault("stage", progress._current_stage.get()))
    worker.start()
    worker.join()
    assert seen["stage"] is None


def test_report_never_raises_when_the_manager_fails(clock, monkeypatch):
    import app.jobs.manager as manager_module

    def broken():
        raise RuntimeError("no manager")

    monkeypatch.setattr(manager_module, "get_job_manager", broken)
    progress.set_current_stage("task-1", "TRANSCRIBING")
    assert progress.report_stage_progress(0.5, "x") is False
    assert progress.report_stage_progress("bad") is False


def test_ydl_hook_reports_download_percentage(monkeypatch):
    calls = []
    monkeypatch.setattr(progress, "report_stage_progress", lambda f, m=None, **_: calls.append((f, m)))
    progress.ydl_progress_hook({"status": "downloading", "downloaded_bytes": 5 * 1048576, "total_bytes": 20 * 1048576})
    progress.ydl_progress_hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes_estimate": 4})
    progress.ydl_progress_hook({"status": "finished", "downloaded_bytes": 4, "total_bytes": 4})
    progress.ydl_progress_hook({"status": "downloading", "downloaded_bytes": 1})
    assert calls == [(0.25, "下载中 25%（5.0 / 20.0 MB）"), (0.25, "下载中 25%（0.0 / 0.0 MB）")]


def test_format_clock():
    assert progress.format_clock(65.9) == "01:05"
    assert progress.format_clock(3725) == "1:02:05"


def test_whisper_reports_progress_per_segment(monkeypatch):
    from app.transcriber import whisper

    calls = []
    monkeypatch.setattr(whisper, "report_stage_progress", lambda f, m=None, **_: calls.append((round(f, 2), m)))

    class Model:
        def transcribe(self, file_path, **kwargs):
            segs = [SimpleNamespace(start=0, end=30, text="a"), SimpleNamespace(start=30, end=120, text="b")]
            return iter(segs), SimpleNamespace(language="zh", duration=120.0)

    transcriber = whisper.WhisperTranscriber.__new__(whisper.WhisperTranscriber)
    transcriber.model = Model()
    result = transcriber.transcript("a.wav")
    assert result.full_text == "a b"
    assert calls == [(0.25, "本地转写 25%（00:30 / 02:00）"), (1.0, "本地转写 100%（02:00 / 02:00）")]


def test_chunked_summary_reports_each_chunk_and_the_merge(monkeypatch):
    from app.gpt import universal_gpt
    from app.models.transcriber_model import TranscriptSegment

    calls = []
    monkeypatch.setattr(universal_gpt, "report_stage_progress",
                        lambda f, m=None, **kw: calls.append((round(f, 2), m, kw.get("force"))))

    class Chunker:
        def __init__(self, *args, **kwargs):
            pass

        def chunk(self, segments, *args, **kwargs):
            return [SimpleNamespace(segments=[s], image_urls=[]) for s in segments]

    monkeypatch.setattr(universal_gpt, "RequestChunker", Chunker)
    gpt = universal_gpt.UniversalGPT(SimpleNamespace(), model="m")
    monkeypatch.setattr(gpt, "_summarize_chunk", lambda chunk, *a, **k: f"part-{chunk.segments[0].text}")
    monkeypatch.setattr(gpt, "_merge_partials", lambda partials, *a, **k: " + ".join(partials))
    source = SimpleNamespace(
        title="t", tags=[], _format=[], style=None, extras=None, link=False, screenshot=False,
        video_img_urls=[], checkpoint_key=None, structured=False,
        segment=[TranscriptSegment(start=i * 10, end=i * 10 + 10, text=str(i)) for i in range(3)],
    )
    assert gpt.summarize(source) == "part-0 + part-1 + part-2"
    assert calls == [
        (0.0, "正在生成第 1/3 段", True),
        (0.33, "正在生成第 2/3 段", True),
        (0.67, "正在生成第 3/3 段", True),
        (1.0, "正在合并 3 段", True),
    ]
