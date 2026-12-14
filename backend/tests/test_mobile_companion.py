"""Use isolated config, fake domain data and a loopback-only ephemeral listener."""
import os
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.request

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import services
from app.core.studio_auth import StudioAuthMiddleware, is_companion_allowed_route
from app.routers import mobile_companion as controls
from app.services import mobile_companion as cfg, mobile_companion_server as server


class CompanionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config.json"
        env = patch.dict(os.environ, MOBILE_COMPANION_FILE=str(self.config),
                         BILINOTE_MOBILE_DIST_DIR=tmp.name, STUDIO_IPC_TOKEN="fixture-desktop")
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(server.stop_companion_server)
        self.client = TestClient(server.create_companion_app())
        self.addCleanup(self.client.close)
        api = FastAPI()
        api.include_router(controls.router, prefix="/api")
        api.add_middleware(StudioAuthMiddleware)
        self.desktop = TestClient(api)
        self.addCleanup(self.desktop.close)
        self.owner = {"X-Studio-Token": "fixture-desktop"}

    def enable(self):
        settings = cfg.update_companion_config(enabled=True, bind_host="127.0.0.1")
        return {"X-Companion-Token": settings["token"]}

    def test_desktop_only_defaults_and_validation(self):
        self.assertFalse(cfg.read_companion_config()["enabled"])
        for path in ("/api/companion/config", "/api/mcp/config"):
            self.assertEqual(self.desktop.get(path).status_code, 403)
            with patch.dict(os.environ, STUDIO_IPC_TOKEN=""):
                self.assertEqual(self.desktop.get(path).status_code, 403)
        with patch.object(cfg, "list_local_interfaces", return_value=[]):
            data = self.desktop.get("/api/companion/config", headers=self.owner)
        self.assertEqual(data.headers["cache-control"], "no-store")
        self.assertFalse(data.json()["data"]["enabled"])
        for port in (True, 80, 8483, 65536, "38490"):
            with self.assertRaises(ValueError):
                cfg.update_companion_config(port=port)
        with self.assertRaises(ValueError):
            cfg.update_companion_config(bind_host="not-an-ip")
        self.config.write_text("{}", encoding="utf-8")
        self.assertFalse(cfg.read_companion_config()["enabled"])

    def test_strict_routes_hot_rotation_no_sensitive_endpoints(self):
        old = self.enable()
        ping = "/api/companion/ping"
        for client in (self.desktop, self.client):
            self.assertEqual(client.get(ping, headers=old).status_code, 200)
            self.assertEqual(client.get(ping).status_code, 403)
            self.assertEqual(client.get(ping, params={"companion_token": old["X-Companion-Token"]}).status_code, 403)
            for method, path in (("GET", "/api/config"), ("GET", "/api/provider"),
                                 ("POST", "/api/generate_note"), ("DELETE", "/api/notes/n1"),
                                 ("PUT", "/api/notes/n1/content"), ("GET", "/api/mcp/config"),
                                 ("GET", "/api/extension/pairing"), ("GET", "/api/notes/lookup-by-url")):
                self.assertFalse(is_companion_allowed_route(method, path))
                self.assertEqual(client.request(method, path, headers=old).status_code, 403)
        token = cfg.rotate_companion_token()["token"]
        self.assertNotEqual(token, old["X-Companion-Token"])
        self.assertEqual(self.client.get(ping, headers=old).status_code, 403)
        self.assertEqual(self.client.get(ping, headers={"X-Companion-Token": token}).status_code, 200)
        cfg.update_companion_config(enabled=False)
        self.assertFalse(cfg.verify_companion_token(token))

    def test_minimal_data_and_asset_policy(self):
        auth = self.enable()
        self.assertEqual(server._public("https://example.org/intro"), "https://example.org/intro")
        self.assertEqual(server._public("C:/Users/example"), "")
        task = {
            "id": "n1",
            "audioMeta": {"title": "hello", "file_path": "/private/example"},
            "api_key": "fixture-secret",
            "markdown": [{
                "content": "fixture-desktop",
                "structured": {
                    "schema_version": 1,
                    "resource_base": "/api/notes/n1/assets/",
                    "sections": [{
                        "id": "sec-1",
                        "title": "步骤与表",
                        "blocks": [
                            {"type": "table", "columns": ["指标", "数值"], "rows": [["延迟", "12ms"]]},
                            {"type": "flow", "steps": ["输入", "推理"]},
                            {"type": "code", "language": "python", "code": "print('kv')"},
                            {"type": "screenshot", "image_url": "screenshots/pic.png", "caption": "架构图"},
                        ],
                    }],
                },
            }],
        }
        root = self.root / "n1"
        root.mkdir()
        image = root / "pic.png"
        image.write_bytes(b"sample")
        notes = SimpleNamespace(ROOT=self.root, list_tasks=lambda: [task], get_task=lambda key: task,
                                asset=lambda key, name: image, _note_dir=lambda key: root)
        learning = SimpleNamespace(query_flashcard_deck=lambda **kw: {"cards": []},
                                   rate_flashcard=lambda **kw: {"mastered": False},
                                   record_quiz_practice=lambda **kw: {"correct": True},
                                   set_pit_mastered=lambda **kw: {"mastered": True})
        search = SimpleNamespace(search_notes=lambda text: [{"snippet": "found"}])
        with patch.multiple(services, create=True, note_storage=notes,
                            library_search=search, learning_state=learning):
            for path in ("/api/notes", "/api/notes/n1", "/api/library/search?q=test",
                         "/api/learning/flashcards/deck"):
                res = self.client.get(path, headers=auth)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.headers["cache-control"], "no-store")
                for value in ("fixture-secret", "/private/example", "fixture-desktop"):
                    self.assertNotIn(value, res.text)
            note_payload = self.client.get("/api/notes/n1", headers=auth).json()["data"]
            structured = note_payload["markdown"][0]["structured"]
            self.assertEqual(structured["resource_base"], "/api/notes/n1/assets/")
            blocks = structured["sections"][0]["blocks"]
            self.assertEqual(blocks[0]["columns"], ["指标", "数值"])
            self.assertEqual(blocks[1]["steps"], ["输入", "推理"])
            self.assertEqual(blocks[2]["code"], "print('kv')")
            self.assertEqual(blocks[3]["caption"], "架构图")
            for path, body in (("flashcards/rate", {"task_id": "n1", "source_kind": "qa", "rating": 3, "card_id": "c"}),
                               ("review-bank/practice", {"task_id": "n1", "section_id": "s"}),
                               ("review-bank/pit-status", {"task_id": "n1", "section_id": "s", "annotation_id": "p"})):
                self.assertEqual(self.client.post("/api/learning/" + path, json=body, headers=auth).status_code, 200)
            media = "/api/notes/n1/assets/pic.png"
            params = {"companion_token": auth["X-Companion-Token"]}
            self.assertEqual(self.client.get(media, params=params).content, b"sample")
            self.assertEqual(self.client.head(media, headers=auth).status_code, 200)
            self.assertEqual(self.client.get(media).status_code, 403)
            self.assertEqual(self.client.get(media + ".json", headers=auth).status_code, 404)
        self.assertEqual(self.client.get("/assets/bundle.js.map").status_code, 404)

    def test_loopback_lifecycle_and_port_collision(self):
        (self.root / "mobile.html").write_bytes(b"mobile")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            port = sock.getsockname()[1]
            cfg.update_companion_config(enabled=True, bind_host="127.0.0.1", port=port)
            self.assertTrue(server.sync_companion_server()["error"])
        self.assertTrue(server.sync_companion_server()["running"])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/mobile.html", timeout=3) as response:
            self.assertEqual(response.read(), b"mobile")
        server.stop_companion_server()
        self.assertFalse(server.get_companion_server_status()["running"])
        with socket.socket() as sock:
            if os.name != "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
