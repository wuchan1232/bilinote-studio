"""Batch items and structured upgrades share the single-note guards: no duplicate paid run, working cancel."""
from __future__ import annotations

import threading
import time
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi.testclient import TestClient

from app import create_app
from app.gpt.universal_gpt import UniversalGPT
from app.jobs.manager import JobManager, reset_job_manager, set_job_manager
from app.services import note_folders, note_storage, note_upgrade
from app.services.protocol_clients import AnthropicClient

URL = "https://www.bilibili.com/video/BV1xx411c7mD?p={}"


@asynccontextmanager
async def _noop_lifespan(_app):
    yield


def wait_for(condition, seconds=5.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "note_results")
    monkeypatch.setattr(note_folders, "STATE_PATH", tmp_path / "data" / "note_folders.json")
    manager = JobManager(max_concurrency=1, state_file=tmp_path / "jobs_state.json")
    set_job_manager(manager)
    try:
        yield TestClient(create_app(_noop_lifespan)), manager
    finally:
        manager.shutdown(wait=True)
        reset_job_manager()


def test_batch_items_cannot_be_submitted_twice_and_can_be_cancelled(studio, monkeypatch):
    from app.routers import note as note_router

    client, manager = studio
    started, release, runs, cancelled = threading.Event(), threading.Event(), [], []

    def fake_run(**kwargs):
        runs.append(kwargs["task_id"])
        started.set()
        release.wait(5)
        try:
            note_storage.check_cancellation(kwargs["task_id"], kwargs["request_id"])
        except note_storage.GenerationCancelled as exc:
            cancelled.append(kwargs["task_id"])
            note_storage.write_status(kwargs["task_id"], "FAILED", str(exc), cancelled=True)

    monkeypatch.setattr(note_router, "run_note_task", fake_run)
    items = [{"title": f"P{n}", "url": URL.format(n), "platform": "bilibili"} for n in (1, 2)]
    batch = client.post("/api/ingestion/enqueue-batch", json={
        "items": items, "model_name": "m", "provider_id": "p", "create_folder": False}).json()["data"]
    running, queued = [item["task_id"] for item in batch["enqueued"]]
    assert started.wait(5)

    try:
        for task_id in (running, queued):
            again = client.post("/api/generate_note", json={
                "task_id": task_id, "video_url": URL.format(1), "platform": "bilibili", "quality": "medium",
                "model_name": "m", "provider_id": "p", "request_id": "second"}).json()
            assert again["code"] == 409, again
            request_id = note_storage.get_task(task_id)["formData"]["request_id"]
            result = client.post(f"/api/notes/{task_id}/cancel", json={"request_id": request_id}).json()
            assert result["code"] == 0 and result["data"]["cancel_requested"], result
        stored = note_storage.get_task(queued)
        assert (stored["status"], stored["cancelled"]) == ("FAILED", True)
    finally:
        release.set()
    assert wait_for(lambda: manager.list_jobs().active_count == 0)
    assert runs == [running] and cancelled == [running]
    assert {job["status"] for job in manager.list_jobs().recent} == {"CANCELLED"}
    assert running not in note_router._active_tasks


def _seed(task_id):
    note_storage.save_task({
        "id": task_id, "status": "SUCCESS", "audioMeta": {"title": "旧笔记"},
        "markdown": [{"ver_id": "v1", "content": "旧正文"}],
        "transcript": {"segments": [{"start": 0.0, "end": 5.0, "text": "一段字幕"}]}})


def _use_model(monkeypatch, handler):
    client = AnthropicClient("synthetic", "https://synthetic.invalid",
                             http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(note_upgrade, "get_client",
                        lambda *_args, **_kwargs: UniversalGPT(client=client, model="claude-sonnet-5-6"))


def test_upgrade_does_not_repeat_a_timed_out_paid_request(studio, monkeypatch):
    client, _manager = studio
    _seed("legacy")
    sent = []

    def timed_out(request):
        sent.append(request)
        raise httpx.ReadTimeout("timed out", request=request)

    _use_model(monkeypatch, timed_out)
    result = client.post("/api/notes/legacy/upgrade-structured", json={"provider_id": "p", "model_name": "m"}).json()
    assert result["code"] != 0
    assert len(sent) == 1


@pytest.mark.parametrize("batch", [False, True])
def test_cancelled_upgrade_leaves_the_note_unchanged(studio, monkeypatch, batch):
    client, manager = studio
    _seed("legacy")
    sent, release = threading.Event(), threading.Event()

    def slow(_request):
        sent.set()
        release.wait(5)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "升级后的正文"}], "stop_reason": "end_turn"})

    _use_model(monkeypatch, slow)
    monkeypatch.setattr(note_upgrade, "extract_structured_note_json", lambda *_args, **_kwargs: {"title": "新"})
    monkeypatch.setattr(note_upgrade, "serialize_structured_note_to_markdown", lambda _doc: "新")
    body = {"provider_id": "p", "model_name": "m"}
    replies = []
    path = "/api/notes/batch-upgrade-structured" if batch else "/api/notes/legacy/upgrade-structured"
    call = threading.Thread(target=lambda: replies.append(
        client.post(path, json={**body, "task_ids": ["legacy"]} if batch else body).json()))
    call.start()
    assert sent.wait(5)
    assert client.post("/api/notes/legacy/upgrade-structured", json=body).json()["code"] == 409
    assert manager.cancel(manager.get_active_job_for_task("legacy").job_id)
    release.set()
    call.join(5)
    assert wait_for(lambda: manager.list_jobs().active_count == 0)
    assert [version["ver_id"] for version in note_storage.get_task("legacy")["markdown"]] == ["v1"]
    assert manager.list_jobs().recent[0]["status"] == "CANCELLED"


def test_every_provider_protocol_can_generate(monkeypatch):
    from app.services import ai_client
    from app.services.provider import ProviderService

    for protocol in ("openai-responses", "anthropic", "gemini"):
        monkeypatch.setattr(ProviderService, "get_provider_by_id", staticmethod(lambda _id, _protocol=protocol: {
            "id": "p", "name": "n", "type": "custom", "api_key": "synthetic", "enabled": True,
            "base_url": "https://synthetic.invalid/v1", "protocol": _protocol}))
        gpt = ai_client.get_client("p", "m")
        try:
            assert callable(gpt.summarize) and callable(gpt.configure_generation), protocol
        finally:
            ai_client.close_client(gpt.client)
