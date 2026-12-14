"""Local derived data only. Never follow note links or resolve media."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.services import note_storage

_LOCK = threading.RLock()
_STOP = set("标题 章节 参数 内容 名称 概念 说明 示例 总结 小结 目录 定义 介绍 结论 注意 方法 重点 备注 其他 这个 一个 我们 可以 使用 the and for with this that name value description".split())
_INLINE = re.compile(r"`([^`]+)`|\*\*([^*]+)\*\*|==([^=]+)==")
_WEIGHT = {"code": 9, "hl": 8, "table": 7, "title": 6, "ul": 5, "tag": 4, "keyword": 3}


def _db_path() -> Path:
    return note_storage.ROOT.parent / "concept_index.sqlite3"


def _linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


@contextmanager
def _database():
    with _LOCK:
        path = _db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if any(_linked(path.with_name(path.name + suffix)) for suffix in ("", "-journal", "-wal", "-shm")):
            raise ValueError("索引路径无效")
        with closing(sqlite3.connect(path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE IF NOT EXISTS concepts(
                    term_key TEXT, term TEXT, task_id TEXT, section_id TEXT,
                    section_title TEXT, weight REAL, snippet TEXT, updated_at TEXT,
                    PRIMARY KEY(term_key,task_id,section_id));
                CREATE INDEX IF NOT EXISTS concepts_task ON concepts(task_id);
                CREATE TABLE IF NOT EXISTS indexed_notes(
                    task_id TEXT PRIMARY KEY, title TEXT, fingerprint TEXT, updated_at TEXT);
            """)
            with db:
                yield db


def _text(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return _text(item.get("spans") or item.get("text") or item.get("content"))
    if isinstance(item, list):
        return "".join(map(_text, item))
    return ""


def section_signals(section):
    """Walk structured blocks, including nested lists of cells/spans."""
    if isinstance(section, list):
        for child in section:
            yield from section_signals(child)
    elif isinstance(section, dict):
        styles = section.get("emphasis")
        for style in styles if isinstance(styles, list) else [styles]:
            if style in ("code", "hl", "ul"):
                yield style, _text(section)
        for row in section.get("rows") or []:
            cells = row.get("cells") if isinstance(row, dict) else row
            if isinstance(cells, list) and cells:
                yield "table", _text(cells[0])
        for child in section.values():
            yield from section_signals(child)


def _version(task):
    versions = task.get("markdown")
    return versions[0] if isinstance(versions, list) and versions and isinstance(versions[0], dict) else {}


def extract_note_concepts(task_id: str, task: dict, structured: dict | None = None,
                          tags: list[str] | None = None) -> list[dict]:
    version = _version(task)
    if structured is None:
        structured = version.get("structured")
    best = {}
    sid = title = ""

    def add(value, kind, context=""):
        if not isinstance(value, str):
            return
        term = " ".join(value.split()).strip(" \t.,，。;；：:！!？?、|【】《》*~=\u0060“”\"'")
        key = term.strip().casefold()
        if (not 2 <= len(term) <= 36 or key in _STOP or not any(c.isalpha() for c in term)
                or "://" in term or any(c in term for c in "<>[]")):
            return
        weight = _WEIGHT[kind]
        old = best.get(key)
        if old and old["weight"] >= weight:
            if old["term"].islower() and not term.islower():
                old["term"] = term
            return
        best[key] = dict(term_key=key, term=term, task_id=task_id, section_id=sid,
                         section_title=title, weight=weight,
                         snippet=" ".join((context or term).split())[:180])

    def keywords(value):
        for part in re.split(r"[，。；、：！？,;:!?\s]+", value):
            add(part, "keyword", value)

    def add_embedded(value):
        if not isinstance(value, str) or not re.search(r"[\u4e00-\u9fff\s]", value):
            return
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9_+#.-]{1,31}", value):
            add(tok, "keyword", value)

    if isinstance(structured, dict) and structured.get("sections"):
        for n, sec in enumerate(structured["sections"], 1):
            if not isinstance(sec, dict):
                continue
            sid = str(sec.get("id") or sec.get("section_id") or f"sec-{n}")[:128]
            title = _text(sec.get("title"))[:300]
            add(title, "title")
            add_embedded(title)
            for style, text in section_signals(sec):
                add(text, style)
                add_embedded(text)
            for takeaway in sec.get("core_takeaways") or []:
                keywords(_text(takeaway))
                if isinstance(takeaway, dict):
                    for word in takeaway.get("keywords") or []:
                        add(word, "keyword")
    else:
        n, fence = 0, ""
        for line in str(version.get("content") or "").splitlines():
            line = line.strip()
            if line.startswith(("`" * 3, "~~~")):
                if not fence or fence == line[:3]:
                    fence = "" if fence else line[:3]
                continue
            if fence:
                continue
            heading = re.match(r"^#{2,3}\s+(.+?)\s*#*$", line)
            if heading:
                n += 1
                sid, title = f"sec-{n}", heading[1][:300]
                add(title, "title")
            for match in _INLINE.finditer(line):
                add(match[1] or match[2] or match[3], "code" if match[1] else "hl", line)
            row = line.strip("|")
            if "|" in row:
                add(row.split("|", 1)[0], "table", line)
    sid = title = ""
    for source in (tags, task.get("tags"), version.get("tags"),
                   (task.get("audioMeta") or {}).get("tags"),
                   structured.get("tags") if isinstance(structured, dict) else None):
        if isinstance(source, list):
            for tag in source:
                add(tag, "tag")
    return sorted(best.values(), key=lambda r: (-r["weight"], r["term_key"]))[:40]


def _active(only=None):
    root = note_storage.ROOT
    if not root.exists():
        return {}
    if _linked(root) or _linked(root / "_tombstones"):
        raise ValueError("笔记目录无效")
    result, seen = {}, set()
    for folder in root.iterdir():
        if "__" not in folder.name or not folder.is_dir():
            continue
        tid = folder.name.rsplit("__", 1)[1]
        if (only is not None and only != tid) or not note_storage.TASK_ID.fullmatch(tid):
            continue
        if tid in seen:
            result.pop(tid, None)
            continue
        seen.add(tid)
        meta = folder / "_meta"
        path = meta / "manifest.json"
        tomb = root / "_tombstones" / (tid + ".json")
        if any(_linked(p) for p in (folder, meta, path, tomb)) or tomb.exists():
            continue
        try:
            raw = path.read_bytes()
            manifest = json.loads(raw)
            item = manifest.get("task") or {}
            if (manifest.get("deletion_pending") or item.get("deletion_pending")
                    or item.get("archived_at") or item.get("id") != tid):
                continue
            result[tid] = (hashlib.sha256(raw).hexdigest(), path)
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return result


def _drop(db, tid):
    db.execute("DELETE FROM concepts WHERE task_id=?", (tid,))
    db.execute("DELETE FROM indexed_notes WHERE task_id=?", (tid,))


def remove_note(task_id: str):
    note_storage.valid_id(task_id)
    with _database() as db:
        _drop(db, task_id)


def _sync(only=None):
    # Storage reads run outside the DB lock. Recheck the manifest before publishing.
    with _LOCK:
        active = _active(only)
        with _database() as db:
            old = {} if only else dict(db.execute("SELECT task_id,fingerprint FROM indexed_notes"))
            if only is None:
                for tid in old.keys() - active.keys():
                    _drop(db, tid)
            elif only not in active:
                _drop(db, only)
                return
    for tid in ([only] if only is not None else active):
        if only is None and old.get(tid) == active[tid][0]:
            continue
        try:
            task = note_storage.get_task(tid)
            if (not task or task.get("id") != tid or task.get("archived_at")
                    or task.get("deletion_pending") or not _version(task)):
                remove_note(tid)
                continue
            title = str((task.get("audioMeta") or {}).get("title") or tid)[:300]
            rows = extract_note_concepts(tid, task)
        except (FileNotFoundError, TypeError, ValueError, AttributeError, RecursionError):
            remove_note(tid)
            continue
        now = datetime.now(timezone.utc).isoformat()
        with _database() as db:
            if _current_fingerprint(tid, active[tid][1]) != active[tid][0]:
                db.execute("DELETE FROM concepts WHERE task_id=? AND EXISTS "
                           "(SELECT 1 FROM indexed_notes WHERE task_id=? AND fingerprint=?)",
                           (tid, tid, active[tid][0]))
                db.execute("DELETE FROM indexed_notes WHERE task_id=? AND fingerprint=?", (tid, active[tid][0]))
                continue
            _drop(db, tid)
            db.execute("INSERT INTO indexed_notes VALUES(?,?,?,?)", (tid, title, active[tid][0], now))
            db.executemany("""INSERT INTO concepts VALUES(:term_key,:term,:task_id,
                :section_id,:section_title,:weight,:snippet,:updated_at)""",
                (dict(row, updated_at=now) for row in rows))


def index_note(task_id: str):
    note_storage.valid_id(task_id)
    _sync(task_id)


def ensure_fresh():
    _sync()


def get_note_backlinks(task_id: str, *, limit_concepts: int = 8, limit_notes_per_concept: int = 4) -> dict:
    note_storage.valid_id(task_id)
    if not (1 <= limit_concepts <= 50 and 1 <= limit_notes_per_concept <= 50):
        raise ValueError("limit 无效")
    ensure_fresh()
    with _database() as db:
        if not db.execute("SELECT 1 FROM indexed_notes WHERE task_id=?", (task_id,)).fetchone():
            raise FileNotFoundError("笔记不存在")
        concepts = []
        for row in db.execute("""
            SELECT a.term_key,a.term,a.section_id,a.section_title,count(DISTINCT b.task_id) AS mention_count
            FROM concepts a JOIN concepts b ON a.term_key=b.term_key AND a.task_id!=b.task_id
            WHERE a.task_id=? GROUP BY a.term_key
            ORDER BY mention_count DESC,a.weight DESC,a.term_key LIMIT ?""", (task_id, limit_concepts)):
            mentions = db.execute("""
                SELECT task_id,title,section_id,section_title,snippet
                FROM concepts JOIN indexed_notes USING(task_id)
                WHERE term_key=? AND task_id!=? ORDER BY weight DESC,task_id LIMIT ?""",
                (row["term_key"], task_id, limit_notes_per_concept))
            concepts.append(dict(row, mentions=list(map(dict, mentions))))
    return {"task_id": task_id, "concepts": concepts}


def query_concept(term: str, *, limit: int = 20) -> dict:
    key = term.strip().casefold()
    if not key or len(term) > 100 or not 1 <= limit <= 50:
        raise ValueError("检索参数无效")
    ensure_fresh()
    with _database() as db:
        rows = db.execute("""
            SELECT term_key,term,task_id,title,section_id,section_title,snippet
            FROM concepts JOIN indexed_notes USING(task_id) WHERE instr(term_key,?)>0
            ORDER BY (term_key=?) DESC,weight DESC,term_key,task_id LIMIT ?""", (key, key, limit))
        return {"term": term, "items": list(map(dict, rows))}


def _current_fingerprint(tid, path):
    tomb = note_storage.ROOT / "_tombstones" / (tid + ".json")
    if any(_linked(p) for p in (path.parent.parent, path.parent, path, tomb.parent, tomb)) or tomb.exists():
        return None
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None
