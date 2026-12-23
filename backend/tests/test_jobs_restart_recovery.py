"""重启后任务恢复：中断标记、从落盘数据重建 runner、单项继续与一键继续。"""

from __future__ import annotations

import json
import sys
import threading
import time
import types
from pathlib import Path

import pytest


def _wait_until(predicate, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def _write_state(path: Path, jobs: list[dict]) -> None:
    path.write_text(json.dumps({"schema_version": 1, "jobs": jobs}, ensure_ascii=False), encoding="utf-8")


def _job(job_id: str, task_id: str, status: str, *, kind: str = "generate", created_at: str, **extra) -> dict:
    data = {
        "job_id": job_id,
        "task_id": task_id,
        "kind": kind,
        "title": f"标题-{task_id}",
        "status": status,
        "progress": 40,
        "stage_message": "",
        "model_name": "m",
        "provider_id": "p",
        "created_at": created_at,
        "updated_at": created_at,
        "finished_at": created_at if status in ("SUCCESS", "FAILED", "CANCELLED") else None,
        "retryable": False,
    }
    data.update(extra)
    return data


@pytest.fixture
def fake_recovery(monkeypatch):
    """用可控的工厂替换内置恢复逻辑，记录被重建的任务。"""
    from app.jobs import recovery
    from app.jobs.models import JobKind

    calls: list[str] = []
    blocked: set[str] = set()

    def factory(spec):
        if spec.task_id in blocked:
            raise recovery.RecoveryUnavailable("笔记已不存在，无法继续")
        calls.append(spec.task_id)

        def runner(record, token, update):
            token.raise_if_cancelled()
            return {"resumed": spec.task_id}

        return recovery.RecoveryPlan(runner=runner)

    for kind in JobKind:
        monkeypatch.setitem(recovery._FACTORIES, kind, factory)
    return types.SimpleNamespace(calls=calls, blocked=blocked)


def test_restart_marks_active_jobs_interrupted_and_keeps_all_of_them(tmp_path: Path, fake_recovery):
    from app.jobs.manager import JobManager
    from app.jobs.models import JobStatus

    state = tmp_path / "jobs_state.json"
    jobs = [
        _job(f"q{i}", f"queued-{i}", "QUEUED", kind="batch_item", created_at=f"2026-12-10T10:{i:02d}:00+00:00")
        for i in range(5)
    ]
    jobs.append(_job("run", "running", "TRANSCRIBING", created_at="2026-12-10T09:00:00+00:00"))
    # 历史记录多于上限，旧实现截取末尾 50 条时会把排在前面的活跃任务丢掉
    jobs += [
        _job(f"h{i}", f"hist-{i}", "SUCCESS", created_at=f"2026-12-01T{i // 60:02d}:{i % 60:02d}:00+00:00")
        for i in range(60)
    ]
    _write_state(state, jobs)

    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        snap = manager.list_jobs()
        assert snap.active_count == 0
        interrupted = [j for j in snap.recent if j["interrupted"]]
        assert {j["job_id"] for j in interrupted} == {"q0", "q1", "q2", "q3", "q4", "run"}
        for item in interrupted:
            assert item["status"] == JobStatus.FAILED.value
            assert item["retryable"] is True
            assert item["stage_message"] == "上次运行已中断，可继续"
        assert manager.interrupted_count() == 6

        # 标记会落盘，再次重启仍可继续
        persisted = json.loads(state.read_text(encoding="utf-8"))["jobs"]
        assert sum(1 for j in persisted if j.get("interrupted")) == 6
        assert sum(1 for j in persisted if not j.get("interrupted")) == 50
    finally:
        manager.shutdown()

    again = JobManager(max_concurrency=1, state_file=state)
    try:
        assert again.interrupted_count() == 6
    finally:
        again.shutdown()


def test_retry_after_restart_rebuilds_runner_and_replaces_interrupted_record(tmp_path: Path, fake_recovery):
    from app.jobs.manager import JobManager
    from app.jobs.models import JobStatus

    state = tmp_path / "jobs_state.json"
    _write_state(state, [_job("old", "note-1", "SUMMARIZING", created_at="2026-12-10T10:00:00+00:00")])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        new_job = manager.retry("old")
        assert fake_recovery.calls == ["note-1"]
        assert _wait_until(lambda: manager.get_job(new_job.job_id).status == JobStatus.SUCCESS)
        # 被接续的中断记录移除，列表里同一篇只剩新的一条
        assert manager.get_job("old") is None
        assert [j["task_id"] for j in manager.list_jobs().recent] == ["note-1"]
        assert manager.interrupted_count() == 0
    finally:
        manager.shutdown()


def test_resume_interrupted_requeues_in_original_order_and_reports_failures(tmp_path: Path, fake_recovery):
    from app.jobs.manager import JobManager
    from app.jobs.models import JobStatus

    state = tmp_path / "jobs_state.json"
    _write_state(state, [
        _job("b", "second", "QUEUED", created_at="2026-12-10T10:02:00+00:00"),
        _job("a", "first", "DOWNLOADING", created_at="2026-12-10T10:01:00+00:00"),
        _job("c", "gone", "QUEUED", created_at="2026-12-10T10:03:00+00:00"),
        _job("d", "done", "SUCCESS", created_at="2026-12-10T09:00:00+00:00"),
    ])
    fake_recovery.blocked.add("gone")
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        result = manager.resume_interrupted()
        assert [j["task_id"] for j in result["resumed"]] == ["first", "second"]
        assert result["failed"] == [
            {"job_id": "c", "task_id": "gone", "title": "标题-gone", "reason": "笔记已不存在，无法继续"}
        ]
        assert _wait_until(lambda: manager.list_jobs().active_count == 0)
        statuses = {j["task_id"]: j["status"] for j in manager.list_jobs().recent}
        assert statuses["first"] == statuses["second"] == JobStatus.SUCCESS.value
        # 无法继续的仍保留为中断记录，用户可以去详情页处理
        assert manager.get_job("c").interrupted is True
        # 已成功的历史任务不会被继续
        assert "done" not in fake_recovery.calls
    finally:
        manager.shutdown()


def test_retry_refuses_when_task_is_already_queued(tmp_path: Path, fake_recovery):
    from app.jobs.manager import JobManager
    from app.jobs.models import JobKind, JobSpec, JobStatus

    manager = JobManager(max_concurrency=1, state_file=tmp_path / "jobs_state.json")
    gate = threading.Event()
    try:
        def boom(record, token, update):
            raise RuntimeError("x")

        failed = manager.enqueue(JobSpec(task_id="dup", kind=JobKind.GENERATE), boom)
        assert _wait_until(lambda: manager.get_job(failed.job_id).status == JobStatus.FAILED)
        manager.enqueue(JobSpec(task_id="dup", kind=JobKind.GENERATE), lambda r, t, u: gate.wait(3))
        with pytest.raises(ValueError, match="已在队列中"):
            manager.retry(failed.job_id)
    finally:
        gate.set()
        manager.shutdown()


def test_external_job_is_retryable_through_recovery(tmp_path: Path, fake_recovery):
    """generate_note 注册的外部追踪任务没有 runner，失败后也应能从队列重试。"""
    from app.jobs.manager import JobManager
    from app.jobs.models import JobKind, JobSpec, JobStatus

    manager = JobManager(max_concurrency=1, state_file=tmp_path / "jobs_state.json")
    try:
        rec = manager.register_external_job(JobSpec(task_id="ext", kind=JobKind.GENERATE, title="外部"))
        assert rec.retryable is True
        manager.fail_job(rec.job_id, error_summary="模型超时")
        retried = manager.retry(rec.job_id)
        assert _wait_until(lambda: manager.get_job(retried.job_id).status == JobStatus.SUCCESS)
        assert fake_recovery.calls == ["ext"]
    finally:
        manager.shutdown()


def test_payload_survives_restart_but_stays_out_of_public_snapshot(tmp_path: Path):
    from app.jobs.manager import JobManager
    from app.jobs.models import JobKind, JobSpec

    state = tmp_path / "jobs_state.json"
    manager = JobManager(max_concurrency=1, state_file=state)
    payload = {"provider_id": "p", "model_name": "m", "style": "knowledge"}
    try:
        rec = manager.register_external_job(
            JobSpec(task_id="up", kind=JobKind.UPGRADE_STRUCTURED, model_name="m", provider_id="p", payload=payload)
        )
        assert "payload" not in manager.list_jobs().active[0]
    finally:
        manager.shutdown()

    restarted = JobManager(max_concurrency=1, state_file=state)
    try:
        with restarted._lock:
            assert restarted._entries[rec.job_id].spec.payload == payload
        assert restarted.get_job(rec.job_id).interrupted is True
    finally:
        restarted.shutdown()


def test_unknown_kind_reports_clear_message(tmp_path: Path, monkeypatch):
    from app.jobs import recovery
    from app.jobs.manager import JobManager
    from app.jobs.models import JobKind

    monkeypatch.delitem(recovery._FACTORIES, JobKind.GENERATE)
    state = tmp_path / "jobs_state.json"
    _write_state(state, [_job("x", "t", "QUEUED", created_at="2026-12-10T10:00:00+00:00")])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        assert manager.interrupted_count() == 0
        assert manager.list_jobs().recent[0]["retryable"] is False
        with pytest.raises(ValueError, match="暂不支持从队列继续"):
            manager.retry("x")
    finally:
        manager.shutdown()


def test_concurrent_retry_allows_only_one_winner_without_double_reset(tmp_path: Path, monkeypatch):
    from app.jobs import recovery
    from app.jobs.manager import JobManager
    from app.jobs.models import JobKind

    entered = threading.Event()
    release = threading.Event()
    resets: list[str] = []

    def slow_factory(spec):
        entered.set()
        release.wait(3)
        return recovery.RecoveryPlan(runner=lambda r, t, u: None)

    monkeypatch.setitem(recovery._FACTORIES, JobKind.GENERATE, slow_factory)
    state = tmp_path / "jobs_state.json"
    _write_state(state, [_job("j1", "t-dup", "QUEUED", created_at="2026-12-10T10:00:00+00:00")])
    manager = JobManager(max_concurrency=1, state_file=state)
    monkeypatch.setattr(manager, "_reset_note_storage_for_retry", lambda tid: resets.append(tid))
    outcomes: list[str] = []
    try:
        def worker():
            try:
                manager.retry("j1")
                outcomes.append("ok")
            except ValueError:
                outcomes.append("rejected")

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        assert entered.wait(2)
        t2.start()
        t2.join(timeout=2)
        release.set()
        t1.join(timeout=2)
        assert sorted(outcomes) == ["ok", "rejected"]
        assert resets == ["t-dup"]
    finally:
        release.set()
        manager.shutdown()


def _save_note(note_storage, task_id: str, form: dict) -> None:
    note_storage.save_task({
        "id": task_id,
        "status": "PENDING",
        "markdown": "",
        "audioMeta": {"title": "恢复测试", "video_id": "", "platform": "bilibili"},
        "transcript": {"full_text": "", "segments": []},
        "formData": form,
    })


def test_builtin_note_factory_resumes_from_saved_form_data(tmp_path: Path, monkeypatch):
    """内置工厂：读取笔记 formData，用新的请求 ID 调用 resume_note_task。"""
    from app.jobs.manager import JobManager
    from app.jobs.models import JobStatus
    from app.services import note_storage

    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    form = {"video_url": "https://www.bilibili.com/video/BV1xx", "platform": "bilibili",
            "model_name": "m", "provider_id": "p", "request_id": "req-old"}
    _save_note(note_storage, "note-ok", form)
    _save_note(note_storage, "note-broken", {"video_url": "https://www.bilibili.com/video/BV2xx"})

    seen: list[tuple[str, str]] = []

    def fake_resume(task_id, request_id):
        seen.append((task_id, request_id))
        note_storage.write_status(task_id, "SUCCESS", "")

    stub = types.ModuleType("app.routers.note")
    stub.resume_note_task = fake_resume
    monkeypatch.setitem(sys.modules, "app.routers.note", stub)

    state = tmp_path / "jobs_state.json"
    _write_state(state, [
        _job("j1", "note-ok", "TRANSCRIBING", created_at="2026-12-10T10:00:00+00:00"),
        _job("j2", "note-broken", "QUEUED", created_at="2026-12-10T10:01:00+00:00"),
        _job("j3", "note-missing", "QUEUED", created_at="2026-12-10T10:02:00+00:00"),
    ])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        result = manager.resume_interrupted()
        assert [j["task_id"] for j in result["resumed"]] == ["note-ok"]
        reasons = {f["task_id"]: f["reason"] for f in result["failed"]}
        assert reasons == {"note-broken": "缺少原始生成参数，请在笔记详情中重新生成",
                           "note-missing": "笔记已不存在，无法继续"}
        new_id = result["resumed"][0]["job_id"]
        assert _wait_until(lambda: manager.get_job(new_id).status == JobStatus.SUCCESS)
        assert seen and seen[0][0] == "note-ok" and seen[0][1] != "req-old"
    finally:
        manager.shutdown()


def test_builtin_note_factory_fails_job_when_note_ends_failed(tmp_path: Path, monkeypatch):
    from app.jobs.manager import JobManager
    from app.jobs.models import JobStatus
    from app.services import note_storage

    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    _save_note(note_storage, "note-x", {"video_url": "u", "platform": "local", "model_name": "m", "provider_id": "p"})

    stub = types.ModuleType("app.routers.note")
    stub.resume_note_task = lambda task_id, request_id: note_storage.write_status(task_id, "FAILED", "下载失败")
    monkeypatch.setitem(sys.modules, "app.routers.note", stub)

    state = tmp_path / "jobs_state.json"
    _write_state(state, [_job("j", "note-x", "QUEUED", created_at="2026-12-10T10:00:00+00:00")])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        new_job = manager.retry("j")
        assert _wait_until(lambda: manager.get_job(new_job.job_id).status == JobStatus.FAILED)
        assert manager.get_job(new_job.job_id).error_summary == "下载失败"
    finally:
        manager.shutdown()


def test_resume_note_task_reuses_saved_settings_and_guards_duplicates(tmp_path: Path, monkeypatch):
    """resume_note_task 按 formData 调用原管线，并登记活跃任务防止重复继续。"""
    from app.routers import note as note_router
    from app.services import note_storage

    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    form = {"video_url": "https://www.bilibili.com/video/BV1xx", "platform": "bilibili", "quality": "fast",
            "model_name": "m", "provider_id": "p", "request_id": "req-old", "format": ["link"],
            "style": "knowledge", "generation_options": {}, "output_language": "source"}
    _save_note(note_storage, "note-r", form)

    captured: dict = {}

    def fake_run(**kwargs):
        captured.update(kwargs)
        captured["active_during_run"] = "note-r" in note_router._active_tasks
        with note_router._active_lock:
            note_router._active_tasks.discard(kwargs["task_id"])
            note_router._active_requests.pop(kwargs["task_id"], None)

    monkeypatch.setattr(note_router, "run_note_task", fake_run)
    note_router.resume_note_task("note-r", "req-new")

    assert captured["video_url"] == form["video_url"]
    assert captured["quality"].value == "fast"
    assert captured["request_id"] == "req-new"
    assert captured["output_language"] == "source"
    assert captured["_format"] == ["link"]
    assert captured["generation_options"] is not None
    assert captured["active_during_run"] is True
    assert note_storage.get_task("note-r")["formData"]["request_id"] == "req-new"

    with note_router._active_lock:
        note_router._active_tasks.add("note-r")
    try:
        with pytest.raises(RuntimeError, match="正在生成"):
            note_router.resume_note_task("note-r", "req-other")
    finally:
        with note_router._active_lock:
            note_router._active_tasks.discard("note-r")


def test_jobs_router_resume_interrupted_endpoint(tmp_path: Path, fake_recovery):
    from fastapi.testclient import TestClient

    from app import create_app
    from app.jobs.manager import JobManager, reset_job_manager, set_job_manager

    state = tmp_path / "jobs_state.json"
    _write_state(state, [_job("i1", "t1", "QUEUED", created_at="2026-12-10T10:00:00+00:00")])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        set_job_manager(manager)
        client = TestClient(create_app(lifespan=None))
        listed = client.get("/api/jobs").json()["data"]["recent"]
        assert listed[0]["interrupted"] is True and listed[0]["retryable"] is True
        resp = client.post("/api/jobs/resume-interrupted")
        assert resp.status_code == 200
        body = resp.json()["data"]
        assert [j["task_id"] for j in body["resumed"]] == ["t1"]
        assert body["failed"] == []
    finally:
        reset_job_manager()
        manager.shutdown()


def test_resume_interrupted_respects_confirmed_job_ids_and_list_keeps_old_interrupted(tmp_path: Path, fake_recovery):
    """51 条非活动记录含最早/最新 2 条中断：list_jobs 不截断旧中断，且按 job_ids 只恢复确认项。"""
    from fastapi.testclient import TestClient

    from app import create_app
    from app.jobs.manager import JobManager, reset_job_manager, set_job_manager

    state = tmp_path / "jobs_state.json"
    jobs = [_job("old-int", "task-old", "QUEUED", created_at="2026-12-01T00:00:00+00:00")]
    jobs += [
        _job(f"ok-{i}", f"task-ok-{i}", "SUCCESS", created_at=f"2026-12-05T{i // 60:02d}:{i % 60:02d}:00+00:00")
        for i in range(49)
    ]
    jobs.append(_job("new-int", "task-new", "TRANSCRIBING", created_at="2026-12-10T10:00:00+00:00"))
    _write_state(state, jobs)

    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        snap = manager.list_jobs()
        interrupted_ids = [j["job_id"] for j in snap.recent if j["interrupted"]]
        assert set(interrupted_ids) == {"old-int", "new-int"}

        set_job_manager(manager)
        client = TestClient(create_app(lifespan=None))
        resp = client.post("/api/jobs/resume-interrupted", json={"job_ids": ["new-int"]})
        assert resp.status_code == 200
        body = resp.json()["data"]
        assert [j["task_id"] for j in body["resumed"]] == ["task-new"]
        assert fake_recovery.calls == ["task-new"]
        assert manager.get_job("old-int") is not None
        assert manager.get_job("old-int").interrupted is True
    finally:
        reset_job_manager()
        manager.shutdown()


def test_clear_finished_keeps_failed_and_interrupted_and_dismiss_removes_single(tmp_path: Path, fake_recovery):
    """清空已完成仅移除 SUCCESS，保留失败/取消/中断记录；单条放弃接口仅移除目标项。"""
    from fastapi.testclient import TestClient

    from app import create_app
    from app.jobs.manager import JobManager, reset_job_manager, set_job_manager
    from app.jobs.models import JobKind, JobSpec

    state = tmp_path / "jobs_state.json"
    _write_state(state, [
        _job("j-ok", "t-ok", "SUCCESS", created_at="2026-12-10T09:00:00+00:00"),
        _job("j-fail", "t-fail", "FAILED", created_at="2026-12-10T09:01:00+00:00", error_summary="网络错误"),
        _job("j-cancel", "t-cancel", "CANCELLED", created_at="2026-12-10T09:02:00+00:00"),
        _job("j-int", "t-int", "SUMMARIZING", created_at="2026-12-10T09:03:00+00:00"),
    ])
    manager = JobManager(max_concurrency=1, state_file=state)
    gate = threading.Event()
    try:
        set_job_manager(manager)
        client = TestClient(create_app(lifespan=None))

        clr = client.post("/api/jobs/clear-finished")
        assert clr.status_code == 200
        assert clr.json()["data"]["cleared"] == 1
        remaining_ids = {j["job_id"] for j in manager.list_jobs().recent}
        assert remaining_ids == {"j-fail", "j-cancel", "j-int"}

        # 单条放弃中断记录
        dismiss = client.post("/api/jobs/j-int/dismiss")
        assert dismiss.status_code == 200
        assert dismiss.json()["data"]["dismissed"] is True
        assert manager.get_job("j-int") is None
        assert {j["job_id"] for j in manager.list_jobs().recent} == {"j-fail", "j-cancel"}

        # 活跃任务不能被 dismiss
        running = manager.enqueue(JobSpec(task_id="t-run", kind=JobKind.GENERATE), lambda r, t, u: gate.wait(3))
        bad = client.post(f"/api/jobs/{running.job_id}/dismiss")
        assert bad.json()["code"] == 409
    finally:
        gate.set()
        reset_job_manager()
        manager.shutdown()


def test_archived_and_deleted_notes_are_not_retryable_or_counted_interrupted(tmp_path: Path, monkeypatch):
    """已归档笔记在队列中不标 retryable、不计入 interrupted_count；恢复归档后重新可重试；已删笔记自动剔除。"""
    from app.jobs.manager import JobManager
    from app.services import note_storage

    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    form = {"video_url": "https://www.bilibili.com/video/BV1xx", "platform": "bilibili",
            "model_name": "m", "provider_id": "p"}
    _save_note(note_storage, "note-arch", form)
    _save_note(note_storage, "note-live", form)
    note_storage.set_status("note-arch", "FAILED")
    note_storage.set_archived("note-arch", True)

    tombstones = note_storage.ROOT / "_tombstones"
    tombstones.mkdir(parents=True, exist_ok=True)
    (tombstones / "note-gone.json").write_text(
        json.dumps({"id": "note-gone", "deleted_at": "2026-12-01T00:00:00Z"}),
        encoding="utf-8",
    )

    state = tmp_path / "jobs_state.json"
    _write_state(state, [
        _job("j-arch", "note-arch", "SUMMARIZING", created_at="2026-12-10T10:00:00+00:00"),
        _job("j-live", "note-live", "QUEUED", created_at="2026-12-10T10:01:00+00:00"),
        _job("j-gone", "note-gone", "FAILED", created_at="2026-12-10T10:02:00+00:00"),
    ])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        assert manager.interrupted_count() == 1
        recent = {j["job_id"]: j for j in manager.list_jobs().recent}
        assert "j-gone" not in recent
        assert recent["j-arch"]["retryable"] is False
        assert recent["j-arch"]["note_archived"] is True
        assert recent["j-live"]["retryable"] is True
        assert recent["j-live"]["note_archived"] is False

        # 恢复归档后立即可重新重试并计入中断数
        note_storage.set_archived("note-arch", False)
        manager.sync_note_state("note-arch", deleted=False)
        assert manager.interrupted_count() == 2
        refreshed = {j["job_id"]: j for j in manager.list_jobs().recent}
        assert refreshed["j-arch"]["retryable"] is True
        assert refreshed["j-arch"]["note_archived"] is False

        # 永久删除同步清理队列记录
        manager.sync_note_state("note-arch", deleted=True)
        assert manager.get_job("j-arch") is None
    finally:
        manager.shutdown()


def test_restart_summarizing_warns_unknown_external_request_and_cost(tmp_path: Path, fake_recovery):
    from app.jobs.manager import JobManager

    state = tmp_path / "jobs_state.json"
    _write_state(state, [
        _job("j-sum", "note-sum", "SUMMARIZING", created_at="2026-12-10T10:00:00+00:00"),
        _job("j-tr", "note-tr", "TRANSCRIBING", created_at="2026-12-10T10:01:00+00:00"),
        _job("j-q", "note-q", "QUEUED", created_at="2026-12-10T10:02:00+00:00"),
    ])
    manager = JobManager(max_concurrency=1, state_file=state)
    try:
        sum_job = manager.get_job("j-sum")
        tr_job = manager.get_job("j-tr")
        q_job = manager.get_job("j-q")
        assert sum_job.interrupted is True
        assert "外部请求状态未知" in sum_job.stage_message
        assert "额外调用费用" in sum_job.error_summary
        assert tr_job.stage_message == "上次运行已中断，可继续"
        assert tr_job.error_summary == "应用重启导致任务中断"
        assert q_job.stage_message == "上次运行已中断，可继续"
        assert q_job.error_summary == "应用重启导致任务中断"
    finally:
        manager.shutdown()
