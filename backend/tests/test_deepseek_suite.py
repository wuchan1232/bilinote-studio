"""Offline unit tests for DeepSeek full-suite API integration (web_tools, Search, ASR, TTS)."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

import httpx

from app.services import audio_study, deepseek_official, native_search, web_search
from app.services.protocol_clients import anthropic_options
from app.transcriber import deepseek_asr


def _wav_bytes(frames=2400):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wf.writeframes(b"\x01\x00" * frames)
    return buf.getvalue()


class DeepSeekSuiteTests(unittest.TestCase):
    def test_official_host_validation_rejects_relays(self):
        for ok in (
            "https://api.deepseek.com",
            "https://api.deepseek.com/v1",
            "https://api.deepseek.com/anthropic",
            "https://API.DEEPSEEK.COM:443/v1/",
        ):
            self.assertTrue(deepseek_official.is_official_deepseek_base_url(ok), ok)
        for bad in (
            "http://api.deepseek.com",
            "https://api.deepseek.com.evil.invalid/v1",
            "https://relay.invalid/api.deepseek.com",
            "https://user:pass@api.deepseek.com/v1",
            "https://api.deepseek.com:8443/v1",
            "https://api.deepseek.com/v1?x=1",
        ):
            self.assertFalse(deepseek_official.is_official_deepseek_base_url(bad), bad)

    def test_anthropic_options_uses_deepseek_web_search_alone_and_falls_back_with_functions(self):
        msgs = [{"role": "user", "content": "hi"}]
        alone = anthropic_options("deepseek-flash", msgs, {"tools": [{"type": "web_search"}]}, deepseek=True)
        self.assertEqual(alone["tools"], [{"type": "deepseek_web_search", "name": "deepseek_web_search"}])

        mixed = anthropic_options(
            "deepseek-flash",
            msgs,
            {"tools": [{"type": "web_search"}, {"type": "function", "function": {"name": "f", "parameters": {}}}]},
            deepseek=True,
        )
        self.assertEqual(mixed["tools"][0]["type"], "web_search_20250305")

        pro = anthropic_options("deepseek-v4-pro", msgs, {"tools": [{"type": "web_search"}]}, deepseek=True)
        self.assertEqual(pro["tools"][0]["type"], "web_search_20250305")

    def test_native_search_extracts_deepseek_web_search_and_deep_fetch_sources(self):
        blocks = [
            {"type": "server_tool_use", "id": "s1", "name": "deepseek_web_search", "input": {"action": "search", "queries": ["q"]}},
            {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [
                {"type": "web_search_result", "url": "https://docs.python.org/3/", "title": "Python Docs", "snippet": "Official docs"}
            ]},
            {"type": "server_tool_use", "id": "s2", "name": "deepseek_web_search", "input": {"action": "open_page", "url": "https://example.org/deep"}},
            {"type": "web_fetch_tool_result", "tool_use_id": "s2", "content": {
                "type": "web_fetch_result",
                "url": "https://example.org/deep",
                "content": {"type": "document", "title": "Deep Page", "source": {"type": "text", "data": ""}},
            }},
        ]
        used, sources = native_search.anthropic_search(blocks)
        self.assertTrue(used)
        self.assertEqual([s["url"] for s in sources], ["https://docs.python.org/3/", "https://example.org/deep"])
        self.assertEqual(sources[0]["text"], "Official docs")

    def test_deepseek_external_search_inherits_official_key_and_parses_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "web_search.json"
            captured = []

            def handler(req):
                captured.append(req)
                return httpx.Response(200, json={"results": [
                    {"url": "https://api-docs.deepseek.com/", "title": "DeepSeek Docs", "summary": "完整摘要", "snippet": "短摘要"}
                ]})

            real_client = httpx.Client
            with patch.object(web_search, "SETTINGS_PATH", path), \
                 patch.object(web_search, "_inherited_deepseek_key", return_value="ds-official-secret"), \
                 patch.object(web_search.httpx, "Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)):
                saved = web_search.save_settings(True, "", "", "deepseek")
                self.assertTrue(saved["deepseek_inherited"])
                self.assertTrue(web_search.available())
                sources = web_search.search_web("DeepSeek API " + "x" * 200)
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0]["text"], "完整摘要")
            self.assertEqual(str(captured[0].url), "https://api.deepseek.com/v1/tools/search")
            self.assertEqual(captured[0].headers["Authorization"], "Bearer ds-official-secret")
            body = json.loads(captured[0].content)
            self.assertLessEqual(len(body["query"]), 128)
            self.assertEqual(body["count"], 6)

    def test_deepseek_asr_transcribes_chunks_with_real_http_multipart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "sample.mp3"
            src.write_bytes(b"fake-audio")
            c1 = root / "c1.wav"
            c2 = root / "c2.wav"
            c1.write_bytes(_wav_bytes(800))
            c2.write_bytes(_wav_bytes(800))

            captured = []

            def handler(req: httpx.Request):
                captured.append((str(req.url), req.headers.get("Authorization"), req.headers.get("Content-Type"), req.content))
                filename = "c1" if b'filename="c1.wav"' in req.content else "c2"
                return httpx.Response(200, json={"request_id": "req-1", "text": f"text-{filename}", "duration_ms": 60000})

            real_client = httpx.Client
            with patch.object(deepseek_asr, "get_official_deepseek_provider", return_value={"api_key": "ds-key", "base_url": "https://api.deepseek.com", "enabled": True}), \
                 patch.object(deepseek_asr, "_probe_duration", return_value=95.0), \
                 patch.object(deepseek_asr, "_slice_to_wav_chunks", return_value=[(c1, 0.0, 60.0), (c2, 60.0, 95.0)]), \
                 patch.object(deepseek_asr.httpx, "Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)), \
                 patch.dict("os.environ", {"NOTE_OUTPUT_DIR": str(root / "notes")}):
                result = deepseek_asr.DeepSeekASRTranscriber().transcript(str(src))

            self.assertEqual(len(result.segments), 2)
            self.assertEqual(result.segments[0].start, 0.0)
            self.assertEqual(result.segments[0].end, 60.0)
            self.assertEqual(result.segments[1].start, 60.0)
            self.assertEqual(result.segments[1].end, 95.0)
            self.assertEqual(result.full_text, "text-c1\ntext-c2")
            self.assertEqual(len(captured), 2)
            for url, auth, content_type, body in captured:
                self.assertEqual(url, "https://api.deepseek.com/v1/tools/asr")
                self.assertEqual(auth, "Bearer ds-key")
                self.assertIn("multipart/form-data", content_type or "")
                self.assertIn(b"RIFF", body)

    def test_deepseek_asr_fails_fast_on_402_and_retries_429(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "long.mp3"
            src.write_bytes(b"long-audio")
            chunks = []
            for i in range(6):
                p = root / f"c{i}.wav"
                p.write_bytes(_wav_bytes(400))
                chunks.append((p, i * 60.0, (i + 1) * 60.0))

            calls_402 = []

            def handler_402(req: httpx.Request):
                calls_402.append(req.url)
                return httpx.Response(402, json={"error": "insufficient balance"})

            real_client = httpx.Client
            with patch.object(deepseek_asr, "get_official_deepseek_provider", return_value={"api_key": "ds-secret-402", "base_url": "https://api.deepseek.com", "enabled": True}), \
                 patch.object(deepseek_asr, "_probe_duration", return_value=360.0), \
                 patch.object(deepseek_asr, "_slice_to_wav_chunks", return_value=chunks), \
                 patch.object(deepseek_asr, "MAX_WORKERS", 2), \
                 patch.object(deepseek_asr.httpx, "Client", side_effect=lambda **kw: real_client(transport=httpx.MockTransport(handler_402), **kw)), \
                 patch.dict("os.environ", {"NOTE_OUTPUT_DIR": str(root / "notes_402")}):
                with self.assertRaises(RuntimeError) as ctx:
                    deepseek_asr.DeepSeekASRTranscriber().transcript(str(src))
            self.assertIn("余额不足", str(ctx.exception))
            self.assertNotIn("ds-secret-402", str(ctx.exception))
            # Bounded workers=2 should stop before dispatching all 6 chunks
            self.assertLessEqual(len(calls_402), 2)

            # Transient 429 retries once and succeeds
            attempts = {"n": 0}

            def handler_429(req: httpx.Request):
                attempts["n"] += 1
                if attempts["n"] == 1:
                    return httpx.Response(429, headers={"Retry-After": "0.01"})
                return httpx.Response(200, json={"text": "recovered"})

            with patch.object(deepseek_asr, "RETRY_BACKOFF_BASE", 0.01), \
                 real_client(transport=httpx.MockTransport(handler_429)) as client:
                data = deepseek_asr._transcribe_chunk(client, "ds-secret", chunks[0][0])
            self.assertEqual(data["text"], "recovered")
            self.assertEqual(attempts["n"], 2)

    def test_deepseek_tts_merges_wav_chunks_rejects_truncated_and_never_leaks_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_path = root / "audio_study" / "test_ds"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            wav_payload = _wav_bytes(2400)
            opener = Mock()

            def respond(req, **kw):
                self.assertEqual(req.full_url, "https://api.deepseek.com/v1/tools/tts")
                self.assertEqual(req.get_header("Authorization"), "Bearer ds-tts-secret")
                body = json.loads(req.data.decode("utf-8"))
                self.assertEqual(body["voice_id"], "tide")
                self.assertEqual(body["format"], "wav")
                stream = io.BytesIO(wav_payload)
                stream.status = 200
                return stream

            opener.open.side_effect = respond
            with patch.object(audio_study, "_base_dir", return_value=root / "audio_study"), \
                 patch.object(audio_study, "_deepseek_tts_provider", return_value={"api_key": "ds-tts-secret", "base_url": "https://api.deepseek.com"}), \
                 patch.object(audio_study, "_opener", return_value=opener):
                final = audio_study.synthesize_deepseek_tts("你好" * 1600, voice="tide", out_path=out_path)
                self.assertTrue(final.is_file())
                self.assertEqual(final.suffix, ".wav")
                self.assertEqual(opener.open.call_count, 2)
                with wave.open(str(final), "rb") as wf:
                    self.assertEqual(wf.getnframes(), 4800)

            # Truncated WAV (declared 2400 frames, body cut short) must fail and never leak key
            truncated_payload = wav_payload[:100]
            bad_opener = Mock()
            bad_stream = io.BytesIO(truncated_payload)
            bad_stream.status = 200
            bad_opener.open.return_value = bad_stream
            truncated_out = root / "audio_study" / "truncated_ds"
            with patch.object(audio_study, "_base_dir", return_value=root / "audio_study"), \
                 patch.object(audio_study, "_deepseek_tts_provider", return_value={"api_key": "ds-tts-secret", "base_url": "https://api.deepseek.com"}), \
                 patch.object(audio_study, "_opener", return_value=bad_opener):
                with self.assertRaises(RuntimeError) as ctx:
                    audio_study.synthesize_deepseek_tts("短文本", voice="stella", out_path=truncated_out)
            self.assertNotIn("ds-tts-secret", str(ctx.exception))
            self.assertFalse(truncated_out.with_suffix(".wav").exists())

            # Streaming WAV (RIFF 0xFFFFFFFF / data 0xFFFFFFFF like live DeepSeek TTS) must succeed with finite output
            streaming_wav = bytearray(wav_payload)
            streaming_wav[4:8] = b"\xff\xff\xff\xff"
            data_pos = streaming_wav.find(b"data")
            self.assertGreater(data_pos, 0)
            streaming_wav[data_pos + 4:data_pos + 8] = b"\xff\xff\xff\xff"
            stream_opener = Mock()
            stream_resp = io.BytesIO(bytes(streaming_wav))
            stream_resp.status = 200
            stream_opener.open.return_value = stream_resp
            streaming_out = root / "audio_study" / "streaming_ds"
            with patch.object(audio_study, "_base_dir", return_value=root / "audio_study"), \
                 patch.object(audio_study, "_deepseek_tts_provider", return_value={"api_key": "ds-tts-secret", "base_url": "https://api.deepseek.com"}), \
                 patch.object(audio_study, "_opener", return_value=stream_opener):
                final_stream = audio_study.synthesize_deepseek_tts("短文本", voice="stella", out_path=streaming_out)
                self.assertTrue(final_stream.is_file())
                with wave.open(str(final_stream), "rb") as wf:
                    self.assertEqual(wf.getnframes(), 2400)

    def test_anthropic_search_allows_soft_max_uses_exceeded_after_success(self):
        from app.services.native_search import anthropic_search
        from app.services.protocol_clients import anthropic_options

        mixed = anthropic_options(
            "deepseek-flash",
            [{"role": "user", "content": "q"}],
            {"tools": [{"type": "web_search"}, {"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]},
            deepseek=True,
        )
        self.assertEqual(mixed["tools"][0], {"type": "web_search_20250305", "name": "web_search", "max_uses": 5})

        used, sources = anthropic_search([
            {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "q1"}},
            {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [
                {"type": "web_search_result", "url": "https://docs.python.org/3.13/", "title": "Python 3.13", "snippet": "ok"},
            ]},
            {"type": "server_tool_use", "id": "s2", "name": "web_search", "input": {"query": "q2"}},
            {"type": "web_search_tool_result", "tool_use_id": "s2", "content": {
                "type": "web_search_tool_result_error", "error_code": "max_uses_exceeded",
            }},
        ])
        self.assertTrue(used)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["url"], "https://docs.python.org/3.13/")


if __name__ == "__main__":
    unittest.main()
