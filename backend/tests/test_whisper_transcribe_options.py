import threading
from types import SimpleNamespace

import pytest

from app.transcriber.hints import current_hints, transcription_hints
from app.transcriber.whisper import WhisperTranscriber, build_transcribe_options

ENV_KEYS = ("WHISPER_VAD_FILTER", "WHISPER_LANGUAGE", "WHISPER_INITIAL_PROMPT", "WHISPER_PROMPT_WITH_TITLE")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_defaults_enable_vad_and_auto_language():
    options = build_transcribe_options()
    assert options["vad_filter"] is True
    assert options["vad_parameters"] == {"min_silence_duration_ms": 500}
    assert "language" not in options
    assert "initial_prompt" not in options


def test_title_becomes_prompt_and_can_be_disabled(monkeypatch):
    assert build_transcribe_options("  深度学习入门 第3讲 ")["initial_prompt"] == "深度学习入门 第3讲"
    monkeypatch.setenv("WHISPER_PROMPT_WITH_TITLE", "0")
    assert "initial_prompt" not in build_transcribe_options("深度学习入门")


def test_fixed_prompt_is_joined_with_title_and_trimmed(monkeypatch):
    monkeypatch.setenv("WHISPER_INITIAL_PROMPT", "PyTorch，Transformer")
    assert build_transcribe_options("注意力机制")["initial_prompt"] == "PyTorch，Transformer。注意力机制"
    long_title = "标" * 300
    prompt = build_transcribe_options(long_title)["initial_prompt"]
    assert len(prompt) == 200
    assert prompt.startswith("PyTorch，Transformer。")
    assert prompt.endswith(long_title[-(200 - len("PyTorch，Transformer。")):])

    very_long_fixed = "固" * 250
    monkeypatch.setenv("WHISPER_INITIAL_PROMPT", very_long_fixed)
    fixed_only = build_transcribe_options("短标题")["initial_prompt"]
    assert len(fixed_only) == 200
    assert fixed_only == very_long_fixed[-200:]


@pytest.mark.parametrize("value, expected", [("zh", "zh"), (" en ", "en"), ("auto", None), ("", None)])
def test_language_setting(monkeypatch, value, expected):
    monkeypatch.setenv("WHISPER_LANGUAGE", value)
    assert build_transcribe_options().get("language") == expected


@pytest.mark.parametrize("value", ["0", "false", "off", "No"])
def test_vad_can_be_turned_off(monkeypatch, value):
    monkeypatch.setenv("WHISPER_VAD_FILTER", value)
    options = build_transcribe_options()
    assert "vad_filter" not in options and "vad_parameters" not in options


def test_hints_are_scoped_to_the_block_and_the_thread():
    seen = {}

    def other_thread():
        seen["other"] = current_hints().title

    with transcription_hints(title="  标题  "):
        assert current_hints().title == "标题"
        worker = threading.Thread(target=other_thread)
        worker.start()
        worker.join()
    assert seen["other"] is None
    assert current_hints().title is None
    with transcription_hints(title="   "):
        assert current_hints().title is None


class FakeModel:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def transcribe(self, file_path, **kwargs):
        self.calls.append((file_path, kwargs))
        if self.error:
            raise self.error
        segments = [SimpleNamespace(start=0.0, end=1.5, text=" 你好 "), SimpleNamespace(start=1.5, end=3.0, text="世界")]
        return iter(segments), SimpleNamespace(language="zh")


def _transcriber(model):
    instance = WhisperTranscriber.__new__(WhisperTranscriber)
    instance.model = model
    return instance


def test_transcript_passes_options_and_title(monkeypatch):
    monkeypatch.setenv("WHISPER_LANGUAGE", "zh")
    model = FakeModel()
    with transcription_hints(title="机器学习"):
        result = _transcriber(model).transcript("a.wav")
    file_path, kwargs = model.calls[0]
    assert file_path == "a.wav"
    assert kwargs["vad_filter"] is True
    assert kwargs["language"] == "zh"
    assert kwargs["initial_prompt"] == "机器学习"
    assert result.full_text == "你好 世界"
    assert [(s.start, s.end, s.text) for s in result.segments] == [(0.0, 1.5, "你好"), (1.5, 3.0, "世界")]


def test_transcript_raises_the_real_error():
    with pytest.raises(RuntimeError, match="decoder broke"):
        _transcriber(FakeModel(RuntimeError("decoder broke"))).transcript("a.wav")
