"""Synthetic wire streaming only: no provider database, server, or paid calls."""
import json
import asyncio
import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from openai import OpenAI
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services.ai_runtime import complete, visible_answer
from app.utils.ai_errors import error_details
from app.services.protocol_clients import ResponsesClient, AnthropicClient
from app.services import chat_service, reading_stream
from app.services.gemini_client import GeminiClient
from app.routers import chat as router
from tests.test_reading_protocols import responses_body, text_output, TOOLS


def sse(events):
    return ''.join('data: ' + json.dumps(e, ensure_ascii=False) + '\n\n' for e in events).encode()


def drain(iterator):
    events = []
    while True:
        try:
            events.append(next(iterator))
        except StopIteration as end:
            return events, end.value


class ReadingStreamTest(unittest.TestCase):
    def test_chat_thinking_artifact_survives_tool_round_without_becoming_visible_text(self):
        events = [
            {'choices': [{'index': 0, 'delta': {'reasoning_content': 'provider-'}, 'finish_reason': None}]},
            {'choices': [{'index': 0, 'delta': {'reasoning_content': 'artifact', 'tool_calls': [
                {'index': 0, 'id': 'call-1', 'type': 'function', 'function': {'name': 'get_note_content', 'arguments': '{}'}}]}, 'finish_reason': 'tool_calls'}]},
        ]
        client = self.sdk(events)
        visible, (first, _) = drain(complete(client, 'deepseek-synthetic', [{'role': 'user', 'content': 'Public question'}], tools=TOOLS, stream=True))
        self.assertFalse(any('provider-artifact' in str(event) for event in visible))
        message = first.choices[0].message
        drain(complete(client, 'deepseek-synthetic', [message, {'role': 'tool', 'tool_call_id': 'call-1', 'content': 'public result'}], tools=TOOLS, stream=True))
        self.assertEqual(self.wire[1]['messages'][0]['reasoning_content'], 'provider-artifact')

    def sdk(self, events, *, responses=False):
        self.wire = []
        def handler(request):
            self.wire.append(json.loads(request.content))
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=sse(events))
        client = OpenAI(api_key='synthetic-secret', base_url='https://synthetic.invalid/v1', max_retries=0,
                        http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.addCleanup(client.close)
        return ResponsesClient(client) if responses else client

    def test_chat_text_fragments_usage_and_tool_arguments(self):
        events = [
            {'choices': [{'index': 0, 'delta': {'content': '分', 'tool_calls': [
                {'index': 0, 'id': 'c1', 'function': {'name': 'get_note_content', 'arguments': '{'}}]}}]},
            {'choices': [{'index': 0, 'delta': {'content': '段', 'tool_calls': [
                {'index': 0, 'function': {'arguments': '}'}}]}, 'finish_reason': 'tool_calls'}]},
            {'choices': [], 'usage': {'prompt_tokens': 12, 'completion_tokens': 2, 'total_tokens': 14}}]
        client = self.sdk(events)
        stream = complete(client, 'synthetic', [{'role': 'user', 'content': '问题'}], tools=TOOLS, stream=True)
        first = next(stream)
        self.assertEqual(first, {'type': 'delta', 'text': '分'})
        rest, (response, usage) = drain(stream)
        self.assertEqual(rest[0]['text'], '段')
        self.assertEqual(response.choices[0].message.tool_calls[0].function.arguments, '{}')
        self.assertEqual(usage['input_tokens'], 12)
        self.assertTrue(self.wire[0]['stream'])
        self.assertEqual(len(self.wire), 1)

    def test_responses_stream_native_reasoning_and_completion(self):
        native = [{'type': 'reasoning', 'id': 'rs', 'summary': [], 'encrypted_content': 'cipher'}, *text_output('答案')]
        client = self.sdk([{'type': 'response.output_text.delta', 'delta': '答'},
                           {'type': 'response.output_text.delta', 'delta': '案'},
                           {'type': 'response.completed', 'response': responses_body(native)}], responses=True)
        events, (response, usage) = drain(complete(client, 'gpt-6-sol', [{'role': 'user', 'content': '问题'}],
                            stream=True, reasoning_effort='high', tools=TOOLS, final=True))
        self.assertEqual([e['text'] for e in events], ['答', '案'])
        self.assertEqual(visible_answer(response), '答案')
        self.assertEqual(response.choices[0].message.native, native)
        self.assertEqual(usage['input_tokens'], 456)
        self.assertEqual(self.wire[0]['reasoning'], {'effort': 'high'})
        self.assertEqual(self.wire[0]['tool_choice'], 'none')

    def test_anthropic_multiline_sse_text_usage_tool_native(self):
        events = [{'type': 'message_start', 'message': {'usage': {'input_tokens': 11, 'cache_read_input_tokens': 2}}},
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
            {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': '答案'}},
            {'type': 'content_block_start', 'index': 1, 'content_block': {'type': 'tool_use', 'id': 'c', 'name': 'get_note_content', 'input': {}}},
            {'type': 'content_block_delta', 'index': 1, 'delta': {'type': 'input_json_delta', 'partial_json': '{}'}},
            {'type': 'message_delta', 'delta': {'stop_reason': 'tool_use'}}, {'type': 'message_stop'}]
        wire = []
        def handler(request):
            wire.append(json.loads(request.content))
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=sse(events))
        client = AnthropicClient('synthetic-secret', 'https://synthetic.invalid',
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.addCleanup(client.close)
        deltas, (response, usage) = drain(complete(client, 'claude-synthetic', [{'role': 'user', 'content': '问题'}], stream=True, tools=TOOLS))
        self.assertEqual(deltas[0]['text'], '答案')
        self.assertEqual(usage['input_tokens'], 13)
        self.assertEqual(response.choices[0].message.native[1]['input'], {})
        self.assertTrue(wire[0]['stream'])

    def test_premature_close_and_upstream_error_never_retry(self):
        for events in ([{'choices': [{'delta': {'content': 'partial'}}]}],
                       [{'error': {'message': 'synthetic-secret rejected', 'type': 'invalid_request_error'}}]):
            client = self.sdk(events)
            with self.assertRaises(Exception) as caught:
                drain(complete(client, 'synthetic', [{'role': 'user', 'content': '问题'}], stream=True))
            self.assertNotIn('synthetic-secret', str(caught.exception))
            self.assertEqual(len(self.wire), 1)

    def test_close_releases_upstream_without_second_request(self):
        client = self.sdk([{'choices': [{'delta': {'content': 'first'}}]},
                           {'choices': [{'delta': {'content': 'second'}, 'finish_reason': 'stop'}]}])
        stream = complete(client, 'synthetic', [{'role': 'user', 'content': 'q'}], stream=True)
        self.assertEqual(next(stream)['text'], 'first')
        stream.close()
        self.assertEqual(len(self.wire), 1)

    def test_route_service_tools_attachments_and_done_contract(self):
        wires = []
        def handler(request):
            wires.append(json.loads(request.content))
            events = ([{'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 'c',
                'function': {'name': 'get_note_content', 'arguments': '{}'}}]}, 'finish_reason': 'tool_calls'}]}]
                if len(wires) == 1 else [{'choices': [{'delta': {'content': '答'}}]},
                                       {'choices': [{'delta': {'content': '案'}, 'finish_reason': 'stop'}]}])
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=sse(events))
        client = OpenAI(api_key='synthetic-secret', base_url='https://synthetic.invalid/v1', max_retries=0,
                        http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        app = FastAPI()
        app.include_router(router.router)
        with patch.object(chat_service, 'get_client', return_value=SimpleNamespace(model='synthetic', client=client)), \
             patch.object(chat_service, 'execute_tool', return_value='笔记原文') as tool:
            response = TestClient(app).post('/chat/ask/stream', json={'task_id': 'one', 'question': '问题',
                'provider_id': 'p', 'model_name': 'synthetic', 'context_mode': 'selection',
                'attachments': [{'type': 'quote', 'name': '引用', 'text': '引文'}]})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertEqual(events[0]['type'], 'start')
        self.assertEqual([e['text'] for e in events if e['type'] == 'delta'], ['答', '案'])
        self.assertEqual(events[-1]['result']['answer'], '答案')
        self.assertEqual(events[-1]['result']['sources'], [])
        self.assertIn('context', events[-1]['result'])
        self.assertIn('引文', wires[0]['messages'][-1]['content'])
        self.assertEqual(wires[1]['messages'][-1]['content'], '笔记原文')
        tool.assert_called_once_with('one', 'get_note_content', {})
        self.assertTrue(client.is_closed())

    def test_route_error_contract(self):
        app = FastAPI()
        app.include_router(router.router)
        with patch.object(chat_service, 'get_client', side_effect=ValueError('供应商不可用')):
            response = TestClient(app).post('/chat/ask/stream', json={'task_id': 'one', 'question': '问题',
                'provider_id': 'p', 'model_name': 'synthetic', 'context_mode': 'selection'})
        event = json.loads(response.text.removeprefix('data: ').strip())
        self.assertEqual(event['type'], 'error')
        self.assertIn('error_details', event['data'])

    def test_route_cancel_before_model_call_closes_client(self):
        client = self.sdk([])
        from app.models.ai_requests import AskRequest
        request = AskRequest(task_id='one', question='问题', provider_id='p', model_name='synthetic', context_mode='selection')
        async def cancel():
            response = router.ask_question_stream(request)
            self.assertIn('"type": "start"', await anext(response.body_iterator))
            await response.body_iterator.aclose()
        with patch.object(chat_service, 'get_client', return_value=SimpleNamespace(model='synthetic', client=client)):
            asyncio.run(cancel())
        self.assertTrue(client.is_closed())
        self.assertEqual(self.wire, [])

    def test_unsupported_stream_sdk_is_explicit_and_does_not_fallback(self):
        calls = []
        def create(**kwargs):
            calls.append(kwargs)
            raise TypeError('stream unsupported')
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)), api_key='secret')
        with self.assertRaises(Exception) as caught:
            drain(complete(client, 'synthetic', [{'role': 'user', 'content': 'q'}], stream=True))
        self.assertIn('SDK', str(caught.exception))
        self.assertEqual(len(calls), 1)

    def test_route_cancel_mid_delta_closes_active_transport(self):
        closed, wires = [], []
        class Body(httpx.SyncByteStream):
            def __iter__(self):
                yield sse([{'choices': [{'delta': {'content': '部分'}}]}])
                raise AssertionError('Cancellation must not consume another upstream chunk')
            def close(self):
                closed.append(True)
        def handler(request):
            wires.append(request)
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=Body())
        client = OpenAI(api_key='synthetic-secret', base_url='https://synthetic.invalid/v1', max_retries=0,
                        http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        from app.models.ai_requests import AskRequest
        request = AskRequest(task_id='one', question='问题', provider_id='p', model_name='synthetic', context_mode='selection')
        async def cancel():
            response = router.ask_question_stream(request)
            for _ in range(4):
                event = json.loads((await anext(response.body_iterator)).removeprefix('data: ').strip())
            self.assertEqual(event, {'type': 'delta', 'text': '部分'})
            await response.body_iterator.aclose()
        with patch.object(chat_service, 'get_client', return_value=SimpleNamespace(model='synthetic', client=client)):
            asyncio.run(cancel())
        self.assertTrue(closed)
        self.assertEqual(len(wires), 1)
        self.assertTrue(client.is_closed())

    def test_stream_compaction_preserves_current_question_and_result(self):
        client = self.sdk([{'choices': [{'delta': {'content': '答案'}, 'finish_reason': 'stop'}]}])
        compaction = {'compacted': True, 'consumed_messages': 2, 'summary': '历史摘要'}
        with patch.object(chat_service, 'get_client', return_value=SimpleNamespace(model='synthetic', client=client)), \
             patch.object(chat_service, 'estimate_context', return_value=280000), \
             patch.object(chat_service, 'compact_history', return_value=compaction):
            events = list(chat_service.chat_stream(task_id='one', question='当前问题', provider_id='p', model_name='synthetic',
                context_mode='selection', history=[{'role': 'user' if i % 2 == 0 else 'assistant', 'content': str(i)} for i in range(6)]))
        self.assertIn({'type': 'status', 'phase': 'compacting'}, events)
        self.assertEqual(self.wire[0]['messages'][-1]['content'], '当前问题')
        self.assertIn('历史摘要', str(self.wire[0]['messages']))
        self.assertEqual(events[-1]['result']['compaction'], compaction)
        self.assertTrue(events[-1]['result']['context']['compacted'])

    def test_anthropic_stream_http_error_retains_safe_details_no_retry(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(429, headers={'request-id': 'r-stream'}, json={
                'error': {'type': 'rate_limit_error', 'message': 'synthetic-secret rate limited'}})
        client = AnthropicClient('synthetic-secret', 'https://synthetic.invalid',
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.addCleanup(client.close)
        with self.assertRaises(Exception) as caught:
            drain(complete(client, 'claude-synthetic', [{'role': 'user', 'content': 'q'}], stream=True))
        detail = error_details(caught.exception)
        self.assertEqual(detail['http_status'], 429)
        self.assertEqual(detail['request_id'], 'r-stream')
        self.assertEqual(detail['upstream_code'], 'rate_limit_error')
        self.assertNotIn('synthetic-secret', detail['detail'])
        self.assertEqual(len(requests), 1)

    def anthropic(self, events, *, raw=None):
        content = raw if raw is not None else sse(events)
        client = AnthropicClient('synthetic-secret', 'https://synthetic.invalid', http_client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, content=content))))
        self.addCleanup(client.close)
        return client

    def ask(self, client, **options):
        return drain(complete(client, 'synthetic', [{'role': 'user', 'content': 'q'}], stream=True, **options))

    def test_anthropic_tool_call_without_arguments_is_an_empty_object(self):
        def tool_events(fragments):
            return [{'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'tool_use', 'id': 'c', 'name': 'get_note_content', 'input': {}}},
                    *[{'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'input_json_delta', 'partial_json': f}} for f in fragments],
                    {'type': 'message_delta', 'delta': {'stop_reason': 'tool_use'}}, {'type': 'message_stop'}]
        for fragments in ([''], []):
            _, (response, _) = self.ask(self.anthropic(tool_events(fragments)), tools=TOOLS)
            message = response.choices[0].message
            self.assertEqual(message.tool_calls[0].function.arguments, '{}')
            self.assertEqual(message.native[0]['input'], {})
        with self.assertRaises(Exception):
            self.ask(self.anthropic(tool_events(['', '{"a":'])), tools=TOOLS)

    def test_long_reasoning_emits_periodic_status_without_reasoning_text(self):
        clock = SimpleNamespace(now=0.0)
        def body(events):
            for event in events:
                clock.now += 4
                yield sse([event])
        thinking = {
            'openai-chat': [{'choices': [{'index': 0, 'delta': {'reasoning_content': '想'}}]}],
            'openai-responses': [{'type': 'response.reasoning_summary_text.delta', 'delta': '想'}],
            'anthropic': [{'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'thinking_delta', 'thinking': '想'}}],
            'gemini': [{'candidates': [{'index': 0, 'content': {'parts': [{'text': '想', 'thought': True}]}}]}]}
        for protocol, chunk in thinking.items():
            text = StreamEndTest.TEXT[protocol]
            start = [{'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'thinking', 'thinking': ''}}] if protocol == 'anthropic' else []
            events = [*start, *chunk * 10, *text, *StreamEndTest.MARKER[protocol]]
            http_client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, content=body(events))))
            client = (AnthropicClient('k', 'https://synthetic.invalid', http_client=http_client) if protocol == 'anthropic' else
                      GeminiClient('k', 'https://synthetic.invalid', http_client=http_client) if protocol == 'gemini' else
                      OpenAI(api_key='k', base_url='https://synthetic.invalid/v1', max_retries=0, http_client=http_client))
            client = ResponsesClient(client) if protocol == 'openai-responses' else client
            self.addCleanup(client.close)
            # Four seconds per upstream event: 10 before the text, or 13 with Anthropic's framing.
            for interval, expected in ((15, 3 if protocol == 'anthropic' else 2), (1000, 0)):
                with self.subTest(protocol=protocol, interval=interval), \
                     patch.object(reading_stream, 'time', SimpleNamespace(monotonic=lambda: clock.now)), \
                     patch.object(reading_stream, 'QUIET_STATUS_SECONDS', interval):
                    seen, _ = self.ask(client)
                    self.assertEqual(seen, [{'type': 'status', 'phase': 'generating'}] * expected
                                     + [{'type': 'delta', 'text': '完整答案'}])

    def test_silent_upstream_times_out_without_status(self):
        def body():
            yield sse([{'choices': [{'index': 0, 'delta': {'reasoning_content': '想'}}]}])
            raise httpx.ReadTimeout('silent')
        client = OpenAI(api_key='k', base_url='https://synthetic.invalid/v1', max_retries=0, http_client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=body()))))
        self.addCleanup(client.close)
        stream = complete(client, 'synthetic', [{'role': 'user', 'content': 'q'}], stream=True)
        with self.assertRaises(Exception) as caught:
            next(stream)
        self.assertEqual(caught.exception.details['kind'], 'timeout')

    def test_unicode_line_separators_inside_json_do_not_split_events(self):
        text = '一\u2028二\u2029三\u0085四'
        events = [{'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
                  {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': text}},
                  {'type': 'message_stop'}]
        for newline in (b'\n', b'\r\n', b'\r'):
            raw = sse(events).replace(b'\n', newline)
            # One byte per chunk also splits CRLF and multi-byte characters.
            for content in (raw, (raw[i:i + 1] for i in range(len(raw)))):
                deltas, (response, _) = self.ask(self.anthropic(None, raw=content))
                self.assertEqual(deltas, [{'type': 'delta', 'text': text}])
                self.assertEqual(visible_answer(response), text)

    def test_anthropic_null_cache_usage_counts_as_zero(self):
        events = [{'type': 'message_start', 'message': {'usage': {
                      'input_tokens': 5, 'cache_creation_input_tokens': None, 'cache_read_input_tokens': 2}}},
                  {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': '答'}},
                  {'type': 'message_stop'}]
        _, (_, usage) = self.ask(self.anthropic(events))
        self.assertEqual(usage['input_tokens'], 7)

    def test_chat_tool_calls_with_reused_or_missing_index(self):
        def call(name, arguments, **extra):
            return {'function': {**({'name': name} if name else {}), 'arguments': arguments}, **extra}
        two = [('get_note_content', '{}', 'a'), ('lookup_transcript', '{"keyword":"x"}', 'b')]
        cases = {
            'reused index': ([call(two[0][0], '{}', index=0, id='a'), call(two[1][0], '{"keyword"', index=0, id='b'),
                              call(None, ':"x"}', index=0)], two),
            'missing index': ([call(two[0][0], '{}', id='a'), call(two[1][0], '{"keyword"', id='b'),
                               call(None, ':"x"}')], two),
            'new id on every fragment': ([call(two[1][0], '{"keyword"', index=0, id='a'), call(None, ':"x"}', index=0, id='b')], two[1:]),
            'interleaved': ([call(two[1][0], '{"keyword"', index=1, id='b'), call(two[0][0], '{}', index=0, id='a'),
                             call(None, ':"x"}', index=1)], two),
        }
        for label, (deltas, expected) in cases.items():
            with self.subTest(label):
                events = [*[{'choices': [{'index': 0, 'delta': {'tool_calls': [d]}}]} for d in deltas],
                          {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}]}]
                _, (response, _) = self.ask(self.sdk(events), tools=TOOLS)
                self.assertEqual([(c.function.name, c.function.arguments, c.id)
                                  for c in response.choices[0].message.tool_calls], expected)


class StreamTailTest(unittest.TestCase):
    @staticmethod
    def chat(deltas):
        class Stream:
            response = httpx.Response(200, headers={'content-type': 'text/event-stream'})

            def __iter__(self):
                return iter({'choices': [{'index': 0, **choice}]} for choice in deltas)

            def close(self):
                self.response.close()

        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: Stream())))
        return drain(reading_stream._chat(client, 'test', [], {}, None))[1]

    @staticmethod
    def fragment(name, args, index, identifier):
        fn = {'arguments': args}
        if name:
            fn['name'] = name
        call = {'function': fn}
        if index is not None:
            call['index'] = index
        if identifier:
            call['id'] = identifier
        return {'delta': {'tool_calls': [call]}}

    def test_interleaved_stable_ids_take_precedence_over_index(self):
        for index in (None, 0):
            with self.subTest(index=index):
                response = self.chat([
                    self.fragment('first', '{', index, 'a'), self.fragment('second', '{', index, 'b'),
                    self.fragment(None, '"a":1}', index, 'a'), self.fragment(None, '"b":2}', index, 'b'),
                    {'delta': {}, 'finish_reason': 'tool_calls'}])
                calls = response.choices[0].message.tool_calls
                self.assertEqual([(c.id, c.function.name, c.function.arguments) for c in calls],
                                 [('a', 'first', '{"a":1}'), ('b', 'second', '{"b":2}')])

    def test_ambiguous_tool_fragment_is_rejected(self):
        for index in (None, 0):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, '归属'):
                self.chat([self.fragment('first', '{', index, 'a'), self.fragment('second', '{', index, 'b'),
                           self.fragment(None, '}', index, None), {'delta': {}, 'finish_reason': 'tool_calls'}])

    def test_call_without_arguments_does_not_block_the_next_one(self):
        for index in (None, 0):
            with self.subTest(index=index):
                response = self.chat([
                    self.fragment('list_folders', '', index, 'a'), self.fragment('search', '', index, 'b'),
                    self.fragment(None, '{"q":', index, None), self.fragment(None, '1}', index, None),
                    {'delta': {}, 'finish_reason': 'tool_calls'}])
                self.assertEqual([(c.id, c.function.name, c.function.arguments)
                                  for c in response.choices[0].message.tool_calls],
                                 [('a', 'list_folders', ''), ('b', 'search', '{"q":1}')])

    def test_marker_on_every_chunk_does_not_limit_later_pauses(self):
        def source():
            for text, pause in (('一', 0), ('二', 0), ('三', .3)):
                time.sleep(pause)
                yield text

        with patch.object(reading_stream, 'END_GRACE_SECONDS', .1):
            reader, seen = reading_stream._Upstream(SimpleNamespace()), []
            for text in reader.read(source()):
                seen.append(text)
                reader.content()
                reader.finish()
        self.assertEqual(seen, ['一', '二', '三'])

    def test_failed_close_does_not_discard_the_answer(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def source():
            yield 'answer'
            release.wait(5)

        response = SimpleNamespace(close=Mock(side_effect=RuntimeError('already closed')))
        with patch.object(reading_stream, 'END_GRACE_SECONDS', .1):
            reader, seen = reading_stream._Upstream(response), []
            for text in reader.read(source()):
                seen.append(text)
                reader.finish()
        self.assertEqual(seen, ['answer'])
        response.close.assert_called_once_with()

    def test_tool_id_alias_keeps_single_slot_compatible(self):
        response = self.chat([self.fragment('first', '{', None, 'a'), self.fragment(None, '"x":1', None, 'b'),
                              self.fragment(None, '}', None, 'c'), {'delta': {}, 'finish_reason': 'tool_calls'}])
        calls = response.choices[0].message.tool_calls
        self.assertEqual([(c.id, c.function.name, c.function.arguments) for c in calls],
                         [('c', 'first', '{"x":1}')])

    def test_chat_clean_eof_after_resumed_content_is_not_completion(self):
        for later in ({'content': 'more'}, {'reasoning_content': 'late'},
                      {'tool_calls': [{'id': 't', 'function': {'name': 'f', 'arguments': '{}'}}]}):
            with self.subTest(delta=later), self.assertRaisesRegex(ValueError, '完成标记'):
                self.chat([{'delta': {'content': 'first'}, 'finish_reason': 'stop'}, {'delta': later}])

    def test_grace_ends_blocked_response_without_touching_shared_connection(self):
        for version in (None, b'HTTP/2'):
            with self.subTest(version=version):
                entered, close, exited = threading.Event(), threading.Event(), threading.Event()
                class Body(httpx.SyncByteStream):
                    def __iter__(self):
                        yield b'first'
                        entered.set()
                        close.wait(2)
                        exited.set()

                    def close(self):
                        close.set()

                extensions = {}
                if version:
                    transport = Mock()
                    extensions = {'http_version': version, 'network_stream': transport}
                response = httpx.Response(200, stream=Body(), extensions=extensions)
                with patch.object(reading_stream, 'END_GRACE_SECONDS', .15):
                    reader = reading_stream._Upstream(response)
                    events = reader.read(response.iter_bytes())
                    try:
                        self.assertEqual(next(events), b'first')
                        reader.finish()
                        started = time.monotonic()
                        self.assertEqual(list(events), [])
                        if version:
                            transport.get_extra_info.assert_not_called()
                        self.assertLess(time.monotonic() - started, 1)
                        self.assertTrue(entered.is_set())
                        self.assertTrue(close.is_set())
                        self.assertTrue(exited.wait(1))
                    finally:
                        response.close()
                        events.close()


class StreamEndTest(unittest.TestCase):
    """Real sockets: how the connection ends decides whether a finished answer survives."""
    TEXT = {'openai-chat': [{'choices': [{'index': 0, 'delta': {'content': '完整答案'}}]}],
            'anthropic': [{'type': 'message_start', 'message': {'usage': {'input_tokens': 5}}},
                          {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
                          {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': '完整答案'}}],
            'openai-responses': [{'type': 'response.output_text.delta', 'delta': '完整答案'}],
            'gemini': [{'candidates': [{'index': 0, 'content': {'parts': [{'text': '完整答案'}]}}]}]}
    MARKER = {'openai-chat': [{'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]}],
              'anthropic': [{'type': 'message_stop'}],
              'openai-responses': [{'type': 'response.completed', 'response': responses_body(text_output('完整答案'))}],
              'gemini': [{'candidates': [{'index': 0, 'finishReason': 'STOP'}]}]}
    CHAT_USAGE = {'choices': [], 'usage': {'prompt_tokens': 7, 'completion_tokens': 1, 'total_tokens': 8}}

    def ask(self, protocol, body, ending, **options):
        """ending: 'reset' drops the connection, 'open' keeps it silent until the client leaves."""
        server = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(server.close)
        released = threading.Event()

        def serve():
            connection, _ = server.accept()
            with connection:
                request = b''
                while b'\r\n\r\n' not in request:
                    request += connection.recv(65536)
                head, rest = request.split(b'\r\n\r\n', 1)
                length = int(next(line.split(b':')[1] for line in head.split(b'\r\n') if line.lower().startswith(b'content-length')))
                while len(rest) < length:
                    rest += connection.recv(65536)
                connection.sendall(b'HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ntransfer-encoding: chunked\r\n\r\n'
                                   + f'{len(body):x}\r\n'.encode() + body + b'\r\n')
                if ending == 'open':
                    try:
                        connection.recv(1)
                    except OSError:
                        pass
                    released.set()

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        url = f'http://127.0.0.1:{server.getsockname()[1]}'
        http_client = httpx.Client(timeout=30, trust_env=False)
        if protocol == 'anthropic':
            client = AnthropicClient('synthetic-secret', url, http_client=http_client)
        elif protocol == 'gemini':
            client = GeminiClient('synthetic-secret', url, http_client=http_client)
        else:
            client = OpenAI(api_key='synthetic-secret', base_url=url + '/v1', max_retries=0, timeout=30, http_client=http_client)
            client = ResponsesClient(client) if protocol == 'openai-responses' else client
        self.addCleanup(client.close)
        try:
            with patch.object(reading_stream, 'END_GRACE_SECONDS', .2):
                return drain(complete(client, 'synthetic', [{'role': 'user', 'content': 'q'}], stream=True, **options))
        finally:
            if ending == 'open':
                self.assertTrue(released.wait(10))
            worker.join(10)

    def test_finished_answer_survives_a_broken_or_never_closed_connection(self):
        for protocol in self.TEXT:
            for ending in ('reset', 'open'):
                with self.subTest(protocol=protocol, ending=ending):
                    events, (response, _) = self.ask(protocol, sse(self.TEXT[protocol] + self.MARKER[protocol]), ending)
                    self.assertEqual([e['text'] for e in events], ['完整答案'])
                    self.assertEqual(visible_answer(response), '完整答案')

    def test_chat_done_marker_and_late_usage(self):
        for ending in ('reset', 'open'):
            with self.subTest(ending):
                _, (response, usage) = self.ask('openai-chat', sse([*self.TEXT['openai-chat'], *self.MARKER['openai-chat'], self.CHAT_USAGE])
                                                + b'data: [DONE]\n\n', ending)
                self.assertEqual(visible_answer(response), '完整答案')
                self.assertEqual((usage['input_tokens'], usage['estimated']), (7, False))

    def test_tool_round_keeps_its_arguments_when_the_server_never_closes(self):
        tool = {'type': 'tool_use', 'id': 'c', 'name': 'lookup_transcript', 'input': {}}
        delta = lambda text: {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'input_json_delta', 'partial_json': text}}
        call = lambda text, **extra: {'choices': [{'index': 0, 'delta': {'tool_calls': [{'index': 0, 'function': {'arguments': text, **extra}}]}}]}
        bodies = {
            'anthropic': [{'type': 'content_block_start', 'index': 0, 'content_block': tool}, delta('{"keyword":'), delta('"x"}'),
                          {'type': 'message_stop'}],
            'openai-chat': [call('{"keyword":', name='lookup_transcript'), call('"x"}'),
                            {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}]}],
            'openai-responses': [{'type': 'response.completed', 'response': responses_body([
                {'type': 'function_call', 'id': 'i', 'call_id': 'c', 'name': 'lookup_transcript', 'arguments': '{"keyword":"x"}'}])}],
        }
        for protocol, body in bodies.items():
            with self.subTest(protocol):
                _, (response, _) = self.ask(protocol, sse(body), 'open', tools=TOOLS)
                self.assertEqual(json.loads(response.choices[0].message.tool_calls[0].function.arguments), {'keyword': 'x'})

    def test_no_marker_unreliable_marker_and_error_events_still_fail(self):
        for protocol in self.TEXT:
            with self.subTest(protocol=protocol), self.assertRaises(Exception) as caught:
                self.ask(protocol, sse(self.TEXT[protocol]), 'reset')
            self.assertEqual(caught.exception.details['kind'], 'connection')
        marked = {'choices': [{'index': 0, 'delta': {'content': '半'}, 'finish_reason': 'stop'}]}
        with self.assertRaises(Exception):
            self.ask('openai-chat', sse([marked, marked]), 'reset')
        with self.assertRaises(Exception) as caught:
            self.ask('openai-chat', sse([*self.TEXT['openai-chat'], *self.MARKER['openai-chat'],
                                         {'error': {'message': 'late failure', 'type': 'server_error'}}]), 'open')
        self.assertIn('late failure', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
