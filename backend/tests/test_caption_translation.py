"""后台字幕翻译：进度、续译、停止、出错保留、重新生成和接口。"""
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.media.router import router
from app.gpt.universal_gpt import UniversalGPT
from app.services import caption_translation as captions, note_storage, transcript_translator as translator

LINES = 100


def lines(count=LINES):
    return [{"start": n, "end": n + 1, "text": f"This is spoken sentence number {n}"} for n in range(count)]


class Model:
    """按真实接口返回，记录每次请求里的句子；script 决定某次请求如何失败。"""

    def __init__(self):
        self.requests: list[list[int]] = []
        self.prompts: list[str] = []
        self.limits: list[int] = []
        self.script = lambda number, wanted: None
        self.gate = threading.Event()
        self.gate.set()
        self._lock = threading.Lock()
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        prompt = kwargs["messages"][0]["content"]
        rows = json.loads(prompt.rsplit("字幕：\n", 1)[1])
        with self._lock:
            self.requests.append([int(key) for key in rows])
            self.prompts.append(prompt)
            self.limits.append(kwargs.get("max_tokens"))
            number = len(self.requests)
        self.gate.wait(5)
        special = self.script(number, [int(key) for key in rows])
        if isinstance(special, Exception):
            raise special
        text = special if isinstance(special, str) else json.dumps(
            {key: f"译{key}" for key in rows if not special or int(key) not in special}, ensure_ascii=False)
        return SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
            choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=text, refusal=None))])


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "note_results")
    monkeypatch.setenv("CAPTION_TRANSLATION_FILE", str(tmp_path / "caption_translation.json"))
    model = Model()

    def gpt(*_args):
        item = UniversalGPT(client=model, model="m")
        item._max_retry_attempts = 1
        return item

    monkeypatch.setattr(translator, "translation_model", lambda _task: ("p", "m"))
    monkeypatch.setattr(translator, "_gpt_from_selection", gpt)
    yield model
    model.gate.set()
    captions.shutdown()
    wait_done("n", missing_ok=True)


def note(segments=None, task_id="n", **extra):
    note_storage.save_task({"id": task_id, "status": "SUCCESS", "audioMeta": {"title": "Lesson"},
                            "markdown": [{"ver_id": "v1", "content": "正文"}],
                            "transcript": {"language": "en", "full_text": "", "segments": segments or lines()}, **extra})


def wait_done(task_id="n", missing_ok=False):
    for _ in range(500):
        if task_id not in captions._jobs:
            return None if missing_ok else captions.get_state(task_id)
        time.sleep(0.01)
    raise AssertionError("翻译没有结束")


def stored(task_id="n"):
    return note_storage.get_task(task_id)["transcript"]


def translated(task_id="n"):
    return [index for index, item in enumerate(stored(task_id)["segments"]) if item.get("translated_text")]


def test_translates_in_background_and_saves_every_file(world):
    note()
    world.gate.clear()
    state = captions.start("n")
    assert state["status"] in ("queued", "running") and state["done"] == 0 and state["total"] == LINES
    assert captions.start("n")["status"] in ("queued", "running")  # 重复点击不会再开一个
    before = note_storage.get_task("n")["updated_at"]
    world.gate.set()
    state = wait_done()
    assert (state["status"], state["done"], state["message"]) == ("done", LINES, "")
    assert state["texts"]["42"] == "译42"
    assert sorted(index for batch in world.requests for index in batch) == list(range(LINES))
    assert note_storage.get_task("n")["updated_at"] == before  # 不影响正在编辑的正文
    folder = note_storage._note_dir("n") / "_meta"
    for name in ("manifest.json", "transcript.json", "result.json"):
        assert "译99" in (folder / name).read_text(encoding="utf-8")
    usage = stored()["translation"]["usage"]
    assert usage == {"requests": 3, "input_tokens": 300, "output_tokens": 150}
    # 已完成的再点一次不请求模型
    captions.start("n")
    assert len(world.requests) == 3


def test_prompt_has_title_and_previous_lines(world):
    note()
    captions.start("n")
    wait_done()
    second = next(prompt for prompt, rows in zip(world.prompts, world.requests) if rows[0] == 35)
    assert "视频标题：Lesson" in second and "sentence number 34" in second.split("字幕：\n")[0]


def test_long_captions_are_never_cut(world):
    note(lines(1200))
    captions.start("n")
    state = wait_done()
    assert (state["status"], state["done"]) == ("done", 1200)


def test_every_request_has_an_output_limit(world):
    note()
    captions.start("n")
    wait_done()
    assert world.limits == [translator.MAX_OUTPUT_TOKENS] * 3


def test_partly_translated_older_note_asks_only_for_the_missing_lines(world):
    # 旧版本留下的译文没有进度记录
    note([{"start": n, "end": n + 1, "text": f"Older sentence {n}", **({"translated_text": f"旧译{n}"} if n != 1 else {})} for n in range(3)])
    state = captions.get_state("n")
    assert (state["status"], state["done"], state["target_lang"]) == ("paused", 2, "zh-CN")
    captions.start("n")
    assert wait_done()["texts"] == {"0": "旧译0", "1": "译1", "2": "旧译2"}
    assert world.requests == [[1]]


def test_translation_model_prefers_the_dedicated_choice(tmp_path, monkeypatch):
    from app.services import purpose_preferences
    from app.services.model import ModelService
    from app.services.provider import ProviderService

    monkeypatch.setenv("PURPOSE_PREFERENCES_FILE", str(tmp_path / "purpose_preferences.json"))
    keys = {"cheap": "k", "main": "k", "no-key": ""}
    monkeypatch.setattr(ProviderService, "get_provider_by_id", staticmethod(lambda id: {"id": id, "api_key": keys.get(id, "")}))
    monkeypatch.setattr(ProviderService, "get_all_providers", staticmethod(lambda: [{"id": "main", "enabled": 1, "api_key": "k"}]))
    monkeypatch.setattr(ModelService, "get_all_models", staticmethod(lambda: [{"provider_id": "main", "model_name": "any"}]))
    task = {"formData": {"provider_id": "main", "model_name": "note-model"}}

    purpose_preferences.update_purpose_preferences({"translation": {"provider_id": "cheap", "model_name": "small"}})
    assert translator.translation_model(task) == ("cheap", "small")
    purpose_preferences.update_purpose_preferences({"translation": None})
    assert translator.translation_model(task) == ("main", "note-model")
    assert translator.translation_model({"formData": {"provider_id": "no-key", "model_name": "gone"}}) == ("main", "any")
    keys.clear()
    monkeypatch.setattr(ProviderService, "get_all_providers", staticmethod(lambda: []))
    with pytest.raises(translator.NoModelError):
        translator.translation_model(task)


def test_missing_lines_are_asked_once_more_then_reported(world):
    note()
    world.script = lambda number, wanted: {5} if number <= 3 else None
    captions.start("n")
    assert wait_done()["status"] == "done"
    assert world.requests[-1] == [5]

    world.requests.clear()
    world.script = lambda number, wanted: {5, 6}
    captions.start("n", restart=True)
    state = wait_done()
    assert (state["status"], state["done"], state["message"]) == ("paused", LINES - 2, "还有 2 句没有译出，可继续")
    assert stored()["segments"][5]["translated_text"] == "译5"  # 重译没成功时保留旧译文


def test_failure_keeps_paid_lines_and_continue_asks_only_for_the_rest(world):
    note(lines(400))
    world.script = lambda number, wanted: TimeoutError("timed out") if number > 4 else None
    captions.start("n")
    state = wait_done()
    assert state["status"] == "paused" and state["message"] == "连不上模型，请检查网络后继续"
    kept = translated()
    assert 0 < len(kept) == state["done"] < 400
    # 连续失败后不再逐批尝试；并行时晚到的成功会让计数重来一次
    assert len(world.requests) <= 4 + 2 * captions.PARALLEL < 400 // translator.BATCH_LINES + 1

    world.requests.clear()
    world.script = lambda number, wanted: None
    captions.start("n")
    assert wait_done()["done"] == 400
    asked = [index for batch in world.requests for index in batch]
    assert not set(asked) & set(kept) and len(asked) == 400 - len(kept)


@pytest.mark.parametrize("status, text", [(401, "请检查 API Key"), (402, "额度不足"), (404, "模型不存在")])
def test_hopeless_errors_stop_at_once(world, status, text):
    note(lines(400))
    error = RuntimeError("rejected")
    error.status_code = status
    world.script = lambda number, wanted: error
    captions.start("n")
    state = wait_done()
    assert state["status"] == "paused" and text in state["message"]
    assert len(world.requests) <= captions.PARALLEL


def test_stop_then_continue(world):
    note(lines(400))
    world.gate.clear()
    captions.start("n")
    while len(world.requests) < captions.PARALLEL:
        time.sleep(0.01)
    state = captions.stop("n")
    assert state["stopping"] and state["status"] == "running"
    world.gate.set()
    state = wait_done()
    assert not state["stopping"]
    # 已经发出的请求照样收下，不再发新的
    assert (state["status"], state["message"], state["done"]) == ("paused", "已停止", 35 * captions.PARALLEL)
    assert len(world.requests) == captions.PARALLEL
    captions.start("n")
    assert wait_done()["done"] == 400


def test_restart_of_the_app_shows_interrupted_and_resumes_a_full_retranslation(world):
    note([dict(item, translated_text="旧") for item in lines()])
    captions._save("n", {}, {}, status="running", target_lang="zh-CN", pending=[[60, 99]], provider_id="p", model_name="m")
    state = captions.get_state("n")
    assert (state["status"], state["message"], state["done"]) == ("paused", "应用重启，翻译中断", 60)
    captions.start("n")
    wait_done()
    texts = [item["translated_text"] for item in stored()["segments"]]
    assert texts[59] == "旧" and texts[60:] == [f"译{n}" for n in range(60, 100)]


def test_continue_keeps_the_language_and_restart_uses_the_setting(world):
    note([dict(item, translated_text="旧") if n < 90 else item for n, item in enumerate(lines())])
    captions.write_settings({"target_lang": "ja"})
    state = captions.get_state("n")
    assert (state["status"], state["target_lang"], state["next_target_lang"]) == ("paused", "zh-CN", "ja")
    captions.start("n")
    assert wait_done()["target_lang"] == "zh-CN"
    assert world.requests == [list(range(90, 100))] and "简体中文" in world.prompts[0]
    captions.start("n", restart=True)
    assert wait_done()["target_lang"] == "ja"
    assert "日语" in world.prompts[-1] and len(translated()) == LINES


def test_regeneration_keeps_translations_and_changed_captions_drop_them(world):
    note()
    captions.start("n")
    wait_done()
    note()  # 重新生成会写回没有译文的字幕
    assert len(translated()) == LINES and captions.get_state("n")["status"] == "done"
    note([dict(item, text="New text " + item["text"]) for item in lines()])
    assert translated() == [] and captions.get_state("n")["status"] == "idle"


def test_captions_replaced_or_note_deleted_while_translating(world, monkeypatch):
    note()
    world.gate.clear()
    captions.start("n")
    while not world.requests:
        time.sleep(0.01)
    note(lines(20)[::-1])
    world.gate.set()
    state = wait_done()
    assert translated() == [] and state["status"] in ("idle", "paused")

    note(task_id="gone")
    world.gate.clear()
    captions.start("gone")
    while len(world.requests) < 4:
        time.sleep(0.01)
    note_storage.set_archived("gone", True)
    monkeypatch.setattr("app.db.video_task_dao.delete_task_by_id", lambda _task_id: None)
    note_storage.delete_task("gone")
    world.gate.set()
    wait_done("gone", missing_ok=True)
    assert note_storage.get_task("gone") is None


def test_auto_start_modes(world):
    note(lines(300), "long")
    captions.auto_start("long")
    state = captions.get_state("long")
    assert (state["status"], state["needed"]) == ("skipped", True) and "300 句" in state["message"]
    assert world.requests == []

    note(lines(40), "short")
    captions.auto_start("short", "source")
    assert captions.get_state("short")["status"] == "idle"
    captions.auto_start("short")
    assert wait_done("short")["done"] == 40

    note([{"start": 0, "end": 1, "text": "这是一段中文字幕，不需要翻译成中文"}], "zh")
    captions.auto_start("zh")
    assert captions.get_state("zh")["needed"] is False and "zh" not in captions._jobs

    captions.write_settings({"auto": "all"})
    note(lines(300), "all")
    captions.auto_start("all")
    assert wait_done("all")["done"] == 300
    captions.write_settings({"auto": "off"})
    note(lines(40), "off")
    captions.auto_start("off")
    assert captions.get_state("off")["status"] == "idle"


def test_auto_start_without_a_model_explains_why(world, monkeypatch):
    def none(_task):
        raise translator.NoModelError("没有可用的模型")

    monkeypatch.setattr(translator, "translation_model", none)
    note()
    captions.auto_start("n")
    assert captions.get_state("n")["message"] == "没有可用的模型"


def test_parse_translation():
    parse = translator.parse_translation
    assert parse('```json\n{"1": "一", "2": " 二 "}\n```', [1, 2]) == {1: "一", 2: "二"}
    assert parse('<think>{"1": "x"}</think>{"1": "一", "9": "多出来的"}', [1]) == {1: "一"}
    assert parse('{"1": "一", "2": "他说\\"好\\"", "3": "被截', [1, 2, 3]) == {1: "一", 2: '他说"好"'}
    assert parse('["一", "二"]', [4, 5]) == {4: "一", 5: "二"}
    assert parse('["一"]', [4, 5]) == {}  # 条数对不上就不能按顺序猜
    assert parse('[{"id": 4, "text": "一"}]', [4, 5]) == {4: "一"}
    assert parse("抱歉，我不能翻译", [1]) == {}


@pytest.mark.parametrize("text, language, target, expected", [
    ("Today we will look at connection pools", "en", "zh-CN", True),
    ("Today we will look at connection pools", "zh", "zh-CN", True),
    ("今天我们来看数据库连接池的 maximumPoolSize 参数", None, "zh-CN", False),
    ("今日はデータベースの接続プールについて説明します", None, "zh-CN", True),
    ("오늘은 데이터베이스 연결 풀을 살펴보겠습니다", "ko", "ko", False),
    ("Today we will look at connection pools", "en-US", "en", False),
    ("Aujourd'hui nous allons voir les connexions", "fr", "en", True),
    ("今天我们来看数据库连接池的几个关键参数", "zh", "en", True),
    ("12:30 - 45%", "en", "zh-CN", False),
])
def test_needs_translation(text, language, target, expected):
    assert translator.needs_translation([{"text": text}], language, target) is expected


def test_batches_are_bounded_by_lines_and_characters():
    assert [len(batch) for batch in translator.split_batches([(n, "a") for n in range(80)])] == [35, 35, 10]
    assert [len(batch) for batch in translator.split_batches([(n, "a" * 1000) for n in range(5)])] == [2, 2, 1]


def test_routes(world):
    app = FastAPI()
    app.include_router(router, prefix="/api")
    client = TestClient(app)
    note()
    base = "/api/media/n/captions"
    state = client.get(base).json()["data"]
    assert state["status"] == "idle" and state["needed"] and state["texts"] == {}
    assert client.post(f"{base}/translate", json={}).json()["code"] == 0
    wait_done()
    state = client.get(base, params={"rev": -1}).json()["data"]
    assert len(state["texts"]) == LINES
    assert "texts" not in client.get(base, params={"rev": state["rev"]}).json()["data"]
    assert client.post(f"{base}/stop").json()["data"]["status"] == "done"
    assert client.get("/api/media/missing/captions").json()["code"] == 404
    note([{"start": 0, "end": 1, "text": " "}], "empty")
    assert client.post("/api/media/empty/captions/translate").json()["msg"] == "这篇笔记没有字幕"
    settings = "/api/caption_translation/settings"
    assert client.get(settings).json()["data"] == {"auto": "short", "target_lang": "zh-CN", "short_limit": 260}
    assert client.put(settings, json={"auto": "all"}).json()["data"]["auto"] == "all"
    assert client.put(settings, json={"target_lang": "xx"}).json()["code"] == 400
    assert client.get(settings).json()["data"]["target_lang"] == "zh-CN"
