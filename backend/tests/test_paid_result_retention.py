"""A paid answer survives any later failure, and is dropped once the note is saved."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.gpt.universal_gpt import UniversalGPT
from app.models.generation_options import GenerationOptions
from app.routers import note as note_router
from app.services import note as note_service, note_storage, transcript_translator

SRT = "1\n00:00:00,000 --> 00:00:04,000\n第一句字幕内容\n\n2\n00:00:04,000 --> 00:00:09,000\n第二句字幕内容\n"


def reply(text):
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(
        finish_reason="stop", message=SimpleNamespace(content=text, refusal=None))])


class Model:
    """Counts the calls that would have been paid for."""

    def __init__(self):
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **_kwargs):
        self.calls += 1
        return reply(json.dumps({"title": "课", "sections": [{
            "id": "s1", "title": "第一节", "blocks": [{"type": "paragraph", "text": f"第 {self.calls} 次生成"}]}]}))


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTE_OUTPUT_DIR", str(tmp_path / "note_results"))
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "note_results")
    source = tmp_path / "lesson.srt"
    source.write_text(SRT, encoding="utf-8")
    model = Model()
    monkeypatch.setattr(note_service.NoteGenerator, "_get_gpt", lambda *_args: UniversalGPT(client=model, model="m"))
    monkeypatch.setattr(note_service.NoteGenerator, "_auto_note_title", staticmethod(lambda *_args: (None, False)))
    monkeypatch.setattr(note_service.NoteGenerator, "_save_metadata", lambda *_args, **_kwargs: None)

    def generate(request_id, style="tutorial"):
        form = {"video_url": str(source), "platform": "local", "model_name": "m", "provider_id": "p",
                "style": style, "request_id": request_id}
        note_storage.create_draft("n", form)
        note_storage.save_task({"id": "n", "status": "PENDING", "formData": form})
        note_router.run_note_task("n", str(source), "local", note_router.DownloadQuality.medium, model_name="m",
                                  provider_id="p", _format=["link"], style=style,
                                  generation_options=GenerationOptions(), request_id=request_id)
        return note_storage.get_task("n")

    return generate, model


@pytest.mark.parametrize("target", ["app.services.note.NoteGenerator._post_process_markdown",
                                    "app.services.note_storage.save_result"])
def test_retry_after_a_late_failure_does_not_pay_again(pipeline, target):
    generate, model = pipeline
    with patch(target, side_effect=OSError("disk busy")):
        assert generate("r1")["status"] == "FAILED"
    assert model.calls == 1

    saved = generate("r2")
    assert saved["status"] == "SUCCESS", saved.get("statusMessage")
    assert "第 1 次生成" in saved["markdown"][0]["content"]
    assert model.calls == 1
    assert not note_storage.checkpoint_path("n").exists()

    # The user asked for a new version of a saved note: that is a new paid answer.
    again = generate("r3")
    assert "第 2 次生成" in again["markdown"][0]["content"]
    assert model.calls == 2


def test_result_is_not_reused_for_other_settings_or_forever(pipeline):
    generate, model = pipeline
    with patch("app.services.note_storage.save_result", side_effect=OSError("disk busy")):
        for number in range(4):
            assert generate(f"r{number}")["status"] == "FAILED"
        assert model.calls == 2  # one answer, two free retries, then a fresh one
        generate("other", style="knowledge")
        assert model.calls == 3


def segments(count):
    return [{"start": n, "end": n + 1, "text": f"sentence number {n}"} for n in range(count)]


def translate(monkeypatch, failing, *, count=3, force=False, items=None):
    monkeypatch.setattr(transcript_translator, "_BATCH_SIZE", 1)
    calls = []

    def batch(_gpt, rows, target_lang):
        calls.append(rows[0][0])
        if rows[0][0] in failing:
            raise TimeoutError("timed out")
        return {index: f"译{index}" for index, _text in rows}

    monkeypatch.setattr(transcript_translator, "_call_translation_batch", batch)
    result, missing = transcript_translator._translate_segments(
        items or segments(count), object(), target_lang="zh-CN", force=force)
    return [item.get("translated_text") for item in result], missing, calls


def test_one_failed_caption_batch_keeps_the_translated_ones(monkeypatch):
    assert translate(monkeypatch, {1}) == (["译0", None, "译2"], 1, [0, 1, 2])
    assert translate(monkeypatch, {2}) == (["译0", "译1", None], 1, [0, 1, 2])
    # Two failures in a row mean quota or network trouble: stop spending.
    assert translate(monkeypatch, {1, 2, 3}, count=5) == (["译0", None, None, None, None], 4, [0, 1, 2])
    with pytest.raises(TimeoutError):
        translate(monkeypatch, {0, 1, 2})


def test_failed_retranslation_keeps_the_old_text(monkeypatch):
    items = [dict(item, translated_text="旧") for item in segments(2)]
    assert translate(monkeypatch, {1}, force=True, items=items) == (["译0", "旧"], 1, [0, 1])
