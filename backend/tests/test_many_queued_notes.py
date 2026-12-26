"""Many single submissions wait for their turn without using up the threads that serve requests."""
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from app.routers import note as note_router
from app.services import note_storage
from app.services.task_serial_executor import ConcurrentTaskExecutor

COUNT = 60


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    gate, state = threading.Event(), {"started": [], "finished": [], "peak": 0}

    def run(task_id, *_args, **_kwargs):
        def work():
            state["started"].append(task_id)
            state["peak"] = max(state["peak"], len(state["started"]) - len(state["finished"]))
            gate.wait(30)
            state["finished"].append(task_id)
        try:
            note_router.task_serial_executor.run(work)
        finally:
            with note_router._active_lock:
                note_router._active_tasks.discard(task_id)
                note_router._active_requests.pop(task_id, None)
    monkeypatch.setattr(note_router, "run_note_task", run)
    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    app.get("/ping")(lambda: "pong")
    web = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        time.sleep(0.01)
    port = web.servers[0].sockets[0].getsockname()[1]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False) as client:
        yield client, gate, state
    gate.set()
    web.should_exit = True
    thread.join(10)


def test_requests_are_answered_while_many_notes_wait(server):
    client, gate, state = server
    for number in range(COUNT):
        reply = client.post("/api/generate_note", json={
            "task_id": f"note{number}", "video_url": "https://example.com/post", "platform": "web", "quality": "medium",
            "model_name": "m", "provider_id": "p", "format": [], "style": "tutorial"}).json()
        assert reply["code"] == 0, reply
    begun = time.monotonic()
    assert client.get("/ping").json() == "pong"
    assert time.monotonic() - begun < 2
    limit = note_router.task_serial_executor._max_workers
    assert len(state["started"]) <= limit

    gate.set()
    deadline = time.monotonic() + 15
    while len(state["finished"]) < COUNT and time.monotonic() < deadline:
        time.sleep(0.02)
    assert sorted(state["finished"]) == sorted(f"note{number}" for number in range(COUNT))
    assert state["peak"] <= limit


def test_waiting_work_is_dropped_on_exit_and_errors_do_not_stop_the_queue():
    executor = ConcurrentTaskExecutor(max_workers=1)
    gate, ran = threading.Event(), []
    executor.submit(lambda: gate.wait(5) and ran.append("first") or 1 / 0)
    time.sleep(0.05)
    executor.submit(ran.append, "second")
    executor.submit(ran.append, "third")
    executor.cancel_waiting()
    gate.set()
    executor.submit(ran.append, "later")
    executor.shutdown(wait=True)
    assert ran == ["first", "later"]
