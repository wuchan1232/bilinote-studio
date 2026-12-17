"""Normalize provider search evidence without interpreting prose URLs as citations."""
import hashlib
import re
from urllib.parse import urlsplit


_NATIVE_SEARCH_FAILURE_RE = re.compile(
    r'(?i)(?:web_search_options|web_search_20250305|deepseek_web_search|google_search|search_options'
    r'|web_search_error|原生搜索失败|当前协议尚未接入原生联网'
    r'|(?:web[ _-]?search|search[ _-]?tool|grounding).{0,40}(?:not support|unsupport|invalid|unknown|unrecognized|not allowed|disabled|unavailable|failed)'
    r'|(?:not support|unsupport|invalid|unknown|unrecognized|extra inputs are not permitted|does not support).{0,40}(?:web[ _-]?search|search_options|google_search|server_tool))'
)


def is_native_search_failure(exc, protocol='openai-chat'):
    """Identify upstream errors specifically caused by unsupported/failed native web search."""
    if exc is None:
        return False
    details = getattr(exc, 'details', None)
    status = details.get('http_status') if isinstance(details, dict) else None
    if status in (401, 402, 403, 429):
        return False
    parts = [str(exc or '')]
    if isinstance(details, dict):
        for key in ('detail', 'upstream_code', 'message', 'kind'):
            if details.get(key):
                parts.append(str(details[key]))
    text = ' '.join(parts)
    if _NATIVE_SEARCH_FAILURE_RE.search(text):
        return True
    # OpenAI-compatible gateways often return generic 400/422 "unknown/extra parameter" when
    # web_search_options is attached on openai-chat.
    if protocol == 'openai-chat' and status in (400, 422, 501) and re.search(
        r'(?i)(?:unknown|unrecognized|unexpected|unsupported|extra).{0,25}(?:field|param|argument|property|input)',
        text,
    ):
        return True
    return False


def sources(entries):
    result, seen = [], set()
    for item in entries:
        if not isinstance(item, dict):
            continue
        url = item.get('url')
        if not isinstance(url, str) or len(url) > 4096:
            continue
        try:
            parsed = urlsplit(url)
            parsed.port
        except ValueError:
            continue
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or url in seen:
            continue
        seen.add(url)
        result.append({'source_type': 'web', 'source_id': 'web-' + hashlib.sha256(url.encode()).hexdigest()[:16],
                       'url': url, 'title': str(item.get('title') or parsed.hostname)[:300],
                       'text': str(item.get('cited_text') or item.get('snippet') or '')[:1200]})
        if len(result) >= 30:
            break
    return result


def chat_sources(annotations):
    return sources(item.get('url_citation') or item for item in annotations
                   if isinstance(item, dict) and item.get('type') == 'url_citation')


def attach_chat_search(response):
    choices = getattr(response, 'choices', None) or []
    annotations = []
    if choices:
        for item in getattr(choices[0].message, 'annotations', None) or []:
            annotations.append(item.model_dump() if hasattr(item, 'model_dump') else item)
    response.web_sources = chat_sources(annotations)
    response.web_search_used = bool(response.web_sources)


def anthropic_search(blocks):
    calls = {b['id'] for b in blocks if b.get('type') == 'server_tool_use'
             and b.get('name') in ('web_search', 'deepseek_web_search', 'deepseek_read_url')
             and isinstance(b.get('id'), str) and b['id']}
    entries, used = [], False
    first_error = None
    for block in blocks:
        if block.get('type') == 'web_search_tool_result' and block.get('tool_use_id') in calls:
            content = block.get('content')
            if isinstance(content, dict) and content.get('type') == 'web_search_tool_result_error':
                code = content.get('error_code')
                if code == 'max_uses_exceeded':
                    first_error = first_error or code
                    continue
                from app.utils.ai_errors import ProtocolResponseError
                raise ProtocolResponseError({'type': 'web_search_error', 'code': code,
                                             'message': '服务商原生搜索失败：' + str(code or 'unknown')})
            if isinstance(content, list):
                if content and all(isinstance(item, dict) and item.get('type') == 'web_search_tool_result_error' for item in content):
                    code = content[0].get('error_code')
                    if code == 'max_uses_exceeded':
                        first_error = first_error or code
                        continue
                    from app.utils.ai_errors import ProtocolResponseError
                    raise ProtocolResponseError({'type': 'web_search_error', 'code': code,
                                                 'message': '服务商原生搜索失败：' + str(code or 'unknown')})
                used = True
                entries.extend(item for item in content if isinstance(item, dict) and item.get('type') == 'web_search_result')
        elif block.get('type') == 'web_fetch_tool_result' and block.get('tool_use_id') in calls:
            content = block.get('content')
            if isinstance(content, dict) and content.get('type') == 'web_fetch_result':
                used = True
                doc = content.get('content') if isinstance(content.get('content'), dict) else {}
                entries.append({'url': content.get('url'), 'title': doc.get('title') or content.get('title')})
        elif block.get('type') == 'text':
            entries.extend(item for item in block.get('citations') or []
                           if isinstance(item, dict) and item.get('type') == 'web_search_result_location')
    if first_error and not used:
        from app.utils.ai_errors import ProtocolResponseError
        raise ProtocolResponseError({'type': 'web_search_error', 'code': first_error,
                                     'message': '服务商原生搜索失败：' + str(first_error or 'unknown')})
    return used, sources(entries)
