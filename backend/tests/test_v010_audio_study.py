"""No network, live credentials, audio services or subprocesses required."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import wave

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import audio_study as routes
from app.services import audio_study as audio, mobile_companion_server as companion
from app.services import learning_state, note_storage


def fake_wave(text, path, cfg):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        f.writeframes(b"\x08\x00" * 8000)
    return path


class AudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for obj in (patch.object(note_storage, "ROOT", self.root / "notes"),
                    patch.dict(os.environ, STUDIO_IPC_TOKEN="desktop-fixture",
                               MOBILE_COMPANION_FILE=str(self.root / "pair.json")),
                    patch.object(note_storage, "get_task", return_value={
                        "audioMeta": {"title": "测试"}, "markdown": [{"content": "# 第一章\n结论。"}]})):
            obj.start()
            self.addCleanup(obj.stop)
        app = FastAPI()
        app.include_router(routes.router, prefix="/api")
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.client.headers["X-Studio-Token"] = "desktop-fixture"
        self.base = "/api/audio-study"

    def test_config(self):
        url = self.base + "/config"
        for response in [self.client.get(url), self.client.put(url, json={"speed": 1.2})]:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertNotIn("api_key", response.text)
        self.assertEqual(audio.read_audio_study_config()["speed"], 1.2)
        for body in ({"speed": True}, {"speed": 3}, {"api_key": "private"}, {"provider_mode": "bad"}):
            res = self.client.put(url, json=body)
            self.assertEqual(res.status_code, 400)
            self.assertNotIn("private", res.text)
        with patch.dict(os.environ, STUDIO_IPC_TOKEN=""):
            for method, route in (("get", "/tracks"), ("get", "/config"), ("put", "/config"),
                                  ("post", "/generate"), ("delete", "/tracks/test")):
                self.assertEqual(self.client.request(method, self.base + route).status_code, 403)
        self.assertEqual(self.client.post(self.base + "/generate",
                         json={"scope": "note", "limit": True}).status_code, 400)

    def test_scripts(self):
        item = dict(task_id="n1", full_question="答案？", correct_key="B", explanation="原因")
        with patch.object(learning_state, "query_review_bank", side_effect=[{}, {"wrong_quizzes": [item]}]) as bank:
            row = audio.build_review_script()
            self.assertEqual([c.kwargs["status"] for c in bank.call_args_list], ["due", "pending"])
            self.assertIn("请先思考三秒……正确答案：B", row["script"])
        with patch.object(learning_state, "query_review_bank", return_value={}):
            with self.assertRaises(ValueError):
                audio.build_review_script()
        self.assertIn("结论", audio.build_note_script("n1")["script"])
        section = dict(core_takeaways=[{"spans": [{"text": "知识点"}]}],
                       annotations=[dict(kind="pit", full_detail="误解")])
        with patch.object(note_storage, "get_task",
                          return_value={"markdown": [{"structured": {"sections": [section]}}]}):
            self.assertIn("知识点。避坑", audio.build_note_script("n1")["script"])
        with patch("app.services.purpose_preferences.get_purpose_preferences", return_value={}):
            with self.assertRaisesRegex(ValueError, "对话模型"):
                audio.rewrite_podcast_script("原稿", "标题")

    def test_powershell_file(self):
        text = "'$(example); 中文"
        def run(cmd, **kwargs):
            self.assertFalse(kwargs["shell"])
            self.assertNotIn(text, " ".join(cmd))
            env = kwargs["env"]
            self.assertEqual(Path(env["BN_IN"]).read_text(encoding="utf-8"), text)
            fake_wave("", Path(env["BN_OUT"]), {})
        audio._base_dir().mkdir()
        with patch.object(audio.sys, "platform", "win32"), patch.object(audio.subprocess, "run", run):
            path = audio.synthesize_system_tts(text, speed=1, out_path=audio._base_dir() / "fixture")
            self.assertEqual(audio._duration(path), 1)

    def test_provider(self):
        cfg = {"api_key": "secret-fixture", "base_url": "https://example.invalid/v1/"}
        audio._base_dir().mkdir()
        opener = Mock()
        def respond(req, **kw):
            self.assertEqual(req.full_url, "https://example.invalid/v1/audio/speech")
            self.assertLessEqual(len(json.loads(req.data)["input"]), 3500)
            self.assertEqual(req.get_header("Authorization"), "Bearer secret-fixture")
            data = io.BytesIO(b"\xff\xfb\x90" + bytes(414))
            data.status = 200
            return data
        opener.open.side_effect = respond
        args = dict(provider_id="p", model="tts-1", voice="alloy", speed=1, out_path=audio._base_dir() / "mock")
        with patch.object(audio, "_provider", return_value=cfg), patch.object(audio, "_opener", return_value=opener):
            path = audio.synthesize_openai_compatible("文"*3501, **args)
            self.assertEqual(path.stat().st_size, 834)
            self.assertEqual(opener.open.call_count, 2)
            opener.open.side_effect = RuntimeError(cfg["api_key"])
            with self.assertRaises(RuntimeError) as exc:
                audio.synthesize_openai_compatible("内容", **args)
            self.assertNotIn(cfg["api_key"], str(exc.exception))
            self.assertEqual(path.stat().st_size, 834)
        with self.assertRaises(RuntimeError):
            audio._NoRedirect().redirect_request(None)

    def test_stream_and_mobile(self):
        row = audio.generate_audio_track(scope="note", task_id="n1", synthesizer=fake_wave)
        tid = row["track_id"]
        track = self.base + "/tracks/" + tid
        stream = track + "/stream"
        listing = self.base + "/tracks"
        data = audio.get_track_file(tid)[0].read_bytes()
        self.assertNotIn(str(self.root), str(row))
        with self.assertRaises(ValueError):
            audio.get_track_file("../x")
        with TestClient(companion.create_companion_app()) as phone, \
                patch.object(companion.pairing, "verify_companion_token", side_effect=lambda t: t == "phone"):
            self.assertEqual(phone.get(listing, params={"companion_token": "phone"}).status_code, 403)
            phone.headers["X-Companion-Token"] = "phone"
            self.assertEqual(phone.get(stream, params={"companion_token": "phone"}).status_code, 403)
            for method, route in (("GET", self.base + "/config"), ("PUT", self.base + "/config"),
                                  ("POST", self.base + "/generate"), ("DELETE", track)):
                self.assertEqual(phone.request(method, route).status_code, 403)
            for client in (phone, self.client):
                self.assertEqual(client.get(listing).json()["data"]["items"][0]["track_id"], tid)
                self.assertEqual(client.get(stream).content, data)
                self.assertEqual(client.head(stream).content, b"")
                res = client.get(stream, headers={"Range": "bytes=1-5"})
                self.assertEqual(res.status_code, 206)
                self.assertEqual(res.content, data[1:6])
                self.assertEqual(res.headers["content-range"], f"bytes 1-5/{len(data)}")
                self.assertEqual(res.headers["cache-control"], "no-store")
                for invalid in ["bytes=1-0", "bytes=99999999-", "bytes=0-2,4-6"]:
                    self.assertEqual(client.get(stream, headers={"Range": invalid}).status_code, 416)
        self.assertEqual(self.client.delete(track).status_code, 200)
        self.assertEqual(self.client.get(stream).status_code, 404)

    def test_symlink(self):
        row = audio.generate_audio_track(scope="note", task_id="n1", synthesizer=fake_wave)
        path, _ = audio.get_track_file(row["track_id"])
        other = path.rename(self.root / "other.wav")
        try:
            path.symlink_to(other)
        except OSError:
            self.skipTest("当前系统不允许创建链接")
        with self.assertRaises(ValueError):
            audio.get_track_file(row["track_id"])

    def test_generate_request_only(self):
        audio.update_audio_study_config({"provider_mode": "system", "provider_id": "external"})
        with patch.object(audio, "synthesize_openai_compatible") as remote, \
                patch.object(audio, "rewrite_podcast_script", return_value="串讲") as rewrite, \
                patch.object(audio, "synthesize_system_tts",
                             side_effect=lambda text, **kw: fake_wave(text, kw["out_path"], {})) as local:
            self.client.get(self.base + "/tracks")
            self.client.get(self.base + "/config")
            local.assert_not_called()
            body = {"scope": "note", "task_id": "n1", "mode": "quick"}
            quick = self.client.post(self.base + "/generate", json=body)
            self.assertEqual(quick.status_code, 200)
            rewrite.assert_not_called()
            body["mode"] = "podcast"
            podcast = self.client.post(self.base + "/generate", json=body)
            self.assertEqual(podcast.json()["data"]["script"], "串讲")
            self.assertEqual(local.call_count, 2)
            rewrite.assert_called_once()
            remote.assert_not_called()
        with patch.object(audio, "synthesize_system_tts", side_effect=RuntimeError("private")):
            body["mode"] = "quick"
            res = self.client.post(self.base + "/generate", json=body)
            self.assertEqual(res.status_code, 502)
            self.assertNotIn("private", res.text)
