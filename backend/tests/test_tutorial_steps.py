"""步骤版教程：结构、拼接、本地核对和选图。"""
import json
import types
import unittest
from unittest.mock import patch

from app.gpt import prompt as prompt_mod
from app.gpt import tutorial_merge
from app.gpt.universal_gpt import UniversalGPT
from app.models.gpt_model import GPTSource
from app.models.structured_note import (
    extract_structured_note_json,
    insert_missing_brackets,
    normalize_structured_note,
    serialize_structured_note_to_markdown,
    step_numbers,
    structured_image_slots,
)
from app.models.transcriber_model import TranscriptSegment
from app.utils.dynamic_frames import step_frame
from app.utils.tutorial_checks import check_tutorial, find_gaps, normalize_spoken, unsupported_values


def text(spans):
    return "".join(span["text"] for span in spans)


def steps_section(*items, title="导出", **extra):
    return {"title": title, "blocks": [{"type": "steps", "items": list(items)}], **extra}


def tutorial(*sections, **extra):
    return normalize_structured_note({"note_style": "tutorial", "title": "剪辑", "sections": list(sections), **extra})


class StepStructureTests(unittest.TestCase):
    def test_prompt_example_is_accepted_without_losing_fields(self):
        doc = extract_structured_note_json(prompt_mod.TUTORIAL_NOTE_SCHEMA_TEMPLATE.split("\n", 1)[1])
        self.assertEqual(doc["task"]["goal"], "跟着做完会得到什么，一句话")
        self.assertEqual(doc["task"]["image"]["timestamp"], 760)
        section = doc["sections"][0]
        self.assertEqual(section["outcome"], "做完这一段后是什么状态")
        step = section["blocks"][0]["items"][0]
        self.assertEqual((step["id"], step["start"], step["end"]), ("st-1", 80, 108))
        self.assertEqual([(s["text"], s["emphasis"]) for s in step["action"]],
                         [("在 ", "plain"), ("文件 > 导出", "code"), (" 里选择 ", "plain"), ("MP4", "code")])
        self.assertEqual(step["params"], [{"name": "帧率", "value": "30 fps"}])
        self.assertTrue(step["optional"])
        for field in ("caution", "expect", "fallback", "code", "unclear"):
            self.assertIn(field, step)
        self.assertEqual(section["quiz"]["correct_key"], "B")

    def test_optional_fields_stay_absent_and_resaving_is_stable(self):
        doc = tutorial(steps_section({"action": "1. 点击保存", "start": "00:10", "params": [], "caution": "", "unclear": None}))
        step = doc["sections"][0]["blocks"][0]["items"][0]
        self.assertEqual(set(step), {"id", "action", "start", "end"})
        self.assertEqual(text(step["action"]), "点击保存")
        self.assertNotIn("task", doc)
        self.assertNotIn("gaps", doc)
        self.assertNotIn("outcome", doc["sections"][0])
        self.assertEqual(normalize_structured_note(json.loads(json.dumps(doc))), doc)

    def test_optional_marker_in_action_becomes_the_flag(self):
        doc = tutorial(steps_section({"action": "选择麦克风（可选）"}, {"action": "可选：换主题"}, {"action": "打开可选功能"}))
        steps = doc["sections"][0]["blocks"][0]["items"]
        self.assertEqual([text(step["action"]) for step in steps], ["选择麦克风", "换主题", "打开可选功能"])
        self.assertEqual([step.get("optional") for step in steps], [True, True, None])

    def test_step_ids_stay_unique_and_keep_existing_ones(self):
        doc = tutorial(steps_section({"id": "st-2", "action": "甲"}, {"action": "乙"}),
                       steps_section({"id": "st-2", "action": "丙"}, {"action": "丁"}))
        ids = [step["id"] for section in doc["sections"] for step in section["blocks"][0]["items"]]
        self.assertEqual(ids[0], "st-2")
        self.assertEqual(len(set(ids)), 4)

    def test_variants_share_numbers_and_following_steps_continue(self):
        doc = tutorial(
            steps_section({"action": "打开"}),
            {"title": "导出", "blocks": [
                {"type": "steps", "variant": "方案 A", "items": [{"action": "甲一"}, {"action": "甲二"}]},
                {"type": "steps", "variant": "方案 B", "items": [{"action": "乙一"}]}]},
            steps_section({"action": "关闭"}))
        self.assertEqual(list(step_numbers(doc["sections"]).values()), [1, 2, 3, 2, 4])

    def test_markdown_contains_every_field(self):
        doc = tutorial(steps_section(
            {"action": "点 `导出`", "start": 80, "end": 90, "params": [["帧率", "30 fps"]], "caution": "先保存",
             "expect": "出现进度条", "fallback": "换目录", "unclear": "没说码率", "optional": True,
             "code": {"language": "bash", "code": "a\nb"}, "screenshot": {"timestamp": 85, "image_url": "images/a.jpg", "caption": "面板"}},
            outcome="得到视频"), task={"goal": "一段视频", "needs": ["剪映 5.9"]},
            gaps=[{"start": 100, "end": 130, "text": "点击转场"}], platform="bilibili", video_id="BV1")
        md = serialize_structured_note_to_markdown(doc)
        for piece in ("**做出来**：一段视频", "- 剪映 5.9", "做完后：得到视频", "1. （可选）点 `导出` [原片 @ 01:20](https://www.bilibili.com",
                      "   - **注意**：先保存", "   - 帧率：`30 fps`", "   - 应看到：出现进度条", "   - 没成功：换目录",
                      "   - 待核对：没说码率", "   ```bash\n   a\n   b\n   ```", "   ![面板](images/a.jpg)", "可能漏了这些操作", "点击转场"):
            self.assertIn(piece, md)

    def test_every_image_position_is_listed(self):
        doc = tutorial({"title": "章", "blocks": [
            {"type": "screenshot", "timestamp": 1, "image_url": "images/1.jpg"},
            {"type": "steps", "items": [{"action": "甲", "screenshot": {"timestamp": 2, "image_url": "images/2.jpg"}}]}]},
            task={"image": {"timestamp": 3, "image_url": "images/3.jpg"}})
        self.assertEqual([slot["image_url"] for slot in structured_image_slots(doc)], ["images/3.jpg", "images/1.jpg", "images/2.jpg"])

    def test_steps_written_directly_in_a_section_are_kept(self):
        doc = extract_structured_note_json(json.dumps({"note_style": "tutorial", "sections": [
            {"title": "章", "steps": [{"action": "点击甲"}]}]}))
        self.assertEqual(doc["sections"][0]["blocks"][0]["type"], "steps")


class BrokenJsonTests(unittest.TestCase):
    # 取自真实模型输出的两种漏写：steps 块没收尾就写章节字段；blocks 漏了 ]。
    BROKEN = ('{"note_style": "tutorial", "title": "录屏", "sections": ['
              '{"title": "设置", "blocks": [{"type": "steps", "items": [{"action": "选 ]} 键", "start": "00:14"}], '
              '"core_takeaways": [{"spans": [{"text": "要点"}]}], "annotations": []}, '
              '{"title": "录制", "blocks": [{"type": "steps", "items": [{"action": "点开始"}, {"action": "点停止"}]}, '
              '"core_takeaways": [], "annotations": []}]}]')

    def repair_gpt(self, reply="{}"):
        gpt = UniversalGPT.__new__(UniversalGPT)
        gpt.max_request_bytes, gpt.requests = 10 ** 9, []
        gpt._request_size = lambda messages: 0

        def create(messages):
            gpt.requests.append(messages[0]["content"])
            return types.SimpleNamespace(choices=[types.SimpleNamespace(
                finish_reason="stop", message=types.SimpleNamespace(content=reply, refusal=None))])
        gpt._chat_completion_create = create
        return gpt

    def test_missing_brackets_are_restored_without_another_request(self):
        gpt = self.repair_gpt()
        doc = gpt._parse_or_fallback_structured(self.BROKEN, types.SimpleNamespace(title="", segment=[]), "tutorial")
        self.assertEqual(gpt.requests, [])
        self.assertEqual([[text(step["action"]) for step in section["blocks"][0]["items"]] for section in doc["sections"]],
                         [["选 ]} 键"], ["点开始", "点停止"]])
        self.assertEqual(len(doc["sections"][0]["core_takeaways"]), 1)

    def test_truncated_or_valid_json_is_left_alone(self):
        for size in range(1, self.BROKEN.index('{"title": "录制"')):
            self.assertIsNone(insert_missing_brackets(self.BROKEN[:size]))
        self.assertIsNone(insert_missing_brackets('{"a": [1, {"b": "]"}]}'))
        self.assertIsNone(insert_missing_brackets('{"sections": ["b": 1]}'))

    def test_repair_request_carries_no_example_content(self):
        gpt = self.repair_gpt()
        broken = '{"title": "录屏", "sections": [{"title": "设置" "blocks": []}]}'
        with self.assertRaises(ValueError):
            gpt._parse_or_fallback_structured(broken, types.SimpleNamespace(title="", segment=[]), "tutorial")
        self.assertEqual(len(gpt.requests), 1)
        for example in ("磁盘已满", "原理或背景说明", "30 fps", "文件 > 导出"):
            self.assertNotIn(example, gpt.requests[0])
        self.assertIn('"unclear"', gpt.requests[0])


class MergeTests(unittest.TestCase):
    def doc(self):
        return tutorial(
            steps_section({"action": "打开 `导出` 面板", "start": 10}, {"action": "把帧率设成 30", "start": 20},
                          title="准备", annotations=[{"id": "a1", "kind": "why", "full_detail": "甲"}]),
            steps_section({"action": "打开导出面板", "start": 40, "expect": "右侧出现面板"}, {"action": "把帧率改成 60", "start": 50},
                          title="准备（续）", outcome="参数就绪", annotations=[{"id": "a1", "kind": "why", "full_detail": "乙"}]))

    def test_operations_change_structure_but_not_step_text(self):
        doc = self.doc()
        done = tutorial_merge.apply_operations(doc, {
            "goal": "导出视频", "merge": [["S1", "S2"]], "titles": {"S1": "设好导出参数"},
            "duplicates": [{"step": "T3", "same_as": "T1"}], "corrections": [{"step": "T2", "corrected_by": "T4"}]})
        doc = normalize_structured_note(doc)
        self.assertEqual(done, {"merge": 1, "titles": 1, "duplicates": 1, "corrections": 1})
        self.assertEqual([s["title"] for s in doc["sections"]], ["设好导出参数"])
        items = doc["sections"][0]["blocks"][0]["items"]
        self.assertEqual([text(s["action"]) for s in items], ["打开 导出 面板", "把帧率设成 30", "把帧率改成 60"])
        self.assertEqual(text(items[0]["expect"]), "右侧出现面板")
        self.assertEqual(text(items[1]["caution"]), "作者后来更正：把帧率改成 60")
        self.assertEqual({a["full_detail"] for a in doc["sections"][0]["annotations"]}, {"甲", "乙"})
        self.assertEqual((doc["task"]["goal"], doc["sections"][0]["outcome"]), ("导出视频", "参数就绪"))

    def test_untrustworthy_operations_are_ignored(self):
        doc = self.doc()
        before = json.dumps(doc, sort_keys=True)
        done = tutorial_merge.apply_operations(doc, {
            "merge": [["S1", "S9"], ["S2", "S1"], "S1"], "titles": {"S7": "x", "S1": ""},
            # 数值不同，不是同一次操作
            "duplicates": [{"step": "T4", "same_as": "T2"}, {"step": "T1", "same_as": "T3"}, None],
            "corrections": [{"step": "T4", "corrected_by": "T2"}, {"step": "Tx"}]})
        self.assertEqual(sum(done.values()), 0)
        self.assertEqual(json.dumps(doc, sort_keys=True), before)

    def generate(self, merge_reply):
        calls = []

        class Client:
            protocol = "openai-chat"

            def __init__(self):
                self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

            def create(self, **kwargs):
                content = kwargs["messages"][0]["content"]
                calls.append(content if isinstance(content, str) else content[0]["text"])
                if "教程提纲" in calls[-1]:
                    if isinstance(merge_reply, Exception):
                        raise merge_reply
                    reply = merge_reply
                else:
                    n = len(calls)
                    reply = json.dumps({"note_style": "tutorial", "title": "t", "task": {"needs": [f"素材{n}"]}, "sections": [
                        steps_section({"action": f"第 {n} 段独有的操作", "start": n * 5}, title=f"段{n}")]}, ensure_ascii=False)
                return types.SimpleNamespace(choices=[types.SimpleNamespace(
                    message=types.SimpleNamespace(content=reply), finish_reason="stop")], usage=None)

        gpt = UniversalGPT(Client(), model="mock")
        gpt.max_chunk_text_chars = 60
        gpt.retry_attempts = 1
        source = GPTSource(title="长教程", tags="", style="tutorial", structured=True, _format=["link"], segment=[
            TranscriptSegment(start=0, end=5, text="甲" * 50), TranscriptSegment(start=5, end=10, text="乙" * 50)])
        with patch("time.sleep"):
            return json.loads(gpt.summarize(source)), calls

    def test_long_video_merge_sends_an_outline_and_keeps_all_steps(self):
        doc, calls = self.generate(json.dumps({"goal": "成品", "titles": {"S2": "收尾"}}))
        self.assertEqual(len(calls), 3)
        self.assertNotIn("emphasis", calls[2])
        self.assertIn("T2 [00:10] 第 2 段独有的操作", calls[2])
        self.assertEqual([s["title"] for s in doc["sections"]], ["段1", "收尾"])
        self.assertEqual(doc["task"], {"goal": "成品", "needs": ["素材1", "素材2"]})

    def test_failed_merge_falls_back_to_the_joined_note(self):
        for reply in ("不是 JSON", ValueError("上游错误")):
            doc, _ = self.generate(reply)
            self.assertEqual([s["title"] for s in doc["sections"]], ["段1", "段2"])
            ids = [step["id"] for s in doc["sections"] for step in s["blocks"][0]["items"]]
            self.assertEqual(len(set(ids)), 2)

    def test_cancelling_during_merge_still_cancels(self):
        stop = ValueError("取消")
        stop.cancelled = True
        with self.assertRaises(ValueError):
            self.generate(stop)


class LocalCheckTests(unittest.TestCase):
    def test_spoken_numbers_are_unified(self):
        for spoken, expected in (("百分之八十", "80%"), ("一千零八十", "1080"), ("三点一二", "3.12"), ("三百五", "350"),
                                 ("一万五", "15000"), ("二十四", "24"), ("一零八零", "1080"), ("1,200", "1200"), ("３０帧", "30帧")):
            self.assertEqual(normalize_spoken(spoken), expected)

    def step(self, action, **extra):
        return tutorial(steps_section({"action": action, "start": 100, "end": 110, **extra}))["sections"][0]["blocks"][0]["items"][0]

    def test_values_with_a_spoken_source_are_not_flagged(self):
        segments = [(95, 105, "帧率设成三十帧，分辨率一千零八十，按 control 加 shift 加 E"), (105, 112, "不透明度百分之八十，版本三点一二")]
        for action, params in (("按 `Ctrl+Shift+E`", []), ("把不透明度调到 80%", []), ("导出", [["帧率", "30 fps"], ["分辨率", "1080P"]]),
                               ("安装 Python 3.12", []), ("选择 MP4 和 H.264", []), ("点击 2 次", []), ("勾选 3 个选项", [])):
            self.assertEqual(unsupported_values(self.step(action, params=params), segments), [], action)

    def test_values_without_a_source_are_flagged(self):
        segments = [(95, 105, "帧率设成三十帧，分辨率一千零八十")]
        self.assertEqual(unsupported_values(self.step("按 `Ctrl+E`", params=[["码率", "8000 kbps"], ["帧率", "30"]]), segments),
                         ["Ctrl+E", "8000"])
        # 短数字只看附近，长数字在别处讲过也算有出处
        far = [(95, 105, "这里没有数字"), (900, 910, "45 和 1920")]
        self.assertEqual(unsupported_values(self.step("设成 45 和 1920"), far), ["45"])

    def software(self, gap="先点击转场面板，选择叠化，再拖动到两段中间"):
        return [(0, 10, "打开软件，点击文件菜单，新建项目"), (10, 20, "点击导入按钮，选择文件夹"),
                (120, 130, gap), (130, 140, "点击应用按钮，保存一下"), (300, 310, "最后点击导出按钮，在窗口里选择格式")]

    def test_uncovered_operations_become_one_gap(self):
        doc = tutorial(steps_section({"action": "新建", "start": 0, "end": 10}, {"action": "导入", "start": 10, "end": 20},
                                     {"action": "导出", "start": 300, "end": 310}))
        gaps = find_gaps(doc, self.software())
        self.assertEqual([(g["start"], g["end"]) for g in gaps], [(120, 141)])
        self.assertIn("转场面板", gaps[0]["text"])
        doc["sections"][0]["blocks"][0]["items"][1].update(end=140)
        self.assertEqual(find_gaps(doc, self.software()), [])

    def test_other_kinds_of_video_do_not_report_gaps(self):
        doc = tutorial(steps_section({"action": "切菜", "start": 0, "end": 10}))
        cooking = [(i * 40, i * 40 + 10, "打开火，选择小火，倒入两勺酱油，再打开盖子") for i in range(1, 9)]
        self.assertEqual(find_gaps(doc, cooking), [])

    def test_check_writes_notes_and_skips_when_it_cannot_judge(self):
        def fresh():
            return tutorial(steps_section({"action": "把帧率设成 45", "start": 0, "end": 10, "unclear": "没说格式"}))
        segments = [TranscriptSegment(start=0, end=10, text="调一下帧率")]
        step = check_tutorial(fresh(), segments)["sections"][0]["blocks"][0]["items"][0]
        self.assertEqual(step["unclear"], "没说格式；字幕里没有 45")
        # 看过画面、没有时间的正文、知识笔记都不核对
        self.assertEqual(check_tutorial(fresh(), segments, visual=True), fresh())
        self.assertEqual(check_tutorial(fresh(), [TranscriptSegment(start=0, end=0, text="正文")]), fresh())
        knowledge = {**fresh(), "note_style": "knowledge"}
        self.assertEqual(check_tutorial(json.loads(json.dumps(knowledge)), segments), knowledge)


class StepFrameTests(unittest.TestCase):
    def samples(self, changes, count=60, density=.4):
        return [{"time": i / 2, "global_change": changes.get(i / 2, 0), "local_change": changes.get(i / 2, 0),
                 "changed_tile_fraction": 0, "info_density": density} for i in range(count)]

    def test_picks_the_still_frame_after_the_operation(self):
        # 10~14 秒讲解，画面在 15 秒才变化并于 15.5 秒停稳
        picked = step_frame(10, 14, 25, self.samples({11: .3, 15: .3}), 30)
        self.assertEqual(picked["time"], 15.5)

    def test_never_crosses_into_the_next_step(self):
        picked = step_frame(10, 14, 15, self.samples({11: .3, 15: .3}), 30)
        self.assertEqual(picked["time"], 11.5)

    def test_without_changes_or_evidence(self):
        self.assertEqual(step_frame(10, 14, 20, self.samples({}), 30)["time"], 14)
        self.assertIsNone(step_frame(40, 44, 50, self.samples({}), 60))
        blank = self.samples({})
        for sample in blank:
            sample["info_density"] = 0 if sample["time"] > 12 else .4
        self.assertEqual(step_frame(10, 14, 20, blank, 30)["time"], 12)


class StepScreenshotTests(unittest.TestCase):
    def generator(self, folder, take):
        from pathlib import Path
        from app.services.note import NoteGenerator
        gen = NoteGenerator.__new__(NoteGenerator)
        gen.run_dir, gen.video_duration, gen.video_img_urls = Path(folder), 60, []
        gen.frame_evidence = [{"time": 40, "score": 1}]
        gen.frame_samples = [{"time": i / 2, "global_change": .3 if i in (22, 50) else 0, "local_change": 0,
                              "changed_tile_fraction": 0, "info_density": .4, "fingerprint": "abc"[(i >= 22) + (i >= 50)]}
                             for i in range(120)]
        gen._take_screenshot = lambda _video, ts, index: take(ts, index)
        return gen

    def doc(self):
        return tutorial(steps_section(
            {"action": "甲", "start": 5, "end": 9, "screenshot": "结果"},
            {"action": "乙", "start": 15, "end": 18, "screenshot": "同一画面"},
            {"action": "丙", "start": 20, "end": 24, "screenshot": True}),
            task={"goal": "成品", "image": {"timestamp": 39}})

    def test_pictures_follow_the_operation_and_repeats_are_dropped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            taken = []
            gen = self.generator(folder, lambda ts, i: taken.append(ts) or f"s{i}.jpg")
            doc = gen._insert_structured_screenshots(self.doc(), "v.mp4")
            steps = doc["sections"][0]["blocks"][0]["items"]
            # 甲说完 2 秒后画面才变；乙的画面和甲完全相同，不重复配
            self.assertEqual(taken, [40, 11.5, 25.5])
            self.assertEqual(steps[0]["screenshot"]["caption"], "结果")
            self.assertEqual(steps[0]["screenshot"]["image_url"], "images/s1.jpg")
            self.assertNotIn("screenshot", steps[1])
            self.assertEqual(doc["task"]["image"]["timestamp"], 40)
            self.assertEqual(len(json.loads((gen.run_dir / "screenshot_evidence.json").read_text("utf-8"))), 3)

    def test_one_failed_picture_does_not_discard_a_paid_note(self):
        import tempfile

        def take(ts, index):
            if ts == 11.5:
                raise RuntimeError("坏帧")
            return "ok.jpg"

        def broken(ts, index):
            raise RuntimeError("视频损坏")

        with tempfile.TemporaryDirectory() as folder:
            steps = self.generator(folder, take)._insert_structured_screenshots(self.doc(), "v.mp4")["sections"][0]["blocks"][0]["items"]
            self.assertNotIn("screenshot", steps[0])
            self.assertIn("screenshot", steps[2])
            with self.assertRaisesRegex(RuntimeError, "视频损坏"):
                self.generator(folder, broken)._insert_structured_screenshots(self.doc(), "v.mp4")


if __name__ == "__main__":
    unittest.main()
