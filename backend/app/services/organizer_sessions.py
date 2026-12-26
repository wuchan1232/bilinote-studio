"""Durable metadata-only sessions driven by a real LangGraph approval interrupt.

SQLite transactions fence requests, while provider calls run outside the session
lock so cancellation can invalidate a late response. Each revision has its own
graph thread; old checkpoints can never become the active approval again.
"""
import copy
import hashlib
import hmac
import json
import os
import queue
import re
import shutil
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from app.services import organizer as service
from app.services.ai_runtime import estimate_context
from app.services.context_compaction import compact_history, CONTEXT_LIMIT, AUTO_COMPACT_THRESHOLD
from app.services.model_context import resolve as resolve_context
from app.utils.model_errors import model_error
from app.utils.ai_errors import SafeAIError

SESSION_ROOT = Path('data') / 'organizer_sessions'
LOCK = threading.RLock()
ACTIVE = {}
COMPACTING = {}
STREAMS = {}
LIVE_SINKS = {}
RUNTIME_ID = uuid.uuid4().hex
VIDEO_CANDIDATES_MAX = 120
RETENTION_DEFAULT = 10
RETENTION_MIN = 1
RETENTION_MAX = 100
PROTECTED_STATUSES = ('planning', 'executing', 'undoing', 'interrupted', 'rollback_failed')
STOPPED_TEXT = '当前任务已停止，待执行计划已作废。'
STOPPED_EVENT = '已停止；晚到结果不会恢复计划'


class RetentionConflict(ValueError):
    def __init__(self, kind, preview):
        self.data = {'kind': kind, **preview}
        super().__init__(preview['warning'] if kind != 'retention_stale' else
                         '会话或保留设置已变化，请重新查看覆盖名单并确认')


class _TurnStopped(ValueError):
    stopped = True


class _TurnCancel(dict):
    """One SSE reader and one worker share this state, never a whole session."""

    def __init__(self):
        super().__init__(cancelled=False)
        self.key = None
        self.finished = False

    def check(self, key):
        if self.key != key or self['cancelled']:
            raise _TurnStopped('此任务已停止')

    def disconnect(self):
        with LOCK:
            if self.finished or self['cancelled']:
                return
            self['cancelled'] = True
            close = self.get('stream_close')
        self._close(close)

    @staticmethod
    def _close(close):
        if close:
            try:
                close()
            except Exception:
                pass

    def __setitem__(self, key, value):
        if key != 'stream_close':
            return super().__setitem__(key, value)
        # Handle a disconnect that raced with the provider publishing its handle.
        with LOCK:
            super().__setitem__(key, value)
            stopped = self['cancelled']
        if stopped:
            self._close(value)


def _start_active(session_id):
    token = uuid.uuid4().hex
    ACTIVE[session_id] = token
    return token


def _finish_active(session_id, token):
    if ACTIVE.get(session_id) == token:
        ACTIVE.pop(session_id, None)


class GraphState(TypedDict, total=False):
    session_id: str
    revision: int
    instruction: str
    provider_id: str
    model_name: str
    protocol: str
    web_search: bool
    web_search_mode: str
    scope: dict
    action: str
    route: str
    text: str
    plan: dict
    result: dict
    read_notes: list
    reasoning_effort: str
    context_limit: int
    context: dict
    sources: list
    tool_events: list
    work_log: list
    query_filters: dict
    video_candidates: list
    video_search_meta: dict


@contextmanager
def _db():
    SESSION_ROOT.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(SESSION_ROOT / 'sessions.sqlite', timeout=30)
    try:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
        connection.execute('CREATE TABLE IF NOT EXISTS session_settings (id INTEGER PRIMARY KEY CHECK(id=1), retention_limit INTEGER NOT NULL, token_secret TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)')
        if 'revision' not in {row[1] for row in connection.execute('PRAGMA table_info(session_settings)')}:
            connection.execute('ALTER TABLE session_settings ADD COLUMN revision INTEGER NOT NULL DEFAULT 0')
        connection.execute('INSERT OR IGNORE INTO session_settings(id,retention_limit,token_secret) VALUES (1, ?, ?)',
                           (RETENTION_DEFAULT, uuid.uuid4().hex))
        connection.execute('CREATE TABLE IF NOT EXISTS retired_sessions (id TEXT PRIMARY KEY, retired_at REAL NOT NULL)')
        connection.execute('CREATE TABLE IF NOT EXISTS retention_requests (id TEXT PRIMARY KEY, signature TEXT NOT NULL, body TEXT NOT NULL)')
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def _load(db, session_id):
    if not isinstance(session_id, str) or not re.fullmatch('[a-f0-9]{32}', session_id):
        raise ValueError('会话 ID 无效')
    row = db.execute('SELECT body FROM sessions WHERE id=?', (session_id,)).fetchone()
    if not row:
        raise FileNotFoundError('会话不存在')
    return json.loads(row[0])


def _save(db, session):
    session['updated_at'] = time.time()
    db.execute('INSERT OR REPLACE INTO sessions(id,body) VALUES (?,?)',
               (session['session_id'], json.dumps(session, ensure_ascii=False)))


def _event(session, kind, text):
    events = session['events']
    events.append({'sequence': events[-1]['sequence'] + 1 if events else 1,
                   'type': kind, 'message': text, 'created_at': time.time()})
    session['events'] = events[-200:]


def _history(session, role, text, phase='message', sources=None, tool_events=None, work_log=None,
             video_candidates=None, video_search_meta=None, plan_id=None):
    entry = {'id': uuid.uuid4().hex, 'role': role,
             'content': text, 'phase': phase, 'created_at': time.time()}
    if sources:
        entry['sources'] = copy.deepcopy(sources)
    if tool_events:
        entry['tool_events'] = copy.deepcopy(tool_events)
    if work_log:
        entry['work_log'] = copy.deepcopy(work_log)
    if video_candidates:
        entry['video_candidates'] = copy.deepcopy(video_candidates)
    if video_search_meta:
        entry['video_search_meta'] = copy.deepcopy(video_search_meta)
    if plan_id:
        entry['plan_id'] = plan_id
    session['history'].append(entry)


def _pending_work_log(session):
    records = copy.deepcopy(session.get('streaming_work_log') or [])
    active = STREAMS.get((session['session_id'], session['revision'])) or {}
    partial = str(active.get('partial_text', session.get('streaming_reply')) or '').strip()
    if partial:
        records.append(partial)
    return records


def _clear_streaming(session):
    session.update(
        streaming_reply='',
        streaming_work_log=[],
        streaming_phase='',
        streaming_tool_events=[],
        streaming_sources=[],
        streaming_candidates=[],
    )


def _public(session):
    result = {k: copy.deepcopy(v) for k, v in session.items()
              if k not in ('requests', 'graph_thread', 'action', 'owner', 'last_message', 'pending_clarification')}
    result['messages'] = [{**m, 'text': m['content']} for m in result['history']]
    result.setdefault('memory', {'summary': '', 'through_id': None, 'compacted_messages': 0})
    result.setdefault('protocol', 'openai-chat')
    result.setdefault('error_details', None)
    result.setdefault('streaming_work_log', [])
    result.setdefault('streaming_phase', '')
    result.setdefault('streaming_tool_events', [])
    result.setdefault('streaming_sources', [])
    result.setdefault('streaming_candidates', [])
    result.setdefault('video_candidates', {})
    result['folder_candidates'] = copy.deepcopy((session.get('pending_clarification') or {}).get('candidates', []))
    result['pending_plan_id'] = ((result.get('plan') or {}).get('plan_id')
                                 if result['status'] == 'awaiting_approval' else None)
    if result['status'] in ('planning', 'executing', 'undoing') and session['session_id'] not in ACTIVE:
        result['status'] = 'interrupted'
        result['error'] = '上次任务已中断，请显式恢复；不会自动执行或重试模型'
    return result


def _settings(db):
    return db.execute('SELECT retention_limit,token_secret,revision FROM session_settings WHERE id=1').fetchone()


def _session_rows(db):
    return [(sid, body, json.loads(body)) for sid, body in db.execute('SELECT id,body FROM sessions ORDER BY id')]


def _retention_info(db):
    limit, _, revision = _settings(db)
    count = db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]
    return {'limit': limit, 'min_limit': RETENTION_MIN, 'max_limit': RETENTION_MAX,
            'count': count, 'over_limit': count > limit, 'revision': revision}


def retention():
    with LOCK, _db() as db:
        return _retention_info(db)


def _validate_limit(limit):
    if type(limit) is not int or not RETENTION_MIN <= limit <= RETENTION_MAX:
        raise ValueError('保留数量须为 1 到 100 的整数')


def _journal_states(rows):
    states = {}
    for sid, _, session in rows:
        plan = session.get('plan')
        if not plan:
            continue
        try:
            record = service._read(plan['plan_id'])
            states[sid] = {'status': record['status'], 'fingerprint': service._fingerprint(record)}
        except (OSError, ValueError, KeyError):
            # Unknown journal state cannot prove that recovery is unnecessary.
            states[sid] = {'status': 'unreadable'}
    return states


def _retention_preview(db, operation, limit=None):
    if operation not in ('create', 'set_limit'):
        raise ValueError('未知保留设置操作')
    current_limit, secret, settings_revision = _settings(db)
    if operation == 'create':
        if limit is not None and limit != current_limit:
            raise ValueError('新建会话必须使用当前保留数量')
        limit = current_limit
    _validate_limit(limit)
    rows = _session_rows(db)
    journals = _journal_states(rows)
    required = max(0, len(rows) + (operation == 'create') - limit)
    eligible = sorted((s for _, _, s in rows if s['status'] not in PROTECTED_STATUSES
                       and s['session_id'] not in ACTIVE and journals.get(s['session_id'], {}).get('status')
                       not in ('executing', 'undoing', 'rollback_failed', 'unreadable')),
                      key=lambda s: (s.get('updated_at', 0), s['session_id']))
    candidates = eligible[:required]
    blocked = len(candidates) < required
    snapshot = {'operation': operation, 'limit': limit, 'current_limit': current_limit,
                'settings_revision': settings_revision,
                'sessions': [(sid, body) for sid, body, _ in rows], 'active': sorted(ACTIVE), 'journals': journals}
    token = hmac.new(secret.encode(), json.dumps(snapshot, sort_keys=True).encode(), hashlib.sha256).hexdigest()
    warning = ('存在正在运行或需要恢复的会话，无法完成覆盖；请先停止或恢复任务，再重新预检。' if blocked else
               '将覆盖以下旧会话及其聊天记录。待审批计划将作废；该会话的撤销入口将消失。笔记和已执行的整理结果不变，操作审计仍保留。' if required else '')
    return {'operation': operation, 'limit': limit, 'current_limit': current_limit, 'count': len(rows),
            'required_count': required, 'evictions': [{'session_id': s['session_id'],
                'title': next((m['content'][:80] for m in s.get('history', []) if m['role'] == 'user'), '新会话'),
                'status': s['status'], 'updated_at': s.get('updated_at', 0),
                'created_at': s.get('created_at', s.get('updated_at', 0)),
                'message_count': len(s.get('history', [])), 'revision': s['revision'],
                'has_pending_plan': s['status'] == 'awaiting_approval',
                'loses_undo': (s.get('result') or {}).get('status') == 'executed'} for s in candidates],
            'protected_count': len(rows) - len(eligible), 'blocked': blocked,
            'confirmation_token': token if required and not blocked else None, 'warning': warning}


def retention_preview(operation, limit=None):
    with LOCK, _db() as db:
        return _retention_preview(db, operation, limit)


def _require_confirmation(preview, confirmation_token):
    if preview['blocked']:
        raise RetentionConflict('retention_blocked', preview)
    if confirmation_token is not None and not hmac.compare_digest(
            confirmation_token, preview['confirmation_token'] or ''):
        raise RetentionConflict('retention_stale', preview)
    if preview['required_count'] and confirmation_token is None:
        raise RetentionConflict('retention_required', preview)


def _receipt(db, key, signature):
    if not key:
        return None
    row = db.execute('SELECT signature,body FROM retention_requests WHERE id=?', (key,)).fetchone()
    if row:
        if row[0] != signature:
            raise ValueError('request_id 已被其他请求使用')
        return json.loads(row[1])
    return None


def _save_receipt(db, key, signature, result):
    if key:
        db.execute('INSERT INTO retention_requests VALUES (?,?,?)',
                   (key, signature, json.dumps(result, ensure_ascii=False)))


def owner_retired(session_id):
    # A read-only tombstone check avoids a service/session lock inversion. Missing
    # databases are legacy journals; no ordinary session execution can create them.
    path = SESSION_ROOT / 'sessions.sqlite'
    if not path.exists():
        return False
    with closing(sqlite3.connect(path, timeout=30)) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='retired_sessions'").fetchone()
        return bool(exists and db.execute('SELECT 1 FROM retired_sessions WHERE id=?', (session_id,)).fetchone())


def _evict(db, preview):
    if not preview['evictions']:
        return
    checkpoint_path = SESSION_ROOT / 'checkpoints.sqlite'
    if checkpoint_path.exists():
        db.execute('ATTACH DATABASE ? AS retention_graph', (str(checkpoint_path.resolve()),))
        tables = [row[0] for row in db.execute("SELECT name FROM retention_graph.sqlite_master WHERE type='table'")]
        thread_tables = [name for name in tables if 'thread_id' in
                         {row[1] for row in db.execute('PRAGMA retention_graph.table_info("' + name.replace('"', '""') + '")')}]
    else:
        thread_tables = []
    for item in preview['evictions']:
        sid = item['session_id']
        db.execute('INSERT OR REPLACE INTO retired_sessions VALUES (?,?)', (sid, time.time()))
        db.execute('DELETE FROM sessions WHERE id=?', (sid,))
        for table in thread_tables:
            db.execute('DELETE FROM retention_graph."' + table.replace('"', '""') +
                       '" WHERE thread_id=? OR substr(thread_id,1,33)=?', (sid, sid + ':'))
    # SQLite coordinates both live databases in this transaction. WAL crash
    # recovery may commit only one attached DB; durable tombstones also fence any
    # residual graph state/owner plan, preventing it from ever executing again.


def set_retention(limit, confirmation_token=None, request_id=None):
    _validate_limit(limit)
    signature = _signature('set_limit', {'limit': limit, 'confirmation_token': confirmation_token})
    key = request_id or ('token:' + confirmation_token if confirmation_token else None)
    with LOCK, _db() as db:
        prior = _receipt(db, key, signature)
        if prior is not None:
            return prior
        preview = _retention_preview(db, 'set_limit', limit)
        _require_confirmation(preview, confirmation_token)
        _evict(db, preview)
        db.execute('UPDATE session_settings SET retention_limit=?,revision=revision+1 WHERE id=1', (limit,))
        result = _retention_info(db)
        _save_receipt(db, key, signature, result)
        return result


def create(scope=None, provider_id=None, model_name=None, confirmation_token=None, request_id=None, protocol='openai-chat'):
    scope = copy.deepcopy(scope) if isinstance(scope, dict) else {'kind': 'all', 'folder_id': None, 'task_ids': []}
    # A UI selection is an upper bound until a message explicitly places work in scope.
    session = {'session_id': uuid.uuid4().hex, 'revision': 0, 'status': 'idle', 'created_at': time.time(),
               'scope': {**scope, 'authorized': False, 'exclude_favorites': False, 'target_count': 0},
               'query_scope': copy.deepcopy(scope),
               'target_summary': {'count': 0, 'note_ids': [], 'folder_name': None,
                                  'authorized': False, 'exclude_favorites': False},
               'history': [], 'memory': {'summary': '', 'through_id': None, 'compacted_messages': 0},
               'events': [], 'plan': None, 'result': None, 'error': None, 'error_details': None,
               'video_candidates': {},
               'streaming_reply': '', 'streaming_work_log': [], 'streaming_phase': '',
               'streaming_tool_events': [], 'streaming_sources': [], 'streaming_candidates': [],
               'protocol': protocol, 'web_search': True, 'web_search_mode': 'native',
               'requests': {}, 'action': '', 'provider_id': provider_id, 'model_name': model_name}
    with LOCK, _db() as db:
        signature = _signature('create', {'scope': scope, 'provider_id': provider_id,
                                         'model_name': model_name, 'confirmation_token': confirmation_token,
                                         'protocol': protocol})
        key = request_id or ('token:' + confirmation_token if confirmation_token else None)
        prior = _receipt(db, key, signature)
        if prior is not None:
            # A retry cannot resurrect a later-evicted session from its receipt.
            return _public(_load(db, prior['session_id']))
        preview = _retention_preview(db, 'create')
        _require_confirmation(preview, confirmation_token)
        _evict(db, preview)
        _save(db, session)
        _save_receipt(db, key, signature, {'session_id': session['session_id']})
    return _public(session)


def get(session_id):
    with LOCK, _db() as db:
        return _public(_load(db, session_id))


def list_sessions():
    with LOCK, _db() as db:
        sessions = [json.loads(row[0]) for row in db.execute(
            "SELECT body FROM sessions ORDER BY json_extract(body,'$.updated_at') DESC")]
        info = _retention_info(db)
    return {'sessions': [_public(s) for s in sessions], 'retention': info, 'runtime_id': RUNTIME_ID}


def export_backup():
    """整库备份用：只含会话正文和保留数量，不含签名密钥与图检查点。"""
    if not (SESSION_ROOT / 'sessions.sqlite').is_file():
        return None
    with LOCK, _db() as db:
        return {'schema_version': 1, 'retention_limit': _settings(db)[0],
                'sessions': [session for _, _, session in _session_rows(db)]}


def load_backup(path):
    """恢复前先确认备份中的会话可用，此时还没有改动任何数据。"""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        _validate_limit(data['retention_limit'])
        for session in data['sessions']:
            if not re.fullmatch('[a-f0-9]{32}', session['session_id']):
                raise ValueError('会话 ID 无效')
            if session.get('plan'):
                service._journal_path(session['plan']['plan_id'])
            if not all(isinstance(session[key], kind) for key, kind in
                       (('updated_at', (int, float)), ('revision', int), ('status', str),
                        ('history', list), ('events', list), ('requests', dict))):
                raise ValueError('会话内容无效')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError('备份中的助手会话已损坏，未恢复任何数据') from exc
    return data


def import_backup(data, plans):
    """合并备份中的会话，同一会话保留较新的一份。"""
    imported = {}
    with LOCK, _db() as db:
        current = {sid: session.get('updated_at', 0) for sid, _, session in _session_rows(db)}
        for session in data['sessions']:
            sid = session['session_id']
            if sid in ACTIVE or sid in COMPACTING or current.get(sid, -1) >= session['updated_at']:
                continue
            plan_id = (session.get('plan') or {}).get('plan_id')
            if session['status'] in ('planning', 'awaiting_approval'):
                # 待确认的计划依赖未备份的检查点，且只针对当时的笔记库，恢复后作废。
                work_log = _pending_work_log(session)
                session['revision'] += 1
                session.update(status='cancelled', plan=None, error=None, error_details=None,
                               pending_clarification=None)
                _history(session, 'assistant', STOPPED_TEXT, 'cancelled',
                         tool_events=session.get('streaming_tool_events'), work_log=work_log)
                _clear_streaming(session)
            db.execute('INSERT OR REPLACE INTO sessions(id,body) VALUES (?,?)',
                       (sid, json.dumps(session, ensure_ascii=False)))
            db.execute('DELETE FROM retired_sessions WHERE id=?', (sid,))
            imported[sid] = plan_id
        for source in plans.glob('*.json') if plans.is_dir() else ():
            target = service._journal_path(source.stem)
            if source.stem in imported.values() or not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        db.execute('UPDATE session_settings SET retention_limit=MAX(retention_limit,?) WHERE id=1',
                   (data['retention_limit'],))
    return len(imported)


def _signature(kind, data):
    return hashlib.sha256(json.dumps({'kind': kind, 'data': data}, sort_keys=True).encode()).hexdigest()


def _request(session, kind, data):
    signature = _signature(kind, data)
    prior = session['requests'].get(data['request_id'])
    if prior:
        if prior['signature'] != signature:
            raise ValueError('request_id 已被其他请求使用')
        return True
    if session['revision'] != data['expected_revision']:
        raise ValueError('会话版本已变化，请刷新后确认当前计划')
    session['requests'][data['request_id']] = {'signature': signature}
    return False


def _live(state):
    with LOCK, _db() as db:
        session = _load(db, state['session_id'])
        if session['revision'] != state['revision'] or session['status'] == 'cancelled':
            raise ValueError('此任务已被停止或新消息替代，晚到结果已丢弃')
        key = (state['session_id'], state['revision'])
        turn = STREAMS.get(key)
        if isinstance(turn, _TurnCancel):
            turn.check(key)
        return session


def _active_history(session):
    history = session['history']
    through = session.get('memory', {}).get('through_id')
    if through:
        index = next((i for i, item in enumerate(history) if item['id'] == through), None)
        if index is None:
            raise ValueError('上下文摘要边界无效，请检查会话记录')
        history = history[index + 1:]
    return [{key: copy.deepcopy(item[key]) for key in ('id', 'role', 'content')}
            for item in history if item['role'] in ('user', 'assistant')]


def _prepare_context(session, provider_id, model_name, force=False, extra_context=None, compaction_token=None,
                     protocol='openai-chat'):
    """Only memory changes; authorization, approval and full audit history never do."""
    budget = resolve_context(provider_id, model_name, session.get('context_limit', CONTEXT_LIMIT))
    active = _active_history(session)
    memory = copy.deepcopy(session.get('memory') or {'summary': '', 'through_id': None, 'compacted_messages': 0})
    context = None
    rounds = 0
    while rounds < 3 and (force or len(active) >= 160 or estimate_context([
            {'role': 'user', 'content': json.dumps({'summary': memory['summary'],
             'metadata': extra_context or {}}, ensure_ascii=False)}, *active]) >= budget['compact_threshold']):
        rounds += 1
        if compaction_token is not None:
            with LOCK:
                if COMPACTING.get(session['session_id']) != compaction_token:
                    raise ValueError('压缩已停止，晚到压缩结果已丢弃')
        client = service.get_client(provider_id, model_name, protocol=protocol)
        try:
            outcome = compact_history(client.client, model_name, active, summary=memory['summary'], keep_recent=4,
                                      context_limit=budget['input_limit'], threshold=budget['compact_threshold'],
                                      output_reserve=budget['output_reserve'])
        finally:
            service.close_client(client.client)
        if not outcome['compacted']:
            if context is None:
                context = copy.deepcopy(session.get('context'))
            break
        context = outcome['context']
        consumed = outcome['consumed_messages']
        if type(consumed) is not int or not 0 < consumed <= len(active) - 4:
            raise ValueError('上下文压缩返回的边界无效')
        memory.update(summary=outcome['summary'], through_id=active[consumed - 1]['id'],
                      compacted_messages=memory['compacted_messages'] + consumed)
        active = active[consumed:]
        force = False
    with LOCK, _db() as db:
        live = _load(db, session['session_id'])
        if compaction_token is not None and COMPACTING.get(session['session_id']) != compaction_token:
            raise ValueError('压缩已停止，晚到压缩结果已丢弃')
        if live['revision'] != session['revision'] or live.get('memory') != session.get('memory'):
            raise ValueError('会话已变化，晚到压缩结果已丢弃')
        live['memory'] = memory
        if compaction_token is not None:
            live.update(error=None, error_details=None, compaction_protocol=protocol)
        if context is not None:
            live['context'] = context
            _event(live, 'compacted' if memory != session.get('memory') else 'compact_skipped',
                   '上下文压缩完成，完整记录和审批计划已保留' if memory != session.get('memory') else '当前上下文无需压缩')
        _save(db, live)
    return live, active


def compact(session_id, data):
    with LOCK, _db() as db:
        session = _load(db, session_id)
        if _request(session, 'compact', data):
            return _public(session)
        if session_id in ACTIVE or session['status'] in ('planning', 'executing', 'undoing'):
            raise ValueError('当前任务未结束，请先停止或恢复')
        _save(db, session)
        token = _start_active(session_id)
        COMPACTING[session_id] = token
    try:
        live, _ = _prepare_context(session, data['provider_id'], data['model_name'], force=True,
                                   compaction_token=token, protocol=data.get('protocol', 'openai-chat'))
        return _public(live)
    except Exception as exc:
        # Failed compaction remains retryable and preserves every previous field.
        with LOCK, _db() as db:
            live = _load(db, session_id)
            if live['revision'] == session['revision']:
                live['requests'].pop(data['request_id'], None)
                live['error'] = str(exc) if isinstance(exc, SafeAIError) else model_error(exc)
                live['error_details'] = copy.deepcopy(exc.details) if isinstance(exc, SafeAIError) else None
                _save(db, live)
        raise
    finally:
        with LOCK:
            _finish_active(session_id, token)
            if COMPACTING.get(session_id) == token:
                COMPACTING.pop(session_id, None)


def cancel_compaction(session_id, data):
    """Invalidate only the running summary request, preserving approval authority."""
    with LOCK, _db() as db:
        session = _load(db, session_id)
        if _request(session, 'cancel_compaction', data):
            return _public(session)
        token = COMPACTING.pop(session_id, None)
        if token is not None:
            _finish_active(session_id, token)
            _event(session, 'compact_cancelled', '上下文压缩已停止，完整记录与审批计划已保留')
        _save(db, session)
        return _public(session)


def _confirmation(text):
    return bool(re.fullmatch(r'\s*(?:好的?[，, ]*)?(?:确认(?:执行)?|确定(?:执行)?|执行(?:吧)?|可以(?:执行)?|同意(?:执行)?|就这样(?:执行)?)[。！!\s]*', text))


def _stream_callbacks(state):
    key = (state['session_id'], state['revision'])
    with LOCK:
        _live(state)
        stream_state = STREAMS.setdefault(key, {'cancelled': False})
        if isinstance(stream_state, _TurnCancel):
            stream_state.check(key)
    text, last_save, save_interval = '', 0.0, .15

    def cancelled():
        try:
            _live(state)
            return stream_state['cancelled']
        except ValueError:
            return True

    def forward_live(event):
        sink = LIVE_SINKS.get(key)
        if sink is not None:
            try:
                sink(copy.deepcopy(event))
            except Exception:
                pass

    def event_sink(event):
        nonlocal text, last_save, save_interval
        forward_live(event)
        etype = event.get('type')
        if etype in ('work_log', 'status'):
            with LOCK, _db() as db:
                session = _load(db, state['session_id'])
                if session['revision'] != state['revision'] or session['status'] != 'planning':
                    raise ValueError('此任务已停止，未展示晚到工作过程')
                if etype == 'work_log':
                    progress = str(event.get('text') or '').strip()
                    if progress:
                        session.setdefault('streaming_work_log', []).append(progress)
                    text, last_save = '', 0.0
                    stream_state['partial_text'] = ''
                    session['streaming_reply'] = ''
                else:
                    session['streaming_phase'] = str(event.get('phase') or '')
                _save(db, session)
            return
        if etype == 'tool_event':
            with LOCK, _db() as db:
                session = _load(db, state['session_id'])
                if session['revision'] != state['revision'] or session['status'] != 'planning':
                    raise ValueError('此任务已停止，未展示晚到工具记录')
                records = session.setdefault('streaming_tool_events', [])
                record = event['event']
                if not any(old.get('id') == record.get('id') for old in records):
                    records.append(copy.deepcopy(record))
                session['streaming_tool_events'] = records[-32:]
                _save(db, session)
            return
        if etype == 'sources':
            with LOCK, _db() as db:
                session = _load(db, state['session_id'])
                if session['revision'] != state['revision'] or session['status'] != 'planning':
                    return
                session['streaming_sources'] = copy.deepcopy(event.get('sources') or [])
                _save(db, session)
            return
        if etype == 'candidates':
            with LOCK, _db() as db:
                session = _load(db, state['session_id'])
                if session['revision'] != state['revision'] or session['status'] != 'planning':
                    return
                session['streaming_candidates'] = copy.deepcopy(event.get('candidates') or [])
                _save(db, session)
            return
        if etype == 'reset':
            text = ''
        elif etype == 'delta':
            text += event.get('text') or ''
            if len(text) > 100000:
                raise ValueError('模型返回内容过长')
        else:
            return
        stream_state['partial_text'] = text
        now = time.monotonic()
        if text and now - last_save < save_interval:
            return
        with LOCK, _db() as db:
            session = _load(db, state['session_id'])
            if session['revision'] != state['revision'] or session['status'] != 'planning':
                raise ValueError('此任务已停止，未展示晚到内容')
            session['streaming_reply'] = text
            if etype == 'delta' and text:
                session['streaming_phase'] = 'generating'
            _save(db, session)
        last_save = now if text else 0.0
        # Each save rewrites the whole session; long sessions save less often.
        save_interval = max(.15, 10 * (time.monotonic() - now))

    return cancelled, event_sink, stream_state


def _lightweight_overview():
    with service.folders.LOCK:
        public_folders = service.folders._public(service.folders._read())['folders']
    return {'folders': public_folders, 'note_count': _live_note_count()}


def _live_note_count():
    """Count without opening manifests: they embed transcripts and every version.
    Deletion always journals first, so only journalled notes can be pending."""
    root, valid = service.notes.ROOT, service.notes.TASK_ID
    journals = {path.stem: path for path in (root / '_pending_deletions').glob('*.json') if valid.fullmatch(path.stem)}
    live = set()
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                task_id = entry.name.rsplit('__', 1)[-1]
                if ('__' in entry.name and valid.fullmatch(task_id) and entry.is_dir(follow_symlinks=False)
                        and os.path.isfile(os.path.join(entry.path, '_meta', 'manifest.json'))):
                    live.add(task_id)
                    if task_id in journals:
                        journals[task_id] = Path(entry.path) / '_meta' / 'manifest.json'
    except FileNotFoundError:
        return 0
    for task_id, path in journals.items():
        try:
            pending = json.loads(path.read_text(encoding='utf-8')).get('deletion_pending')
        except (OSError, ValueError):
            pending = True
        (live.discard if pending else live.add)(task_id)
    return len(live)


def _agent_node(state):
    """Unified tool-calling loop node replacing regex dual-track routing (0.6.0 1A model)."""
    session = _live(state)
    overview = _lightweight_overview()
    session, history = _prepare_context(
        session,
        state['provider_id'],
        state['model_name'],
        extra_context={'instruction': state['instruction'], 'library_overview': overview},
        protocol=state.get('protocol', 'openai-chat'),
    )
    context, sources, tool_events, work_log = {}, [], [], []
    plans, candidates, video_meta = [], [], {}
    registry = copy.deepcopy(session.get('video_candidates') or {})
    owner = {'session_id': state['session_id'], 'revision': state['revision']}
    cancelled, event_sink, stream_state = _stream_callbacks(state)
    try:
        text = service.answer(
            state['instruction'],
            state['provider_id'],
            state['model_name'],
            history,
            '',
            session['target_summary'],
            [],
            reasoning_effort=state.get('reasoning_effort', 'auto'),
            context_limit=state.get('context_limit', CONTEXT_LIMIT),
            context_sink=context,
            memory_summary=session['memory']['summary'],
            protocol=state.get('protocol', 'openai-chat'),
            sources_sink=sources,
            web_search=state.get('web_search', True),
            web_search_mode=state.get('web_search_mode', 'native'),
            query_filters=state.get('query_filters'),
            cancellation=cancelled,
            event_sink=event_sink,
            stream_state=stream_state,
            tool_events_sink=tool_events,
            work_log_sink=work_log,
            allow_plan=True,
            plan_owner=owner,
            plan_sink=plans,
            candidates_sink=candidates,
            registered_candidates=registry,
            video_meta_sink=video_meta,
            library_overview=overview,
        )
    except Exception as exc:
        if plans:
            with service.LOCK:
                for p in plans:
                    try:
                        rec = service._read(p['plan_id'])
                        rec['status'] = 'superseded'
                        service._save(rec)
                    except (OSError, ValueError, FileNotFoundError):
                        pass
        exc.stopped = stream_state['cancelled']
        exc.sources = sources
        exc.tool_events = tool_events
        exc.work_log = work_log
        exc.video_candidates = candidates
        exc.video_search_meta = video_meta
        raise

    try:
        _live(state)
    except ValueError:
        if plans:
            with service.LOCK:
                for p in plans:
                    try:
                        rec = service._read(p['plan_id'])
                        rec['status'] = 'superseded'
                        service._save(rec)
                    except (OSError, ValueError, FileNotFoundError):
                        pass
        raise

    # 持久化本轮新签发的服务端视频候选登记表（最多保留最近 VIDEO_CANDIDATES_MAX 条）
    if registry != (session.get('video_candidates') or {}):
        if len(registry) > VIDEO_CANDIDATES_MAX:
            keys = list(registry.keys())[-VIDEO_CANDIDATES_MAX:]
            registry = {k: registry[k] for k in keys}
        with LOCK, _db() as db:
            live = _load(db, state['session_id'])
            if live['revision'] == state['revision']:
                live['video_candidates'] = registry
                _save(db, live)

    context.update(
        compacted=bool(session['memory']['compacted_messages']),
        compacted_messages=session['memory']['compacted_messages'],
    )
    proposed = plans[-1] if plans else None
    if proposed is not None:
        proposed['context'] = copy.deepcopy(context)
    return {
        'route': 'propose' if proposed else 'completed',
        'text': text,
        'plan': proposed,
        'context': context,
        'sources': sources,
        'tool_events': tool_events,
        'work_log': work_log,
        'video_candidates': candidates,
        'video_search_meta': video_meta,
    }


def _approval_node(state):
    _live(state)
    answer = interrupt({'session_id': state['session_id'], 'revision': state['revision'],
                        'plan_id': state['plan']['plan_id'], 'operations': state['plan']['operations']})
    if answer != {'approved': True, 'plan_id': state['plan']['plan_id'], 'revision': state['revision']}:
        raise ValueError('审批与当前计划不匹配')
    return {}


def _execute_node(state):
    # The router holds LOCK throughout resume; cancellation/edits cannot interleave
    # with irreversible metadata commit. Journal execute is itself idempotent.
    _live(state)
    return {'result': service.execute(state['plan']['plan_id'], owner={
        'session_id': state['session_id'], 'revision': state['revision']})}


@contextmanager
def _graph():
    SESSION_ROOT.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(SESSION_ROOT / 'checkpoints.sqlite', check_same_thread=False)
    try:
        saver = SqliteSaver(connection)
        builder = StateGraph(GraphState)
        builder.add_node('agent', _agent_node)
        builder.add_node('approval', _approval_node)
        builder.add_node('execute', _execute_node)
        builder.add_edge(START, 'agent')
        builder.add_conditional_edges(
            'agent',
            lambda state: bool((state.get('plan') or {}).get('operations')),
            {True: 'approval', False: END},
        )
        builder.add_edge('approval', 'execute')
        builder.add_edge('execute', END)
        # Explicitly suppress optional LangSmith telemetry even when the user has
        # globally enabled tracing. Context variables also propagate to graph nodes.
        # Do not mutate the user's process/system environment.
        with tracing_context(enabled=False):
            yield builder.compile(checkpointer=saver)
    finally:
        connection.close()


def _config(session):
    return {'configurable': {'thread_id': session['graph_thread']}, 'callbacks': []}


def message(session_id, data, *, live_sink=None, turn_cancel=None):
    if turn_cancel is not None:
        with LOCK:
            turn_cancel.check(None)
    if data['instruction'].strip().lower() in ('/compact', '压缩上下文'):
        return compact(session_id, {**{key: data[key] for key in
                                   ('expected_revision', 'request_id', 'provider_id', 'model_name')},
                                   'protocol': data.get('protocol', 'openai-chat')})
    scope = copy.deepcopy(data.get('scope')) if isinstance(data.get('scope'), dict) else {'kind': 'all', 'folder_id': None, 'task_ids': []}
    with LOCK, _db() as db:
        session = _load(db, session_id)
        if _request(session, 'message', data):
            return _public(session)
        if (session_id in COMPACTING and session['status'] != 'cancelled') or session['status'] in ('planning', 'executing', 'undoing'):
            raise ValueError('当前任务未结束，请先停止或恢复')
        if _confirmation(data['instruction']):
            _history(session, 'user', data['instruction'])
            text = ('当前计划仍待审批，请点击这份计划的“确认执行”按钮；此次文字回复没有执行或替换计划。'
                    if session['status'] == 'awaiting_approval' and session.get('plan') else
                    '当前没有待审批的可执行计划。请先说明操作和笔记范围；生成计划后再点击“确认执行”。')
            _history(session, 'assistant', text, 'confirmation_hint')
            _event(session, 'confirmation_hint', text)
            _save(db, session)
            return _public(session)
        if session.get('plan') and session['status'] == 'awaiting_approval':
            _history(session, 'assistant', '上一版计划已失效；需要重新确认新计划。', 'superseded')
        revision = session['revision'] + 1
        key = (session_id, revision)
        if turn_cancel is not None:
            turn_cancel.check(None)
        session['revision'] = revision
        session.update(
            status='planning', plan=None, error=None, error_details=None, result=None, context=None,
            streaming_reply='', streaming_tool_events=[], streaming_work_log=[], streaming_phase='preparing',
            streaming_sources=[], streaming_candidates=[],
            pending_clarification=None,
            reasoning_effort=data.get('reasoning_effort', 'auto'),
            context_limit=data.get('context_limit', CONTEXT_LIMIT),
            protocol=data.get('protocol', 'openai-chat'),
            web_search=data.get('web_search', True),
            web_search_mode=data.get('web_search_mode', 'native'),
            query_scope=copy.deepcopy(scope),
            provider_id=data['provider_id'],
            model_name=data['model_name'],
            graph_thread=session_id + ':' + str(revision),
            last_message=copy.deepcopy(data),
        )
        _history(session, 'user', data['instruction'])
        _event(session, 'planning', '正在处理知识助手请求')
        _save(db, session)
        token = _start_active(session_id)
        if live_sink is not None:
            LIVE_SINKS[key] = live_sink
        if turn_cancel is not None:
            turn_cancel.key = key
            STREAMS[key] = turn_cancel

    retired = False

    def retire():
        nonlocal retired
        if not retired:
            LIVE_SINKS.pop(key, None)
            STREAMS.pop(key, None)
            if turn_cancel is not None:
                turn_cancel.finished = True
            _finish_active(session_id, token)
            retired = True

    try:
        with _graph() as graph:
            output = graph.invoke({
                'session_id': session_id,
                'revision': revision,
                'instruction': data['instruction'],
                'scope': scope,
                'provider_id': data['provider_id'],
                'model_name': data['model_name'],
                'protocol': data.get('protocol', 'openai-chat'),
                'web_search': data.get('web_search', True),
                'web_search_mode': data.get('web_search_mode', 'native'),
                'reasoning_effort': data.get('reasoning_effort', 'auto'),
                'context_limit': data.get('context_limit', CONTEXT_LIMIT),
            }, _config(session))
        with LOCK, _db() as db:
            session = _load(db, session_id)
            if session['revision'] != revision:
                retire()
                return _public(session)
            if turn_cancel is not None:
                turn_cancel.check(key)
            status = 'awaiting_approval' if output.get('__interrupt__') else 'completed'
            plan = output.get('plan')
            session.update(
                status=status,
                plan=plan,
                error=None,
                context=output.get('context'),
                streaming_reply='',
            )
            if plan:
                session['owner'] = {'session_id': session_id, 'revision': revision}
                session['target_summary'] = {
                    'count': plan.get('scope_count', 0),
                    'note_ids': [n['id'] for n in plan.get('notes', [])],
                    'folder_name': None,
                    'authorized': True,
                    'exclude_favorites': False,
                }
            _history(
                session,
                'assistant',
                output['text'],
                status,
                sources=output.get('sources'),
                tool_events=output.get('tool_events'),
                work_log=output.get('work_log') or session.get('streaming_work_log'),
                video_candidates=output.get('video_candidates'),
                video_search_meta=output.get('video_search_meta') or None,
                plan_id=plan['plan_id'] if plan else None,
            )
            _clear_streaming(session)
            _event(session, status, output['text'])
            _save(db, session)
            retire()
            return _public(session)
    except Exception as exc:
        detail = str(exc) if isinstance(exc, SafeAIError) else model_error(exc)
        with LOCK, _db() as db:
            session = _load(db, session_id)
            if session['revision'] == revision:
                work_log = _pending_work_log(session)
                # We closed this stream ourselves, so its error says nothing about the model.
                stopped = (turn_cancel is not None and turn_cancel['cancelled']) or getattr(exc, 'stopped', False)
                session.update(
                    status='cancelled' if stopped else 'failed',
                    error=None if stopped else detail,
                    plan=None,
                    streaming_reply='',
                    error_details=copy.deepcopy(exc.details) if isinstance(exc, SafeAIError) and not stopped else None,
                )
                _history(
                    session,
                    'assistant',
                    STOPPED_TEXT if stopped else '模型请求未完成：' + detail,
                    session['status'],
                    sources=getattr(exc, 'sources', None),
                    tool_events=getattr(exc, 'tool_events', None) or session.get('streaming_tool_events'),
                    work_log=work_log or getattr(exc, 'work_log', None),
                    video_candidates=getattr(exc, 'video_candidates', None),
                    video_search_meta=getattr(exc, 'video_search_meta', None) or None,
                )
                _clear_streaming(session)
                _event(session, session['status'], STOPPED_EVENT if stopped else '任务失败，没有执行修改')
                _save(db, session)
            retire()
            return _public(session)
    finally:
        with LOCK:
            retire()


def action(session_id, kind, data):
    with LOCK:
        with _db() as db:
            session = _load(db, session_id)
            if _request(session, kind, data):
                return _public(session)
            if session_id in COMPACTING and kind != 'cancel':
                raise ValueError('当前任务未结束，请先停止或恢复')
            plan = session.get('plan')
            if kind in ('approve', 'undo') and (not plan or data.get('plan_id') != plan['plan_id']):
                raise ValueError('计划已失效或与当前会话不匹配')
            if kind == 'approve' and session['status'] != 'awaiting_approval':
                # Same plan can also be confirmed with a fresh request id without applying twice.
                if session['status'] == 'completed' and (session.get('result') or {}).get('status') == 'executed':
                    _save(db, session)
                    return _public(session)
                raise ValueError('当前会话没有待审批计划')
            if kind == 'undo' and (session['status'] != 'completed' or not session.get('result')):
                raise ValueError('当前没有可撤销的执行')
            if kind == 'cancel':
                if session['status'] in ('executing', 'undoing'):
                    raise ValueError('执行阶段已提交，请完成后使用撤销')
                # The aborted worker may already have recorded this stop.
                recorded = session['status'] == 'cancelled' and session_id not in ACTIVE
                work_log = _pending_work_log(session)
                stream_state = STREAMS.get((session_id, session['revision']))
                if isinstance(stream_state, _TurnCancel):
                    stream_state.disconnect()
                elif stream_state is not None:
                    stream_state['cancelled'] = True
                    close_stream = stream_state.get('stream_close')
                    if close_stream:
                        close_stream()
                session['revision'] += 1
                session.update(status='cancelled', plan=None, error=None, error_details=None, streaming_reply='',
                               pending_clarification=None)
                if not recorded:
                    _history(session, 'assistant', STOPPED_TEXT, 'cancelled',
                             tool_events=session.get('streaming_tool_events'), work_log=work_log)
                    _event(session, 'cancelled', STOPPED_EVENT)
                _clear_streaming(session)
                _save(db, session)
                return _public(session)
            if kind == 'recover' and session['status'] not in ('planning', 'executing', 'undoing', 'failed'):
                raise ValueError('此会话不需要恢复')
            if kind == 'recover' and session_id in ACTIVE:
                raise ValueError('任务仍在运行，请先停止')
            session['status'] = 'executing' if kind == 'approve' else 'undoing' if kind == 'undo' else 'interrupted'
            _save(db, session)
            token = _start_active(session_id)
        # LangGraph runs nodes on its worker executor. Release the coordinator lock
        # during invoke; persisted executing/undoing status rejects competing writes.
        LOCK.release()
        try:
            if kind == 'approve':
                with _graph() as graph:
                    output = graph.invoke(Command(resume={'approved': True, 'plan_id': plan['plan_id'],
                                                          'revision': session['owner']['revision']}), _config(session))
                result = output['result']
            elif kind == 'undo':
                result = service.undo(plan['plan_id'], owner=session['owner'])
            elif kind == 'recover':
                result = service.recover(plan['plan_id'], owner=session['owner']) if plan else None
            else:
                raise ValueError('未知会话操作')
            with _db() as db:
                session = _load(db, session_id)
                session['revision'] += 1
                session.update(status='completed' if kind != 'recover' else 'failed', result=result, error=None,
                               error_details=None)
                if result:
                    session['plan'] = result
                if kind == 'recover':
                    session['plan'] = None
                text = {'approve': '已按确认计划完成修改，可撤销。', 'undo': '已撤销本次修改。',
                        'recover': '中断任务已恢复为安全状态，请重新发送要求生成新计划；未自动重试模型。'}[kind]
                _history(session, 'assistant', text, kind)
                _event(session, kind, text)
                _save(db, session)
                return _public(session)
        except Exception as exc:
            with _db() as db:
                session = _load(db, session_id)
                session['revision'] += 1
                session.update(status='failed', error=str(exc))
                _event(session, 'failed', str(exc))
                _history(session, 'assistant', '操作失败：' + str(exc), 'failed')
                _save(db, session)
                return _public(session)
        finally:
            LOCK.acquire()
            _finish_active(session_id, token)


def stream_message(session_id, data, cancellation=None):
    """Bridge unified LangGraph message execution to real-time SSE frames."""
    event_queue = queue.Queue()
    sentinel = object()
    turn_cancel = _TurnCancel()

    def on_live_event(raw):
        etype = raw.get('type')
        if etype == 'delta':
            event_queue.put({'type': 'delta', 'text': raw.get('text') or ''})
        elif etype == 'reset':
            event_queue.put({'type': 'reset'})
        elif etype == 'status':
            event_queue.put({'type': 'work', 'phase': raw.get('phase') or '', 'tool': raw.get('tool')})
        elif etype == 'work_log':
            event_queue.put({'type': 'work', 'text': raw.get('text') or ''})
        elif etype == 'tool_event':
            event_queue.put({'type': 'tool', 'event': copy.deepcopy(raw.get('event') or {})})
        elif etype == 'sources':
            event_queue.put({'type': 'sources', 'sources': copy.deepcopy(raw.get('sources') or [])})
        elif etype == 'candidates':
            event_queue.put({
                'type': 'candidates',
                'candidates': copy.deepcopy(raw.get('candidates') or []),
                'platform_status': copy.deepcopy(raw.get('platform_status') or {}),
                'warnings': list(raw.get('warnings') or []),
            })
        elif etype == 'plan':
            event_queue.put({'type': 'plan', 'plan': copy.deepcopy(raw.get('plan'))})

    def runner():
        try:
            result = message(session_id, data, live_sink=on_live_event, turn_cancel=turn_cancel)
            event_queue.put({'type': 'done', 'session': result})
        except SafeAIError as exc:
            event_queue.put({'type': 'error', 'code': 500, 'msg': str(exc), 'data': {'error_details': exc.details}})
        except FileNotFoundError as exc:
            event_queue.put({'type': 'error', 'code': 404, 'msg': str(exc)})
        except ValueError as exc:
            event_queue.put({'type': 'error', 'code': 409, 'msg': str(exc), 'data': getattr(exc, 'data', None)})
        except Exception as exc:
            detail = str(exc) if isinstance(exc, RuntimeError) else '知识助手流式请求失败，请检查所选模型连接或后端日志'
            event_queue.put({'type': 'error', 'code': 500, 'msg': detail})
        finally:
            event_queue.put(sentinel)

    yield {'type': 'meta', 'session_id': session_id, 'expected_revision': data.get('expected_revision')}
    if cancellation and cancellation.get('cancelled'):
        return
    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    try:
        while True:
            if cancellation and cancellation.get('cancelled'):
                break
            try:
                item = event_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is sentinel:
                break
            yield item
    finally:
        turn_cancel.disconnect()


def enqueue_session_candidates(session_id, data):
    """Anti-injection batch enqueue: resolve server-registered candidate_ids only."""
    from app.domains.ingestion import collection

    raw_ids = data.get('candidate_ids') or []
    ordered_ids = list(dict.fromkeys(str(cid).strip() for cid in raw_ids if str(cid).strip()))
    if not ordered_ids:
        raise ValueError('请至少勾选 1 个候选视频')

    with LOCK, _db() as db:
        session = _load(db, session_id)
        registry = session.get('video_candidates') or {}
        items = []
        id_order = []
        for cid in ordered_ids:
            record = registry.get(cid)
            if not isinstance(record, dict) or not record.get('url'):
                raise ValueError(f'视频候选 {cid} 不存在或不属于当前会话')
            items.append({
                'url': record['url'],
                'platform': record.get('platform') or '',
                'title': record.get('title') or record['url'],
            })
            id_order.append(cid)

    batch_result = collection.enqueue_batch_items(
        items=items,
        model_name=data['model_name'],
        provider_id=data['provider_id'],
        style=data.get('style') or 'knowledge',
        formats=data.get('formats') or ['link'],
        extras=data.get('extras'),
        screenshot=bool(data.get('screenshot', False)),
        link=bool(data.get('link', True)),
        video_understanding=bool(data.get('video_understanding', False)),
        video_interval=int(data.get('video_interval') or 0),
        grid_size=list(data.get('grid_size') or []),
        frame_mode=data.get('frame_mode') or 'dynamic',
        output_language=data.get('output_language') or 'zh-CN',
        create_folder=bool(data.get('create_folder', False)),
        folder_name=data.get('folder_name'),
        folder_id=data.get('folder_id'),
    )

    enqueued = batch_result.get('enqueued') or []
    url_to_cid = {items[idx]['url']: id_order[idx] for idx in range(len(id_order))}
    cid_status = {}
    enriched_enqueued = []
    for entry in enqueued:
        cid = url_to_cid.get(entry.get('url'))
        enriched = {**entry, 'candidate_id': cid} if cid else dict(entry)
        enriched_enqueued.append(enriched)
        if cid:
            cid_status[cid] = {
                'enqueued_task_id': entry.get('task_id'),
                'enqueued_job_id': entry.get('job_id'),
                'enqueued_batch_id': batch_result.get('batch_id'),
            }

    if cid_status:
        with LOCK, _db() as db:
            live = _load(db, session_id)
            reg = live.setdefault('video_candidates', {})
            for cid, patch_info in cid_status.items():
                if isinstance(reg.get(cid), dict):
                    reg[cid].update(patch_info)
            for msg in live.get('history') or []:
                for cand in msg.get('video_candidates') or []:
                    cid = cand.get('candidate_id')
                    if cid in cid_status:
                        cand.update(cid_status[cid])
            _save(db, live)

    return {
        'batch_id': batch_result.get('batch_id'),
        'folder': batch_result.get('folder'),
        'enqueued': enriched_enqueued,
        'skipped': batch_result.get('skipped') or [],
    }


def _derive_note_title(session, msg_index, msg, explicit_title):
    if isinstance(explicit_title, str) and explicit_title.strip():
        return explicit_title.strip()[:120]
    history = session.get('history') or []
    for idx in range(msg_index - 1, -1, -1):
        if history[idx].get('role') == 'user':
            prompt = str(history[idx].get('content') or '').strip()
            prompt = re.sub(r'^(?:请帮我|帮我|请问|请)', '', prompt).strip(' ，,。？！?!')
            if prompt:
                return prompt[:48]
    for line in str(msg.get('content') or '').splitlines():
        cleaned = line.strip().lstrip('#').strip()
        if cleaned:
            return cleaned[:48]
    return '知识助手整理笔记'


def _format_sources_appendix(sources):
    if not sources:
        return ''
    lines = ['', '---', '', '## 参考来源', '']
    seen = set()
    for src in sources:
        if not isinstance(src, dict):
            continue
        stype = src.get('source_type') or src.get('type') or ''
        if stype == 'web' and src.get('url'):
            key = ('web', src['url'])
            if key in seen:
                continue
            seen.add(key)
            title = str(src.get('title') or src['url']).strip()[:160]
            lines.append(f'- [{title}]({src["url"]})')
        elif src.get('note_id') or src.get('title'):
            title = str(src.get('title') or src.get('note_id') or '库内笔记').strip()[:160]
            sec = str(src.get('section_title') or '').strip()[:120]
            key = ('note', src.get('note_id'), sec)
            if key in seen:
                continue
            seen.add(key)
            suffix = f' · {sec}' if sec and sec not in ('元数据', '笔记信息') else ''
            lines.append(f'- 库内笔记：{title}{suffix}')
    return '\n'.join(lines) if len(lines) > 5 else ''


def save_message_as_note(session_id, data):
    """Persist an assistant message and its verified sources as a standard records-v2 note."""
    message_id = str(data.get('message_id') or '').strip()
    folder_id = data.get('folder_id')
    if folder_id is not None:
        folder_id = str(folder_id).strip() or None
        if folder_id and folder_id != service.folders.DEFAULT_ID:
            service.notes.valid_id(folder_id)
            known = {f['id'] for f in service.folders.list_folders().get('folders') or []}
            if folder_id not in known:
                raise FileNotFoundError('目标文件夹不存在')

    with LOCK, _db() as db:
        session = _load(db, session_id)
        history = session.get('history') or []
        found_idx = next(
            (i for i, item in enumerate(history) if item.get('id') == message_id and item.get('role') == 'assistant'),
            None,
        )
        if found_idx is None:
            raise FileNotFoundError('未找到对应的助手回答')
        msg = history[found_idx]
        content = str(msg.get('content') or '').strip()
        if not content:
            raise ValueError('该回答没有可保存的正文内容')
        existing_id = msg.get('saved_note_id')
        if existing_id and service.notes.get_task(existing_id) is not None:
            return {
                'task_id': existing_id,
                'title': msg.get('saved_note_title') or _derive_note_title(session, found_idx, msg, data.get('title')),
                'already_saved': True,
            }
        final_title = _derive_note_title(session, found_idx, msg, data.get('title'))
        sources = copy.deepcopy(msg.get('sources') or [])
        model_name = session.get('model_name') or ''
        provider_id = session.get('provider_id') or ''

    appendix = _format_sources_appendix(sources)
    final_markdown = content + ('\n' + appendix if appendix else '')
    task_id = f'asst-{uuid.uuid4().hex[:12]}'
    ver_id = f'v-{uuid.uuid4().hex[:8]}'
    now_iso = datetime.now(timezone.utc).isoformat()

    service.notes.save_task({
        'id': task_id,
        'status': 'SUCCESS',
        'createdAt': now_iso,
        'audioMeta': {
            'title': final_title,
            'platform': 'assistant',
            'video_id': task_id,
            'duration': 0,
        },
        'formData': {
            'platform': 'assistant',
            'model_name': model_name,
            'provider_id': provider_id,
            'style': 'assistant',
            'session_id': session_id,
            'message_id': message_id,
        },
        'markdown': [
            {
                'ver_id': ver_id,
                'content': final_markdown,
                'style': 'assistant',
                'model_name': model_name,
                'created_at': now_iso,
            }
        ],
        'transcript': {'language': 'zh', 'full_text': '', 'segments': []},
        'sources': sources,
    })

    if folder_id and folder_id != service.folders.DEFAULT_ID:
        service.folders.move_notes([task_id], folder_id)

    with LOCK, _db() as db:
        live = _load(db, session_id)
        for item in live.get('history') or []:
            if item.get('id') == message_id:
                item['saved_note_id'] = task_id
                item['saved_note_title'] = final_title
                break
        _save(db, live)

    return {'task_id': task_id, 'title': final_title, 'already_saved': False}
