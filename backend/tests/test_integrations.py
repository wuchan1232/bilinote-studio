import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import integrations as integrations_router
from app.services import integrations
from app.services.integrations import IntegrationError


OBSIDIAN_NOTE = "---\ntitle: \"测试\"\ntags:\n  - BiliNote\n---\n\n# 测试\n\n正文\n"


class FakeResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class FakeAnki:
    """模拟 AnkiConnect：记录收到的 action，按 action 返回结果。"""

    def __init__(self, models=None, fields=None, decks=None, duplicates=(), fail_add=()):
        self.models = models if models is not None else {"Basic": ["Front", "Back"]}
        self.decks = list(decks or ["Default"])
        self.duplicates = set(duplicates)
        self.fail_add = set(fail_add)
        self.calls = []
        self.trust_env = True
        self.added = []

    def post(self, url, json=None, timeout=None):
        self.calls.append((json["action"], json["params"]))
        assert json["version"] == 6
        action, params = json["action"], json["params"]
        if action == "version":
            return FakeResponse({"result": 6, "error": None})
        if action == "deckNames":
            return FakeResponse({"result": self.decks, "error": None})
        if action == "modelNames":
            return FakeResponse({"result": list(self.models), "error": None})
        if action == "modelFieldNames":
            return FakeResponse({"result": self.models[params["modelName"]], "error": None})
        if action == "createDeck":
            if params["deck"] not in self.decks:
                self.decks.append(params["deck"])
            return FakeResponse({"result": 1, "error": None})
        if action == "canAddNotes":
            result = [next(iter(n["fields"].values())) not in self.duplicates for n in params["notes"]]
            return FakeResponse({"result": result, "error": None})
        if action == "addNotes":
            ids = []
            for index, note in enumerate(params["notes"]):
                front = next(iter(note["fields"].values()))
                if front in self.fail_add:
                    ids.append(None)
                else:
                    self.added.append(note)
                    ids.append(1000 + index)
            return FakeResponse({"result": ids, "error": None})
        return FakeResponse({"result": None, "error": f"unsupported action {action}"})

    def close(self):
        pass


class ObsidianWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = patch.dict(os.environ, {"NOTE_OUTPUT_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.vault = Path(self.tmp.name) / "vault"
        self.vault.mkdir()
        (self.vault / ".obsidian").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **overrides):
        args = dict(vault_path=str(self.vault), filename="测试笔记", content=OBSIDIAN_NOTE, task_id="task-1")
        args.update(overrides)
        return integrations.write_obsidian_note(**args)

    def test_creates_note_in_default_subfolder_with_marker(self):
        result = self.write()
        target = self.vault / "BiliNote" / "测试笔记.md"
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["relative_path"], "BiliNote/测试笔记.md")
        self.assertTrue(result["looks_like_vault"])
        text = target.read_text(encoding="utf-8")
        self.assertTrue(text.startswith('---\nbilinote_id: "task-1"\ntitle: "测试"'))
        self.assertIn("# 测试", text)

    def test_second_write_updates_same_file_even_after_rename(self):
        self.write()
        original = self.vault / "BiliNote" / "测试笔记.md"
        renamed = self.vault / "BiliNote" / "我改过名字.md"
        original.rename(renamed)
        result = self.write(content=OBSIDIAN_NOTE.replace("正文", "新正文"), filename="新标题")
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["relative_path"], "BiliNote/我改过名字.md")
        self.assertIn("新正文", renamed.read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in (self.vault / "BiliNote").iterdir()), ["我改过名字.md"])
        # 标记只出现一次
        self.assertEqual(renamed.read_text(encoding="utf-8").count("bilinote_id:"), 1)

    def test_never_overwrites_users_own_file_with_same_name(self):
        folder = self.vault / "BiliNote"
        folder.mkdir()
        (folder / "测试笔记.md").write_text("我自己的笔记", encoding="utf-8")
        result = self.write()
        self.assertEqual(result["relative_path"], "BiliNote/测试笔记 (2).md")
        self.assertEqual((folder / "测试笔记.md").read_text(encoding="utf-8"), "我自己的笔记")

    def test_content_without_frontmatter_gets_one(self):
        self.write(content="# 只有正文\n")
        text = (self.vault / "BiliNote" / "测试笔记.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith('---\nbilinote_id: "task-1"\n---\n\n# 只有正文'))

    def test_sanitizes_filename_and_subfolder(self):
        result = self.write(filename='a/b:c*?"<>|. ', subfolder="学习/视频 笔记")
        self.assertEqual(result["relative_path"], "学习/视频 笔记/a_b_c______.md")
        result = self.write(task_id="task-2", filename="CON", subfolder="")
        self.assertEqual(result["relative_path"], "_CON.md")

    def test_rejects_traversal_and_bad_input(self):
        with self.assertRaisesRegex(IntegrationError, r"\.\."):
            self.write(subfolder="../outside")
        with self.assertRaises(IntegrationError):
            self.write(vault_path="relative/path")
        with self.assertRaises(IntegrationError):
            self.write(vault_path=str(self.vault / "missing"))
        with self.assertRaises(IntegrationError):
            self.write(vault_path="")
        with self.assertRaises(IntegrationError):
            self.write(task_id="../evil")
        with self.assertRaises(IntegrationError):
            self.write(content="   ")
        self.assertFalse((Path(self.tmp.name) / "outside").exists())

    def test_symlinked_subfolder_pointing_outside_is_rejected(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        try:
            os.symlink(outside, self.vault / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(IntegrationError):
            self.write(subfolder="link")
        self.assertEqual(list(outside.iterdir()), [])

    def test_external_edit_and_confirm_recheck(self):
        target = Path(self.write()["path"])
        target.write_text(integrations.with_marker("hand edited", "task-1"), encoding="utf-8")
        result = self.write()
        self.assertEqual(result["conflict_reason"], "external_edit")
        candidate = result["candidates"][0]
        target.write_text(integrations.with_marker("edited again", "task-1"), encoding="utf-8")
        args = dict(conflict_action="overwrite", expected_target_path=candidate["path"],
                    expected_target_sha256=candidate["sha256"])
        self.assertEqual(self.write(**args)["conflict_reason"], "target_changed_during_confirm")
        self.assertIn("edited again", target.read_text(encoding="utf-8"))
        args["expected_target_sha256"] = self.write()["candidates"][0]["sha256"]
        self.assertEqual(self.write(**args)["status"], "updated")

    def test_legacy_missing_baseline_multiple_matches_and_copy(self):
        first = Path(self.write()["path"])
        state = Path(self.tmp.name, "_meta", "obsidian_sync_state.json")
        state.unlink()
        self.assertEqual(self.write()["conflict_reason"], "missing_baseline")
        second = first.with_name("also.md")
        second.write_bytes(first.read_bytes())
        result = self.write()
        self.assertEqual(result["conflict_reason"], "multiple_matches")
        self.assertEqual(len(result["candidates"]), 2)
        copied = Path(self.write(conflict_action="save_copy")["path"])
        self.assertIn('bilinote_source_id: "task-1"', copied.read_text(encoding="utf-8"))
        self.assertNotIn("bilinote_id:", copied.read_text(encoding="utf-8"))
        self.assertEqual(self.write()["candidates"], result["candidates"])
        self.assertFalse(state.exists())

    def test_pending_baseline_recovers_only_exact_committed_bytes(self):
        import os
        for operation in ("create", "update", "overwrite"):
            for change in ("none", "body", "yaml"):
                with self.subTest(operation=operation, change=change):
                    tid = f"pending-{operation}-{change}"
                    def write(content, **opts):
                        return integrations.write_obsidian_note(vault_path=str(self.vault),
                            task_id=tid, filename=tid, content=content, **opts)
                    opts = {}
                    if operation != "create":
                        target = Path(write("before")["path"])
                        if operation == "overwrite":
                            target.write_text(integrations.with_marker("manual", tid), encoding="utf-8")
                            snapshot = write("after")["candidates"][0]
                            opts = dict(conflict_action="overwrite", expected_target_path=snapshot["path"],
                                        expected_target_sha256=snapshot["sha256"])
                    original = os.replace
                    def fail_baseline(src, dst):
                        if Path(dst).name == "obsidian_sync_state.json":
                            raise OSError("injected state write failure")
                        return original(src, dst)
                    with patch.object(integrations.os, "replace", side_effect=fail_baseline):
                        partial = write("after", **opts)
                        self.assertFalse(partial["baseline_synced"])
                        self.assertTrue(partial["warning"])
                    target = Path(partial["path"])
                    head = target.read_text(encoding="utf-8")
                    if change == "none":
                        recovered = write("after")
                        self.assertEqual(recovered["status"], "unchanged")
                        self.assertTrue(recovered["baseline_synced"])
                        self.assertEqual(write("next")["status"], "updated")
                    else:
                        user_text = (head + "\nuser text" if change == "body"
                                     else head.replace("---\n", "---\naliases: [mine]\n", 1))
                        target.write_text(user_text, encoding="utf-8")
                        self.assertEqual(write("next")["status"], "conflict")
                        self.assertEqual(target.read_text(encoding="utf-8"), user_text)
                    self.assertEqual(integrations._matches(target.parent, tid), [target])

    def test_body_replace_failure_does_not_advance_state(self):
        original = integrations.os.replace
        target = Path(self.write()["path"])
        state = integrations._state_file()
        before = state.read_bytes(), target.read_bytes()
        def fail_body(src, dst):
            if Path(dst) == target:
                raise OSError("injected body write failure")
            return original(src, dst)
        with patch.object(integrations.os, "replace", side_effect=fail_body):
            with self.assertRaises(OSError):
                self.write(content="next")
        self.assertEqual((state.read_bytes(), target.read_bytes()), before)
        self.assertEqual(self.write(content="next")["status"], "updated")

    def test_truncated_raster_never_replaces_note_or_asset(self):
        from app.services import note_storage
        target = Path(self.write()["path"])
        state = integrations._state_file()
        before = target.read_bytes(), state.read_bytes()
        for ext, data in (("png", b"\x89PNG\r\n\x1a\n"), ("jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF")):
            original = Path(self.tmp.name, "input." + ext)
            original.write_bytes(data)
            with patch.object(note_storage, "asset", return_value=original):
                with self.assertRaises(IntegrationError):
                    self.write(content="![caption](bilinote-asset:0)", attachments=[
                        {"token": "bilinote-asset:0", "source": "images/" + original.name}])
            self.assertEqual((target.read_bytes(), state.read_bytes()), before)
            self.assertEqual(original.read_bytes(), data)
            self.assertFalse((target.parent / "BiliNote-assets").exists())

    def test_failed_commit_does_not_advance_state(self):
        target = Path(self.write()["path"])
        state = Path(self.tmp.name, "_meta", "obsidian_sync_state.json")
        before = state.read_bytes(), target.read_bytes()
        with patch.object(integrations, "_atomic_write", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.write(content="new")
        self.assertEqual(before, (state.read_bytes(), target.read_bytes()))

    def test_assets_precede_note_and_never_replace_hand_edits(self):
        args = dict(content="![](bilinote-asset:0)", attachments=[
            {"token": "bilinote-asset:0", "source": "opaque"}])
        with patch.object(integrations, "_controlled_asset", return_value=(b"asset", "png")):
            target = Path(self.write(**args)["path"])
            media = target.parent / "BiliNote-assets"
            old, = media.iterdir()
            old.write_bytes(b"my version")
            self.assertEqual(self.write(**args)["status"], "updated")
            fresh, = [p for p in media.iterdir() if p != old]
            self.assertIn(fresh.name, target.read_text(encoding="utf-8"))
            self.assertEqual(old.read_bytes(), b"my version")
            self.write(content="text only")
            self.assertEqual(fresh.read_bytes(), b"asset")
            self.assertEqual(old.read_bytes(), b"my version")

    def test_unbound_asset_reader_does_not_touch_existing_note_or_state(self):
        target = Path(self.write()["path"])
        state = Path(self.tmp.name, "_meta", "obsidian_sync_state.json")
        before = state.read_bytes(), target.read_bytes()
        with self.assertRaises(IntegrationError):
            self.write(content="![](bilinote-asset:0)", attachments=[
                {"token": "bilinote-asset:0", "source": "opaque"}])
        self.assertEqual(before, (state.read_bytes(), target.read_bytes()))

    def test_no_temp_files_left_behind(self):
        self.write()
        leftovers = [p.name for p in (self.vault / "BiliNote").iterdir() if p.name.startswith(".bilinote-")]
        self.assertEqual(leftovers, [])

    def test_sync_state_os_lock_protects_long_held_lock_and_recovers_after_exit(self):
        import subprocess
        import sys
        import time

        meta = Path(self.tmp.name, "_meta")
        meta.mkdir(parents=True, exist_ok=True)
        lock = meta / "obsidian_sync_state.lock"

        # 场景 A：持锁期间即使 .lock mtime 远超旧 120s，并发写入仍必须拒绝且不损坏基线
        with integrations._sync_state():
            one_hour_ago = time.time() - 3600
            os.utime(lock, (one_hour_ago, one_hour_ago))
            with self.assertRaisesRegex(IntegrationError, "同步状态忙"):
                self.write()
            self.assertTrue(lock.exists())
        self.assertEqual(self.write()["status"], "created")

        # 场景 B：跨进程排他与子进程退出后内核自动释放（无需删除 .lock）
        backend_dir = str(Path(__file__).resolve().parents[1])
        env = dict(os.environ, PYTHONPATH=backend_dir)
        holder_code = (
            "import os, sys, msvcrt\n" if os.name == "nt" else "import os, sys, fcntl\n"
        ) + (
            "from pathlib import Path\n"
            "lock = Path(sys.argv[1])\n"
            "fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)\n"
            "if os.name == 'nt':\n"
            "    if os.fstat(fd).st_size == 0:\n"
            "        os.write(fd, b'\\0')\n"
            "    os.lseek(fd, 0, os.SEEK_SET)\n"
            "    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)\n"
            "else:\n"
            "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "print('LOCKED', flush=True)\n"
            "sys.stdin.readline()\n"
            "os._exit(0)\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", holder_code, str(lock)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            first_line = proc.stdout.readline().strip()
            if first_line != "LOCKED":
                err = proc.stderr.read()
                self.fail(f"lock holder failed: stdout={first_line!r} stderr={err!r}")
            with self.assertRaisesRegex(IntegrationError, "同步状态忙"):
                self.write(content=OBSIDIAN_NOTE.replace("正文", "并发冲突"))
            proc.stdin.write("exit\n")
            proc.stdin.flush()
            self.assertEqual(proc.wait(timeout=5), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
        # 模拟进程强杀未删锁文件，内核释锁后下一次写入立刻成功
        self.assertTrue(lock.exists())
        res2 = self.write(content=OBSIDIAN_NOTE.replace("正文", "进程退出后恢复"))
        self.assertEqual(res2["status"], "updated")

    def test_controlled_asset_enforces_streaming_size_limit(self):
        from app.services import note_storage

        target = Path(self.write()["path"])
        state = Path(self.tmp.name, "_meta", "obsidian_sync_state.json")
        before = state.read_bytes(), target.read_bytes()
        img_file = Path(self.tmp.name) / "oversized.png"
        img_file.write_bytes(b"x" * 64)
        with patch.object(note_storage, "asset", return_value=img_file), \
             patch.object(integrations, "_MAX_TOTAL_ASSET_BYTES", 16):
            with self.assertRaisesRegex(IntegrationError, "附件总大小过大"):
                self.write(
                    content="![图](bilinote-asset:0)",
                    attachments=[{"token": "bilinote-asset:0", "source": "images/oversized.png"}],
                )
        self.assertEqual(before, (state.read_bytes(), target.read_bytes()))

    def test_media_ignores_literal_asset_token_in_prose_and_code_blocks(self):
        prose_and_code = (
            "教程正文提到 bilinote-asset:0 字样。\n\n"
            "行内示例：`![示例](bilinote-asset:0)`\n\n"
            "```markdown\n![代码块图](bilinote-asset:0)\n```\n"
        )
        res = self.write(content=prose_and_code)
        self.assertEqual(res["status"], "created")
        saved = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("教程正文提到 bilinote-asset:0 字样。", saved)
        self.assertIn("`![示例](bilinote-asset:0)`", saved)
        self.assertIn("```markdown\n![代码块图](bilinote-asset:0)\n```", saved)

        mixed = prose_and_code + "\n![真实图](bilinote-asset:0)\n"
        with patch.object(integrations, "_controlled_asset", return_value=(b"asset-bytes", "png")):
            res2 = self.write(
                content=mixed,
                attachments=[{"token": "bilinote-asset:0", "source": "images/real.png"}],
            )
        self.assertEqual(res2["status"], "updated")
        saved2 = Path(res2["path"]).read_text(encoding="utf-8")
        self.assertIn("教程正文提到 bilinote-asset:0 字样。", saved2)
        self.assertIn("`![示例](bilinote-asset:0)`", saved2)
        self.assertIn("```markdown\n![代码块图](bilinote-asset:0)\n```", saved2)
        self.assertIn("![真实图](BiliNote-assets/", saved2)

    def test_media_ignores_indented_and_multiline_code_spans_but_not_next_paragraph(self):
        doc = (
            "普通引导段落。\n\n"
            "    ![四空格缩进](bilinote-asset:0)\n\n"
            "\t![Tab缩进](bilinote-asset:0)\n\n"
            "跨行代码 `示例开始\n![跨行代码](bilinote-asset:0)\n示例结束` 结束。\n\n"
            "这里有一个未闭合反引号 `unfinished\n\n"
            "![真实图](bilinote-asset:0)\n"
        )
        with patch.object(integrations, "_controlled_asset", return_value=(b"asset-bytes", "png")):
            res = self.write(
                content=doc,
                attachments=[{"token": "bilinote-asset:0", "source": "images/real.png"}],
            )
        self.assertEqual(res["status"], "created")
        saved = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("    ![四空格缩进](bilinote-asset:0)", saved)
        self.assertIn("\t![Tab缩进](bilinote-asset:0)", saved)
        self.assertIn("`示例开始\n![跨行代码](bilinote-asset:0)\n示例结束`", saved)
        self.assertIn("![真实图](BiliNote-assets/", saved)

        only_examples = (
            "    ![四空格缩进](bilinote-asset:0)\n\n"
            "\t![Tab缩进](bilinote-asset:0)\n\n"
            "`示例开始\n![跨行代码](bilinote-asset:0)\n示例结束`\n"
        )
        res_examples = self.write(content=only_examples, filename="仅示例", task_id="task-only-examples")
        self.assertEqual(res_examples["status"], "created")
        saved_ex = Path(res_examples["path"]).read_text(encoding="utf-8")
        self.assertIn("    ![四空格缩进](bilinote-asset:0)", saved_ex)
        self.assertIn("\t![Tab缩进](bilinote-asset:0)", saved_ex)
        self.assertIn("`示例开始\n![跨行代码](bilinote-asset:0)\n示例结束`", saved_ex)


class AnkiConnectTests(unittest.TestCase):
    CARDS = [
        {"front": "Q1", "back": "A1", "tags": ["BiliNote::测试", "BiliNote::Quiz"]},
        {"front": "Q2", "back": "A2", "tags": ["has space"]},
        {"front": " ", "back": "ignored"},
    ]

    def test_status_bypasses_proxy_and_lists_decks(self):
        fake = FakeAnki(decks=["Zeta", "Alpha"])
        result = integrations.anki_status(fake)
        self.assertEqual(result, {"version": 6, "decks": ["Alpha", "Zeta"]})
        self.assertFalse(fake.trust_env)

    def test_push_creates_deck_and_adds_cards(self):
        fake = FakeAnki()
        result = integrations.push_anki_cards(cards=self.CARDS, deck="我的牌组", session=fake)
        self.assertEqual(result, {"deck": "我的牌组", "note_type": "Basic", "added": 2, "duplicates": 0, "failed": 0})
        self.assertIn(("createDeck", {"deck": "我的牌组"}), fake.calls)
        first = fake.added[0]
        self.assertEqual(first["fields"], {"Front": "Q1", "Back": "A1"})
        self.assertEqual(first["deckName"], "我的牌组")
        self.assertEqual(first["options"], {"allowDuplicate": False, "duplicateScope": "deck"})
        self.assertEqual(fake.added[1]["tags"], ["has_space"])

    def test_default_deck_and_duplicates_and_failures(self):
        fake = FakeAnki(duplicates={"Q1"}, fail_add={"Q2"})
        result = integrations.push_anki_cards(cards=self.CARDS + [{"front": "Q3", "back": "A3"}], session=fake)
        self.assertEqual(result["deck"], "BiliNote")
        self.assertEqual((result["added"], result["duplicates"], result["failed"]), (1, 1, 1))

    def test_picks_localized_basic_note_type(self):
        fake = FakeAnki(models={"填空题": ["文字"], "问答题": ["正面", "背面"]})
        result = integrations.push_anki_cards(cards=self.CARDS[:1], session=fake)
        self.assertEqual(result["note_type"], "问答题")
        self.assertEqual(fake.added[0]["fields"], {"正面": "Q1", "背面": "A1"})

    def test_falls_back_to_any_two_field_note_type(self):
        fake = FakeAnki(models={"Cloze": ["Text"], "My Type": ["Q", "A", "Extra"]})
        result = integrations.push_anki_cards(cards=self.CARDS[:1], session=fake)
        self.assertEqual(result["note_type"], "My Type")
        self.assertEqual(fake.added[0]["fields"], {"Q": "Q1", "A": "A1"})

    def test_requested_note_type_errors(self):
        with self.assertRaisesRegex(IntegrationError, "没有名为"):
            integrations.push_anki_cards(cards=self.CARDS[:1], note_type="不存在", session=FakeAnki())
        with self.assertRaisesRegex(IntegrationError, "少于两个字段"):
            integrations.push_anki_cards(
                cards=self.CARDS[:1], note_type="Cloze", session=FakeAnki(models={"Cloze": ["Text"], "Basic": ["F", "B"]}),
            )

    def test_rejects_empty_and_oversized_batches(self):
        with self.assertRaises(IntegrationError):
            integrations.push_anki_cards(cards=[{"front": "", "back": ""}], session=FakeAnki())
        many = [{"front": f"Q{i}", "back": "A"} for i in range(integrations.MAX_ANKI_CARDS + 1)]
        with self.assertRaises(IntegrationError):
            integrations.push_anki_cards(cards=many, session=FakeAnki())

    def test_connection_and_protocol_errors_are_friendly(self):
        class Down(FakeAnki):
            def post(self, *args, **kwargs):
                raise requests.ConnectionError("refused")

        with self.assertRaisesRegex(IntegrationError, "连不上 Anki"):
            integrations.anki_status(Down())

        class Rejects(FakeAnki):
            def post(self, url, json=None, timeout=None):
                return FakeResponse({"result": None, "error": "deck name invalid"})

        with self.assertRaisesRegex(IntegrationError, "deck name invalid"):
            integrations.anki_status(Rejects())

        class Garbage(FakeAnki):
            def post(self, url, json=None, timeout=None):
                return FakeResponse(ValueError("not json"))

        with self.assertRaises(IntegrationError):
            integrations.anki_status(Garbage())

    def test_url_from_environment(self):
        with patch.dict(os.environ, {"ANKICONNECT_URL": "http://127.0.0.1:9999"}):
            self.assertEqual(integrations.ankiconnect_url(), "http://127.0.0.1:9999")
        with patch.dict(os.environ, {"ANKICONNECT_URL": "http://localhost:8765"}):
            self.assertEqual(integrations.ankiconnect_url(), "http://localhost:8765")
        with patch.dict(os.environ, {"ANKICONNECT_URL": ""}):
            self.assertEqual(integrations.ankiconnect_url(), "http://127.0.0.1:8765")
        with patch.dict(os.environ, {"ANKICONNECT_URL": "http://example.com:8765"}):
            with self.assertRaises(IntegrationError):
                integrations.ankiconnect_url()
        with patch.dict(os.environ, {"ANKICONNECT_URL": "file:///etc/passwd"}):
            with self.assertRaises(IntegrationError):
                integrations.ankiconnect_url()


class IntegrationRouterTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(integrations_router.router, prefix="/api")
        self.client = TestClient(app)
        self.tmp = tempfile.TemporaryDirectory()
        env = patch.dict(os.environ, {"NOTE_OUTPUT_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_obsidian_write_success_and_error(self):
        response = self.client.post("/api/integrations/obsidian/write", json={
            "vault_path": self.tmp.name, "filename": "笔记", "content": OBSIDIAN_NOTE, "task_id": "abc",
        })
        body = response.json()
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["data"]["relative_path"], "BiliNote/笔记.md")
        self.assertFalse(body["data"]["looks_like_vault"])

        body = self.client.post("/api/integrations/obsidian/write", json={
            "vault_path": "nope", "filename": "笔记", "content": OBSIDIAN_NOTE, "task_id": "abc",
        }).json()
        self.assertEqual(body["code"], 400)
        self.assertIn("完整路径", body["msg"])

    def test_obsidian_partial_success_warning(self):
        result = {"status": "created", "baseline_synced": False, "warning": "待恢复"}
        with patch("app.services.integrations.write_obsidian_note", return_value=result):
            body = self.client.post("/api/integrations/obsidian/write", json={
                "vault_path": self.tmp.name, "filename": "test", "content": "text", "task_id": "abc",
            }).json()
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["msg"], result["warning"])
        self.assertIs(body["data"]["baseline_synced"], False)

    def test_anki_endpoints(self):
        fake = FakeAnki()
        with patch("app.services.integrations.requests.Session", return_value=fake):
            status = self.client.get("/api/integrations/anki/status").json()
            pushed = self.client.post("/api/integrations/anki/push", json={
                "cards": [{"front": "Q", "back": "A", "tags": ["t"]}], "deck": "D",
            }).json()
        self.assertEqual(status["code"], 0)
        self.assertEqual(status["data"]["version"], 6)
        self.assertEqual(pushed["code"], 0)
        self.assertEqual(pushed["data"]["added"], 1)
        self.assertEqual(pushed["msg"], "已推送 1 张闪卡")

    def test_anki_offline_status(self):
        class Down(FakeAnki):
            def post(self, *args, **kwargs):
                raise requests.ConnectionError("refused")

        with patch("app.services.integrations.requests.Session", return_value=Down()):
            body = self.client.get("/api/integrations/anki/status").json()
        self.assertEqual(body["code"], 503)
        self.assertIn("AnkiConnect", body["msg"])


if __name__ == "__main__":
    unittest.main()
