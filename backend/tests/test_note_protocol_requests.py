"""Note generation through the protocol adapters, checked on a synthetic wire."""
import json
import unittest

import httpx
from openai import OpenAI

from app.gpt.universal_gpt import UniversalGPT
from app.models.generation_options import GenerationOptions
from app.services.gemini_client import GeminiClient
from app.services.protocol_clients import AnthropicClient, ResponsesClient

MESSAGES = [{'role': 'user', 'content': '总结'}]


def anthropic_reply(text='好'):
    return httpx.Response(200, json={'type': 'message', 'content': [{'type': 'text', 'text': text}],
                                     'stop_reason': 'end_turn', 'usage': {'input_tokens': 1, 'output_tokens': 1}})


class NoteProtocolRequestTests(unittest.TestCase):
    def gpt(self, client, model='claude-sonnet-5-6', **options):
        gpt = UniversalGPT(client=client, model=model, temperature=0.7)
        gpt._retry_base_backoff = 0
        gpt.configure_generation(GenerationOptions(**options), enable_503_retry_default=True)
        return gpt

    def anthropic(self, handler):
        return AnthropicClient('synthetic', 'https://synthetic.invalid', http_client=httpx.Client(
            transport=httpx.MockTransport(handler), timeout=120))

    def test_responses_adapter_sends_only_the_attempts_that_are_counted(self):
        sent = []

        def handler(request):
            sent.append(request)
            return httpx.Response(500, json={'error': {'message': 'upstream'}}, headers={'retry-after-ms': '1'})

        sdk = OpenAI(api_key='synthetic', base_url='https://synthetic.invalid/v1',
                     http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.assertEqual(sdk.max_retries, 2)
        gpt = self.gpt(ResponsesClient(sdk), model='gpt-6-sol', retry_attempts=2)
        with self.assertRaises(Exception):
            gpt._chat_completion_create(MESSAGES)
        self.assertEqual(len(sent), 2)
        self.assertEqual(gpt._http_attempt_count, 2)
        self.assertEqual(gpt.client.client.timeout, 240.0)

    def test_note_timeout_reaches_the_http_adapters(self):
        for client in (self.anthropic(lambda _: anthropic_reply()),
                       GeminiClient('synthetic', 'https://synthetic.invalid', http_client=httpx.Client(timeout=120))):
            self.assertEqual(self.gpt(client).client.client.timeout.read, 240.0)

    def test_rejected_temperature_is_left_out_once(self):
        sent = []

        def handler(request):
            sent.append(json.loads(request.content))
            if 'temperature' in sent[-1]:
                return httpx.Response(400, json={'type': 'error', 'error': {
                    'type': 'invalid_request_error', 'message': '`temperature` is deprecated for this model.'}})
            return anthropic_reply()

        gpt = self.gpt(self.anthropic(handler), retry_attempts=3)
        response = gpt._chat_completion_create(MESSAGES)
        self.assertEqual(response.choices[0].message.content, '好')
        self.assertEqual(['temperature' in body for body in sent], [True, False])

    def test_other_rejections_are_not_sent_again(self):
        sent = []

        def handler(request):
            sent.append(request)
            return httpx.Response(400, json={'type': 'error', 'error': {'message': 'prompt is too long'}})

        with self.assertRaises(httpx.HTTPStatusError):
            self.gpt(self.anthropic(handler), retry_attempts=3)._chat_completion_create(MESSAGES)
        self.assertEqual(len(sent), 1)

    def test_automatic_output_limit_leaves_room_for_long_notes(self):
        sent = []

        def handler(request):
            sent.append(json.loads(request.content)['max_tokens'])
            return anthropic_reply()

        self.gpt(self.anthropic(handler))._chat_completion_create(MESSAGES)
        self.gpt(self.anthropic(handler), model='claude-3-haiku-20240307')._chat_completion_create(MESSAGES)
        self.gpt(self.anthropic(handler), max_output_tokens=3000)._chat_completion_create(MESSAGES)
        self.assertEqual(sent, [8192, 4096, 3000])


if __name__ == '__main__':
    unittest.main()
