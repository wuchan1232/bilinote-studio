import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.studio_auth import StudioAuthMiddleware, StudioCORSMiddleware
from app.services import extension_pairing as pairing


class PairingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "pairing.json"
        env = patch.dict(os.environ, EXTENSION_PAIRING_FILE=str(self.path),
                         STUDIO_IPC_TOKEN="main", BILINOTE_CORS_MODE="dev")
        env.start()
        self.addCleanup(env.stop)
        self.id = "a" * 32
        self.origin = "chrome-extension://" + self.id
        self.url = "/api/extension/status"
        app = FastAPI()

        @app.api_route("/{path:path}", methods=["GET", "POST", "PUT"])
        def ok(path: str):
            return {"ok": True}

        app.add_middleware(StudioAuthMiddleware)
        app.add_middleware(StudioCORSMiddleware)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def pair(self):
        cfg = pairing.update_pairing_config(True, [self.origin.upper()])
        self.assertEqual(cfg["allowed_extension_ids"], [self.id])
        return {"Origin": self.origin, "X-Extension-Token": cfg["token"]}

    def test_validation_and_rotation(self):
        self.assertFalse(pairing.read_pairing_config()["enabled"])
        self.assertFalse(pairing.is_allowed_extension_origin(self.origin))
        for ids in [["q" * 32], [self.id] * 6, [self.origin + "/"], self.id]:
            with self.assertRaises(ValueError):
                pairing.update_pairing_config(True, ids)
        headers = self.pair()
        token = headers["X-Extension-Token"]
        self.assertRegex(token, "^bne_[0-9a-f]{48}$")
        self.assertTrue(pairing.verify_extension_token(token, self.origin))
        for origin in [self.origin + "/", self.origin.upper(), "chrome-extension://" + "b" * 32]:
            self.assertFalse(pairing.verify_extension_token(token, origin))
        pairing.rotate_pairing_token()
        self.assertEqual(self.client.get(self.url, headers=headers).status_code, 403)
        self.path.write_text("{", encoding="utf-8")
        self.assertFalse(pairing.is_allowed_extension_origin(self.origin))

    def test_routes(self):
        headers = self.pair()
        for url in [self.url, "/api/sys_health", "/api/jobs", "/api/notes/lookup-by-url"]:
            self.assertEqual(self.client.get(url, headers=headers).status_code, 200)
            self.assertEqual(self.client.post(url, headers=headers).status_code, 403)
        for url in ["/api/generate_note", "/api/ingestion/resolve-collection"]:
            self.assertEqual(self.client.post(url, headers=headers).status_code, 200)
            self.assertEqual(self.client.get(url, headers=headers).status_code, 403)
        for url in ["/api/jobs/", "/api/jobs/events", "/api/extension/pairing", "/api/config"]:
            resp = self.client.get(url, headers=headers)
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(resp.headers["access-control-allow-origin"], self.origin)
            self.assertEqual(resp.json()["msg"], "扩展令牌无权访问该接口")
        self.assertEqual(self.client.get("/api/config", headers={
            "X-Studio-Token": "main", "X-Extension-Token": "bad"}).status_code, 200)

    def test_without_ipc(self):
        os.environ["STUDIO_IPC_TOKEN"] = ""
        h = self.pair()
        self.assertEqual(self.client.get("/api/config").status_code, 200)
        self.assertEqual(self.client.get("/api/extension/pairing").status_code, 403)
        for headers in [{"Origin": self.origin}, {"X-Extension-Token": h["X-Extension-Token"]},
                        {**h, "Origin": "chrome-extension://" + "b"*32},
                        {**h, "X-Extension-Token": "bad"}, {**h, "X-Extension-Token": ""}]:
            self.assertEqual(self.client.get("/api/sys_health", headers=headers).status_code, 403)

    def test_dynamic_cors(self):
        h = {"Origin": self.origin, "Access-Control-Request-Method": "GET",
             "Access-Control-Request-Headers": "X-Extension-Token, Content-Type",
             "Access-Control-Request-Private-Network": "true"}
        self.assertEqual(self.client.options(self.url, headers=h).status_code, 400)
        self.pair()
        resp = self.client.options(self.url, headers=h)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("X-Extension-Token", resp.headers["access-control-allow-headers"])
        self.assertEqual(resp.headers["access-control-allow-credentials"], "true")
        self.assertEqual(resp.headers["access-control-allow-private-network"], "true")
        self.assertIn("Origin", resp.headers["vary"])
        self.assertEqual(self.client.options("/api/config", headers=h).status_code, 400)
        pairing.update_pairing_config(False)
        resp = self.client.options(self.url, headers=h)
        self.assertEqual(resp.status_code, 400)
        self.assertNotIn("access-control-allow-origin", resp.headers)

    def test_official_native_pairing_refuses_evicting_full_whitelist(self):
        five_ids = [ch * 32 for ch in ("a", "b", "c", "d", "e")]
        pairing.update_pairing_config(True, five_ids)
        with self.assertRaises(ValueError):
            pairing.assert_official_native_pairing_slot()
        with self.assertRaises(ValueError):
            pairing.enable_official_native_pairing()
        # Existing 5 whitelisted IDs remain untouched
        self.assertEqual(pairing.read_pairing_config()["allowed_extension_ids"], five_ids)
