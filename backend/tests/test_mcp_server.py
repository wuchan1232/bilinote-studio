"""Exercise MCP over real text streams, isolating data providers and network I/O."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import mcp_server, services
from app.routers import mcp_settings
from app.services import mcp_config


class McpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "mcp.json"
        env = patch.dict(os.environ, MCP_CONFIG_FILE=str(self.path), STUDIO_IPC_TOKEN="private-sample-value")
        env.start()
        self.addCleanup(env.stop)

    def rpc(self, *msgs, handler=None):
        incoming = "\n".join(json.dumps(dict(jsonrpc="2.0", **m)) for m in msgs)
        out = io.StringIO()
        mcp_server.serve_stdio(io.StringIO(incoming), out, enqueue_handler=handler)
        text = out.getvalue()
        for value in ("private-sample-value", "sk-abcdeTEST", "/home/private", "sample-cookie", "Z:", "bne_fakekey"):
            self.assertNotIn(value, text)
        return [json.loads(row) for row in text.splitlines()]

    def call(self, name, handler=None, **kwargs):
        msg = dict(id=1, method="tools/call", params={"name": name, "arguments": kwargs})
        return self.rpc(msg, handler=handler)[0]["result"]

    def ok(self, name, **kwargs):
        result = self.call(name, **kwargs)
        self.assertFalse(result["isError"], result)
        return json.loads(result["content"][0]["text"])

    def test_wire(self):
        rows = self.rpc(dict(id=0, method="initialize"), dict(method="notifications/initialized"),
                        dict(method="tools/call", params={"name": "enqueue_video_note"}),
                        dict(id="tools", method="tools/list"), dict(id=7, method="ping"))
        self.assertEqual([r["id"] for r in rows], [0, "tools", 7])
        self.assertEqual(rows[0]["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(rows[2]["result"], {})
        tools = rows[1]["result"]["tools"]
        self.assertEqual(len(tools), 5)
        self.assertEqual({t["name"] for t in tools}, {
            "search_video_notes", "get_note_outline", "read_note_section",
            "list_due_reviews", "enqueue_video_note"})
        self.assertTrue(all(t["inputSchema"]["additionalProperties"] is False for t in tools))

    def test_read_only_tools(self):
        def search(*a, **kw):
            print("ordinary output, not an RPC frame")
            return {"results": [{"task_id": "n1", "section_id": "s1", "title": "演示",
                                 "text": "理解 token 与 secret 前先检查 sk-abcdeTEST", "file_path": "/home/private",
                                 "time_ranges": [{"start": 1, "end": 4, "label": "00:01", "cookie": "sample-cookie"}]}]}
        search_func = Mock(side_effect=search)
        sec = {"id": "s1", "title": "节标题", "core_takeaways": [{"spans": [{"text": "要点"}]}],
               "blocks": [{"spans": [{"text": "正文理解 token 概念"}]}, {"type": "table", "rows": [["甲", "乙"]]}],
               "annotations": [{"kind": "pit", "short_hint": "勿忘", "full_detail": "提示 Z:\\local\\test 与 /home/private 注意"}],
               "quiz": {"short_prompt": "测试"}}
        note = {"id": "n1", "audioMeta": {"title": "演示", "file_path": "/home/private"},
                "formData": {"video_url": "https://www.youtube.com/watch?v=abcdefghijk&cookie=sample-cookie"},
                "markdown": [{"structured": {"sections": [sec]}}]}
        storage = SimpleNamespace(valid_id=Mock(), get_task=Mock(return_value=note))
        deck = Mock(return_value={"cards": [{"card_key": "card:n1:q", "front": "secret 概念 private-sample-value",
                                            "back": "bne_fakekey", "source_kind": "qa",
                                            "fsrs": {"fsrs_state": "review", "interval_days": 5}}]})
        with patch.object(services, "library_search", SimpleNamespace(search_library=search_func), create=True), \
             patch.object(services, "note_storage", storage, create=True), \
             patch.object(services, "learning_state", SimpleNamespace(query_flashcard_deck=deck), create=True):
            hit = self.ok("search_video_notes", query="节", folder="f1")[0]
            self.assertEqual(hit["note_id"], "n1")
            self.assertEqual(hit["note_title"], "演示")
            self.assertIn("理解 token 与 secret", hit["snippet"])
            self.assertIn("[已脱敏]", hit["snippet"])
            search_func.assert_called_once_with("节", filters={"folder_id": "f1"}, limit=8)
            self.assertTrue(self.call("search_video_notes", query="节", limit=True)["isError"])
            outline = self.ok("get_note_outline", task_id="n1")
            self.assertEqual(outline["sections"][0]["takeaways"], ["要点"])
            self.assertEqual(outline["source_url"], "https://www.youtube.com/watch?v=abcdefghijk")
            info = self.ok("read_note_section", task_id="n1", section_id="s1")
            self.assertEqual(info["text"], "正文理解 token 概念")
            self.assertEqual(info["tables"], [["甲 乙"]])
            self.assertEqual(info["annotations"][0]["short_hint"], "勿忘")
            self.assertIn("[已脱敏]", info["annotations"][0]["full_detail"])
            self.assertNotIn("annotations", self.ok("read_note_section", task_id="n1", section_id="s1",
                                                     include_annotations=False))
            self.assertTrue(self.call("read_note_section", task_id="n1", section_id="no")["isError"])
            due_item = self.ok("list_due_reviews", source="qa")[0]
            self.assertEqual(due_item["interval_days"], 5)
            self.assertIn("secret 概念", due_item["front"])
            self.assertIn("[已脱敏]", due_item["front"])
            deck.assert_called_once_with(status="due", source="qa", limit=15)
            storage.get_task.side_effect = ValueError("/home/private")
            self.assertTrue(self.call("get_note_outline", task_id="n1")["isError"])

    def test_enqueue_opt_in_policy(self):
        handler = Mock(return_value={"queued": True, "task_id": "t-ok-1", "status": "PENDING"})
        args = {"url": "https://www.youtube.com/watch?v=abcdefghijk"}
        for raw in (None, '{"allow_enqueue":"yes"}'):
            if raw is not None:
                self.path.write_text(raw, encoding="utf-8")
            self.assertFalse(mcp_config.read_mcp_config()["allow_enqueue"])
            denied = self.call("enqueue_video_note", handler, **args)
            self.assertTrue(denied["isError"])
            self.assertIn("默认禁止", denied["content"][0]["text"])
        handler.assert_not_called()

        mcp_config.update_mcp_config(allow_enqueue=True)
        self.assertTrue(mcp_config.read_mcp_config()["allow_enqueue"])
        bad_url = self.call("enqueue_video_note", handler, url="https://evil.example.com/v")
        self.assertTrue(bad_url["isError"])
        handler.assert_not_called()

        ok = self.call("enqueue_video_note", handler, **args, title_hint="demo")
        self.assertFalse(ok["isError"], ok)
        self.assertEqual(json.loads(ok["content"][0]["text"])["task_id"], "t-ok-1")
        handler.assert_called_once_with("https://www.youtube.com/watch?v=abcdefghijk", "demo")

        with patch("app.services.purpose_preferences.get_purpose_preferences", return_value={"generation": None}):
            missing_model = self.call("enqueue_video_note", **args)
            self.assertTrue(missing_model["isError"])
            self.assertIn("默认生成模型", missing_model["content"][0]["text"])

        class _FakeResp:
            status = 200

            def read(self):
                return json.dumps({"code": 0, "data": {"task_id": "real-task-9"}}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake_opener = SimpleNamespace(open=Mock(return_value=_FakeResp()))
        with patch("app.services.purpose_preferences.get_purpose_preferences",
                   return_value={"generation": {"provider_id": "openai", "model_name": "gpt-4o-mini"}}), \
             patch("urllib.request.build_opener", return_value=fake_opener):
            queued = self.call("enqueue_video_note", **args)
            self.assertFalse(queued["isError"], queued)
            self.assertEqual(json.loads(queued["content"][0]["text"])["task_id"], "real-task-9")
            req_sent = fake_opener.open.call_args.args[0]
            self.assertEqual(req_sent.get_header("X-studio-token"), "private-sample-value")
            sent_body = json.loads(req_sent.data.decode("utf-8"))
            self.assertEqual(sent_body["provider_id"], "openai")
            self.assertEqual(sent_body["model_name"], "gpt-4o-mini")

    def test_desktop_only(self):
        app = FastAPI()
        app.include_router(mcp_settings.router, prefix="/api")
        client = TestClient(app)
        path = "/api/mcp/config"
        auth = {"X-Studio-Token": "private-sample-value"}
        with patch("app.core.runtime.get_runtime", return_value=SimpleNamespace(base_dir=self.path.parent)):
            for headers in ({}, {"X-Studio-Token": "wrong"}):
                self.assertEqual(client.get(path, headers=headers).status_code, 403)
                self.assertEqual(client.put(path, headers=headers, json={"allow_enqueue": True}).status_code, 403)
            self.assertEqual(client.put(path, headers=auth, json={"allow_enqueue": 1}).status_code, 422)
            res = client.get(path, headers=auth)
            self.assertEqual(res.headers["cache-control"], "no-store")
            self.assertNotIn("private-sample-value", res.text)
            data = res.json()["data"]
            self.assertFalse(data["allow_enqueue"])
            self.assertIn("enqueue_video_note", [t["name"] for t in data["tools"]])
            enabled = client.put(path, headers=auth, json={"allow_enqueue": True})
            self.assertEqual(enabled.status_code, 200)
            self.assertEqual(enabled.headers["cache-control"], "no-store")
            self.assertTrue(enabled.json()["data"]["allow_enqueue"])
            self.assertTrue(json.loads(self.path.read_text(encoding="utf-8"))["allow_enqueue"])
            disabled = client.put(path, headers=auth, json={"allow_enqueue": False})
            self.assertEqual(disabled.status_code, 200)
            self.assertFalse(json.loads(self.path.read_text(encoding="utf-8"))["allow_enqueue"])
            client_cfg = json.loads(data["client_config_json"])["mcpServers"]["bilinote-studio"]
            self.assertEqual(set(client_cfg["env"]), {"BILINOTE_DATA_ROOT"})
            with patch.dict(os.environ, STUDIO_IPC_TOKEN=""):
                self.assertEqual(client.get(path, headers=auth).status_code, 403)
