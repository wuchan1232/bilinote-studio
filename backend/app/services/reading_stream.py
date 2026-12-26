"""True upstream deltas, normalized to the existing reading response shape."""
import json
import queue
import re
import socket
import threading
import time

import httpx

from app.services.protocol_clients import _dict, _response, _call, _responses_input, _anthropic_input, responses_options, anthropic_options
from app.utils.ai_errors import SafeAIError, error_details, ProtocolResponseError
from app.utils.protocol_response import require_sse, event_json
from app.utils.ai_errors import ResponseFormatError


# How long a server may stay silent after its completion marker. Late usage arrives within this.
END_GRACE_SECONDS = 5.0
# The UI gives up after 120 s without an event, although a model may still be reasoning.
QUIET_STATUS_SECONDS = 15.0


def _data(value):
    return value if isinstance(value, dict) else _dict(value)


def _request_id(stream):
    identifier = getattr(stream, '_request_id', None)
    if isinstance(identifier, str):
        return identifier
    headers = getattr(getattr(stream, 'response', None), 'headers', {})
    return headers.get('x-request-id') or headers.get('request-id')


def _track(upstream, cancellation):
    if cancellation is not None:
        from app.services.ai_client import close_client
        cancellation['stream_close'] = lambda: close_client(upstream)
        if cancellation.get('cancelled'):
            close_client(upstream)
            raise ValueError('流式请求已取消')


class _Upstream:
    """Drain optional trailing metadata after a credible terminal marker."""
    def __init__(self, upstream):
        self.response = getattr(upstream, 'response', upstream)
        self.ever_finished = self.finished = self.reliable = False
        self.deadline = None

    def content(self):
        self.finished = False
        self.deadline = None
        if self.ever_finished:
            # A relay that marked a partial chunk cannot turn a broken read into success.
            self.reliable = False

    def finish(self):
        if not self.ever_finished:
            self.reliable = True
        if self.reliable and not self.finished:
            # Without a credible marker a pause may be mid-answer; only the HTTP timeout ends it.
            self.deadline = time.monotonic() + END_GRACE_SECONDS
        self.ever_finished = self.finished = True

    def _close_tail(self):
        response = self.response
        ext = getattr(response, 'extensions', {})
        retired = sock = None
        try:
            # An active HTTP/1.1 response is not multiplexed, but its connection
            # may already have returned to the pool. Only wake a retired socket.
            if isinstance(response, httpx.Response) and ext.get('http_version') == b'HTTP/1.1':
                stream = ext.get('network_stream')
                try:
                    sock = stream.get_extra_info('socket')
                    if isinstance(sock, socket.socket):
                        retired = socket.socket(sock.family, sock.type, sock.proto,
                                                fileno=socket.dup(sock.fileno()))
                except (AttributeError, OSError, ValueError):
                    pass
            close = getattr(response, 'close', None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass  # The answer is already complete.
        finally:
            if retired is not None:
                try:
                    if sock.fileno() == -1:
                        retired.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                finally:
                    retired.close()

    def read(self, source):
        iterator = iter(source)
        demand, result = queue.SimpleQueue(), queue.SimpleQueue()
        worker = None

        def pull():
            while demand.get():
                try:
                    item = next(iterator)
                except BaseException as exc:
                    result.put((False, exc))
                    return
                result.put((True, item))

        try:
            while True:
                try:
                    if worker is None and not self.finished:
                        item = next(iterator)
                    else:
                        # Start just once and only pull on demand: closing a generator
                        # between visible deltas must not consume the next upstream event.
                        if worker is None:
                            worker = threading.Thread(target=pull, daemon=True)
                            worker.start()
                        try:
                            remaining = None if self.deadline is None else self.deadline - time.monotonic()
                            if remaining is not None and remaining <= 0:
                                raise queue.Empty
                            demand.put(True)
                            ok, item = result.get(timeout=remaining)
                        except queue.Empty:
                            self._close_tail()
                            return
                        if not ok:
                            raise item
                except StopIteration:
                    return
                except httpx.TransportError:
                    if self.reliable:
                        return
                    raise
                yield item
        finally:
            if worker is not None:
                demand.put(False)


def _sse_events(response):
    """Decode SSE data frames. httpx iter_lines() also splits on U+2028, U+2029 and
    U+0085, which may appear unescaped inside JSON strings."""
    lines = []
    def text_lines():
        buffer = ''
        for text in response.iter_text():
            # A trailing CR may be the first half of CRLF; wait for the next chunk.
            *complete, buffer = re.split(r'\r\n|\n|\r(?!\Z)', buffer + text)
            yield from complete
        yield buffer.rstrip('\r')
    for line in text_lines():
        if not line:
            if lines:
                yield event_json('\n'.join(lines), response)
                lines.clear()
        elif line.startswith('data:'):
            lines.append(line[5:].lstrip())
    if lines:
        yield event_json('\n'.join(lines), response)


def _tool_slot(calls, call):
    """Prefer a known identity, then a unique wire index, never arrival order."""
    index, identifier = call.get('index'), call.get('id')
    named = bool((call.get('function') or {}).get('name'))
    if identifier:
        for slot in calls:
            if identifier in slot['ids']:
                return slot
    candidates = [s for s in calls if index is None or s['wire_index'] == index]
    if not candidates and not named and identifier and len(calls) == 1:
        candidates = calls
    if named and identifier:
        candidates = [s for s in candidates if not s['ids']]
    if len(candidates) > 1:
        if not named:
            # A completed JSON object needs no more argument bytes. Preserve
            # sequential, unindexed relays only when one call remains unfinished.
            def complete(slot):
                args = slot['arguments'].strip()
                if not args:
                    # Superseded before any argument arrived: a call without arguments.
                    return slot is not calls[-1]
                if not args.endswith('}'):
                    return False
                try:
                    return isinstance(json.loads(args), dict)
                except ValueError:
                    return False
            candidates = [s for s in candidates if not complete(s)]
        if len(candidates) != 1:
            raise ValueError('工具调用参数分片归属不明确')
    if candidates:
        return candidates[0]
    slot = {'wire_index': index, 'index': len(calls) if index is None else index,
            'ids': set(), 'id': '', 'name': '', 'arguments': ''}
    calls.append(slot)
    return slot


def _chat(client, model, messages, options, cancellation):
    try:
        upstream = client.chat.completions.create(model=model, messages=[_dict(m) for m in messages], stream=True,
                                                 stream_options={'include_usage': True}, **options)
    except TypeError:
        raise ValueError('当前 SDK 不支持 Chat Completions 流式参数；未重试，请关闭流式或更新开发依赖') from None
    text, calls, count, reason = [], [], None, 'stop'
    annotations = []
    reasoning_parts, reasoning_seen = [], False
    usage = {}
    try:
        _track(upstream, cancellation)
        require_sse(getattr(upstream, 'response', None))
        reader = _Upstream(upstream)
        for chunk in reader.read(upstream):
            data = _data(chunk)
            if data.get('error'):
                raise ProtocolResponseError(data['error'], request_id=_request_id(upstream))
            if data.get('usage'):
                count = data['usage'].get('prompt_tokens')
                usage.update(data['usage'])
            for choice in data.get('choices') or []:
                if choice.get('index', 0) != 0:
                    continue
                delta = choice.get('delta') or {}
                if delta.get('content') or delta.get('tool_calls') or delta.get('reasoning_content'):
                    reader.content()
                    reason = None
                if choice.get('finish_reason'):
                    reason = choice['finish_reason']
                    reader.finish()
                if isinstance(delta.get('reasoning_content'), str):
                    reasoning_seen = True
                    reasoning_parts.append(delta['reasoning_content'])
                annotations.extend(delta.get('annotations') or [])
                annotations.extend((choice.get('message') or {}).get('annotations') or [])
                if delta.get('content'):
                    text.append(delta['content'])
                    yield {'type': 'delta', 'text': delta['content']}
                for call in delta.get('tool_calls') or []:
                    acc = _tool_slot(calls, call)
                    if call.get('id'):
                        acc['ids'].add(call['id'])
                        acc['id'] = call['id']
                    function = call.get('function') or {}
                    acc['name'] += function.get('name') or ''
                    acc['arguments'] += function.get('arguments') or ''
            yield None
        if not reader.finished:
            raise ValueError('流式连接提前结束，未收到完成标记')
        response = _response(''.join(text), [_call(c['id'], c['name'], c['arguments']) for c in sorted(calls, key=lambda c: c['index'])], count, reason,
                             raw_usage=usage, request_id=_request_id(upstream))
        from app.services.native_search import chat_sources
        response.web_sources = chat_sources(annotations)
        if reasoning_seen:
            # Some Chat-compatible thinking models require this provider artifact
            # on subsequent tool rounds. It is never emitted as visible text.
            response.choices[0].message.reasoning_content = ''.join(reasoning_parts)
        response.web_search_used = bool(response.web_sources)
        return response
    except json.JSONDecodeError:
        raise ResponseFormatError('sse-json', 'invalid-json', request_id=_request_id(upstream)) from None
    finally:
        upstream.close()


def _responses(client, model, messages, options, cancellation):
    kwargs = responses_options(model, messages, options)
    kwargs['stream'] = True
    try:
        upstream = client.client.responses.create(**kwargs)
    except TypeError:
        raise ValueError('当前 SDK 不支持 Responses 流式参数；未重试，请关闭流式或更新开发依赖') from None
    final = None
    try:
        _track(upstream, cancellation)
        require_sse(getattr(upstream, 'response', None))
        reader = _Upstream(upstream)
        for event in reader.read(upstream):
            data = _data(event)
            kind = data.get('type')
            if kind == 'response.output_text.delta':
                yield {'type': 'delta', 'text': data.get('delta') or ''}
            elif kind in ('response.web_search_call.in_progress', 'response.web_search_call.searching'):
                yield {'type': 'status', 'phase': 'searching'}
            elif kind in ('error', 'response.failed'):
                failed = data.get('response') or data
                raise ProtocolResponseError(failed.get('error') or failed, request_id=_request_id(upstream))
            elif kind in ('response.completed', 'response.incomplete'):
                final = data['response']
                reader.finish()
                if not any(item.get('type') == 'function_call' for item in final.get('output') or []):
                    break  # A tool round drains the stream so the next request reuses the connection.
            yield None
        if final is None:
            raise ValueError('Responses 流式连接提前结束，未收到完成标记')
        native = final.get('output') or []
        text, calls = [], []
        for item in native:
            if item.get('type') == 'message':
                text.extend(b['text'] for b in item.get('content', []) if b.get('type') == 'output_text')
            elif item.get('type') == 'function_call':
                calls.append(_call(item['call_id'], item['name'], item['arguments']))
        reason = 'length' if (final.get('incomplete_details') or {}).get('reason') == 'max_output_tokens' else 'content_filter' if final.get('status') == 'incomplete' else 'stop'
        return _response(''.join(text), calls, (final.get('usage') or {}).get('input_tokens'), reason, native,
                         final.get('usage'), _request_id(upstream), final.get('reasoning'))
    except json.JSONDecodeError:
        raise ResponseFormatError('sse-json', 'invalid-json', request_id=_request_id(upstream)) from None
    finally:
        upstream.close()


def _anthropic(client, model, messages, options, cancellation):
    payload = anthropic_options(model, messages, options,
                                deepseek=getattr(client, 'bilinote_official_deepseek', False) is True)
    payload['stream'] = True
    blocks, arguments, count, reason = {}, {}, None, 'stop'
    usage = {}
    with client.client.stream('POST', client.url, headers={'x-api-key': client.api_key,
            'anthropic-version': '2023-06-01', 'content-type': 'application/json'}, json=payload) as upstream:
        _track(upstream, cancellation)
        if upstream.is_error:
            upstream.read()
        upstream.raise_for_status()
        require_sse(upstream)
        request_id = upstream.headers.get('request-id') or upstream.headers.get('x-request-id')
        reader = _Upstream(upstream)
        for data in reader.read(_sse_events(upstream)):
            kind = data.get('type')
            if kind == 'error':
                raise ProtocolResponseError(data.get('error') or data, request_id=upstream.headers.get('request-id'),
                                            status_code=upstream.status_code)
            if kind == 'message_start':
                usage.update(data['message'].get('usage') or {})
                value = usage.get('input_tokens')
                if type(value) is int:
                    count = value + (usage.get('cache_creation_input_tokens') or 0) + (usage.get('cache_read_input_tokens') or 0)
            elif kind == 'content_block_start':
                blocks[data['index']] = dict(data['content_block'])
                if data['content_block'].get('type') == 'server_tool_use' and data['content_block'].get('name') in ('web_search', 'deepseek_web_search', 'deepseek_read_url'):
                    yield {'type': 'status', 'phase': 'searching'}
            elif kind == 'content_block_delta':
                index, delta = data['index'], data['delta']
                if delta['type'] == 'text_delta':
                    fragment = delta.get('text') or ''
                    blocks[index]['text'] = blocks[index].get('text', '') + fragment
                    yield {'type': 'delta', 'text': fragment}
                elif delta['type'] == 'input_json_delta':
                    arguments[index] = arguments.get(index, '') + delta.get('partial_json', '')
                elif delta['type'] == 'thinking_delta':
                    blocks[index]['thinking'] = blocks[index].get('thinking', '') + delta.get('thinking', '')
                elif delta['type'] == 'signature_delta':
                    blocks[index]['signature'] = blocks[index].get('signature', '') + delta.get('signature', '')
                elif delta['type'] == 'citations_delta':
                    blocks[index].setdefault('citations', []).append(delta.get('citation') or {})
            elif kind == 'message_delta':
                usage.update(data.get('usage') or {})
                stop = data.get('delta', {}).get('stop_reason')
                reason = 'length' if stop == 'max_tokens' else 'content_filter' if stop == 'refusal' else 'stop'
            elif kind == 'message_stop':
                reader.finish()
                if not any(block['type'] == 'tool_use' for block in blocks.values()):
                    break
            yield None
        if not reader.finished:
            raise ValueError('Anthropic 流式连接提前结束，未收到完成标记')
    native, text, calls = [], [], []
    for index, block in sorted(blocks.items()):
        # A call without arguments streams only an empty partial_json; its input stays {}.
        if block['type'] in ('server_tool_use', 'tool_use'):
            block['input'] = json.loads(arguments[index]) if arguments.get(index) else block.get('input') or {}
        if block['type'] == 'tool_use':
            calls.append(_call(block['id'], block['name'], json.dumps(block.get('input') or {}, ensure_ascii=False)))
        elif block['type'] == 'text':
            text.append(block.get('text', ''))
        native.append(block)
    return _response(''.join(text), calls, count, reason, native, usage, request_id)


def stream_completion(client, model, messages, options, estimate, limit, protocol, cancellation=None):
    if protocol == 'gemini':
        from app.services.gemini_client import gemini_stream
        iterator = gemini_stream(client, model, messages, options, cancellation)
    else:
        iterator = {'openai-chat': _chat, 'openai-responses': _responses, 'anthropic': _anthropic}[protocol](client, model, messages, options, cancellation)
    try:
        # The protocol readers yield None for each upstream event, visible or not.
        sent = time.monotonic()
        while True:
            try:
                event = next(iterator)
            except StopIteration as done:
                response = done.value
                break
            if event is None:
                if time.monotonic() - sent < QUIET_STATUS_SECONDS:
                    continue
                event = {'type': 'status', 'phase': 'generating'}
            sent = time.monotonic()
            yield event
    except Exception as exc:
        raise SafeAIError(error_details(exc, protocol, getattr(client, 'api_key', None))) from None
    finally:
        iterator.close()
        if cancellation is not None:
            cancellation.pop('stream_close', None)
    count = getattr(response.usage, 'prompt_tokens', None)
    measured = type(count) is int and count >= 0
    return response, {'input_tokens': count if measured else estimate, 'estimated': not measured,
                      'limit': limit, 'warning': bool(measured and count > limit), 'upstream_protocol': protocol}
