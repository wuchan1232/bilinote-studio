"""B 站与 YouTube 视频搜索服务（面向知识助手的视频发现底座）。

设计约束：
- yt_dlp 仅在真正检索时懒加载，绝不拖慢后端冷启动；
- 复用全局 ProxyConfigManager 与可选 CookieConfigManager（临时 cookiefile 用完即删）；
- 遵守 3A 策略：B 站有 Cookie 优先，无 Cookie 遇 -412 风控且已配外部搜索时自动降级
  `site:bilibili.com/video`，未配外部搜索时返回前往「设置 · 视频下载」配置 Cookie 的引导；
- 仅放行白名单公开视频链接，复用 collection 查重索引标记已入库状态。
"""
from __future__ import annotations

import datetime as dt
import html
import math
import os
import re
import tempfile
from typing import Any, Callable, Literal, TypedDict
from urllib.parse import urlparse

from app.domains.ingestion.collection import _build_existing_index, _canonical_url_key
from app.services import web_search
from app.services.cookie_manager import CookieConfigManager
from app.services.proxy_config_manager import ProxyConfigManager
from app.utils.logger import get_logger
from app.utils.url_parser import extract_video_id, normalize_video_url

logger = get_logger(__name__)

SUPPORTED_PLATFORMS = ("bilibili", "youtube")
DEFAULT_LIMIT = 6
MIN_LIMIT = 1
MAX_LIMIT = 10
DEFAULT_TIMEOUT_SECONDS = 15

_BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_RISK_CONTROL_RE = re.compile(r"(?i)(?:\b412\b|-412|precondition\s+failed|risk\s*control|风控)")

_ALLOWED_HOSTS: dict[str, frozenset[str]] = {
    "bilibili": frozenset({"bilibili.com", "www.bilibili.com", "m.bilibili.com", "b23.tv"}),
    "youtube": frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}),
}

_COOKIE_DOMAINS: dict[str, str] = {
    "bilibili": ".bilibili.com",
    "youtube": ".youtube.com",
}


class VideoCandidate(TypedDict):
    platform: Literal["bilibili", "youtube"]
    video_id: str
    url: str
    title: str
    author: str
    duration_seconds: int | None
    published_at: str
    thumbnail: str
    summary: str
    already_imported: bool
    existing_task_id: str | None


FetcherFn = Callable[[str, str, int, int], list[dict[str, Any]]]
WebFallbackFn = Callable[[str], list[dict[str, Any]]]


def _clean_text(raw: Any, max_len: int = 300) -> str:
    text = html.unescape(_HTML_TAG_RE.sub("", str(raw or "")))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len]


def _parse_duration_seconds(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = int(round(raw))
        return val if val >= 0 else None
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    parts = text.split(":")
    if 2 <= len(parts) <= 3 and all(p.isdigit() for p in parts):
        total = 0
        for part in parts:
            total = total * 60 + int(part)
        return total
    return None


def _parse_published_at(entry: dict[str, Any]) -> str:
    upload_date = str(entry.get("upload_date") or "").strip()
    if len(upload_date) == 8 and upload_date.isdigit():
        return f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}"
    for key in ("timestamp", "release_timestamp", "pubdate"):
        ts = entry.get(key)
        if isinstance(ts, (int, float)) and ts > 0:
            try:
                return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%d")
            except (OverflowError, OSError, ValueError):
                continue
    raw = str(entry.get("published_at") or "").strip()
    return raw[:32]


def _extract_thumbnail(entry: dict[str, Any]) -> str:
    thumb = str(entry.get("thumbnail") or entry.get("pic") or "").strip()
    if not thumb:
        thumbs = entry.get("thumbnails")
        if isinstance(thumbs, list):
            for item in reversed(thumbs):
                if isinstance(item, dict) and item.get("url"):
                    thumb = str(item["url"]).strip()
                    break
    if thumb.startswith("//"):
        thumb = "https:" + thumb
    if thumb.startswith(("http://", "https://")):
        return thumb[:1024]
    return ""


def _sanitize_candidate_url(platform: str, raw_url: str, raw_id: str) -> tuple[str, str] | None:
    candidate = normalize_video_url(str(raw_url or "").strip())
    if not candidate and raw_id:
        if platform == "youtube":
            candidate = f"https://www.youtube.com/watch?v={raw_id}"
        elif platform == "bilibili":
            bv = _BV_RE.search(raw_id)
            if bv:
                candidate = f"https://www.bilibili.com/video/{bv.group(1)}"

    if not candidate:
        return None
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in ("http", "https") or host not in _ALLOWED_HOSTS.get(platform, frozenset()):
        return None
    if parsed.username or parsed.password:
        return None

    if platform == "bilibili":
        bv_match = _BV_RE.search(candidate) or _BV_RE.search(raw_id)
        if not bv_match:
            return None
        bvid = bv_match.group(1)
        return f"https://www.bilibili.com/video/{bvid}", bvid

    if platform == "youtube":
        vid = extract_video_id(candidate, "youtube") or str(raw_id or "").strip()
        if not vid or not re.fullmatch(r"[A-Za-z0-9_-]{6,32}", vid):
            return None
        return f"https://www.youtube.com/watch?v={vid}", vid

    return None


def _write_temp_netscape_cookiefile(platform: str, cookie_str: str) -> str | None:
    cookie_text = (cookie_str or "").strip()
    if not cookie_text:
        return None
    domain = _COOKIE_DOMAINS.get(platform)
    if not domain:
        return None
    lines = ["# Netscape HTTP Cookie File\n"]
    for pair in cookie_text.split(";"):
        pair = pair.strip()
        if "=" not in pair:
            continue
        name, val = pair.split("=", 1)
        name = name.strip()
        val = val.strip()
        if name:
            lines.append(f"{domain}\tTRUE\t/\tFALSE\t0\t{name}\t{val}\n")
    if len(lines) <= 1:
        return None
    fd, tmp_path = tempfile.mkstemp(prefix=f"bilinote_search_{platform}_", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.writelines(lines)
        return tmp_path
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return None


def _default_platform_fetch(platform: str, query: str, count: int, timeout_seconds: int) -> list[dict[str, Any]]:
    import yt_dlp  # 懒加载，严禁顶层导入

    prefix = "ytsearch" if platform == "youtube" else "bilisearch"
    spec = f"{prefix}{count}:{query}"

    ydl_opts: dict[str, Any] = {
        "extract_flat": True,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "socket_timeout": max(3, min(int(timeout_seconds), 30)),
        "retries": 1,
    }

    proxy_url = None
    try:
        proxy_url = ProxyConfigManager().get_proxy_url()
    except Exception:
        proxy_url = None
    if proxy_url:
        ydl_opts["proxy"] = proxy_url

    cookie_file: str | None = None
    try:
        cookie_str = CookieConfigManager().get(platform) or ""
        cookie_file = _write_temp_netscape_cookiefile(platform, cookie_str)
        if cookie_file:
            ydl_opts["cookiefile"] = cookie_file
    except Exception:
        cookie_file = None

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(spec, download=False)
    finally:
        if cookie_file:
            try:
                os.unlink(cookie_file)
            except OSError:
                pass

    if not isinstance(info, dict):
        return []
    raw_entries = info.get("entries")
    return [item for item in (raw_entries or []) if isinstance(item, dict)] if isinstance(raw_entries, list) else []


def _is_bilibili_risk_control(exc: Exception) -> bool:
    return bool(_RISK_CONTROL_RE.search(str(exc or "")))


def _normalize_candidate(
    platform: Literal["bilibili", "youtube"],
    entry: dict[str, Any],
    by_url: dict[str, str],
    by_video_id: dict[str, str],
) -> VideoCandidate | None:
    raw_url = str(entry.get("webpage_url") or entry.get("url") or entry.get("arcurl") or "").strip()
    raw_id = str(entry.get("bvid") or entry.get("id") or "").strip()
    sanitized = _sanitize_candidate_url(platform, raw_url, raw_id)
    if not sanitized:
        return None
    clean_url, video_id = sanitized

    title = _clean_text(entry.get("title") or video_id, max_len=240)
    author = _clean_text(entry.get("uploader") or entry.get("channel") or entry.get("author") or "", max_len=120)
    summary = _clean_text(entry.get("description") or entry.get("text") or "", max_len=260)

    url_key = _canonical_url_key(clean_url)
    existing_task_id = by_url.get(url_key) or by_video_id.get(video_id)

    return {
        "platform": platform,
        "video_id": video_id,
        "url": clean_url,
        "title": title,
        "author": author,
        "duration_seconds": _parse_duration_seconds(entry.get("duration")),
        "published_at": _parse_published_at(entry),
        "thumbnail": _extract_thumbnail(entry),
        "summary": summary,
        "already_imported": bool(existing_task_id),
        "existing_task_id": existing_task_id,
    }


def _bilibili_web_fallback(
    query: str,
    by_url: dict[str, str],
    by_video_id: dict[str, str],
    web_fallback: WebFallbackFn | None,
) -> list[VideoCandidate]:
    fn = web_fallback
    if fn is None:
        if not web_search.available():
            return []
        fn = web_search.search_web

    fallback_query = f"site:bilibili.com/video {query}"
    sources = fn(fallback_query) or []
    results: list[VideoCandidate] = []
    seen_ids: set[str] = set()
    for src in sources:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "").strip()
        if not _BV_RE.search(url):
            continue
        cand = _normalize_candidate(
            "bilibili",
            {
                "url": url,
                "title": src.get("title") or "",
                "text": src.get("text") or "",
            },
            by_url,
            by_video_id,
        )
        if cand and cand["video_id"] not in seen_ids:
            seen_ids.add(cand["video_id"])
            results.append(cand)
    return results


def search_videos(
    query: str,
    *,
    platforms: list[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    fetcher: FetcherFn | None = None,
    web_fallback: WebFallbackFn | None = None,
) -> dict[str, Any]:
    """在 B 站与 YouTube 检索候选视频，合并去重并标注库内查重状态。"""
    cleaned_query = str(query or "").strip()
    if not cleaned_query:
        raise ValueError("请输入视频检索关键词")
    cleaned_query = cleaned_query[:200]

    capped_limit = max(MIN_LIMIT, min(int(limit), MAX_LIMIT))
    capped_timeout = max(3, min(int(timeout_seconds), 30))

    requested = [str(p).strip().lower() for p in (platforms or list(SUPPORTED_PLATFORMS))]
    active_platforms: list[Literal["bilibili", "youtube"]] = []
    for item in requested:
        if item in SUPPORTED_PLATFORMS and item not in active_platforms:
            active_platforms.append(item)  # type: ignore[arg-type]
    if not active_platforms:
        active_platforms = ["bilibili", "youtube"]

    per_platform = max(2, min(capped_limit, math.ceil(capped_limit / len(active_platforms)) + 1))
    fetch_fn = fetcher or _default_platform_fetch
    by_url, by_video_id = _build_existing_index()

    per_platform_candidates: dict[str, list[VideoCandidate]] = {}
    platform_status: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for plat in active_platforms:
        try:
            raw_entries = fetch_fn(plat, cleaned_query, per_platform, capped_timeout) or []
            normalized: list[VideoCandidate] = []
            seen_local: set[str] = set()
            for entry in raw_entries:
                if not isinstance(entry, dict):
                    continue
                cand = _normalize_candidate(plat, entry, by_url, by_video_id)
                if cand and cand["url"] not in seen_local:
                    seen_local.add(cand["url"])
                    normalized.append(cand)
            per_platform_candidates[plat] = normalized
            platform_status[plat] = {
                "status": "ok",
                "code": "ok",
                "count": len(normalized),
                "message": "",
            }
        except Exception as exc:
            logger.warning("[video_search] platform=%s query=%r failed: %s", plat, cleaned_query, exc)
            if plat == "bilibili" and _is_bilibili_risk_control(exc):
                can_fallback = web_fallback is not None or web_search.available()
                if can_fallback:
                    try:
                        fb_candidates = _bilibili_web_fallback(cleaned_query, by_url, by_video_id, web_fallback)
                    except Exception as fb_exc:
                        logger.warning("[video_search] bilibili web_fallback failed: %s", fb_exc)
                        fb_candidates = []
                    if fb_candidates:
                        per_platform_candidates[plat] = fb_candidates
                        platform_status[plat] = {
                            "status": "fallback",
                            "code": "web_fallback",
                            "count": len(fb_candidates),
                            "message": "B 站直连触发风控（-412），已自动通过外部搜索补充 B 站视频结果。",
                        }
                        warnings.append(platform_status[plat]["message"])
                        continue
                msg = "B 站搜索触发风控（-412），请前往「设置 · 视频下载」配置 B 站 Cookie 后重试。"
                per_platform_candidates[plat] = []
                platform_status[plat] = {
                    "status": "blocked",
                    "code": "cookie_required",
                    "count": 0,
                    "message": msg,
                }
                warnings.append(msg)
            else:
                msg = f"{'B 站' if plat == 'bilibili' else 'YouTube'} 搜索暂时不可用，请检查网络或代理设置后重试。"
                per_platform_candidates[plat] = []
                platform_status[plat] = {
                    "status": "error",
                    "code": "fetch_failed",
                    "count": 0,
                    "message": msg,
                }
                warnings.append(msg)

    # 交错合并，避免单个平台占满前排配额
    merged: list[VideoCandidate] = []
    seen_urls: set[str] = set()
    idx = 0
    while len(merged) < capped_limit:
        progressed = False
        for plat in active_platforms:
            bucket = per_platform_candidates.get(plat) or []
            if idx < len(bucket):
                progressed = True
                cand = bucket[idx]
                if cand["url"] not in seen_urls:
                    seen_urls.add(cand["url"])
                    merged.append(cand)
                    if len(merged) >= capped_limit:
                        break
        if not progressed:
            break
        idx += 1

    return {
        "query": cleaned_query,
        "candidates": merged,
        "platform_status": platform_status,
        "warnings": warnings,
    }
