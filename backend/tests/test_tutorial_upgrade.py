"""旧笔记换成步骤版、补写漏掉的一段：已有版本不变，图片按时间放回。"""
import json
import types

import pytest

from app.models.gpt_model import GPTSource
from app.services import note_storage, note_upgrade

SEGMENTS = [{"start": 0, "end": 10, "text": "打开软件，点击文件菜单，新建项目"},
            {"start": 10, "end": 20, "text": "点击导入按钮，选择文件夹"},
            {"start": 120, "end": 130, "text": "点击转场面板，选择叠化，拖动到中间"},
            {"start": 130, "end": 140, "text": "点击应用按钮，时长设置为 12，保存"},
            {"start": 300, "end": 310, "text": "点击导出按钮，在窗口里选择格式"}]
STEPS = {"note_style": "tutorial", "title": "剪辑", "sections": [{"title": "做视频", "time_ranges": [{"start": 0, "end": 310}], "blocks": [
    {"type": "steps", "items": [
        {"action": "点 `文件 > 新建`", "start": 0, "end": 10, "screenshot": "新建窗口"},
        {"action": "点 `导入`", "start": 10, "end": 20},
        {"action": "点 `导出`", "start": 300, "end": 310, "screenshot": "导出窗口"}]}]}]}


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "note_results")
    return tmp_path


def seed(storage, version, segments=SEGMENTS):
    stage = storage / "stage"
    (stage / "images").mkdir(parents=True, exist_ok=True)
    (stage / "frames").mkdir(exist_ok=True)
    for name in ("images/old.jpg", "images/loose.jpg", "frames/f1.jpg"):
        (stage / name).write_bytes(name.encode())
    note_storage.save_task({"id": "n1", "status": "SUCCESS", "audioMeta": {"title": "剪辑"}, "markdown": [
        {"ver_id": "v1", "style": "tutorial", **version}], "transcript": {"segments": segments}}, staging=stage)


def model(monkeypatch, reply):
    sent: list = []

    class Gpt:
        client = types.SimpleNamespace(protocol="openai-chat", close=lambda: None)

        def summarize(self, source: GPTSource):
            sent.append(source)
            return json.dumps(reply, ensure_ascii=False)

    monkeypatch.setattr(note_upgrade, "get_client", lambda *_a, **_k: Gpt())

    def complete(_client, _model, messages, **_kwargs):
        sent.append(messages)
        choice = types.SimpleNamespace(finish_reason="stop", message=types.SimpleNamespace(
            content=reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)))
        return types.SimpleNamespace(choices=[choice]), {}

    monkeypatch.setattr("app.services.ai_runtime.complete", complete)
    return sent


def test_old_images_return_to_matching_steps(storage, monkeypatch):
    seed(storage, {"content": "## 旧\n\n![视频截图 00:08.500](images/old.jpg)\n\n![视频截图 00:15.000](images/loose.jpg)\n",
                   "evidence": {"frames": [{"time": 306, "path": "frames/f1.jpg"}, {"time": 200, "path": "frames/old.jpg"}][:1]}})
    sent = model(monkeypatch, STEPS)
    updated = note_upgrade.upgrade_note_to_structured("n1", provider_id="p", model_name="m")
    assert sent[0]._format == ["link", "screenshot"]
    new, old = updated["markdown"]
    assert old["ver_id"] == "v1" and "## 旧" in old["content"]
    items = new["structured"]["sections"][0]["blocks"][0]["items"]
    # 第 1 步要图，取它时间范围内的旧图；第 2 步没要图，但接收落在它范围内的旧图；第 3 步用保存过的候选画面
    assert [item["screenshot"]["timestamp"] for item in items] == [8, 15, 306]
    assert [item["screenshot"]["caption"] for item in items] == ["新建窗口", "", "导出窗口"]
    folder = note_storage._note_dir("n1")
    for item in items:
        assert (folder / "versions" / item["screenshot"]["image_url"]).resolve().is_file()
    assert new["structured"]["gaps"][0]["start"] == 120
    assert "可能漏了这些操作" in new["content"]


def test_steps_without_a_saved_picture_get_none(storage, monkeypatch):
    seed(storage, {"content": "## 旧\n\n![视频截图 00:08.500](images/old.jpg)\n"})
    model(monkeypatch, STEPS)
    items = note_upgrade.upgrade_note_to_structured("n1", provider_id="p", model_name="m")["markdown"][0]["structured"]["sections"][0]["blocks"][0]["items"]
    assert ["screenshot" in item for item in items] == [True, False, False]


def test_structured_note_without_timed_subtitles_is_refused_before_paying(storage, monkeypatch):
    seed(storage, {"content": json.dumps({**STEPS, "sections": [{"title": "旧", "blocks": [{"type": "paragraph", "text": "正文"}]}]},
                                         ensure_ascii=False)}, segments=[])
    sent = model(monkeypatch, STEPS)
    with pytest.raises(ValueError, match="没有带时间的字幕"):
        note_upgrade.upgrade_note_to_structured("n1", provider_id="p", model_name="m")
    assert sent == []


def gap_note(storage):
    seed(storage, {"content": json.dumps({**STEPS, "gaps": [{"start": 120, "end": 141, "text": "转场"}]}, ensure_ascii=False)})
    task = note_storage.get_task("n1")
    return task["markdown"][0]


def test_filling_a_gap_adds_steps_and_keeps_the_rest(storage, monkeypatch):
    version = gap_note(storage)
    sent = model(monkeypatch, {"steps": [
        {"start": "02:10", "end": "02:20", "action": "时长设为 `99`", "id": "st-1"},
        {"start": "09:00", "end": "09:10", "action": "范围外的操作"}]})
    result = note_upgrade.fill_gap("n1", version_id="v1", gap_id="gap-120", provider_id="p", model_name="m")
    assert result["added"] == 1
    payload = json.loads(sent[0][1]["content"])
    assert [row["text"] for row in payload["transcript"]] == [SEGMENTS[2]["text"], SEGMENTS[3]["text"]]
    new, old = result["task"]["markdown"]
    items = new["structured"]["sections"][0]["blocks"][0]["items"]
    before = version["structured"]["sections"][0]["blocks"][0]["items"]
    assert [items[0], items[1], items[3]] == before
    assert items[2]["start"] == 130 and items[2]["id"] not in {item["id"] for item in before}
    assert items[2]["unclear"] == "字幕里没有 99"
    assert "gaps" not in new["structured"] and old["structured"]["gaps"]


def test_filling_accepts_a_reply_with_a_missing_bracket(storage, monkeypatch):
    gap_note(storage)
    model(monkeypatch, '{"steps": [{"start": "02:10", "action": "加转场", "params": [{"name": "类型", "value": "淡入"}}, '
                       '{"start": "02:15", "action": "点确定"}]}')
    assert note_upgrade.fill_gap("n1", version_id="v1", gap_id="gap-120", provider_id="p", model_name="m")["added"] == 2


def test_filling_reports_when_nothing_is_missing_and_rejects_stale_requests(storage, monkeypatch):
    gap_note(storage)
    model(monkeypatch, {"steps": []})
    with pytest.raises(ValueError, match="更新的版本"):
        note_upgrade.fill_gap("n1", version_id="old", gap_id="gap-120", provider_id="p", model_name="m")
    result = note_upgrade.fill_gap("n1", version_id="v1", gap_id="gap-120", provider_id="p", model_name="m")
    assert result["added"] == 0 and "gaps" not in result["task"]["markdown"][0]["structured"]
    with pytest.raises(ValueError, match="已经处理过"):
        note_upgrade.fill_gap("n1", version_id=result["task"]["markdown"][0]["ver_id"], gap_id="gap-120", provider_id="p", model_name="m")


def test_broken_reply_leaves_the_note_unchanged(storage, monkeypatch):
    gap_note(storage)
    model(monkeypatch, {"unexpected": 1})
    with pytest.raises(ValueError, match="没有返回可用的步骤"):
        note_upgrade.fill_gap("n1", version_id="v1", gap_id="gap-120", provider_id="p", model_name="m")
    assert len(note_storage.get_task("n1")["markdown"]) == 1
