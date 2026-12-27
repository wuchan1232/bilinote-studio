"""字幕翻译的模型请求：判断是否需要翻译、分批、请求并解析译文。

后台执行、进度、续译和设置在 caption_translation。这里按需导入模型相关模块，不拖慢启动。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable, Optional, Sequence

TARGET_LANGS = {
    "zh-CN": "简体中文",
    "zh-TW": "繁体中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
}
DEFAULT_TARGET = "zh-CN"
BATCH_LINES = 35
BATCH_CHARS = 2600
CONTEXT_LINES = 3
MAX_OUTPUT_TOKENS = 6144

_HAN = re.compile(r"[\u4e00-\u9fff]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_PAIR = re.compile(r'"(\d+)"\s*:\s*("(?:[^"\\]|\\.)*")')


def segment_text(segment: Any) -> str:
    value = segment.get("text") if isinstance(segment, dict) else getattr(segment, "text", "")
    return str(value or "").strip()


def segment_translation(segment: Any) -> str:
    value = segment.get("translated_text") if isinstance(segment, dict) else getattr(segment, "translated_text", "")
    return str(value or "").strip()


def needs_translation(segments: Sequence[Any], language: Optional[str] = None, target_lang: str = DEFAULT_TARGET) -> bool:
    """字幕是否是目标语言以外的语言。文字的实际构成优先于识别出的语言标记。"""
    compact = re.sub(r"\s+", "", "".join(segment_text(item) for item in segments or ()))
    if len(compact) < 12:
        return False

    def share(pattern: re.Pattern) -> float:
        return len(pattern.findall(compact)) / len(compact)

    han, kana, hangul, latin = share(_HAN), share(_KANA), share(_HANGUL), share(_LATIN)
    if han + kana + hangul + latin + share(_CYRILLIC) < 0.2:
        return False
    if target_lang.startswith("zh"):
        # 日文也用汉字，要看有没有假名
        return kana >= 0.05 or han < 0.22
    if target_lang == "ja":
        return kana < 0.05
    if target_lang == "ko":
        return hangul < 0.2
    lang = str(language or "").strip().lower()
    if latin < 0.6:
        return True
    # 只看字母分不出英语和其他拉丁字母语言，没有标记时按英语处理
    return bool(lang) and not lang.startswith((target_lang, "zh", "ja", "ko", "auto", "un"))


def split_batches(items: Iterable[tuple[int, str]], lines: int = BATCH_LINES) -> list[list[tuple[int, str]]]:
    batches: list[list[tuple[int, str]]] = []
    size = 0
    for index, text in items:
        if not batches or len(batches[-1]) >= lines or size + len(text) > BATCH_CHARS:
            batches.append([])
            size = 0
        batches[-1].append((index, text))
        size += len(text)
    return batches


def parse_translation(raw: Any, expected: Sequence[int]) -> dict[int, str]:
    """读取模型返回的 {序号: 译文}。输出被截断时保留已经完整的几句。"""
    text = _THINK.sub("", str(raw or "")).strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    parsed: Any = None
    for candidate in (text, *(match.group(0) for match in (re.search(r"\{[\s\S]*\}", text), re.search(r"\[[\s\S]*\]", text)) if match)):
        try:
            parsed = json.loads(candidate)
            break
        except ValueError:
            continue

    found: dict[int, str] = {}

    def keep(index: Any, value: Any) -> None:
        try:
            number = int(str(index).strip())
        except ValueError:
            return
        if isinstance(value, str) and value.strip():
            found[number] = value.strip()

    if isinstance(parsed, dict):
        for key, value in parsed.items():
            keep(key, value)
    elif isinstance(parsed, list):
        for position, item in enumerate(parsed):
            fallback = expected[position] if len(parsed) == len(expected) else None
            if isinstance(item, dict):
                index = item.get("id", item.get("index", fallback))
                keep(index, item.get("translation") or item.get("text"))
            else:
                keep(fallback, item)
    else:
        for key, value in _PAIR.findall(text):
            try:
                keep(key, json.loads(value))
            except ValueError:
                continue
    wanted = set(expected)
    return {index: value for index, value in found.items() if index in wanted}


def build_messages(batch: Sequence[tuple[int, str]], target_lang: str, *, title: str = "", before: Sequence[str] = ()) -> list[dict]:
    language = TARGET_LANGS.get(target_lang, TARGET_LANGS[DEFAULT_TARGET])
    context = ""
    if title:
        context += f"视频标题：{title}\n"
    if before:
        context += "上文（只帮助理解，不要翻译）：\n" + "\n".join(before) + "\n"
    return [{"role": "user", "content": (
        f"把下面 JSON 对象里的每条视频字幕翻译成{language}，自然、准确、简洁。"
        "专有名词、产品名、技术术语和代码可以保留原文。\n"
        "要求：\n"
        "1. 只输出一个 JSON 对象，键名与输入完全一致，值是对应的译文；\n"
        "2. 一条对应一条，不合并、不拆分、不遗漏；一句话跨多条时，按条分开译；\n"
        "3. 不输出解释，也不用 Markdown 代码块。\n"
        f"{context}\n"
        f"字幕：\n{json.dumps({str(index): text for index, text in batch}, ensure_ascii=False)}"
    )}]


def translate_batch(gpt: Any, batch: Sequence[tuple[int, str]], target_lang: str, *, title: str = "",
                    before: Sequence[str] = ()) -> tuple[dict[int, str], dict]:
    """请求一批，返回 {序号: 译文} 和用量。限流、临时故障的重试由 UniversalGPT 负责。"""
    response = gpt._chat_completion_create(build_messages(batch, target_lang, title=title, before=before))
    choices = getattr(response, "choices", None) or []
    content = getattr(getattr(choices[0], "message", None), "content", "") if choices else ""
    return parse_translation(content, [index for index, _ in batch]), gpt._usage_metrics(response)


def _gpt_from_selection(provider_id: Any, model_name: Any) -> Optional[Any]:
    if not provider_id or not model_name:
        return None
    from app.gpt.gpt_factory import GPTFactory
    from app.models.model_config import ModelConfig
    from app.services.provider import ProviderService

    provider = ProviderService.get_provider_by_id(provider_id)
    if not provider or not provider.get("api_key"):
        return None
    return GPTFactory.from_config(ModelConfig(
        api_key=provider["api_key"],
        base_url=provider["base_url"],
        model_name=model_name,
        provider=provider["type"],
        name=provider["name"],
        protocol=provider.get("protocol") or "openai-chat",
    ), backend_id=str(provider["id"]))


class NoModelError(ValueError):
    pass


def translation_model(task: dict) -> tuple[str, str]:
    """字幕翻译专用模型，其次是生成这篇笔记的模型、默认生成模型、任一可用模型。"""
    from app.services.model import ModelService
    from app.services.provider import ProviderService
    from app.services.purpose_preferences import get_purpose_preferences

    prefs = get_purpose_preferences() or {}
    form = task.get("formData") if isinstance(task.get("formData"), dict) else {}
    for choice in (prefs.get("translation"), form, prefs.get("generation")):
        provider_id, model_name = (choice or {}).get("provider_id"), (choice or {}).get("model_name")
        if provider_id and model_name and (ProviderService.get_provider_by_id(provider_id) or {}).get("api_key"):
            return str(provider_id), str(model_name)
    for provider in ProviderService.get_all_providers() or []:
        if not provider.get("enabled") or not provider.get("api_key"):
            continue
        for model in ModelService.get_all_models() or []:
            if model.get("provider_id") == provider["id"] and model.get("model_name"):
                return str(provider["id"]), str(model["model_name"])
    raise NoModelError("没有可用的模型，请先在“设置 → 模型与 API”里配置")


def create_gpt(provider_id: str, model_name: str, *, cancel_check: Callable[[], None],
               notify: Callable[[float, str], None]) -> Any:
    gpt = _gpt_from_selection(provider_id, model_name)
    if gpt is None:
        raise NoModelError("翻译用的模型已不可用，请在“设置 → 模型与 API”里检查")
    gpt.temperature = 0.2
    # 逐句翻译不需要深入思考，支持的模型用低思考强度
    gpt._intermediate_step = True
    if getattr(gpt, "rate_limiter", None) is None:
        # 有些服务默认的输出上限很小，会把每批都截断；也防止模型重复输出时费用失控
        from app.models.generation_options import GenerationOptions
        gpt._generation_options = GenerationOptions(max_output_tokens=MAX_OUTPUT_TOKENS)
    # 默认的总请求上限按一篇笔记设定，长字幕会超过；翻译的批数本身有限
    gpt._max_http_attempts = 100_000
    gpt.generation_cancel_check = cancel_check
    gpt.rate_limit_notifier = notify
    return gpt
