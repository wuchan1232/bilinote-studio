"""模型请求的代理选择：本机与 NO_PROXY 命中的主机直连，其余走代理。只用本机假服务，不请求外网。"""
import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler

from app.services import audio_study, semantic_search
from app.services import model as model_service
from app.services.ai_client import close_client, get_client
from app.services.provider import ProviderService
from app.services.proxy_config_manager import ProxyConfigManager, should_bypass_proxy
from app.transcriber import deepseek_asr
from app.utils.openai_client import build_openai_client

PROXY_KEYS = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY')
PROTOCOLS = ('openai-chat', 'openai-responses', 'anthropic', 'gemini')
REPLIES = {
    '/chat/completions': {
        'id': 'c', 'object': 'chat.completion', 'created': 0, 'model': 'm',
        'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'OK'}}]},
    '/responses': {
        'id': 'r', 'object': 'response', 'created_at': 0, 'model': 'm', 'status': 'completed',
        'output': [{'type': 'message', 'id': 'o', 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': 'OK', 'annotations': []}]}]},
    '/messages': {
        'id': 'a', 'type': 'message', 'role': 'assistant', 'model': 'm', 'stop_reason': 'end_turn',
        'content': [{'type': 'text', 'text': 'OK'}], 'usage': {'input_tokens': 1, 'output_tokens': 1}},
    ':generateContent': {
        'candidates': [{'index': 0, 'finishReason': 'STOP', 'content': {'role': 'model', 'parts': [{'text': 'OK'}]}}]},
    '/embeddings': {
        'object': 'list', 'model': 'm', 'data': [{'object': 'embedding', 'index': 0, 'embedding': [0.5, 1.0]}],
        'usage': {'prompt_tokens': 1, 'total_tokens': 1}},
    '/audio/transcriptions': {'text': 'OK'},
    '/tools/asr': {'text': 'OK'},
}


class ProxyRoutingTest(unittest.TestCase):
    def setUp(self):
        # 代理设置存在当前目录的 config/proxy.json，换到临时目录避免读写真实配置。
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.folder = Path(folder.name)

        environ = patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in PROXY_KEYS:
            os.environ.pop(key, None)
            os.environ.pop(key.lower(), None)

        self.model_seen, self.model_port = self.serve(is_proxy=False)
        self.proxy_seen, proxy_port = self.serve(is_proxy=True)
        self.proxy_url = f'http://127.0.0.1:{proxy_port}'
        self.local_url = f'http://127.0.0.1:{self.model_port}/v1'

    def serve(self, *, is_proxy):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def reply(self):
                self.rfile.read(int(self.headers.get('content-length') or 0))
                seen.append(self.path)
                found = None if is_proxy else next((v for k, v in REPLIES.items() if self.path.endswith(k)), None)
                body = json.dumps(found or {'error': {'message': 'unexpected'}}).encode()
                self.send_response(200 if found else 405)
                self.send_header('content-type', 'application/json')
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_CONNECT = reply

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return seen, server.server_port

    def resolve_to_model_server(self, *hosts):
        """让这些域名连到本机假模型服务，不做 DNS 查询。"""
        connect = socket.create_connection

        def redirected(address, *args, **kwargs):
            if address[0] in hosts:
                address = ('127.0.0.1', self.model_port)
            return connect(address, *args, **kwargs)

        patcher = patch('socket.create_connection', redirected)
        patcher.start()
        self.addCleanup(patcher.stop)

    def provider(self, base_url, protocol='openai-chat'):
        provider = {'id': 'p', 'name': '测试供应商', 'type': 'custom', 'enabled': True, 'api_key': 'synthetic',
                    'base_url': base_url, 'protocol': protocol}
        return patch.object(ProviderService, 'get_provider_by_id', return_value=provider)

    def connect_test(self, base_url, protocol):
        with self.provider(base_url, protocol):
            return model_service.ModelService.connect_test('p', 'm')

    def assert_direct(self):
        self.assertEqual(self.proxy_seen, [])
        self.assertTrue(self.model_seen)

    def test_local_connection_test_and_chat_skip_env_and_settings_proxy(self):
        def env_proxy():
            for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
                os.environ[key] = self.proxy_url

        for source, enable in (('env', env_proxy),
                               ('settings', lambda: ProxyConfigManager().update_config(True, self.proxy_url))):
            enable()
            for protocol in PROTOCOLS:
                with self.subTest(source=source, protocol=protocol):
                    self.model_seen.clear()
                    self.assertTrue(self.connect_test(self.local_url, protocol))
                    with self.provider(self.local_url, protocol):
                        client = get_client('p', 'm').client
                    self.addCleanup(close_client, client)
                    answer = client.chat.completions.create(model='m', messages=[{'role': 'user', 'content': 'hi'}])
                    self.assertEqual(answer.choices[0].message.content, 'OK')
                    self.assertEqual(len(self.model_seen), 2)
                    self.assert_direct()

    def test_local_target_ignores_system_proxy(self):
        # Windows 系统代理不在环境变量里，httpx 通过 getproxies() 读取。
        with patch('httpx._utils.getproxies', return_value={'http': self.proxy_url, 'https': self.proxy_url}):
            for protocol in PROTOCOLS:
                with self.subTest(protocol=protocol):
                    self.assertTrue(self.connect_test(self.local_url, protocol))
        self.assert_direct()

    def test_local_embeddings_and_transcription_are_direct(self):
        ProxyConfigManager().update_config(True, self.proxy_url)
        embed = semantic_search._make_embedder({'model': 'm'}, {'api_key': 'synthetic', 'base_url': self.local_url})
        self.assertEqual(embed(['x']), [[0.5, 1.0]])

        # Groq 等 OpenAI 兼容转写
        client = build_openai_client('synthetic', self.local_url)
        self.addCleanup(client.close)
        self.assertEqual(client.audio.transcriptions.create(model='m', file=('a.wav', b'RIFF')).text, 'OK')

        audio = self.folder / 'a.wav'
        audio.write_bytes(b'RIFF')
        with patch.object(deepseek_asr, 'DEEPSEEK_ASR_URL', self.local_url + '/tools/asr'), \
                patch.object(deepseek_asr, 'get_official_deepseek_provider', return_value={'api_key': 'synthetic'}), \
                patch.object(deepseek_asr, '_probe_duration', return_value=1.0), \
                patch.object(deepseek_asr, '_slice_to_wav_chunks', return_value=[(audio, 0.0, 1.0)]), \
                patch.dict(os.environ, NOTE_OUTPUT_DIR=str(self.folder / 'notes')):
            self.assertEqual(deepseek_asr.DeepSeekASRTranscriber().transcript(str(audio)).full_text, 'OK')
        self.assertEqual(self.model_seen, ['/v1/embeddings', '/v1/audio/transcriptions', '/v1/tools/asr'])
        self.assert_direct()

    def test_no_proxy_host_is_direct_even_with_settings_proxy(self):
        self.resolve_to_model_server('model.invalid')
        ProxyConfigManager().update_config(True, self.proxy_url)
        os.environ['NO_PROXY'] = 'other.invalid, model.invalid'
        for protocol in PROTOCOLS:
            with self.subTest(protocol=protocol):
                self.assertTrue(self.connect_test('http://model.invalid/v1', protocol))
        self.assert_direct()

    def test_other_hosts_still_use_the_proxy(self):
        self.resolve_to_model_server('model.invalid')
        os.environ.update(HTTP_PROXY=self.proxy_url, NO_PROXY='127.0.0.1,localhost')
        for protocol in PROTOCOLS:
            with self.subTest(protocol=protocol):
                self.proxy_seen.clear()
                with self.assertRaises(Exception):
                    self.connect_test('http://model.invalid/v1', protocol)
                self.assertTrue(self.proxy_seen)
                self.assertTrue(all(path.startswith('http://model.invalid/') for path in self.proxy_seen))
        self.assertEqual(self.model_seen, [])

    def test_settings_proxy_wins_over_environment(self):
        os.environ['HTTPS_PROXY'] = 'http://env.invalid:1'
        manager = ProxyConfigManager()
        self.assertEqual(manager.get_proxy_url_for('https://model.invalid/v1'), 'http://env.invalid:1')
        manager.update_config(True, self.proxy_url)
        self.assertEqual(manager.get_proxy_url_for('https://model.invalid/v1'), self.proxy_url)
        self.assertEqual(manager.httpx_options('https://model.invalid/v1'), {'proxy': self.proxy_url})
        self.assertIsNone(manager.get_proxy_url_for('http://localhost:11434/v1'))

    def test_speech_synthesis_uses_the_same_rule(self):
        ProxyConfigManager().update_config(True, self.proxy_url)
        os.environ['NO_PROXY'] = 'direct.invalid'

        def proxies(url):
            return [h.proxies for h in audio_study._opener(url).handlers if isinstance(h, ProxyHandler)]

        self.assertEqual(proxies('https://127.0.0.1:9/v1'), [])
        self.assertEqual(proxies('https://direct.invalid/v1'), [])
        self.assertEqual(proxies('https://model.invalid/v1'), [{'https': self.proxy_url}])

    def test_bypass_matching(self):
        cases = [
            # NO_PROXY, 地址, 是否直连
            ('', 'http://localhost:11434/v1', True),
            ('', 'http://LOCALHOST/v1', True),
            ('', 'http://127.0.0.1:1234/v1', True),
            ('', 'http://127.8.9.10/v1', True),
            ('', 'http://[::1]:1234/v1', True),
            ('', 'http://192.168.1.5/v1', False),
            ('', 'https://localhost.example.com/v1', False),
            ('', 'https://127.0.0.1.example.com/v1', False),
            ('', 'https://127.0.0.1@example.com/v1', False),
            ('', None, False),
            ('', 'http://[bad/v1', False),
            ('*', 'https://example.com/v1', True),
            ('a.com, example.com', 'https://example.com/v1', True),
            ('Example.COM', 'https://api.example.com/v1', True),
            ('.example.com', 'https://api.example.com/v1', True),
            ('*.example.com', 'https://api.example.com/v1', True),
            ('example.com', 'https://notexample.com/v1', False),
            ('example.com:443', 'https://example.com/v1', True),
            ('example.com:8080', 'https://example.com/v1', False),
            ('192.168.1.5', 'http://192.168.1.5:11434/v1', True),
            ('192.168.1.5:11434', 'http://192.168.1.5:11434/v1', True),
            ('192.168.0.0/16', 'http://192.168.1.5:11434/v1', True),
            ('192.168.0.0/16', 'http://10.0.0.5/v1', False),
            ('fd00::/8', 'http://[fd00::5]:11434/v1', True),
            ('[fd00::5]', 'http://[fd00::5]/v1', True),
            (' , ,', 'https://example.com/v1', False),
        ]
        for variable in ('NO_PROXY', 'no_proxy'):
            for value, url, expected in cases:
                with self.subTest(variable=variable, value=value, url=url), \
                        patch.dict(os.environ, {variable: value}):
                    self.assertIs(should_bypass_proxy(url), expected)


if __name__ == '__main__':
    unittest.main()
