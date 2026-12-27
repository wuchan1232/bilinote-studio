"""BiliNote's local, newline-delimited stdio MCP endpoint (no network listener)."""
from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

_PROTOCOL = "2024-11-05"
_MAX_LINE = 1 << 20
_OFF = "默认禁止外部触发生成，请先在桌面端设置开启 MCP 入队"
_SOURCES = ["all", "wrong_quiz", "pit", "qa", "image_occlusion"]


def _tool(name, description, properties, *required):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "required": list(required),
        "additionalProperties": False,
    }}


def _string(size):
    return {"type": "string", "minLength": 1, "maxLength": size}


TOOLS = [
    _tool("search_video_notes", "在本地笔记中检索片段", {
        "query": _string(500), "folder": _string(160),
        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
    }, "query"),
    _tool("get_note_outline", "读取笔记大纲", {"task_id": _string(160)}, "task_id"),
    _tool("read_note_section", "读取指定章节和可选批注", {
        "task_id": _string(160), "section_id": _string(160),
        "include_annotations": {"type": "boolean", "default": True},
    }, "task_id", "section_id"),
    _tool("list_due_reviews", "列出今天到期的复习卡片", {
        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
        "source": {"type": "string", "enum": _SOURCES, "default": "all"},
    }),
    _tool("enqueue_video_note", "将公开视频链接加入本地笔记生成队列（默认关闭，需在桌面端设置开启）", {
        "url": _string(2048),
        "title_hint": _string(200),
    }, "url"),
]


class _Notice(Exception):
    """Constant, safe messages only. Do not wrap external exceptions here."""


def _validate(name, args):
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if not tool:
        raise _Notice("未知工具")
    schema = tool["inputSchema"]
    props = schema["properties"]
    if not isinstance(args, dict) or args.keys() - props.keys() or set(schema["required"]) - args.keys():
        raise _Notice("工具参数缺失或无效")
    for k, v in args.items():
        rule = props[k]
        kind = rule["type"]
        if ((kind == "string" and (not isinstance(v, str) or not v.strip()
                                    or len(v) > rule.get("maxLength", 2048)))
                or (kind == "integer" and (type(v) is not int or not rule["minimum"] <= v <= rule["maximum"]))
                or (kind == "boolean" and type(v) is not bool)
                or ("enum" in rule and v not in rule["enum"])):
            raise _Notice("工具参数类型或取值无效")


# Positive field projections below never serialize arbitrary model dictionaries.
# Free text also needs screening: user-authored notes may contain paths and credentials.
_PRIVATE = re.compile(
    r"(?i)(?:(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'<>]*|\\\\[^\s\"'<>]+|file://[^\s\"'<>]*"
    r"|(?<!\w)/(?:home|users|private|var|tmp|etc|opt|root|mnt|volumes)/[^\s\"'<>]*"
    r"|\bbearer\s+\S+"
    r"|\b(?:sk-|bne_|bnm_|ghp_|github_pat_|AIza)[A-Za-z0-9_-]{6,}"
    r"|\b(?:api[_-]?key|access[_-]?token|authorization|cookie|password|secret"
    r"|(?:studio|extension|companion)[_-]?(?:ipc[_-]?)?token)\s*[:=]\s*\S+)"
)


def _text(value, cap=300):
    if not isinstance(value, str) or not value:
        return ""
    cleaned = value[:cap]
    for key in ("STUDIO_IPC_TOKEN", "OPENAI_API_KEY", "BILINOTE_DATA_ROOT"):
        needle = os.getenv(key)
        if needle and needle in cleaned:
            cleaned = cleaned.replace(needle, "[已脱敏]")
    cleaned = _PRIVATE.sub("[已脱敏]", cleaned)
    return "".join(c for c in cleaned if c.isprintable() or c in "\n\t").strip()


def _dict(obj):
    return obj if isinstance(obj, dict) else {}


def _list(obj, limit=100):
    return obj[:limit] if isinstance(obj, list) else []


def _rows(obj, limit=100):
    return [x for x in _list(obj, limit) if isinstance(x, dict)]


def _number(value):
    if type(value) in (int, float) and 0 <= value < 1e12 and math.isfinite(value):
        return value
    return None


def _times(obj):
    return [{"start": _number(t.get("start")), "end": _number(t.get("end")),
             "label": _text(t.get("label"), 50)} for t in _rows(obj, 20)]


def _render(obj, depth=0):
    if depth > 4:
        return ""
    if isinstance(obj, str):
        return _text(obj, 2000)
    if isinstance(obj, list):
        return " ".join(_render(v, depth+1) for v in obj[:50])[:4000].strip()
    if isinstance(obj, dict):
        if obj.get("type") == "steps":
            from app.models.structured_note import steps_plain_text
            return _text(steps_plain_text(obj), 8000)
        for key in ("spans", "text", "content", "cells"):
            if key in obj:
                return _render(obj[key], depth+1)
    return ""


def _table(block):
    return [_render(row) for row in _list(block.get("rows"), 30)]


def _takeaways(section):
    return [_render(x) for x in _list(section.get("core_takeaways"), 12)]


_VIDEO_HOSTS = {"www.bilibili.com", "bilibili.com", "m.bilibili.com",
                "www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}


def _video_url(url):
    if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        raise _Notice("请输入有效的公开视频链接")
    p = urlsplit(url)
    if (p.scheme not in ("http", "https") or p.netloc.lower() not in _VIDEO_HOSTS
            or not p.path.startswith("/") or p.path.startswith("//")):
        raise _Notice("仅支持公开的 B 站或 YouTube 视频链接")
    return p


def _source(url):
    try:
        p = _video_url(url)
    except (_Notice, ValueError):
        return ""
    # Preserve only a public video identifier, never account paths or tracking parameters.
    from urllib.parse import parse_qs
    if p.hostname == "youtu.be" and re.fullmatch(r"/[a-zA-Z0-9_-]{11}", p.path):
        return urlunsplit(("https", p.hostname, p.path, "", ""))
    if p.hostname.endswith("youtube.com") and p.path == "/watch":
        key = parse_qs(p.query).get("v", [""])[0]
        if re.fullmatch(r"[a-zA-Z0-9_-]{11}", key):
            return "https://www.youtube.com/watch?v=" + key
    if p.hostname.endswith("bilibili.com") and re.fullmatch(r"/video/(?:BV[A-Za-z0-9]+|av\d+)/?", p.path):
        return urlunsplit(("https", p.hostname, p.path, "", ""))
    return ""


def _notes(name, args):
    from app.services import note_storage
    tid = args["task_id"]
    note_storage.valid_id(tid)
    task = _dict(note_storage.get_task(tid))
    if not task or task.get("archived_at") or task.get("id") != tid:
        raise _Notice("未找到对应笔记")
    current = _dict(next(iter(_list(task.get("markdown"), 1)), None))
    structured = _dict(current.get("structured"))
    sections = _rows(structured.get("sections"), 300)
    if name == "get_note_outline":
        meta, form = _dict(task.get("audioMeta")), _dict(task.get("formData"))
        tags = task.get("tags") or _dict(meta.get("raw_info")).get("tags")
        return {"task_id": _text(tid), "title": _text(task.get("title") or meta.get("title") or structured.get("title")),
                "platform": _text(meta.get("platform") or form.get("platform"), 50),
                "source_url": _source(form.get("video_url")),
                "tags": [_text(t, 80) for t in _list(tags, 30) if isinstance(t, str)],
                "sections": [{"section_id": _text(s.get("id")), "title": _text(s.get("title")),
                              "takeaways": _takeaways(s), "time_ranges": _times(s.get("time_ranges")),
                              "has_quiz": bool(_dict(s.get("quiz"))),
                              "pit_count": sum(a.get("kind") == "pit" for a in _rows(s.get("annotations")))}
                             for s in sections]}
    sec = next((s for s in sections if s.get("id") == args["section_id"]), None)
    if sec is None:
        raise _Notice("未找到对应章节")
    quiz = _dict(sec.get("quiz"))
    blocks = _rows(sec.get("blocks"), 80)
    result = {"task_id": _text(tid), "section_id": _text(sec.get("id")), "title": _text(sec.get("title")),
              "text": "\n".join(_render(b) for b in blocks if b.get("type") != "table")[:16000],
              "tables": [_table(b) for b in blocks if b.get("type") == "table"][:10],
              "takeaways": _takeaways(sec), "time_ranges": _times(sec.get("time_ranges")),
              "quiz": {"short_prompt": _text(quiz.get("short_prompt")),
                       "full_question": _text(quiz.get("full_question"), 1200),
                       "option_count": len(_list(quiz.get("options")))} if quiz else None}
    if args.get("include_annotations", True):
        result["annotations"] = [{k: _text(a.get(k), 1200) for k in
                                  ("kind", "short_hint", "full_detail", "timestamp_label")}
                                 for a in _rows(sec.get("annotations"), 40)]
    return result


def _search(args):
    from app.services import library_search
    limit = args.get("limit", 8)
    folder = args.get("folder")
    result = library_search.search_library(args["query"], filters={"folder_id": folder} if folder else {},
                                           limit=limit)
    if isinstance(result, dict):
        result = next((result[k] for k in ("items", "results", "hits") if isinstance(result.get(k), list)), None)
    if not isinstance(result, list):
        raise _Notice("搜索结果格式暂不兼容")
    rows = []
    for x in _rows(result, limit):
        raw_times = x.get("time_ranges")
        if not raw_times and (x.get("start_time") is not None or x.get("end_time") is not None):
            raw_times = [{"start": x.get("start_time"), "end": x.get("end_time"), "label": x.get("timestamp_label") or ""}]
        rows.append({
            "note_id": _text(x.get("note_id") or x.get("task_id")),
            "note_title": _text(x.get("note_title") or x.get("title")),
            "section_id": _text(x.get("section_id")),
            "section_title": _text(x.get("section_title")),
            "time_ranges": _times(raw_times),
            "snippet": _text(x.get("snippet") or x.get("text") or x.get("excerpt") or "", 1200),
        })
    return rows


def _due(args):
    from app.services import learning_state
    limit = args.get("limit", 15)
    deck = learning_state.query_flashcard_deck(status="due", source=args.get("source", "all"), limit=limit)
    return [{**{k: _text(c.get(k), 4000) for k in
                ("card_key", "source_kind", "task_id", "note_title", "section_title", "front", "back", "timestamp_label")},
             "has_image_occlusion": c.get("source_kind") == "image_occlusion",
             "fsrs_state": _text(_dict(c.get("fsrs")).get("fsrs_state")),
             "interval_days": _number(_dict(c.get("fsrs")).get("interval_days"))}
            for c in _rows(deck["cards"], limit)]


def _post_enqueue(url: str, title_hint: str | None = None) -> dict:
    from app.services import purpose_preferences
    from app.utils.url_parser import detect_video_platform

    prefs = purpose_preferences.get_purpose_preferences() or {}
    gen = prefs.get("generation") if isinstance(prefs, dict) else None
    if not isinstance(gen, dict) or not str(gen.get("provider_id") or "").strip() or not str(gen.get("model_name") or "").strip():
        raise _Notice("未配置默认生成模型，请先在桌面端设置默认生成模型")

    parsed = _video_url(url)
    host = (parsed.hostname or "").lower()
    fallback_platform = "youtube" if ("youtube.com" in host or host == "youtu.be") else "bilibili"
    platform = detect_video_platform(url) or fallback_platform

    body = {
        "video_url": url,
        "platform": platform,
        "provider_id": str(gen["provider_id"]).strip(),
        "model_name": str(gen["model_name"]).strip(),
        "quality": "medium",
        "style": "knowledge",
        "link": True,
    }
    api_base = os.getenv("BILINOTE_MCP_API_BASE", "http://127.0.0.1:38484").rstrip("/")
    req = urllib.request.Request(
        f"{api_base}/api/generate_note",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    studio_token = os.getenv("STUDIO_IPC_TOKEN", "").strip()
    if studio_token:
        req.add_header("X-Studio-Token", studio_token)

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=15) as resp:
            if not (200 <= getattr(resp, "status", 200) < 300):
                raise _Notice("入队请求失败，请确认桌面端本地服务正在运行")
            payload = json.loads(resp.read().decode("utf-8"))
    except _Notice:
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        raise _Notice("入队请求失败，请确认桌面端本地服务正在运行") from None

    data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else (payload if isinstance(payload, dict) else {})
    task_id = data.get("task_id") or ""
    return {
        "queued": True,
        "task_id": _text(str(task_id)),
        "platform": _text(str(platform), 50),
    }


def _enqueue(args: dict, enqueue_handler=None) -> dict:
    from app.services import mcp_config

    if mcp_config.read_mcp_config().get("allow_enqueue") is not True:
        raise _Notice(_OFF)
    url = args["url"].strip()
    _video_url(url)
    title_hint = args.get("title_hint")
    if enqueue_handler is not None:
        raw = enqueue_handler(url, title_hint)
        res = _dict(raw)
        out = {"queued": bool(res.get("queued", True))}
        if res.get("task_id") is not None:
            out["task_id"] = _text(str(res.get("task_id")))
        if res.get("status") is not None:
            out["status"] = _text(str(res.get("status")), 60)
        if res.get("platform") is not None:
            out["platform"] = _text(str(res.get("platform")), 50)
        return out
    return _post_enqueue(url, title_hint)


def _call(name, args, enqueue_handler=None):
    _validate(name, args)
    if name == "enqueue_video_note":
        return _enqueue(args, enqueue_handler)
    if name == "search_video_notes":
        return _search(args)
    if name in ("get_note_outline", "read_note_section"):
        return _notes(name, args)
    if name == "list_due_reviews":
        return _due(args)
    raise _Notice("未知工具")


def _error(code, message):
    return {"error": {"code": code, "message": message}}


def _rpc(msg, enqueue_handler=None):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, **_error(-32600, "Invalid Request")}
    if "id" not in msg:
        return None
    rid = msg["id"]
    if type(rid) not in (int, str, type(None)):
        return {"jsonrpc": "2.0", "id": None, **_error(-32600, "Invalid Request")}
    method, params = msg["method"], msg.get("params", {})
    reply = {"jsonrpc": "2.0", "id": rid}
    if not isinstance(params, dict):
        return {**reply, **_error(-32602, "Invalid params")}
    if method == "initialize":
        result = {"protocolVersion": _PROTOCOL, "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": "bilinote-studio", "version": "0.9.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            payload = _call(params.get("name"), params.get("arguments", {}), enqueue_handler)
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False)
            if len(data) > 500000:
                raise _Notice("结果过长，请缩小检索范围")
            result = {"content": [{"type": "text", "text": data}], "isError": False}
        except _Notice as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        except Exception:
            result = {"isError": True, "content": [{"type": "text", "text": "工具执行失败，请核对参数与本地服务状态"}]}
    else:
        return {**reply, **_error(-32601, "Method not found")}
    return {**reply, "result": result}


def serve_stdio(stdin=None, stdout=None, *, enqueue_handler=None):
    source = stdin if stdin is not None else getattr(sys.stdin, "buffer", sys.stdin)
    sink = stdout if stdout is not None else sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        while True:
            line = source.readline(_MAX_LINE + 1)
            if not line:
                return
            if len(line) > _MAX_LINE:
                while line and not line.endswith(b"\n" if isinstance(line, bytes) else "\n"):
                    line = source.readline(_MAX_LINE + 1)
                reply = {"jsonrpc": "2.0", "id": None, **_error(-32700, "Request too large")}
            elif not line.strip():
                continue
            else:
                try:
                    reply = _rpc(json.loads(line), enqueue_handler)
                except (ValueError, UnicodeError, RecursionError):
                    reply = {"jsonrpc": "2.0", "id": None, **_error(-32700, "Parse error")}
            if reply is not None:
                sink.write(json.dumps(reply, ensure_ascii=True, allow_nan=False) + "\n")
                sink.flush()


def main():
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, force=True)
    serve_stdio()


if __name__ == "__main__":
    main()
