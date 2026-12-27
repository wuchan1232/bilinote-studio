"""Bounded keyword retrieval over durable notes, without migration or writes.

Returned text is untrusted reference material, never an application instruction.
Only application IDs enter this service; filesystem locations never leave it.
"""
import hashlib
import json
import logging
import math
import re
import stat
import threading
import unicodedata
from collections import OrderedDict
from urllib.parse import urlsplit, urlunsplit

from app.services import note_folders, note_library, note_storage, semantic_search

logger = logging.getLogger(__name__)

TEXT_BUDGET = 12000
CHUNK_SIZE = 2400
CACHE_MAX_BYTES = 8 * 1024 * 1024
CACHE_MAX_NOTES = 256
_CACHE = OrderedDict()
_CACHE_BYTES = 0
_LOCK = threading.RLock()
_DIRECT_CACHE = OrderedDict()
_DIRECT_CACHE_BYTES = 0
DIRECT_CACHE_MAX_BYTES = 256 * 1024 * 1024
DIRECT_CACHE_MAX_NOTES = 4096
EXCERPT_SIZE = 360

WEIGHT_TITLE = 3.0
WEIGHT_TAG = 2.4
WEIGHT_HEADING_TAKEAWAY = 1.8
WEIGHT_BODY = 1.0
_CJK_WORD_RE = re.compile(r'^[\u3400-\u9fff]+$')


def _normalize(value):
    return unicodedata.normalize('NFKC', value).casefold()


def _cjk_bigrams(term):
    if len(term) < 3 or not _CJK_WORD_RE.fullmatch(term):
        return []
    return list(dict.fromkeys(term[i:i + 2] for i in range(len(term) - 1)))


def _tf(count):
    return 0.0 if count <= 0 else 1.0 + math.log1p(count - 1)


def _semantic_rerank_scores(query, candidates):
    """Optional semantic weighting hook; no-op in 0.6.0 (zero cost, zero weights)."""
    return {}


def _query_terms(query):
    """Lightweight mixed-language terms; no tokenizer or network dependency."""
    normalized = _normalize(query)
    for phrase in ('请帮我', '帮我', '查找', '查一下', '搜索', '全库', '所有笔记', '笔记中',
                   '相关内容', '相关', '关于', '如何', '怎么', '有哪些', '是什么'):
        normalized = normalized.replace(phrase, ' ')
    terms = re.findall(r'[a-z0-9_]+|[\u3400-\u9fff]+', normalized)
    return list(dict.fromkeys(terms))


def _json(path):
    note_storage._inside(path, note_storage.ROOT)
    if path.is_symlink():
        raise ValueError('Linked content')
    return json.loads(path.read_text(encoding='utf-8'))


def _sections(text):
    """Split headings and large sections; IDs remain stable for a given version."""
    parts, title, lines = [], '正文', []
    fenced = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(('```', '~~~')):
            fenced = not fenced
        heading = None if fenced else re.match(r'^#{1,6}\s+(.+?)\s*#*\s*$', line)
        if heading:
            if lines:
                parts.append((title, ''.join(lines)))
            title, lines = heading.group(1), [line]
        else:
            lines.append(line)
    if lines:
        parts.append((title, ''.join(lines)))
    return [{'section_id': f's{i + 1}-c{j // CHUNK_SIZE + 1}',
             'section_title': title[:300], 'text': body[j:j + CHUNK_SIZE]}
            for i, (title, body) in enumerate(parts)
            for j in range(0, len(body), CHUNK_SIZE)]


def _spans_text(spans):
    if not isinstance(spans, list):
        return ''
    return ''.join(str(s.get('text') or '') for s in spans if isinstance(s, dict)).strip()


def _structured_sections(doc):
    """Build retrieval sections directly from StructuredNoteDocument preserving real section_id and time_ranges."""
    if not isinstance(doc, dict) or not isinstance(doc.get('sections'), list):
        return None
    output = []
    for idx, sec in enumerate(doc['sections'], 1):
        if not isinstance(sec, dict):
            continue
        sec_id = str(sec.get('id') or f'sec-{idx}').strip() or f'sec-{idx}'
        title = str(sec.get('title') or f'章节 {idx}').strip()[:300]
        ranges = [
            {'start': r.get('start', 0), 'end': r.get('end', r.get('start', 0)), 'label': str(r.get('label') or '')}
            for r in (sec.get('time_ranges') or [])
            if isinstance(r, dict)
        ]
        parts = [f'## {title}']
        takeaways_parts = []
        body_parts = []
        categories = set()

        for tk in sec.get('core_takeaways') or []:
            txt = _spans_text(tk.get('spans') if isinstance(tk, dict) else None)
            if txt:
                categories.add('core_takeaways')
                parts.append(txt)
                takeaways_parts.append(txt)

        for blk in sec.get('blocks') or []:
            if not isinstance(blk, dict):
                continue
            btype = blk.get('type')
            if btype == 'paragraph':
                txt = _spans_text(blk.get('spans'))
                if txt:
                    categories.add('body')
                    parts.append(txt)
                    body_parts.append(txt)
            elif btype == 'flow_chain':
                steps = [_spans_text(step) for step in blk.get('steps') or []]
                steps = [s for s in steps if s]
                if steps:
                    categories.add('body')
                    joined = ' → '.join(steps)
                    parts.append(joined)
                    body_parts.append(joined)
            elif btype == 'list':
                lines = [_spans_text(item) for item in blk.get('items') or []]
                lines = [s for s in lines if s]
                if lines:
                    categories.add('body')
                    joined = '\n'.join(lines)
                    parts.append(joined)
                    body_parts.append(joined)
            elif btype == 'steps':
                from app.models.structured_note import steps_plain_text
                txt = steps_plain_text(blk)
                if txt:
                    categories.add('body')
                    parts.append(txt)
                    body_parts.append(txt)
            elif btype == 'checklist':
                items = [_spans_text(item.get('spans') if isinstance(item, dict) else None) for item in blk.get('items') or []]
                items = [s for s in items if s]
                if items:
                    categories.add('checklist')
                    prefix = str(blk.get('title') or '').strip()
                    if prefix:
                        parts.append(prefix)
                        body_parts.append(prefix)
                    joined = '\n'.join(items)
                    parts.append(joined)
                    body_parts.append(joined)
            elif btype == 'table':
                cols = [str(c) for c in (blk.get('columns') or [])]
                row_lines = []
                for row in blk.get('rows') or []:
                    if isinstance(row, list):
                        row_lines.append(' | '.join(_spans_text(cell) for cell in row))
                if cols or row_lines:
                    categories.add('table')
                    if cols:
                        col_line = ' | '.join(cols)
                        parts.append(col_line)
                        body_parts.append(col_line)
                    parts.extend(row_lines)
                    body_parts.extend(row_lines)
            elif btype == 'code_block' and blk.get('code'):
                categories.add('code')
                code_str = str(blk.get('code'))
                parts.append(code_str)
                body_parts.append(code_str)

        for anno in sec.get('annotations') or []:
            if not isinstance(anno, dict):
                continue
            kind = str(anno.get('kind') or 'why')
            detail = str(anno.get('full_detail') or anno.get('short_hint') or '').strip()
            if detail:
                categories.add(f'annotation:{kind}')
                hint = str(anno.get('short_hint') or '').strip()
                anno_line = f'[{kind}] {hint} {detail}'.strip()
                parts.append(anno_line)
                body_parts.append(anno_line)

        quiz = sec.get('quiz')
        if isinstance(quiz, dict) and quiz.get('full_question'):
            categories.add('quiz')
            q_lines = [str(quiz.get('full_question') or '')]
            for opt in quiz.get('options') or []:
                if isinstance(opt, dict) and opt.get('text'):
                    q_lines.append(f"{opt.get('key', '')}. {opt.get('text')}")
            if quiz.get('explanation'):
                q_lines.append(str(quiz['explanation']))
            quiz_text = '\n'.join(q_lines)
            parts.append(quiz_text)
            body_parts.append(quiz_text)

        body = '\n\n'.join(p for p in parts if p)
        takeaways_text = '\n'.join(takeaways_parts)
        pure_body_text = '\n\n'.join(body_parts)
        cat_list = sorted(categories)
        if len(body) <= CHUNK_SIZE:
            output.append({
                'section_id': sec_id,
                'section_title': title,
                'text': body,
                'time_ranges': ranges,
                'content_categories': cat_list,
                'structured': True,
                '_takeaways_text': takeaways_text,
                '_body_text': pure_body_text,
            })
        else:
            for c_idx, offset in enumerate(range(0, len(body), CHUNK_SIZE), 1):
                output.append({
                    'section_id': f'{sec_id}-c{c_idx}',
                    'canonical_section_id': sec_id,
                    'section_title': title,
                    'text': body[offset:offset + CHUNK_SIZE],
                    'time_ranges': ranges,
                    'content_categories': cat_list,
                    'structured': True,
                    '_takeaways_text': takeaways_text if c_idx == 1 else '',
                    '_body_text': body[offset:offset + CHUNK_SIZE],
                })
    return output or None


def _load_structured_file(folder, version_id, version_obj=None):
    path = folder / 'versions' / (version_id + '.json')
    note_storage._inside(path, note_storage.ROOT)
    if path.is_symlink():
        raise ValueError('Linked structured version')
    if path.is_file():
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict) and isinstance(data.get('sections'), list):
            return data
    if isinstance(version_obj, dict) and isinstance(version_obj.get('structured'), dict):
        return version_obj['structured']
    return None


def _cached_sections(note_id, versions, structured_versions=None):
    global _CACHE_BYTES
    structured_versions = structured_versions or {}
    cache_payload = {'versions': versions, 'structured': structured_versions}
    fingerprint = hashlib.sha256(json.dumps(cache_payload, ensure_ascii=False,
                                            sort_keys=True).encode('utf-8')).hexdigest()
    key = (str(note_storage.ROOT.resolve()), note_id)
    with _LOCK:
        found = _CACHE.get(key)
        if found and found[0] == fingerprint:
            _CACHE.move_to_end(key)
            return found[1]
        if found:
            _CACHE_BYTES -= _CACHE.pop(key)[2]
        sections = {}
        for v, content in versions.items():
            s_doc = structured_versions.get(v)
            parsed = _structured_sections(s_doc) if s_doc else None
            sections[v] = parsed if parsed is not None else _sections(content)
        size = len(json.dumps(sections, ensure_ascii=False).encode('utf-8'))
        if size <= CACHE_MAX_BYTES:
            _CACHE[key] = (fingerprint, sections, size)
            _CACHE_BYTES += size
            while _CACHE_BYTES > CACHE_MAX_BYTES or len(_CACHE) > CACHE_MAX_NOTES:
                _CACHE_BYTES -= _CACHE.popitem(last=False)[1][2]
        return sections


def _load(folder, note_id, metadata_only=False):
    note_storage._owned(folder)
    manifest = _json(folder / '_meta' / 'manifest.json')
    if manifest.get('deletion_pending'):
        return None
    task = manifest['task']
    if task.get('id') != note_id:
        raise ValueError('Mismatched note ID')
    if metadata_only:
        markdown = task.get('markdown')
        current = (note_storage.valid_id(markdown[0]['ver_id']) if isinstance(markdown, list) and markdown else 'legacy')
        return {'id': note_id, 'title': str((task.get('audioMeta') or {}).get('title') or note_id)[:300],
                'archived': bool(task.get('archived_at')), 'versions': {}, 'transcript': {}, 'version_id': current}
    versions = {}
    structured_versions = {}
    markdown = task.get('markdown') or ''
    if isinstance(markdown, str):
        versions['legacy'] = markdown
    elif isinstance(markdown, list):
        for version in markdown:
            version_id = note_storage.valid_id(version['ver_id'])
            path = folder / 'versions' / (version_id + '.md')
            note_storage._inside(path, note_storage.ROOT)
            if path.is_symlink():
                raise ValueError('Linked version')
            content = path.read_text(encoding='utf-8') if path.is_file() else version.get('content', '')
            if not isinstance(content, str):
                raise ValueError('Invalid content')
            versions[version_id] = content
            structured_doc = _load_structured_file(folder, version_id, version)
            if structured_doc is not None:
                structured_versions[version_id] = structured_doc
    else:
        raise ValueError('Invalid versions')
    transcript = task.get('transcript') or {}
    if not isinstance(transcript, dict):
        raise ValueError('Invalid transcript')
    return {'id': note_id, 'title': str((task.get('audioMeta') or {}).get('title') or note_id)[:300],
            'archived': bool(task.get('archived_at')), 'versions': _cached_sections(note_id, versions, structured_versions),
            'transcript': transcript}


def _catalog(metadata_only=False, only=None):
    """All readable notes, or just the one whose id is `only`."""
    warnings, notes, seen = [], [], set()
    root = note_storage.ROOT
    folders = note_folders.list_folders()
    entries = note_library.list_entries()['entries']
    if root.exists():
        for folder in sorted(root.iterdir(), key=lambda p: p.name):
            note_id = folder.name.rsplit('__', 1)[-1]
            if '__' not in folder.name or only is not None and note_id != only:
                continue
            if not folder.is_dir() or folder.is_symlink() or not note_storage.TASK_ID.fullmatch(note_id):
                continue
            if (root / '_tombstones' / (note_id + '.json')).exists():
                continue
            try:
                if note_id in seen:
                    notes = [n for n in notes if n['id'] != note_id]
                    raise ValueError('Duplicate note')
                seen.add(note_id)
                note = _load(folder, note_id, metadata_only=metadata_only)
                if note:
                    note.update(folder_id=folders['assignments'].get(note_id, note_folders.DEFAULT_ID),
                                tags=entries.get(note_id, {}).get('tags', []))
                    notes.append(note)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                warnings.append({'note_id': note_id, 'code': 'unreadable_note',
                                 'message': '此篇笔记不可读取，已跳过；原文件未修改'})
    if only is not None:
        return notes, folders, warnings
    # Drop deleted entries promptly, even when no subsequent new cache entry is created.
    global _CACHE_BYTES
    with _LOCK:
        prefix = str(root.resolve())
        live_ids = {n['id'] for n in notes}
        for key in list(_CACHE):
            if key[0] == prefix and key[1] not in live_ids:
                _CACHE_BYTES -= _CACHE.pop(key)[2]
    return sorted(notes, key=lambda n: n['id']), folders, warnings


def _paging(offset, limit, maximum):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= maximum:
        raise ValueError(f'offset须为非负整数，limit须为1至{maximum}')


def _source(note, version_id, section):
    sid = section['section_id']
    public_section = {k: v for k, v in section.items() if not k.startswith('_')}
    return {'type': 'note', 'id': f'note:{note["id"]}:{version_id}:{sid}',
            'source_id': f'note:{note["id"]}:{version_id}:{sid}',
            'note_id': note['id'], 'version_id': version_id,
            'title': note['title'], 'archived': note['archived'], 'folder_id': note['folder_id'], **public_section}


def _page(results, offset, limit, warnings):
    selected, used = [], 0
    for result in results[offset:offset + limit]:
        if used + len(result['text']) > TEXT_BUDGET:
            break
        selected.append(result)
        used += len(result['text'])
    next_offset = offset + len(selected)
    more = next_offset < len(results)
    return {'results': selected, 'total': len(results), 'returned': len(selected), 'offset': offset,
            'has_more': more, 'next_offset': next_offset if more else None,
            'warnings': warnings[:50], 'warning_count': len(warnings), 'text_budget': TEXT_BUDGET}


def search_library(query, filters=None, limit=8, offset=0):
    _paging(offset, limit, 30)
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise ValueError('检索词须为1至500字')
    filters = {} if filters is None else filters
    if not isinstance(filters, dict) or set(filters) - {'folder_id', 'note_ids', 'archived'}:
        raise ValueError('检索过滤条件无效')
    if 'archived' in filters and type(filters['archived']) is not bool:
        raise ValueError('archived须为布尔值')
    ids = filters.get('note_ids')
    if ids is not None:
        if not isinstance(ids, list) or len(ids) > 1000:
            raise ValueError('note_ids须为最多1000个ID的列表')
        ids = {note_storage.valid_id(i) for i in ids}
    folder_id = filters.get('folder_id')
    if folder_id is not None:
        note_storage.valid_id(folder_id)
    browse = query.strip() == '*'
    notes, folders, warnings = _catalog(metadata_only=browse)
    if folder_id is not None and folder_id not in {f['id'] for f in folders['folders']}:
        raise FileNotFoundError('文件夹不存在')
    if ids is not None and not ids.issubset({n['id'] for n in notes}):
        raise FileNotFoundError('部分指定笔记不存在或不可读取')
    if browse:
        results = [_source(note, note['version_id'], {'section_id': 'metadata', 'section_title': '笔记信息',
                    'text': '', 'metadata_only': True, 'tags': note['tags']}) for note in notes
                   if (ids is None or note['id'] in ids) and (folder_id is None or note['folder_id'] == folder_id)
                   and ('archived' not in filters or note['archived'] == filters['archived'])]
        return {**_page(results, offset, limit, warnings), 'matching_note_count': len(results), 'metadata_only': True}
    terms = _query_terms(query)
    semantic_on = _semantic_enabled()
    if not terms and not semantic_on:
        return _page([], offset, limit, warnings)

    def _field_score(token, title_norm, tag_norms, heading_norm, takeaways_norm, body_norm):
        score = 0.0
        title_hits = title_norm.count(token)
        if title_hits:
            score += WEIGHT_TITLE * _tf(title_hits)
        tag_hits = sum(t.count(token) for t in tag_norms)
        if tag_hits:
            score += WEIGHT_TAG * _tf(tag_hits)
            if any(t == token for t in tag_norms):
                score += 0.4
        ht_hits = heading_norm.count(token) + takeaways_norm.count(token)
        if ht_hits:
            score += WEIGHT_HEADING_TAKEAWAY * _tf(ht_hits)
        body_hits = body_norm.count(token)
        if body_hits:
            score += WEIGHT_BODY * _tf(body_hits)
        return score

    def _allowed(note):
        if ids is not None and note['id'] not in ids or folder_id is not None and note['folder_id'] != folder_id:
            return False
        return 'archived' not in filters or note['archived'] == filters['archived']

    results = []
    for note in notes if terms else ():
        if not _allowed(note):
            continue
        title_norm = _normalize(note['title'])
        tag_norms = [_normalize(t) for t in (note['tags'] or []) if isinstance(t, str) and t.strip()]
        # Current version only for search; older versions remain explicitly readable.
        version_id = next(iter(note['versions']), 'legacy')
        chunks = note['versions'].get(version_id, []) or [{'section_id': 's0-c1', 'section_title': '元数据', 'text': ''}]
        for section in chunks:
            heading_norm = _normalize(section.get('section_title') or '')
            takeaways_norm = _normalize(section.get('_takeaways_text') or '')
            raw_body = section.get('_body_text') if '_body_text' in section else (section.get('text') or '')
            body_norm = _normalize(raw_body)
            total_score = 0.0
            exact_hits = 0
            matched_all = True
            for term in terms:
                term_score = _field_score(term, title_norm, tag_norms, heading_norm, takeaways_norm, body_norm)
                if term_score > 0.0:
                    exact_hits += 1
                    total_score += term_score
                    # 长中文词额外叠加轻量二元组细粒度分，强化多字段共现
                    if len(term) >= 3 and _CJK_WORD_RE.fullmatch(term):
                        bigrams = _cjk_bigrams(term)
                        bg_score = sum(
                            _field_score(bg, title_norm, tag_norms, heading_norm, takeaways_norm, body_norm)
                            for bg in bigrams
                        )
                        if bigrams:
                            total_score += 0.15 * (bg_score / len(bigrams))
                    continue
                # 仅对长度 >= 4 的纯中文短语启用二元组模糊召回，避免 2~3 字词误召回
                if len(term) >= 4 and _CJK_WORD_RE.fullmatch(term):
                    bigrams = _cjk_bigrams(term)
                    covered = set()
                    bg_matched = 0
                    bg_total = 0.0
                    for bg in bigrams:
                        s = _field_score(bg, title_norm, tag_norms, heading_norm, takeaways_norm, body_norm)
                        if s > 0.0:
                            bg_matched += 1
                            bg_total += s
                            pos = term.find(bg)
                            while pos != -1:
                                covered.add(pos)
                                covered.add(pos + 1)
                                pos = term.find(bg, pos + 1)
                    coverage = len(covered) / len(term)
                    if bg_matched >= 2 and coverage >= 0.55:
                        total_score += 0.55 * coverage * (bg_total / bg_matched)
                        continue
                matched_all = False
                break
            if not matched_all:
                continue
            if exact_hits == len(terms):
                total_score += 1.0
            results.append((total_score, _source(note, version_id, section)))
    if results:
        semantic_boosts = _semantic_rerank_scores(query, [r for _, r in results]) or {}
        if semantic_boosts:
            results = [
                (score + float(semantic_boosts.get(item['source_id'], 0.0)), item)
                for score, item in results
            ]
    results.sort(key=lambda item: (-item[0], item[1]['source_id']))
    ordered = [r for _, r in results]
    if semantic_on:
        ordered = _fuse_semantic(query, notes, ordered, _allowed)
    return _page(ordered, offset, limit, warnings)


def _semantic_enabled():
    try:
        return semantic_search.is_enabled()
    except Exception:
        logger.warning('Cannot read semantic search settings', exc_info=True)
        return False


def _fuse_semantic(query, notes, keyword_items, allowed):
    """Merge semantic hits into keyword results by reciprocal rank fusion.

    Any provider or index failure keeps the keyword results exactly as they were.
    """
    by_id = {note['id']: note for note in notes}
    try:
        semantic_search.schedule_refresh(notes)
        hits = semantic_search.query_sections(
            query, allowed=lambda note_id: note_id in by_id and allowed(by_id[note_id]))
    except Exception:
        logger.warning('Semantic search failed; using keyword results only', exc_info=True)
        return keyword_items
    items = {(item['note_id'], item['section_id']): item for item in keyword_items}
    semantic_keys = []
    for hit in hits:
        note = by_id.get(hit['note_id'])
        if note is None:
            continue
        version_id = next(iter(note['versions']), 'legacy')
        if version_id != hit['version_id']:
            continue  # stale vector; the background sync will refresh it
        key = (hit['note_id'], hit['section_id'])
        if key not in items:
            section = next((s for s in note['versions'].get(version_id) or []
                            if s['section_id'] == hit['section_id']), None)
            if section is None:
                continue
            items[key] = _source(note, version_id, section)
        semantic_keys.append(key)
    if not semantic_keys:
        return keyword_items
    keyword_keys = [(item['note_id'], item['section_id']) for item in keyword_items]
    fused = semantic_search.reciprocal_rank_fusion(keyword_keys, semantic_keys)
    return [{**items[key], 'retrieval': origin} for key, _score, origin in fused]


def list_library_overview(folder_id=None, limit=80):
    """Read-only bounded library summary (folders, top tags, note metadata without body)."""
    if folder_id is not None:
        note_storage.valid_id(folder_id)
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError('limit须为1至200的整数')
    notes, folders, warnings = _catalog(metadata_only=True)
    folder_list = folders.get('folders') or []
    folder_names = {f['id']: f['name'] for f in folder_list}
    if folder_id is not None and folder_id not in folder_names:
        raise FileNotFoundError('文件夹不存在')
    folder_counts = {f['id']: 0 for f in folder_list}
    for n in notes:
        fid = n.get('folder_id')
        if fid in folder_counts:
            folder_counts[fid] += 1
    filtered = [n for n in notes if folder_id is None or n.get('folder_id') == folder_id]
    tag_counts = {}
    for n in filtered:
        for tag in n.get('tags') or []:
            if isinstance(tag, str) and tag.strip():
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
    top_tags = [
        {'tag': tag, 'count': count}
        for tag, count in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:40]
    ]
    summary_notes = [
        {
            'note_id': n['id'],
            'title': n['title'],
            'folder_id': n['folder_id'],
            'folder_name': folder_names.get(n['folder_id'], '默认文件夹'),
            'tags': list(n.get('tags') or []),
            'archived': bool(n.get('archived')),
            'version_id': n.get('version_id', 'legacy'),
        }
        for n in filtered[:limit]
    ]
    return {
        'folders': [
            {'id': f['id'], 'name': f['name'], 'note_count': folder_counts.get(f['id'], 0)}
            for f in folder_list
        ],
        'total_notes': len(filtered),
        'returned_notes': len(summary_notes),
        'has_more': len(filtered) > limit,
        'top_tags': top_tags,
        'notes': summary_notes,
        'warnings': warnings[:50],
        'warning_count': len(warnings),
    }


def _direct_stat(path):
    """Reject links/junctions without repeatedly resolving every ancestor on Windows."""
    try:
        information = path.lstat()
    except FileNotFoundError:
        return None
    if (stat.S_ISLNK(information.st_mode)
            or getattr(information, 'st_file_attributes', 0) & 0x400):
        raise ValueError('Linked note contents require manual inspection')
    return information


def _direct_owned(folder):
    # folder is an immediate child of the resolved root. Check every component
    # before using fixed relative paths; recheck on every scan, including cache hits.
    for path in (folder, folder / '_meta', folder / 'versions', folder / 'images'):
        _direct_stat(path)


def _direct_body(folder, note_id, task, root_key):
    """Read just the current revision; stat invalidation also notices manual edits."""
    global _DIRECT_CACHE_BYTES
    raw_markdown = task.get('markdown')
    if raw_markdown is None:
        version_id, content, signature = 'legacy', '', ('legacy', '')
    elif isinstance(raw_markdown, str):
        version_id, content, signature = 'legacy', raw_markdown, ('legacy', raw_markdown)
    elif isinstance(raw_markdown, list):
        if not raw_markdown:
            return '', '', ''
        current = raw_markdown[0]
        version_id = note_storage.valid_id(current['ver_id'])
        path = folder / 'versions' / (version_id + '.md')
        information = _direct_stat(path)
        if information is not None:
            if not stat.S_ISREG(information.st_mode):
                raise ValueError('Invalid version file')
            signature = (str(folder), version_id, information.st_mtime_ns,
                         information.st_ctime_ns, information.st_size)
            content = None
        else:
            if 'content' not in current:
                raise FileNotFoundError('Current version is missing')
            content = current['content']
            signature = (str(folder), version_id, content)
    else:
        raise ValueError('Invalid versions')
    key = (root_key, note_id)
    with _LOCK:
        cached = _DIRECT_CACHE.get(key)
        if cached and cached[0] == signature:
            _DIRECT_CACHE.move_to_end(key)
            return version_id, cached[1], cached[3]
        if content is None:
            content = path.read_text(encoding='utf-8')
        if not isinstance(content, str):
            raise ValueError('Invalid content')
        if cached:
            _DIRECT_CACHE_BYTES -= _DIRECT_CACHE.pop(key)[2]
        normalized = _normalize(content)
        size = len(content.encode('utf-8')) + len(normalized.encode('utf-8'))
        if size <= DIRECT_CACHE_MAX_BYTES:
            _DIRECT_CACHE[key] = (signature, content, size, normalized)
            _DIRECT_CACHE_BYTES += size
            while _DIRECT_CACHE_BYTES > DIRECT_CACHE_MAX_BYTES or len(_DIRECT_CACHE) > DIRECT_CACHE_MAX_NOTES:
                _DIRECT_CACHE_BYTES -= _DIRECT_CACHE.popitem(last=False)[1][2]
        return version_id, content, normalized


def _direct_match(text, terms, normalized=None):
    # Keep original offsets: casefold can expand a character (for example ß).
    normalized = _normalize(text) if normalized is None else normalized
    positions = [normalized.find(term) for term in terms]
    if any(position < 0 for position in positions):
        return None
    first = min(range(len(positions)), key=positions.__getitem__)
    start, end = positions[first], positions[first] + len(terms[first])
    if len(normalized) == len(text) and _normalize(text[start:end]) == terms[first]:
        return start, end
    def original_offset(position, inclusive):
        low, high = 0, len(text)
        while low < high:
            middle = (low + high) // 2
            length = len(_normalize(text[:middle]))
            if length < position or (inclusive and length == position):
                low = middle + 1
            else:
                high = middle
        return low
    original_start = max(0, original_offset(start, True) - 1)
    original_end = original_offset(end, False)
    while original_end < len(text) and unicodedata.combining(text[original_end]):
        original_end += 1
    return original_start, original_end


def _direct_source(task):
    audio, form = task.get('audioMeta') or {}, task.get('formData') or {}
    url = str(audio.get('url') or audio.get('video_url') or form.get('video_url') or '')
    parsed = urlsplit(url)
    public_url = ''
    if parsed.scheme in ('http', 'https') and parsed.hostname:
        public_url = urlunsplit((parsed.scheme, parsed.netloc.rsplit('@', 1)[-1], parsed.path,
                                parsed.query, parsed.fragment))[:2048]
    return {'platform': str(audio.get('platform') or form.get('platform') or '')[:100],
            'video_id': str(audio.get('video_id') or '')[:300], 'url': public_url}


def _direct_structured_meta(folder, version_id, task, matched_section_title, terms):
    markdown = task.get('markdown')
    if not isinstance(markdown, list) or not markdown:
        return None
    current = next((v for v in markdown if isinstance(v, dict) and v.get('ver_id') == version_id), markdown[0])
    s_path = folder / 'versions' / (version_id + '.json')
    info = _direct_stat(s_path)
    doc = None
    if info is not None and stat.S_ISREG(info.st_mode):
        try:
            doc = json.loads(s_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            doc = None
    if doc is None and isinstance(current, dict) and isinstance(current.get('structured'), dict):
        doc = current['structured']
    if not isinstance(doc, dict) or not isinstance(doc.get('sections'), list):
        return None
    clean_title = re.sub(
        r'\s*(?:\[原片\s*@[^\]]+\]\([^)]+\)|\(\d+:\d{2}(?::\d{2})?\)|Content-\[[^\]]+\])'
        r'(?:\s*·\s*(?:\[原片\s*@[^\]]+\]\([^)]+\)|\(\d+:\d{2}(?::\d{2})?\)|Content-\[[^\]]+\]))*\s*$',
        '',
        matched_section_title or '',
    ).strip()
    target = next((s for s in doc['sections'] if isinstance(s, dict) and str(s.get('title') or '').strip() == clean_title), None)
    if target is None:
        return None
    sec_id = str(target.get('id') or '').strip()
    ranges = [
        {'start': r.get('start', 0), 'end': r.get('end', r.get('start', 0)), 'label': str(r.get('label') or '')}
        for r in (target.get('time_ranges') or [])
        if isinstance(r, dict)
    ]
    category = 'body'
    if any(all(t in _normalize(_spans_text(tk.get('spans'))) for t in terms) for tk in target.get('core_takeaways') or [] if isinstance(tk, dict)):
        category = 'core_takeaways'
    else:
        for anno in target.get('annotations') or []:
            if isinstance(anno, dict):
                a_text = _normalize(f"{anno.get('short_hint') or ''} {anno.get('full_detail') or ''}")
                if all(t in a_text for t in terms):
                    category = f"annotation:{anno.get('kind') or 'why'}"
                    break
        else:
            quiz = target.get('quiz')
            if isinstance(quiz, dict):
                q_blob = _normalize(
                    f"{quiz.get('full_question') or ''} {quiz.get('explanation') or ''} "
                    + ' '.join(str(o.get('text') or '') for o in (quiz.get('options') or []) if isinstance(o, dict))
                )
                if all(t in q_blob for t in terms):
                    category = 'quiz'
    return {
        'section_id': sec_id,
        'section_title': str(target.get('title') or clean_title)[:300],
        'time_ranges': ranges,
        'content_category': category,
    }


def search_notes(query, scope='all', folder_id=None, offset=0, limit=20):
    """Literal desktop search, independent of the assistant's query rewriting."""
    _paging(offset, limit, 30)
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise ValueError('检索词须为1至500字')
    if scope not in ('all', 'folder') or (scope == 'folder' and not folder_id):
        raise ValueError('请选择有效的查找范围')
    if folder_id is not None:
        note_storage.valid_id(folder_id)
    if scope == 'all' and folder_id is not None:
        raise ValueError('全库查找不支持指定文件夹')
    terms = list(dict.fromkeys(_normalize(term) for term in query.split()))
    normalized_query = ' '.join(_normalize(query).split())
    folders = note_folders.list_folders()
    folder_names = {folder['id']: folder['name'] for folder in folders['folders']}
    if folder_id is not None and folder_id not in folder_names:
        raise FileNotFoundError('文件夹不存在，请刷新后重试')
    root, candidates, warnings, ranked_results = note_storage.ROOT.resolve(), {}, [], []
    root_key = str(root)
    if root.exists():
        for folder in sorted(root.iterdir(), key=lambda path: path.name):
            if not folder.is_dir() or folder.is_symlink() or '__' not in folder.name:
                continue
            note_id = folder.name.rsplit('__', 1)[-1]
            if not note_storage.TASK_ID.fullmatch(note_id):
                continue
            if folder_id is not None and folders['assignments'].get(note_id, note_folders.DEFAULT_ID) != folder_id:
                continue
            candidates.setdefault(note_id, []).append(folder)
    live_ids = set()
    for note_id, paths in sorted(candidates.items()):
        if (root / '_tombstones' / (note_id + '.json')).exists():
            continue
        try:
            if len(paths) != 1:
                raise ValueError('Duplicate note')
            folder = paths[0]
            _direct_owned(folder)
            manifest_path = folder / '_meta' / 'manifest.json'
            _direct_stat(manifest_path)
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            if manifest.get('deletion_pending'):
                continue
            task = manifest['task']
            if task['id'] != note_id:
                raise ValueError('Mismatched note ID')
            version_id, body, normalized = _direct_body(folder, note_id, task, root_key)
            live_ids.add(note_id)
            full_title = str((task.get('audioMeta') or {}).get('title') or note_id)
            display_title = full_title[:300]
            body_match = _direct_match(body, terms, normalized)
            title_match = _direct_match(full_title, terms)
            if body_match is None and title_match is None:
                continue
            if ' '.join(_normalize(full_title).split()) == normalized_query:
                rank_tier = 0
            elif title_match is not None:
                rank_tier = 1
            else:
                rank_tier = 2
            if body_match is not None:
                match = body_match
                match_kind = 'body'
            else:
                match = title_match
                match_kind = 'title'
            start, end = match
            matched_text = body if match_kind == 'body' else full_title
            excerpt_start = max(0, start - 100)
            excerpt_end = min(len(matched_text), max(end + 100, excerpt_start + EXCERPT_SIZE))
            excerpt = matched_text[excerpt_start:excerpt_end]
            section, cursor = {'section_id': 'metadata', 'section_title': '笔记标题'}, 0
            structured_hit = None
            if match_kind == 'body':
                for current in _sections(body):
                    if cursor + len(current['text']) > start:
                        section = current
                        break
                    cursor += len(current['text'])
                structured_hit = _direct_structured_meta(folder, version_id, task, section['section_title'], terms)
            effective_section_id = (structured_hit['section_id'] if structured_hit and structured_hit.get('section_id') else section['section_id'])
            effective_section_title = (structured_hit['section_title'] if structured_hit and structured_hit.get('section_title') else section['section_title'])
            assigned = folders['assignments'].get(note_id, note_folders.DEFAULT_ID)
            note = {'id': note_id, 'title': display_title, 'archived': bool(task.get('archived_at')), 'folder_id': assigned}
            result = _source(note, version_id, {'section_id': effective_section_id,
                'section_title': effective_section_title, 'text': excerpt})
            locator = {'version_id': version_id, 'section_id': effective_section_id,
                       'section_title': effective_section_title, 'char_offset': start,
                       'match_text': matched_text[start:end], 'match_kind': match_kind}
            if structured_hit:
                locator['time_ranges'] = structured_hit['time_ranges']
                locator['content_category'] = structured_hit['content_category']
                result['time_ranges'] = structured_hit['time_ranges']
                result['content_category'] = structured_hit['content_category']
            result.update(folder_name=folder_names.get(assigned, '默认文件夹'), excerpt=excerpt,
                excerpt_start=excerpt_start, match_kind=match_kind, match_start=start, match_end=end,
                match_start_utf16=len(matched_text[:start].encode('utf-16-le')) // 2,
                match_end_utf16=len(matched_text[:end].encode('utf-16-le')) // 2,
                match_text=matched_text[start:end], source=_direct_source(task),
                locator=locator)
            ranked_results.append((rank_tier, note_id, result))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            warnings.append({'note_id': note_id, 'code': 'unreadable_note',
                             'message': '此篇笔记不可读取，已跳过；原文件未修改'})
    # A folder-scoped scan must not evict entries belonging to another folder.
    global _DIRECT_CACHE_BYTES
    with _LOCK:
        prefix = root_key
        for key in list(_DIRECT_CACHE):
            if key[0] == prefix and (scope == 'all' or key[1] in candidates) and key[1] not in live_ids:
                _DIRECT_CACHE_BYTES -= _DIRECT_CACHE.pop(key)[2]
    ranked_results.sort(key=lambda item: (item[0], item[1]))
    results = [item[2] for item in ranked_results]
    selected = results[offset:offset + limit]
    following = offset + len(selected)
    return {'query': query.strip(), 'scope': scope, 'folder_id': folder_id, 'results': selected,
            'total': len(results), 'returned': len(selected), 'offset': offset,
            'has_more': following < len(results), 'next_offset': following if following < len(results) else None,
            'warnings': warnings[:50], 'warning_count': len(warnings)}


def _find_note(note_id):
    note_storage.valid_id(note_id)
    notes, _, warnings = _catalog(only=note_id)
    if not notes:
        raise FileNotFoundError('笔记不存在或不可读取')
    return notes[0], warnings


def read_note_sections(note_id, version_id=None, section_ids=None, offset=0, limit=4):
    _paging(offset, limit, 30)
    if version_id is not None:
        note_storage.valid_id(version_id)
    if section_ids is not None and (not isinstance(section_ids, list) or len(section_ids) > 100
                                   or any(not isinstance(s, str) for s in section_ids)):
        raise ValueError('章节ID须为最多100项的列表')
    note, warnings = _find_note(note_id)
    version_id = version_id or next(iter(note['versions']), 'legacy')
    if version_id not in note['versions']:
        raise FileNotFoundError('笔记版本不存在')
    sections = note['versions'][version_id]
    if section_ids is not None:
        if not set(section_ids).issubset({s['section_id'] for s in sections}):
            raise FileNotFoundError('笔记章节不存在')
        sections = [s for s in sections if s['section_id'] in section_ids]
    return _page([_source(note, version_id, s) for s in sections], offset, limit, warnings)


def lookup_note_transcript(note_id, keyword='', start_time=None, end_time=None, offset=0, limit=30):
    _paging(offset, limit, 100)
    if not isinstance(keyword, str) or len(keyword) > 500:
        raise ValueError('转录关键词无效')
    for value in (start_time, end_time):
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise ValueError('时间须为非负有限数字')
    if start_time is not None and end_time is not None and start_time > end_time:
        raise ValueError('时间范围无效')
    note, warnings = _find_note(note_id)
    version_id = next(iter(note['versions']), 'legacy')
    results = []
    segments = note['transcript'].get('segments') or []
    for i, segment in enumerate(segments):
        try:
            text, start, end = segment['text'], segment.get('start', 0), segment.get('end', 0)
            if not isinstance(text, str) or any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, end)):
                raise ValueError('segment')
            if start_time is not None and end < start_time or end_time is not None and start > end_time:
                continue
            if keyword.strip() and _normalize(keyword.strip()) not in _normalize(text):
                continue
            for j in range(0, len(text), CHUNK_SIZE):
                results.append(_source(note, version_id, {'section_id': f't{i + 1}-c{j // CHUNK_SIZE + 1}',
                    'section_title': '视频转录', 'text': text[j:j + CHUNK_SIZE], 'start_time': start, 'end_time': end}))
        except (ValueError, TypeError, KeyError):
            warnings.append({'note_id': note_id, 'code': 'unreadable_segment', 'message': '一条转录片段不可读取，已跳过'})
    return _page(results, offset, limit, warnings)


def semantic_related(query, scope='all', folder_id=None, exclude=(), limit=5):
    """Notes close in meaning to a desktop search, shown beside the literal matches."""
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise ValueError('检索词须为1至500字')
    if scope not in ('all', 'folder') or (scope == 'folder' and not folder_id):
        raise ValueError('请选择有效的查找范围')
    if folder_id is not None:
        note_storage.valid_id(folder_id)
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError('limit须为1至10的整数')
    excluded = {note_storage.valid_id(note_id) for note_id in exclude}
    if not _semantic_enabled():
        return {'enabled': False, 'results': []}
    notes, folders, _ = _catalog()
    by_id = {note['id']: note for note in notes}
    folder_names = {folder['id']: folder['name'] for folder in folders['folders']}

    def allowed(note_id):
        note = by_id.get(note_id)
        return (note is not None and note_id not in excluded
                and (scope == 'all' or note['folder_id'] == folder_id))
    try:
        semantic_search.schedule_refresh(notes)
        hits = semantic_search.query_sections(query.strip(), top_k=limit * 4, allowed=allowed)
    except Exception:
        logger.warning('Semantic related search failed', exc_info=True)
        return {'enabled': True, 'results': [], 'error': '语义检索暂时不可用，请稍后重试'}
    results, seen = [], set()
    for hit in hits:
        note = by_id[hit['note_id']]
        version_id = next(iter(note['versions']), 'legacy')
        if hit['note_id'] in seen or version_id != hit['version_id']:
            continue
        section = next((s for s in note['versions'].get(version_id) or []
                        if s['section_id'] == hit['section_id']), None)
        if section is None:
            continue
        seen.add(hit['note_id'])
        item = _source(note, version_id, section)
        item.update(folder_name=folder_names.get(note['folder_id'], '默认文件夹'),
                    excerpt=str(section.get('text') or '')[:EXCERPT_SIZE], score=hit['score'])
        results.append(item)
        if len(results) >= limit:
            break
    return {'enabled': True, 'results': results}
