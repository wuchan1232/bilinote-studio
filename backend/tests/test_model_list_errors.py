"""Model list failures against a local HTTP fixture; the key must never leave the request."""
import contextlib
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import httpx

from app.services import model as service

KEY = 'custom-0123456789abcdef'


class ModelListErrorTest(unittest.TestCase):
    def setUp(self):
        self.requests = requests = []
        self.reply = reply = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(dict(self.headers))
                body = json.dumps(reply['body']).encode()
                self.send_response(reply['status'])
                self.send_header('content-type', 'application/json')
                self.send_header('content-length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}/v1'

    def fetch(self, protocol, method='get_all_models_by_id'):
        """Return the result, everything logged or printed, and the HTTP clients used with their timeouts."""
        provider = {'id': 'p', 'name': '测试供应商', 'type': 'custom', 'api_key': f' {KEY}\n' if protocol == 'openai-chat' else KEY,
                    'base_url': self.url, 'protocol': protocol}
        printed, used, send = io.StringIO(), [], httpx.Client.send

        def tracked(client, request, **kwargs):
            used.append((client, request.extensions['timeout']['read']))
            return send(client, request, **kwargs)

        with patch.object(service.ProviderService, 'get_provider_by_id', return_value=provider), \
                patch('app.services.proxy_config_manager.ProxyConfigManager.get_proxy_url', return_value=None), \
                patch.object(httpx.Client, 'send', tracked), \
                patch.object(service.logger, 'warning') as warning, patch.object(service.logger, 'info') as info, \
                contextlib.redirect_stdout(printed):
            result = getattr(service.ModelService, method)('p')
        return result, printed.getvalue() + str(warning.call_args_list) + str(info.call_args_list), used

    def test_echoed_key_is_hidden_in_response_and_log(self):
        for protocol in ('openai-chat', 'openai-responses', 'anthropic', 'gemini'):
            for body in ({'error': {'message': f'invalid key {KEY}', 'type': 'auth'}}, {'error': f'invalid key {KEY}'},
                         {'message': f'bad {KEY}'}, [f'bad {KEY}']):
                self.reply.update(status=401, body=body)
                for method in ('get_all_models_by_id', 'get_model_list'):
                    with self.subTest(protocol=protocol, body=body, method=method):
                        result, output, _ = self.fetch(protocol, method)
                        self.assertNotIn(KEY, str(result))
                        self.assertNotIn(KEY, output)
                        if method == 'get_all_models_by_id':
                            self.assertTrue(result['error'])

    def test_one_bounded_request_and_closed_client(self):
        for protocol in ('openai-chat', 'openai-responses', 'anthropic', 'gemini'):
            for status in (500, 200):
                with self.subTest(protocol=protocol, status=status):
                    self.requests.clear()
                    item = {'id': 'm1', 'name': 'models/m1', 'object': 'model', 'created': 1, 'owned_by': 'x'}
                    self.reply.update(status=status, body={'object': 'list', 'data': [item], 'models': [item]})
                    result, _, used = self.fetch(protocol)
                    self.assertEqual(len(self.requests), 1)
                    self.assertEqual([m['id'] for m in result['models']], ['m1'] if status == 200 else [])
                    self.assertEqual(used[0][1], service.LIST_TIMEOUT_SECONDS)
                    self.assertTrue(used[0][0].is_closed)


if __name__ == '__main__':
    unittest.main()
