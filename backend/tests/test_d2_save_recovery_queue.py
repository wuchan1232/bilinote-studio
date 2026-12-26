"""D2：临时笔记目录上的真实保存中断；不调用模型或网络。"""
import ast
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

from app.jobs import manager as jobs
from app.jobs.models import JobKind, JobStatus
from app.jobs.recovery import RecoveryUnavailable
from app.services import note_storage as storage


class _Response:
    @staticmethod
    def success(data):
        return {"code": 0, "data": data}

    @staticmethod
    def error(msg="", code=500):
        return {"code": code, "msg": msg}


def _routes(namespace):
    """只抽取被测路由，不初始化真实模型、ASR 或生产运行目录。"""
    p = Path(__file__).resolve().parents[1] / "app/routers/note.py"
    defs = [n for n in ast.parse(p.read_text(encoding="utf-8-sig")).body
            if isinstance(n, ast.FunctionDef) and n.name in {"retry_note_save", "generate_note", "_queued_job"}]
    for node in defs:
        node.decorator_list = []
    exec(compile(ast.Module(body=defs, type_ignores=[]), str(p), "exec"), namespace)
    return namespace


class D2SaveRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.start(patch.object(storage, "ROOT", self.root / "notes"))
        self.manager = None
        self.state = self.root / "jobs.json"
        self.start(patch.object(jobs, "get_job_manager", side_effect=lambda: self.manager))
        self.start(patch.object(jobs, "build_recovery", side_effect=AssertionError("不得重放模型")))
        self.ns = _routes(dict(note_storage=storage, note_diagnostics=Mock(), R=_Response,
            _diagnostics_payload=lambda _: {}, _active_tasks=set(), _active_lock=threading.RLock(),
            _active_requests={}, note_submissions=Mock(), VideoRequest=object, BackgroundTasks=object))
        self.route = types.ModuleType("app.routers.note")
        self.route.retry_note_save = self.ns["retry_note_save"]
        self.start(patch.dict(sys.modules, {"app.routers.note": self.route}))

    def start(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def boot(self, *records):
        if self.manager is not None:
            self.manager.shutdown()
        if records:
            self.state.write_text(json.dumps({"jobs": records}), encoding="utf-8")
        self.manager = jobs.JobManager(max_concurrency=1, state_file=self.state)
        self.addCleanup(self.manager.shutdown)
        return self.manager

    @staticmethod
    def job(jid="save", task="note", phase="SAVING", req="r1", batch=None, kind="generate"):
        return dict(job_id=jid, task_id=task, title=task, kind=kind, batch_id=batch,
                    status=phase, payload={"request_id": req, "batch_id": batch})

    def crash(self, *, before_journal=False, task="note", batch=None):
        form = {"video_url": "fixture.srt", "platform": "local", "provider_id": "p", "model_name": "m",
                "generation_options": {"max_requests": 2, "retry_attempts": 1},
                "request_id": "r1", "batch_id": batch}
        storage.create_draft(task, form)
        storage.write_status(task, "PENDING")
        storage.write_status(task, "SAVING")
        original = storage._atomic_json
        target = "save-recovery.json" if before_journal else "manifest.json"

        def fail(path, obj):
            if path.name == target:
                raise SystemExit("simulated power loss")
            original(path, obj)

        with patch.object(storage, "_atomic_json", side_effect=fail), self.assertRaises(SystemExit):
            storage.save_task({"id": task, "markdown": "# result", "status": "SUCCESS"}, recoverable=True)
        storage.recover_interrupted_runs()
        folder = storage._note_dir(task)
        return folder, folder / "_meta/save-recovery.json"

    def exercise(self, entry):
        _, journal = self.crash(batch="b")
        version = json.loads(journal.read_text())["manifest"]["task"]["markdown"][0]["ver_id"]
        m = self.boot(self.job(batch="b", kind="batch_item"),
                      self.job("other", req="other", batch="z", kind="batch_item"),
                      self.job("upgrade", req="r1", batch="b", kind="upgrade_structured"))
        self.assertTrue(next(j for j in m.list_jobs().recent if j["job_id"] == "save")["save_recovery_available"])
        if entry == "diagnostics":
            self.assertEqual(self.route.retry_note_save("note")["code"], 0)
        elif entry == "one":
            self.assertEqual(m.retry("save").status, JobStatus.SUCCESS)
        elif entry == "selected":
            self.assertEqual(m.resume_interrupted(["save"])["resumed"][0]["status"], "SUCCESS")
        else:
            # 只运行本用例中的可继续保存项；该类型本身不能走保存恢复分支。
            m.dismiss_job("upgrade")
            out = m.resume_interrupted()
            self.assertEqual([(x["job_id"], x["status"]) for x in out["resumed"]], [("save", "SUCCESS")])
        if entry != "all":
            self.assertNotEqual(m.get_job("upgrade").status, JobStatus.SUCCESS)
        self.assertNotEqual(m.get_job("other").status, JobStatus.SUCCESS)
        before = storage.get_task("note")["markdown"]
        self.assertEqual([(v["ver_id"], v["content"]) for v in before], [(version, "# result")])
        self.assertFalse(journal.exists())
        for mgr in (m, self.boot()):
            mgr.list_jobs()
            rec = mgr.get_job("save")
            self.assertEqual((rec.interrupted, rec.retryable, rec.status), (False, False, JobStatus.SUCCESS))
            with self.assertRaises(ValueError):
                mgr.retry("save")
        self.assertEqual(storage.get_task("note")["markdown"], before)
        jobs.build_recovery.assert_not_called()

    def test_diagnostics(self):
        self.exercise("diagnostics")

    def test_single_retry(self):
        self.exercise("one")

    def test_selected_batch(self):
        self.exercise("selected")

    def test_all_batch(self):
        self.exercise("all")

    def test_simultaneous_click(self):
        _, journal = self.crash()
        version = json.loads(journal.read_text())["manifest"]["task"]["markdown"][0]["ver_id"]
        m = self.boot(self.job())
        entered, release = threading.Event(), threading.Event()
        real = self.route.retry_note_save
        def delayed(*a, **kw):
            self.assertFalse(m._lock._is_owned())
            entered.set()
            if not release.wait(3):
                raise AssertionError("test release timeout")
            return real(*a, **kw)
        with patch.object(self.route, "retry_note_save", side_effect=delayed) as route, ThreadPoolExecutor(2) as pool:
            future = pool.submit(m.retry, "save")
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(ValueError):
                    m.retry("save")
            finally:
                release.set()
            self.assertEqual(future.result(3).status, JobStatus.SUCCESS)
            self.assertEqual(route.call_count, 1)
        self.assertEqual([v["ver_id"] for v in storage.get_task("note")["markdown"]], [version])
        jobs.build_recovery.assert_not_called()

    def blocked(self, mode):
        folder, journal = self.crash(before_journal=mode == "nojournal")
        if mode == "edit":
            (folder / "笔记.md").write_text("用户手动修订", encoding="utf-8")
        if mode == "corrupt":
            journal.write_text("{", encoding="utf-8")
        if mode == "mismatch":
            obj = json.loads(journal.read_text())
            obj["request_id"] = "different"
            journal.write_text(json.dumps(obj), encoding="utf-8")
        before = journal.read_bytes() if journal.exists() else None
        m = self.boot(self.job())
        self.assertEqual(m.interrupted_count(), 0)
        self.assertFalse(m.list_jobs().recent[0]["retryable"])
        self.assertEqual(m.resume_interrupted()["resumed"], [])
        self.assertTrue(m.resume_interrupted(["save"])["failed"])
        with self.assertRaises(RecoveryUnavailable):
            m.retry("save")
        self.assertNotEqual(self.route.retry_note_save("note")["code"], 0)
        self.assertEqual(journal.read_bytes() if journal.exists() else None, before)
        if mode == "edit":
            self.assertEqual((folder / "笔记.md").read_text(encoding="utf-8"), "用户手动修订")
        jobs.build_recovery.assert_not_called()

    def test_missing_journal(self):
        self.blocked("nojournal")

    def test_external_edit(self):
        self.blocked("edit")

    def test_invalid_journal(self):
        self.blocked("corrupt")

    def test_wrong_request(self):
        self.blocked("mismatch")

    def test_second_disk_failure_then_recovery(self):
        _, journal = self.crash()
        before = journal.read_bytes()
        m = self.boot(self.job())
        real = storage._atomic_json
        def fail(path, obj):
            if path.name == "manifest.json":
                raise OSError("disk full")
            real(path, obj)
        with patch.object(storage, "_atomic_json", side_effect=fail), self.assertRaises(RecoveryUnavailable):
            m.retry("save")
        self.assertEqual(journal.read_bytes(), before)
        self.assertEqual(m.retry("save").status, JobStatus.SUCCESS)
        self.assertFalse(journal.exists())
        jobs.build_recovery.assert_not_called()

    def test_mixed_records_use_saved_settings_and_cancellation(self):
        from app.jobs.recovery import _note_generation_factory
        self.crash()
        opts = {"max_requests": 2, "retry_attempts": 1}
        storage.create_draft("normal", {"platform": "local", "video_url": "fixture.srt", "model_name": "m",
            "provider_id": "p", "request_id": "r0", "generation_options": opts})
        calls, started, stop = [], threading.Event(), threading.Event()
        def resume(task_id, req):
            form = storage.get_task(task_id)["formData"]
            calls.append((task_id, req, form["generation_options"]))
            started.set()
            if not stop.wait(3):
                raise AssertionError("test release timeout")
            storage.check_cancellation(task_id, req)
        self.route.resume_note_task = resume
        jobs.build_recovery.side_effect = _note_generation_factory
        m = self.boot(self.job(), self.job("normal-job", task="normal", phase="SUMMARIZING", req="r0"))
        try:
            result = m.resume_interrupted()
            self.assertFalse(result["failed"])
            self.assertEqual(len(result["resumed"]), 2)
            self.assertTrue(started.wait(3))
            normal, = [j for j in result["resumed"] if j["task_id"] == "normal"]
            self.assertTrue(m.cancel(normal["job_id"]))
            self.assertEqual(len(calls), 1)
            self.assertEqual((calls[0][0], calls[0][2]), ("normal", opts))
            self.assertNotEqual(calls[0][1], "r0")
        finally:
            stop.set()
            m.shutdown()
        self.assertEqual(m.get_job(normal["job_id"]).status, JobStatus.CANCELLED)
        self.assertEqual(m.get_job("save").status, JobStatus.SUCCESS)

    def test_explicit_new_request_can_still_regenerate(self):
        self.exercise("one")
        m = self.manager
        data = Mock(task_id="note", request_id="explicit-new", model_name="m", provider_id="p",
                    video_url="fixture.srt", platform="local", prefetched_transcript=None)
        data.model_dump.return_value = {"video_url": "fixture.srt", "request_id": "explicit-new"}
        data.generation_options.model_dump.return_value = {"max_requests": 2}
        data.generation_options.resolve_503_retry_attempts.return_value = 3
        background = Mock()
        self.ns.update(hashlib=hashlib, json=json, _read_transcript_cache=Mock(return_value=True),
                       NoteGenerator=Mock(), TaskStatus=Mock(), run_note_task=Mock(), HTTPException=RuntimeError)
        # 在隔离运行中，无需加载媒体解码和转写插件。
        mods = {}
        for mod_name, fn in [("document_parser", "is_document_path"), ("subtitle_parser", "is_subtitle_path")]:
            key = "app.domains.ingestion." + mod_name
            module = types.ModuleType(key)
            setattr(module, fn, lambda _: True)
            mods[key] = module
        with patch.dict(sys.modules, mods):
            self.assertEqual(self.ns["generate_note"](data, background)["code"], 0)
        self.assertEqual(background.add_task.call_count, 1)
        rec = m.get_active_job_for_task("note")
        self.assertEqual(rec.kind, JobKind.REGENERATE)
        self.assertEqual(m._entries[rec.job_id].spec.payload["request_id"], "explicit-new")
        self.ns["run_note_task"].assert_not_called()

    def _seed_batch_draft(self, count=20, batch="b"):
        records = []
        for i in range(count):
            task, req = f"qitem{i}", f"old{i}"
            storage.create_draft(task, {
                "video_url": "fixture.srt", "platform": "local", "provider_id": "p", "model_name": "m",
                "request_id": req, "batch_id": batch,
            })
            storage.write_status(task, "PENDING")
            records.append(self.job(req, task=task, phase="QUEUED", req=req, batch=batch, kind="batch_item"))
        return records

    def test_twenty_items_double_restart_keep_all_resumable(self):
        from app.jobs.recovery import _note_generation_factory
        self.manager = jobs.JobManager(max_concurrency=2, state_file=self.state)
        self.addCleanup(self.manager.shutdown)
        for item in self._seed_batch_draft(20):
            self.manager.register_external_job(
                jobs.JobSpec(
                    task_id=item["task_id"], kind=JobKind.BATCH_ITEM,
                    batch_id=item["batch_id"], payload=item["payload"],
                ),
                job_id=item["job_id"],
            )
        storage.recover_interrupted_runs()
        self.manager.shutdown()
        m1 = jobs.JobManager(max_concurrency=2, state_file=self.state)
        self.manager = m1
        self.addCleanup(m1.shutdown)
        self.assertEqual(m1.interrupted_count(), 20)
        started, release = [], threading.Event()
        started_lock = threading.Lock()
        def hold(task_id, req):
            storage.write_status(task_id, "PARSING")
            m1.sync_task_status(task_id, "PARSING")
            with started_lock:
                started.append((task_id, req))
            release.wait(10)
        self.route.resume_note_task = hold
        jobs.build_recovery.side_effect = _note_generation_factory
        try:
            res = m1.resume_interrupted()
            self.assertEqual(len(res["resumed"]), 20)
            self.assertEqual(res["failed"], [])
            deadline = threading.Event()
            for _ in range(100):
                with started_lock:
                    if len(started) >= 2:
                        break
                deadline.wait(0.02)
            self.assertEqual(len(started), 2)
            # 模拟等待期间直接退出进程：直接从落盘状态重建新 JobManager
            disk_jobs = json.loads(self.state.read_text(encoding="utf-8"))["jobs"]
            waiting = {j["task_id"] for j in disk_jobs if j["status"] == "QUEUED"}
            self.assertEqual(len(waiting), 18)
            for j in disk_jobs:
                if j["task_id"] in waiting:
                    form = storage.get_task(j["task_id"])["formData"]
                    self.assertEqual(j["payload"]["request_id"], form["request_id"])
            snapshot_bytes = self.state.read_bytes()
        finally:
            release.set()
            m1.shutdown()
        self.state.write_bytes(snapshot_bytes)
        storage.recover_interrupted_runs()
        for _ in range(2):
            reloaded = self.boot()
            self.assertEqual(reloaded.interrupted_count(), 20)
            disk_jobs = json.loads(self.state.read_text(encoding="utf-8"))["jobs"]
            self.assertEqual(sum(bool(j.get("payload", {}).get("superseded_request")) for j in disk_jobs), 0)

    def test_single_step_write_gap_recovery(self):
        from app.jobs.recovery import _note_generation_factory
        # 情况 A：队列已写新 request_id + continuation_pending，但 manifest 同步失败仍留 old-a
        storage.create_draft("gap-a", {
            "video_url": "fixture.srt", "platform": "local", "provider_id": "p", "model_name": "m",
            "request_id": "old-a", "batch_id": "b",
        })
        storage.write_status("gap-a", "PENDING")
        real_save = storage.save_task
        def fail_manifest(task, *args, **kwargs):
            if task.get("id") == "gap-a" and "formData" in task:
                raise OSError("manifest write failed")
            return real_save(task, *args, **kwargs)
        m = self.boot(self.job("old-a", task="gap-a", phase="QUEUED", req="old-a", batch="b", kind="batch_item"))
        jobs.build_recovery.side_effect = _note_generation_factory
        entered_a, release_a = threading.Event(), threading.Event()
        def hold_a(task_id, req):
            entered_a.set()
            release_a.wait(5)
        self.route.resume_note_task = hold_a
        try:
            with patch.object(storage, "save_task", side_effect=fail_manifest):
                rec = m.retry("old-a")
            self.assertTrue(m._entries[rec.job_id].spec.payload.get("continuation_pending"))
            self.assertTrue(entered_a.wait(3))
            snap_a = self.state.read_bytes()
        finally:
            release_a.set()
            m.shutdown()
        self.state.write_bytes(snap_a)
        restarted_a = self.boot()
        self.assertEqual(restarted_a.interrupted_count(), 1)
        self.assertTrue(restarted_a.list_jobs().recent[0]["retryable"])

        # 情况 B：manifest 已同步新 request_id 并带 continued_from_request_id，但队列仍留旧记录
        storage.create_draft("gap-b", {
            "video_url": "fixture.srt", "platform": "local", "provider_id": "p", "model_name": "m",
            "request_id": "new-b", "continued_from_request_id": "old-b", "batch_id": "b",
        })
        storage.write_status("gap-b", "PENDING")
        restarted_b = self.boot(self.job("old-b", task="gap-b", phase="QUEUED", req="old-b", batch="b", kind="batch_item"))
        self.assertEqual(restarted_b.interrupted_count(), 1)
        self.assertTrue(restarted_b.list_jobs().recent[0]["retryable"])

        # 情况 C：队列已包含新 request_id 记录时，同任务的旧记录必须立判 stale
        restarted_c = self.boot(
            self.job("old-b", task="gap-b", phase="QUEUED", req="old-b", batch="b", kind="batch_item"),
            self.job("new-b", task="gap-b", phase="QUEUED", req="new-b", batch="b", kind="batch_item"),
        )
        old_entry = restarted_c.get_job("old-b")
        self.assertEqual((old_entry.interrupted, old_entry.retryable), (False, False))
        self.assertTrue(restarted_c._entries["old-b"].spec.payload.get("superseded_request"))
        self.assertEqual(restarted_c.interrupted_count(), 1)

    def test_cancel_while_queued_blocks_restart_and_old_replay(self):
        from app.jobs.recovery import _note_generation_factory
        self._seed_batch_draft(2)
        storage.recover_interrupted_runs()
        m = self.boot(
            self.job("old0", task="qitem0", phase="QUEUED", req="old0", batch="b", kind="batch_item"),
            self.job("old1", task="qitem1", phase="QUEUED", req="old1", batch="b", kind="batch_item"),
        )
        started, release = threading.Event(), threading.Event()
        def hold(task_id, req):
            started.set()
            release.wait(3)
        self.route.resume_note_task = hold
        jobs.build_recovery.side_effect = _note_generation_factory
        try:
            res = m.resume_interrupted()
            self.assertEqual(len(res["resumed"]), 2)
            self.assertTrue(started.wait(3))
            queued = next(j for j in m.list_jobs().active if j["status"] == "QUEUED")
            self.assertTrue(m.cancel(queued["job_id"]))
            form = storage.get_task(queued["task_id"])["formData"]
            self.assertNotIn("continued_from_request_id", form)
            self.assertTrue(storage.get_task(queued["task_id"]).get("cancelled"))
        finally:
            release.set()
            m.shutdown()
        # 即使注入旧 request_id 记录，也不得重放已取消任务
        old_req = "old0" if queued["task_id"] == "qitem0" else "old1"
        restarted = self.boot(
            self.job("stale-old", task=queued["task_id"], phase="QUEUED", req=old_req, batch="b", kind="batch_item"),
        )
        stale = restarted.get_job("stale-old")
        self.assertEqual((stale.interrupted, stale.retryable), (False, False))
        with self.assertRaises(RecoveryUnavailable):
            restarted.retry("stale-old")

    def test_new_request_and_other_batch_stay_stale(self):
        storage.create_draft("fresh-note", {
            "video_url": "fixture.srt", "platform": "local", "provider_id": "p", "model_name": "m",
            "request_id": "brand-new", "batch_id": "b",
        })
        storage.write_status("fresh-note", "PENDING")
        storage.create_draft("batch-note", {
            "video_url": "fixture.srt", "platform": "local", "provider_id": "p", "model_name": "m",
            "request_id": "same-req", "batch_id": "batch-new",
        })
        storage.write_status("batch-note", "PENDING")
        m = self.boot(
            self.job("old-fresh", task="fresh-note", phase="QUEUED", req="old-req", batch="b", kind="batch_item"),
            self.job("old-batch", task="batch-note", phase="QUEUED", req="same-req", batch="batch-old", kind="batch_item"),
        )
        for jid in ("old-fresh", "old-batch"):
            rec = m.get_job(jid)
            self.assertEqual((rec.interrupted, rec.retryable), (False, False))
            self.assertTrue(m._entries[jid].spec.payload.get("superseded_request"))
            with self.assertRaises(RecoveryUnavailable):
                m.retry(jid)
        self.assertEqual(m.interrupted_count(), 0)


if __name__ == "__main__":
    unittest.main()
