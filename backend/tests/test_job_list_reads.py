"""Listing jobs must not hold the queue lock, or the event loop, while it reads notes."""
import asyncio
import threading

import pytest

from app.jobs import manager as manager_module
from app.jobs.manager import JobManager
from app.jobs.models import JobKind, JobSpec, JobStatus
from app.services import note_storage


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    manager = JobManager(max_concurrency=2, state_file=tmp_path / "jobs.json")
    yield manager
    manager.shutdown(wait=True)


def finish(manager, task_id, *, fail=False):
    form = {"request_id": f"r-{task_id}", "video_url": "https://example.com/v", "model_name": "m", "provider_id": "p"}
    note_storage.save_task({"id": task_id, "status": "PENDING", "formData": form})
    done = threading.Event()

    def run(*_args):
        note_storage.write_status(task_id, "FAILED" if fail else "SUCCESS", "")
        done.set()
        if fail:
            raise RuntimeError("x")
    record = manager.enqueue(JobSpec(task_id=task_id, kind=JobKind.GENERATE, payload={"request_id": f"r-{task_id}"}), run)
    assert done.wait(5)
    while manager.get_job(record.job_id).is_active:
        pass
    return record.job_id


def test_notes_are_read_once_and_without_the_queue_lock(queue, monkeypatch):
    ids = [finish(queue, f"note{n}", fail=n % 2 == 1) for n in range(6)]
    reads = []

    def lock_is_free():
        result = []
        thread = threading.Thread(target=lambda: result.append(queue._lock.acquire(timeout=1) and not queue._lock.release()))
        thread.start()
        thread.join()
        return result[0]
    for name in ("get_task", "get_task_state"):
        original = getattr(note_storage, name, None)
        if original:
            monkeypatch.setattr(note_storage, name, lambda task_id, original=original: reads.append(
                (task_id, lock_is_free())) or original(task_id))
    recent = queue.list_jobs().to_dict()["recent"]
    assert {item["job_id"] for item in recent} == set(ids)
    assert sorted(reads) == [(f"note{n}", True) for n in range(6)]

    reads.clear()
    queue.dismiss_job(ids[0])
    assert all(free for _task_id, free in reads)


def test_a_job_that_changes_while_notes_are_read_is_checked_again(queue, monkeypatch):
    job_id = finish(queue, "note1", fail=True)
    stale = dict(note_storage.get_task("note1"), formData={"request_id": "older"})
    original = manager_module._read_note
    calls = []

    def read(task_id):
        calls.append(task_id)
        if len(calls) == 1:  # the record moves on after its note was read
            queue._entries[job_id].record.updated_at = "2099-01-01T00:00:00+00:00"
            return stale
        return original(task_id)
    monkeypatch.setattr(manager_module, "_read_note", read)
    item, = queue.list_jobs().to_dict()["recent"]
    assert (item["status"], item["retryable"], len(calls)) == (JobStatus.FAILED.value, True, 2)


def test_first_event_is_built_outside_the_event_loop(queue):
    async def first():
        used = []
        stream = queue.event_bus.iter_sse(lambda: used.append(threading.get_ident()) or {"active": []}, once=True)
        packet = await stream.__anext__()
        await stream.aclose()
        return packet, used[0]
    packet, thread_id = asyncio.run(first())
    assert packet.startswith("event: snapshot")
    assert thread_id != threading.get_ident()
