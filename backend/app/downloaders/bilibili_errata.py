"""Opt-in, best-effort first-party errata hints. No remote data is authoritative."""
import json
import logging
import math
import re
import time
import zlib
from collections import defaultdict
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

_LOG = logging.getLogger(__name__)
_SIGNAL = re.compile(r'勘误|更正|纠正|说错了|口误|不是|新版|过时|废弃|deprecated|已改|注意|坑|报错|bug|解决|兼容性|版本', re.I)
_NOISE = re.compile(r'哈哈哈|打卡|三连|币了|催更|前面高能|下次一定|来了来了|完结撒花')
_API = 'https://api.bilibili.com'
_LIMIT = 2 * 1024 * 1024


def _empty():
    return dict(text='', comment_count=0, danmaku_count=0, hot_timestamps=[])


def _clean(item, key):
    value = item.get(key) or item.get('content')
    if not isinstance(value, str):
        return ''
    text = ' '.join(value[:512].split())
    return text if len(text) >= 6 and not _NOISE.search(text) else ''


def extract_errata_context(comments: list[dict], danmakus: list[dict], *, max_chars: int = 2400) -> dict:
    if max_chars <= 0:
        return _empty()
    ranked = {}
    for row in comments:
        if not isinstance(row, dict):
            continue
        text = _clean(row, 'message')
        try:
            likes = int(row.get('like', row.get('likes', 0)) or 0)
        except (TypeError, ValueError, OverflowError):
            likes = 0
        top, signal = bool(row.get('is_top')), bool(_SIGNAL.search(text))
        if text and (top or likes >= 20 or signal):
            ranked[text] = max(ranked.get(text, ()), (top, signal, likes))
    groups = defaultdict(dict)
    for row in danmakus:
        if not isinstance(row, dict):
            continue
        text = _clean(row, 'text')
        try:
            t = float(row.get('time'))
        except (TypeError, ValueError, OverflowError):
            continue
        if text and 0 <= t < 864000:
            groups[int(t) // 15 * 15][text] = bool(_SIGNAL.search(text))
    out = _empty()
    parts = []
    remaining = max_chars
    def add(line):
        nonlocal remaining
        if remaining <= 0:
            return False
        parts.append(line[:remaining])
        remaining -= len(parts[-1]) + 1
        return True
    for text in sorted(ranked, key=ranked.get, reverse=True):
        if not add(('置顶评论：' if ranked[text][0] else '评论区：') + text):
            break
        out['comment_count'] += 1
    for t, group in sorted(groups.items()):
        if len(group) < 3 and not any(group.values()):
            continue
        for text in sorted(group, key=group.get, reverse=True)[:4]:
            if not add(f'{t // 60:02d}:{t % 60:02d} 处弹幕集中提示：{text}'):
                break
            if not out['hot_timestamps'] or out['hot_timestamps'][-1] != t:
                out['hot_timestamps'].append(t)
            out['danmaku_count'] += 1
        if remaining <= 0:
            break
    out['text'] = '\n'.join(parts)
    return out


def _decode(data):
    if len(data) > _LIMIT:
        raise ValueError
    if data.lstrip().startswith((b'<', b'{', b'\xef\xbb\xbf')):
        return data.decode('utf-8-sig')
    for bits in (31, 15, -15):
        try:
            decoder = zlib.decompressobj(bits)
            plain = decoder.decompress(data, _LIMIT + 1)
        except zlib.error:
            continue
        if not decoder.eof or decoder.unused_data or len(plain) > _LIMIT:
            raise ValueError
        return plain.decode('utf-8-sig')
    raise ValueError


def _identifier(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or parsed.netloc.lower() not in {
            'www.bilibili.com', 'm.bilibili.com', 'bilibili.com'}:
        raise ValueError
    match = re.fullmatch(r'/video/(BV[a-zA-Z0-9]{1,40}|av[0-9]{1,18})/?', parsed.path)
    if not match:
        raise ValueError
    value = match[1]
    page = int(parse_qs(parsed.query, max_num_fields=100).get('p', ['1'])[0])
    if page < 1:
        raise ValueError
    return ({'bvid': value} if value.startswith('BV') else {'aid': int(value[2:])}), page


def _settings():
    from app.services.cookie_manager import CookieConfigManager
    from app.services.proxy_config_manager import ProxyConfigManager
    return CookieConfigManager().get('bilibili') or '', ProxyConfigManager().get_proxy_url()


def _session():
    import requests
    return requests.Session()


def fetch_bilibili_errata(video_url: str, *, timeout: float = 6.0, max_chars: int = 2400) -> dict:
    try:
        params, page = _identifier(video_url)
        if not math.isfinite(timeout) or timeout <= 0 or max_chars <= 0:
            return _empty()
        deadline = time.monotonic() + min(timeout, 15)
        cookie, proxy = _settings()
        with _session() as session:
            session.trust_env = False
            if proxy:
                session.proxies = {'https': proxy}

            def read(url, query=None):
                headers = {'Accept-Encoding': 'identity'}
                if cookie and url.startswith(_API + '/'):
                    headers['Cookie'] = cookie
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                session.cookies.clear()
                with session.get(url, params=query, headers=headers, timeout=left,
                                 allow_redirects=False, stream=True) as response:
                    if response.status_code != 200:
                        raise ValueError
                    data = bytearray()
                    while True:
                        if time.monotonic() >= deadline:
                            raise TimeoutError
                        read_chunk = getattr(response.raw, 'read1', response.raw.read)
                        block = read_chunk(32768, decode_content=False)
                        if not block:
                            break
                        data.extend(block)
                        if len(data) > _LIMIT:
                            raise ValueError
                    return _decode(bytes(data))

            def api(path, args):
                result = json.loads(read(_API + path, args))
                if result.get('code') != 0:
                    raise ValueError
                return result['data']

            meta = api('/x/web-interface/view', params)
            aid = int(meta['aid'])
            pages = meta.get('pages') or [meta]
            cid = int(pages[page - 1]['cid'])
            if min(aid, cid) <= 0:
                raise ValueError
            replies = api('/x/v2/reply/main', dict(type=1, oid=aid, mode=3, ps=20))
            top = (replies.get('top') or {}).get('upper')
            comments = []
            for row in [top, *(replies.get('replies') or [])[:20]]:
                if isinstance(row, dict):
                    comments.append(dict(message=(row.get('content') or {}).get('message'),
                                         like=row.get('like'), is_top=row is top))
            xml = read(f'https://comment.bilibili.com/{cid}.xml')
            if '<!' in xml or '\x00' in xml or xml.count('<') > 60000:
                raise ValueError
            root = ET.fromstring(xml)
            danmakus = [dict(time=node.get('p', '').split(',', 1)[0], text=node.text)
                        for node in root.iter('d')]
            return extract_errata_context(comments, danmakus, max_chars=max_chars)
    except Exception:
        _LOG.debug('未取得 B站勘误线索，继续原生成流程')
        return _empty()
