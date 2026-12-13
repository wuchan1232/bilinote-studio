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

    def test_no_temp_files_left_behind(self):
        self.write()
        leftovers = [p.name for p in (self.vault / "BiliNote").iterdir() if p.name.startswith(".bilinote-")]
        self.assertEqual(leftovers, [])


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
