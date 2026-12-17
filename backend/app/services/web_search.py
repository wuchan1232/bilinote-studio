"""Opt-in external search, independent of model-native web tools."""
import json
import hashlib
import os
import re
import threading
import ipaddress
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, unquote

import httpx

SETTINGS_PATH = Path('data') / 'web_search.json'
LOCK = threading.RLock()
TAVILY_BASE_URL = 'https://api.tavily.com'
DEEPSEEK_SEARCH_BASE_URL = 'https://api.deepseek.com/v1/tools/search'
SUPPORTED_PROVIDERS = ('searxng', 'tavily', 'deepseek')


def _fallback_path():
    return SETTINGS_PATH.with_name('web_search_fallbacks.json')


def _fallback_key(provider_id, model_name, protocol='openai-chat'):
    return json.dumps([str(provider_id or ''), str(model_name or ''), str(protocol or 'openai-chat')], ensure_ascii=False)


def _read_fallbacks():
    path = _fallback_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_fallbacks(data):
    path = _fallback_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)


def is_native_search_fallback(provider_id, model_name, protocol='openai-chat'):
    if not provider_id or not model_name:
        return False
    with LOCK:
        record = _read_fallbacks().get(_fallback_key(provider_id, model_name, protocol))
    return isinstance(record, dict) and record.get('fallback_to_external') is True


def mark_native_search_fallback(provider_id, model_name, protocol='openai-chat', reason=''):
    if not provider_id or not model_name:
        return
    key = _fallback_key(provider_id, model_name, protocol)
    with LOCK:
        data = _read_fallbacks()
        data[key] = {
            'provider_id': str(provider_id),
            'model_name': str(model_name),
            'protocol': str(protocol or 'openai-chat'),
            'fallback_to_external': True,
            'reason': str(reason or '')[:240],
            'updated_at': datetime.now(timezone.utc).isoformat(),
        }
        _write_fallbacks(data)


def clear_native_search_fallback(provider_id, model_name, protocol='openai-chat'):
    if not provider_id or not model_name:
        return False
    key = _fallback_key(provider_id, model_name, protocol)
    with LOCK:
        data = _read_fallbacks()
        if key not in data:
            return False
        data.pop(key, None)
        _write_fallbacks(data)
    return True


def should_auto_fallback_to_external(provider_id, model_name, protocol='openai-chat'):
    if not provider_id or not model_name:
        return False
    if is_native_search_fallback(provider_id, model_name, protocol):
        return True
    try:
        from app.services import model_capabilities
        caps = model_capabilities.get_capabilities(provider_id, model_name, protocol or 'openai-chat')
        if not caps.get('stale'):
            ws = (caps.get('features') or {}).get('web_search') or {}
            if ws.get('status') == 'unsupported':
                return True
    except Exception:
        pass
    return False


def resolve_effective_search_mode(provider_id, model_name, protocol, web_search_enabled, requested_mode):
    """Resolve effective search mode, persistently routing known-failing native models to external search."""
    mode = requested_mode or 'native'
    if not web_search_enabled or mode != 'native':
        return mode, False
    if available() and should_auto_fallback_to_external(provider_id, model_name, protocol):
        return 'external', True
    return 'native', False


def _inherited_deepseek_key():
    try:
        from app.services.deepseek_official import get_official_deepseek_provider
        provider = get_official_deepseek_provider()
        return str(provider.get('api_key') or '').strip() if provider else ''
    except Exception:
        return ''


def _provider_ready(provider, profile):
    if not isinstance(profile, dict) or not profile.get('base_url'):
        return False
    if provider == 'searxng':
        return True
    if provider == 'tavily':
        return bool(profile.get('api_key') and profile.get('base_url') == TAVILY_BASE_URL)
    if provider == 'deepseek':
        return bool(profile.get('base_url') == DEEPSEEK_SEARCH_BASE_URL and (profile.get('api_key') or _inherited_deepseek_key()))
    return False


def _store():
    with LOCK:
        exists = SETTINGS_PATH.exists()
        value = json.loads(SETTINGS_PATH.read_text(encoding='utf-8')) if exists else {}
        profiles = {name: {'base_url': '', 'api_key': ''} for name in SUPPORTED_PROVIDERS}
        profiles['tavily']['base_url'] = TAVILY_BASE_URL
        profiles['deepseek']['base_url'] = DEEPSEEK_SEARCH_BASE_URL
        default_provider = 'deepseek' if (not exists and _inherited_deepseek_key()) else 'searxng'
        provider = value.get('provider', default_provider)
        if value.get('schema_version') == 2:
            for name in profiles:
                profile = value.get('profiles', {}).get(name, {})
                profiles[name] = {key: profile.get(key, profiles[name][key]) for key in ('base_url', 'api_key')}
        elif value and provider in profiles:
            profiles[provider] = {key: value.get(key, profiles[provider][key]) for key in ('base_url', 'api_key')}
        # External search is enabled by default (UI toggle removed). Legacy files that were
        # toggled off before the toggle removal automatically become enabled unless explicitly
        # disabled via API (`explicit_disabled: True`).
        if not exists:
            enabled = True
        elif value.get('explicit_disabled') is True:
            enabled = bool(value.get('enabled', False))
        elif 'enabled' in value:
            enabled = True if value.get('schema_version') == 2 and value.get('enabled') is False else bool(value.get('enabled', True))
        else:
            enabled = True
        return {'schema_version': 2, 'enabled': enabled,
                'explicit_disabled': bool(value.get('explicit_disabled', False)),
                'provider': provider, 'profiles': profiles}


def _settings():
    value = _store()
    return {'enabled': value['enabled'], 'provider': value['provider'],
            **value['profiles'].get(value['provider'], {'base_url': '', 'api_key': ''})}


def settings():
    value = _store()
    profiles = {name: {**profile, 'api_key': '********' if profile['api_key'] else ''}
                for name, profile in value['profiles'].items()}
    ready_map = {name: _provider_ready(name, profile) for name, profile in value['profiles'].items()}
    return {'enabled': value['enabled'], 'provider': value['provider'],
            **profiles.get(value['provider'], {'base_url': '', 'api_key': ''}),
            'profiles': profiles,
            'ready': bool(value['enabled'] and ready_map.get(value['provider'], False)),
            'provider_ready': ready_map,
            'deepseek_inherited': bool(_inherited_deepseek_key())}


def available():
    value = _settings()
    if not value['enabled']:
        return False
    return _provider_ready(value['provider'], value)


def page_read_available():
    return available()


def public_page_url(url, secrets=()):
    if not isinstance(url, str) or len(url) > 4000 or any(c.isspace() for c in url) or '\\' in url:
        raise ValueError('网页地址必须为公开 HTTP(S) 地址')
    sanitize_search_query(unquote(url), secrets)
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower().rstrip('.')
    if (parsed.scheme not in ('http', 'https') or not host or parsed.username or parsed.password
            or parsed.port not in (None, 80, 443) or '.' not in host
            or host.endswith(('.localhost', '.local', '.internal', '.test', '.invalid'))):
        raise ValueError('只允许读取公开网页，不接受本地地址或凭据')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if all(part.isdigit() for part in host.split('.')) or host.startswith('0x'):
            raise ValueError('不接受非常规 IP 地址') from None
    else:
        if (not address.is_global or address.is_multicast or address.is_unspecified
                or address.is_reserved or address.is_loopback or address.is_link_local):
            raise ValueError('不接受私有或保留 IP 地址')
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or '/', parsed.query, ''))


def read_web_page(url, cancellation=None):
    from app.services.web_page import read_page
    store = _store()
    secrets = tuple(profile['api_key'] for profile in store['profiles'].values())
    return read_page(url, secrets=secrets, cancellation=cancellation)



def _profile(provider, base_url, api_key, previous):
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError('不支持的外部检索服务')
    base_url = base_url.strip().rstrip('/')
    if provider == 'tavily':
        if base_url not in ('', TAVILY_BASE_URL, TAVILY_BASE_URL + '/search'):
            raise ValueError('Tavily 只能使用官方地址 https://api.tavily.com')
        base_url = TAVILY_BASE_URL
    elif provider == 'deepseek':
        if base_url not in ('', 'https://api.deepseek.com', 'https://api.deepseek.com/v1', DEEPSEEK_SEARCH_BASE_URL):
            raise ValueError('DeepSeek Search 只能使用官方地址 https://api.deepseek.com/v1/tools/search')
        base_url = DEEPSEEK_SEARCH_BASE_URL
    if base_url:
        parts = urlsplit(base_url)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError('检索服务地址必须是 HTTP(S) 地址，不能包含密钥、查询参数或片段')
        parts.port
    if api_key == '********':
        api_key = previous['api_key']
    elif '*' in api_key:
        raise ValueError('请填写完整检索密钥，或保留原掩码')
    return {'base_url': base_url, 'api_key': api_key.strip()}


def _validate_active(value):
    provider = value['provider']
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError('不支持的外部检索服务')
    profile = value['profiles'][provider]
    if value['enabled']:
        _profile(provider, profile['base_url'], profile['api_key'], profile)
        if provider == 'tavily' and (profile['base_url'] != TAVILY_BASE_URL or not profile['api_key']):
            raise ValueError('请先填写 Tavily API Key，再启用外部检索')
        if provider == 'deepseek' and (profile['base_url'] != DEEPSEEK_SEARCH_BASE_URL or not (profile['api_key'] or _inherited_deepseek_key())):
            raise ValueError('请先启用官方 DeepSeek 模型服务商，或填写 DeepSeek API Key')
        if not profile['base_url']:
            raise ValueError('请先填写支持 JSON 搜索的 SearXNG 地址')


def _write(value, *, validate_active=True):
    if validate_active:
        _validate_active(value)
    # Keep the active flat configuration readable by earlier backend releases.
    value.update(value['profiles'][value['provider']])
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS_PATH.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, SETTINGS_PATH)


def save_settings(enabled, base_url, api_key='********', provider='searxng'):
    with LOCK:
        value = _store()
        value['profiles'][provider] = _profile(provider, base_url, api_key, value['profiles'].get(provider, {}))
        value.update(enabled=bool(enabled), explicit_disabled=not bool(enabled), provider=provider)
        _write(value)
    return settings()


def save_profile(provider, base_url, api_key='********'):
    with LOCK:
        value = _store()
        value['profiles'][provider] = _profile(provider, base_url, api_key, value['profiles'].get(provider, {}))
        _write(value, validate_active=(provider == value['provider']))
    return settings()


def save_selection(**changes):
    if not changes or any(key not in ('enabled', 'provider') or val is None for key, val in changes.items()):
        raise ValueError('请提供外部检索开关或服务')
    with LOCK:
        value = _store()
        if 'enabled' in changes:
            changes = {**changes, 'explicit_disabled': not bool(changes['enabled'])}
        value.update(changes)
        _write(value)
    return settings()


def sanitize_search_query(query, secrets=()):
    if not isinstance(query, str) or not query.strip() or len(query) > 4000:
        raise ValueError('检索问题必须为 1–4000 字，不发送整段上下文')
    if any(isinstance(secret, str) and secret and secret in query for secret in secrets) or re.search(r'(?i)\bsk-[\w-]{8,}|\bBearer\s+\S+|(?:api[_ -]?key|authorization|cookie|access[_ -]?token)\s*[:=]', query):
        raise ValueError('检索问题可能包含密钥或凭据，请移除后再联网')
    return query.strip()


def search_web(query):
    store = _store()
    value = {'enabled': store['enabled'], 'provider': store['provider'],
             **store['profiles'].get(store['provider'], {'base_url': '', 'api_key': ''})}
    if not value['enabled'] or not value['base_url']:
        raise ValueError('尚未配置外部检索服务，请在模型与 API 中设置，或使用已支持的原生联网')
    if value['provider'] not in SUPPORTED_PROVIDERS:
        raise ValueError('不支持的外部检索服务')
    tavily = value['provider'] == 'tavily'
    deepseek = value['provider'] == 'deepseek'
    effective_key = value['api_key']
    if tavily and value['base_url'] != TAVILY_BASE_URL:
        raise ValueError('Tavily 只能使用官方地址 https://api.tavily.com')
    if tavily and not effective_key:
        raise ValueError('请先填写 Tavily API Key，再启用外部检索')
    if deepseek:
        if value['base_url'] != DEEPSEEK_SEARCH_BASE_URL:
            raise ValueError('DeepSeek Search 只能使用官方地址 https://api.deepseek.com/v1/tools/search')
        effective_key = effective_key or _inherited_deepseek_key()
        if not effective_key:
            raise ValueError('请先启用官方 DeepSeek 模型服务商，或填写 DeepSeek API Key')
    known_secrets = tuple(
        key for key in [*(profile['api_key'] for profile in store['profiles'].values()), effective_key] if key
    )
    query = sanitize_search_query(query, known_secrets)
    if deepseek:
        endpoint = DEEPSEEK_SEARCH_BASE_URL
    else:
        endpoint = value['base_url'] if value['base_url'].endswith('/search') else value['base_url'] + '/search'
    headers = {'Accept': 'application/json'}
    if effective_key:
        headers['Authorization'] = 'Bearer ' + effective_key
    if tavily:
        request_options = {'json': {'query': query, 'search_depth': 'basic', 'auto_parameters': False,
                                    'max_results': 6, 'topic': 'general', 'include_answer': False,
                                    'include_raw_content': False, 'include_images': False}}
    elif deepseek:
        # DeepSeek Search API enforces a 128-character query limit.
        request_options = {'json': {'query': query[:128], 'count': 6, 'need_content': False}}
    else:
        request_options = {'params': {'q': query, 'format': 'json'}}
    is_post = tavily or deepseek
    provider_label = 'Tavily' if tavily else 'DeepSeek Search' if deepseek else 'SearXNG'
    try:
        with httpx.Client(timeout=25.0, follow_redirects=False) as client:
            with client.stream('POST' if is_post else 'GET', endpoint, headers=headers, **request_options) as response:
                payload = bytearray()
                for chunk in response.iter_bytes():
                    payload.extend(chunk)
                    if len(payload) > 2 * 1024 * 1024:
                        raise ValueError('检索服务响应过大')
                # Bound error bodies too, while retaining status and request ID.
                if response.is_error:
                    bounded_response = httpx.Response(response.status_code, headers=response.headers,
                                                      content=bytes(payload), request=response.request)
                    bounded_response.raise_for_status()
                response.raise_for_status()
        data = json.loads(payload)
        if not isinstance(data, dict) or not isinstance(data.get('results'), list):
            raise ValueError('检索服务没有返回 ' + provider_label + ' JSON results')
        sources, seen = [], set()
        for item in data['results']:
            if not isinstance(item, dict):
                continue
            url = item.get('url', '')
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
            raw_text = item.get('summary') or item.get('snippet') or item.get('content') or '' if deepseek else (item.get('content') or '')
            sources.append({'source_type': 'web', 'source_id': 'web-' + hashlib.sha256(url.encode()).hexdigest()[:16], 'url': url,
                            'title': str(item.get('title') or parsed.hostname)[:300],
                            'text': re.sub('<[^>]*>', '', str(raw_text))[:1500]})
            if len(sources) == 6:
                break
        if not sources:
            raise ValueError('外部检索没有返回可引用的结果，本次未假装联网成功')
        return sources
    except Exception as exc:
        from app.utils.ai_errors import SafeAIError, error_details
        details = error_details(exc, 'external-search', effective_key)
        if tavily:
            messages = {401: 'Tavily API Key 无效，请检查检索密钥',
                        429: 'Tavily 请求过于频繁，请稍后手动重试',
                        432: 'Tavily 套餐额度已用完，请检查额度或等待重置',
                        433: 'Tavily 按量付费额度已用完，请检查账户额度'}
            if details['http_status'] in messages:
                details['detail'] = messages[details['http_status']]
        elif deepseek:
            messages = {401: 'DeepSeek API Key 无效，请检查官方密钥配置',
                        402: 'DeepSeek 账户余额不足，请充值后重试',
                        429: 'DeepSeek 检索请求过于频繁，请稍后重试'}
            if details['http_status'] in messages:
                details['detail'] = messages[details['http_status']]
        raise SafeAIError(details) from None
