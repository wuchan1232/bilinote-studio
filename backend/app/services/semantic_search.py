"""Optional semantic layer for library search: embeddings + reciprocal rank fusion.

Off by default. When the user picks an OpenAI-compatible provider and an embedding
model, note sections are embedded in the background and stored in a local SQLite
file. Keyword search keeps working unchanged; semantic hits are fused in only
when an index for the configured model exists, and any failure falls back to
keyword results. Note text leaves the machine only for the provider the user chose.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path

logger = logging.getLogger(__name__)

SETTINGS_FILE = 'semantic_search.json'
INDEX_FILE = 'semantic_index.sqlite3'
SUPPORTED_PROTOCOLS = ('openai-chat', 'openai-responses')
EMBED_BATCH = 16
EMBED_TEXT_LIMIT = 1500
MAX_SECTIONS = 20000
RRF_K = 60
QUERY_TOP_K = 20
# Cosine floors differ by model, so keep hits close to the best one and above a low floor.
MIN_SCORE = 0.25
RELATIVE_SCORE = 0.8
QUERY_CACHE_SIZE = 64

STATE_DIR: Path | None = None
_LOCK = threading.RLock()
_MATRIX = {'key': None, 'generation': -1, 'rows': [], 'matrix': None}
_GENERATION = 0
_QUERY_CACHE: OrderedDict = OrderedDict()


class SemanticSearchError(Exception):
    """A user-facing configuration or provider problem."""


_SECRET_SNIPPET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+)", re.IGNORECASE)


def _safe_error_message(error: Exception) -> str:
    text = _SECRET_SNIPPET_RE.sub("[REDACTED]", str(error)).strip()
    return (text or type(error).__name__)[:260]


def _state_dir() -> Path:
    if STATE_DIR is not None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        return STATE_DIR
    from app.utils.path_helper import get_data_dir
    return Path(get_data_dir())


# ---------------------------------------------------------------- settings

DEFAULT_SETTINGS = {'enabled': False, 'provider_id': '', 'model': ''}


def read_settings() -> dict:
    path = _state_dir() / SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return dict(DEFAULT_SETTINGS)
    if not isinstance(data, dict):
        return dict(DEFAULT_SETTINGS)
    return {'enabled': data.get('enabled') is True,
            'provider_id': str(data.get('provider_id') or '')[:200],
            'model': str(data.get('model') or '').strip()[:200]}


def _provider(provider_id: str) -> dict | None:
    if not provider_id:
        return None
    from app.services.provider import ProviderService
    return ProviderService.get_provider_by_id(provider_id)


def eligible_providers() -> list[dict]:
    from app.services.provider import ProviderService
    providers = []
    for item in ProviderService.get_all_providers_safe():
        if item and item.get('enabled') and item.get('protocol') in SUPPORTED_PROTOCOLS:
            providers.append({'id': item['id'], 'name': item.get('name') or item['id'],
                              'api_key_configured': bool(item.get('api_key_configured'))})
    return providers


def save_settings(enabled, provider_id, model) -> dict:
    if type(enabled) is not bool:
        raise ValueError('enabled 须为布尔值')
    provider_id = str(provider_id or '').strip()
    model = str(model or '').strip()
    if len(model) > 200 or len(provider_id) > 200:
        raise ValueError('服务商或模型名称过长')
    if enabled:
        if not provider_id or not model:
            raise ValueError('请先选择服务商并填写向量模型名称')
        provider = _provider(provider_id)
        if not provider:
            raise ValueError('所选服务商不存在，请刷新后重试')
        if provider.get('protocol') not in SUPPORTED_PROTOCOLS:
            raise ValueError('语义检索只支持 OpenAI 兼容接口的服务商')
        if not provider.get('api_key'):
            raise ValueError('所选服务商还没有可用的 API Key')
    settings = {'enabled': enabled, 'provider_id': provider_id, 'model': model}
    path = _state_dir() / SETTINGS_FILE
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(settings, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)
    _QUERY_CACHE.clear()
    return settings


def embedding_key(settings: dict, provider: dict | None) -> str:
    """Identify the vector space; switching model or endpoint invalidates stored vectors."""
    base_url = str((provider or {}).get('base_url') or '').rstrip('/')
    raw = json.dumps([settings.get('provider_id'), base_url, settings.get('model')], ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]


# ---------------------------------------------------------------- embedder

def _make_embedder(settings: dict, provider: dict):
    """Return a callable embedding a list of texts via the provider's /embeddings API."""
    from app.utils.openai_client import build_openai_client
    client = build_openai_client(provider.get('api_key'), provider.get('base_url'),
                                 key_label=f"{provider.get('name') or '所选服务商'} 的 API Key",
                                 timeout=60.0).with_options(max_retries=2)
    model = settings['model']

    def embed(texts):
        response = client.embeddings.create(model=model, input=list(texts))
        data = sorted(response.data, key=lambda item: item.index)
        return [list(item.embedding) for item in data]
    return embed


def _active():
    """Return (settings, provider, key) when semantic search is configured, else None."""
    settings = read_settings()
    if not settings['enabled'] or not settings['provider_id'] or not settings['model']:
        return None
    provider = _provider(settings['provider_id'])
    if not provider or provider.get('protocol') not in SUPPORTED_PROTOCOLS or not provider.get('api_key'):
        return None
    return settings, provider, embedding_key(settings, provider)


# ---------------------------------------------------------------- storage

def _connect():
    connection = sqlite3.connect(_state_dir() / INDEX_FILE, timeout=10)
    connection.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    connection.execute('CREATE TABLE IF NOT EXISTS chunks (note_id TEXT NOT NULL, section_id TEXT NOT NULL, '
                       'version_id TEXT NOT NULL, text_hash TEXT NOT NULL, dim INTEGER NOT NULL, '
                       'vector BLOB NOT NULL, PRIMARY KEY (note_id, section_id))')
    return connection


def _bump():
    global _GENERATION
    with _LOCK:
        _GENERATION += 1


def _stored_key(connection) -> str | None:
    row = connection.execute("SELECT value FROM meta WHERE key = 'embedding_key'").fetchone()
    return row[0] if row else None


def _reset_if_key_changed(connection, key: str) -> None:
    if _stored_key(connection) != key:
        connection.execute('DELETE FROM chunks')
        connection.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('embedding_key', ?)", (key,))
        connection.commit()
        _bump()


def clear_index() -> None:
    with _LOCK:
        connection = _connect()
        try:
            connection.execute('DELETE FROM chunks')
            connection.execute("DELETE FROM meta WHERE key = 'embedding_key'")
            connection.commit()
        finally:
            connection.close()
        _bump()
        _QUERY_CACHE.clear()


def index_stats(key: str | None = None) -> dict:
    connection = _connect()
    try:
        stored = _stored_key(connection)
        if key is not None and stored != key:
            return {'sections': 0, 'notes': 0}
        sections, notes = connection.execute('SELECT COUNT(*), COUNT(DISTINCT note_id) FROM chunks').fetchone()
        return {'sections': sections, 'notes': notes}
    finally:
        connection.close()


def indexed_versions(key: str) -> dict:
    connection = _connect()
    try:
        if _stored_key(connection) != key:
            return {}
        return dict(connection.execute('SELECT note_id, MIN(version_id) FROM chunks GROUP BY note_id').fetchall())
    finally:
        connection.close()


def _normalize_vector(values):
    import numpy as np
    vector = np.asarray(values, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    if not vector.size or not np.isfinite(norm) or norm == 0.0:
        raise SemanticSearchError('向量模型返回了无效的向量')
    return vector / norm


def _load_matrix(key: str):
    import numpy as np
    with _LOCK:
        if _MATRIX['key'] == key and _MATRIX['generation'] == _GENERATION:
            return _MATRIX['rows'], _MATRIX['matrix']
        generation = _GENERATION
    connection = _connect()
    try:
        if _stored_key(connection) != key:
            rows, matrix = [], None
        else:
            fetched = connection.execute('SELECT note_id, section_id, version_id, dim, vector FROM chunks '
                                         'ORDER BY note_id, section_id').fetchall()
            dims = {row[3] for row in fetched}
            if len(dims) > 1:
                logger.warning('Semantic index has mixed dimensions; ignoring it until rebuilt')
                fetched = []
            rows = [(row[0], row[1], row[2]) for row in fetched]
            matrix = (np.vstack([np.frombuffer(row[4], dtype=np.float32) for row in fetched])
                      if fetched else None)
    finally:
        connection.close()
    with _LOCK:
        _MATRIX.update(key=key, generation=generation, rows=rows, matrix=matrix)
    return rows, matrix


# ---------------------------------------------------------------- indexing

def _embed_text(title: str, section: dict) -> str:
    text = str(section.get('text') or '').strip()
    heading = str(section.get('section_title') or '').strip()
    return f'{title}\n{heading}\n{text}'.strip()[:EMBED_TEXT_LIMIT]


def _current_sections(notes, key: str) -> dict:
    current = {}
    for note in notes:
        version_id = next(iter(note.get('versions') or {}), 'legacy')
        for section in (note.get('versions') or {}).get(version_id) or []:
            text = _embed_text(note.get('title') or '', section)
            if not text:
                continue
            digest = hashlib.sha256((key + '\n' + text).encode('utf-8')).hexdigest()[:32]
            current[(note['id'], section['section_id'])] = (version_id, text, digest)
    return current


def _version_map(notes) -> dict:
    return {note['id']: next(iter(note.get('versions') or {}), 'legacy') for note in notes
            if any((note.get('versions') or {}).values())}


class SemanticIndexer:
    """Keeps the vector index in step with the library in one background thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._cancel = threading.Event()
        self._state = {'status': 'idle', 'done': 0, 'total': 0, 'message': '', 'finished_at': None}
        # Library versions covered by the last finished sync, keyed by embedding key.
        self.synced = (None, None)

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _set(self, **changes):
        with self._lock:
            self._state.update(changes)

    def running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._cancel.clear()
            self._state = {'status': 'indexing', 'done': 0, 'total': 0, 'message': '正在读取笔记…', 'finished_at': None}
            self._thread = threading.Thread(target=self._run, name='semantic-indexer', daemon=True)
            self._thread.start()
            return True

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout=None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _run(self):
        try:
            self._sync()
        except SemanticSearchError as error:
            self._set(status='error', message=str(error), finished_at=time.time())
        except Exception as error:  # provider SDK errors carry useful text
            logger.exception('Semantic indexing failed')
            self._set(status='error', message=f'建立语义索引失败：{_safe_error_message(error)}'[:300], finished_at=time.time())

    def _sync(self):
        active = _active()
        if active is None:
            self._set(status='idle', message='语义检索未开启', finished_at=time.time())
            return
        settings, provider, key = active
        from app.services import library_search
        notes, _, _ = library_search._catalog()
        versions = _version_map(notes)
        current = _current_sections(notes, key)
        if len(current) > MAX_SECTIONS:
            raise SemanticSearchError(f'笔记分段超过 {MAX_SECTIONS} 段，暂不支持这么大的笔记库')
        with _LOCK:
            connection = _connect()
            try:
                _reset_if_key_changed(connection, key)
                existing = {(row[0], row[1]): (row[2], row[3]) for row in
                            connection.execute('SELECT note_id, section_id, version_id, text_hash FROM chunks')}
                stale = [k for k in existing if k not in current]
                connection.executemany('DELETE FROM chunks WHERE note_id = ? AND section_id = ?', stale)
                # Same text under a new version keeps its vector.
                moved = [(current[k][0], k[0], k[1]) for k, (version, digest) in existing.items()
                         if k in current and digest == current[k][2] and version != current[k][0]]
                connection.executemany('UPDATE chunks SET version_id = ? WHERE note_id = ? AND section_id = ?', moved)
                connection.commit()
            finally:
                connection.close()
            if stale or moved:
                _bump()
        pending = [k for k, value in current.items() if existing.get(k, (None, None))[1] != value[2]]
        self._set(total=len(pending), done=0, message=f'需要计算 {len(pending)} 段' if pending else '')
        if pending:
            embed = _make_embedder(settings, provider)
            for start in range(0, len(pending), EMBED_BATCH):
                if self._cancel.is_set():
                    self._set(status='idle', message='已停止', finished_at=time.time())
                    return
                batch = pending[start:start + EMBED_BATCH]
                vectors = embed([current[k][1] for k in batch])
                if len(vectors) != len(batch):
                    raise SemanticSearchError('向量模型返回的数量和请求不一致')
                rows = []
                for k, values in zip(batch, vectors):
                    vector = _normalize_vector(values)
                    version, _, digest = current[k]
                    rows.append((k[0], k[1], version, digest, int(vector.size), vector.tobytes()))
                with _LOCK:
                    connection = _connect()
                    try:
                        if _stored_key(connection) != key:
                            raise SemanticSearchError('语义检索设置已变化，请重新建立索引')
                        connection.executemany('INSERT OR REPLACE INTO chunks VALUES (?, ?, ?, ?, ?, ?)', rows)
                        connection.commit()
                    finally:
                        connection.close()
                    _bump()
                self._set(done=min(len(pending), start + len(batch)))
        self.synced = (key, versions)
        self._set(status='done', message='', finished_at=time.time())


INDEXER = SemanticIndexer()


def schedule_refresh(notes) -> bool:
    """Start an incremental sync when the library's current versions differ from the index."""
    active = _active()
    if active is None or INDEXER.running():
        return False
    if INDEXER.state()['status'] == 'error':
        return False  # wait for the user to retry from settings instead of looping on failures
    current = _version_map(notes)
    synced_key, synced = INDEXER.synced
    if synced_key == active[2] and synced == current:
        return False
    if synced_key != active[2] and indexed_versions(active[2]) == current:
        INDEXER.synced = (active[2], current)
        return False
    return INDEXER.start()


# ---------------------------------------------------------------- querying

def _embed_query(query: str, settings: dict, provider: dict, key: str):
    cache_key = (key, query)
    with _LOCK:
        cached = _QUERY_CACHE.get(cache_key)
        if cached is not None:
            _QUERY_CACHE.move_to_end(cache_key)
            return cached
    vector = _normalize_vector(_make_embedder(settings, provider)([query[:EMBED_TEXT_LIMIT]])[0])
    with _LOCK:
        _QUERY_CACHE[cache_key] = vector
        while len(_QUERY_CACHE) > QUERY_CACHE_SIZE:
            _QUERY_CACHE.popitem(last=False)
    return vector


def is_enabled() -> bool:
    """Cheap check: settings say on and the provider is usable (no index access)."""
    if not read_settings()['enabled']:
        return False
    return _active() is not None


def available() -> bool:
    active = _active()
    return active is not None and index_stats(active[2])['sections'] > 0


def query_sections(query: str, top_k: int = QUERY_TOP_K, allowed=None) -> list[dict]:
    """Nearest sections for a query, best first. Empty when semantic search is unavailable."""
    import numpy as np
    active = _active()
    if active is None or not isinstance(query, str) or not query.strip():
        return []
    settings, provider, key = active
    rows, matrix = _load_matrix(key)
    if matrix is None or not rows:
        return []
    vector = _embed_query(query.strip(), settings, provider, key)
    if vector.size != matrix.shape[1]:
        logger.warning('Query embedding dimension differs from the index; rebuild needed')
        return []
    scores = matrix @ vector
    order = np.argsort(-scores)
    best = None
    hits = []
    for position in order:
        score = float(scores[position])
        if best is None:
            best = score
        if score < MIN_SCORE or score < best * RELATIVE_SCORE:
            break
        note_id, section_id, version_id = rows[position]
        if allowed is not None and not allowed(note_id):
            continue
        hits.append({'note_id': note_id, 'section_id': section_id, 'version_id': version_id,
                     'score': round(score, 4)})
        if len(hits) >= top_k:
            break
    return hits


def reciprocal_rank_fusion(keyword_ids, semantic_ids, k: int = RRF_K):
    """Fuse two ranked id lists; returns [(id, score, origin)] best first."""
    scores, origins = {}, {}
    for origin, ids in (('keyword', keyword_ids), ('semantic', semantic_ids)):
        for rank, item_id in enumerate(dict.fromkeys(ids)):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank + 1)
            origins[item_id] = 'both' if item_id in origins and origins[item_id] != origin else origin
    first_seen = {item_id: index for index, item_id in enumerate(dict.fromkeys([*keyword_ids, *semantic_ids]))}
    return sorted(((item_id, score, origins[item_id]) for item_id, score in scores.items()),
                  key=lambda entry: (-entry[1], first_seen[entry[0]]))


def status() -> dict:
    settings = read_settings()
    provider = _provider(settings['provider_id']) if settings['provider_id'] else None
    key = embedding_key(settings, provider) if provider and settings['model'] else None
    stats = index_stats(key) if key else {'sections': 0, 'notes': 0}
    return {**settings, 'providers': eligible_providers(), 'indexer': INDEXER.state(),
            'indexed_sections': stats['sections'], 'indexed_notes': stats['notes'],
            'ready': bool(_active()) and stats['sections'] > 0}
