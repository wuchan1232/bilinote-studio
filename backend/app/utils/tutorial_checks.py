"""教程笔记的本地核对：对照原始字幕找漏掉的操作和没有出处的数值，不请求模型。"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

from app.models.structured_note import iter_steps

# 目前只认软件类操作；做饭、手工类用词差别大，误报比漏报更烦人。
_OPERATION = re.compile(
    r"点击|点一下|点开|单击|双击|右键|勾选|取消勾选|选中|选择|打开|关闭|拖动|拖到|拖进|输入|填写|填上|粘贴|复制|"
    r"安装|卸载|运行|执行|按下|按住|新建|创建|保存|导出|导入|切换到|设置为|设成|改成|调到|调成|"
    r"\b(?:click|double-click|right-click|select|drag|paste|install|press|type in|open the|save as|export|import)\b", re.I)
_SOFTWARE = re.compile(
    r"点击|单击|双击|右键|勾选|菜单|界面|快捷键|按钮|鼠标|软件|插件|命令|终端|代码|窗口|面板|浏览器|文件夹|"
    r"\b(?:click|menu|button|shortcut|terminal|command|plugin|browser|folder)\b", re.I)

_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_UNITS = {"十": 10, "百": 100, "千": 1000}
_CN_NUMBER = re.compile(r"[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二三四五六七八九]+)?")
_NUMBER = re.compile(r"\d+(?:\.\d+)*")
# 与字母连写的数字是名称的一部分（MP4、H.264、ES6），不当作参数核对。
_VALUE = re.compile(r"(?<![A-Za-z\d.])(?:[vV])?(\d+(?:\.\d+)*)\s*([个次步项条张行种遍下页层章节]?)")
_SHORTCUT = re.compile(r"(?:(?:Ctrl|Control|Shift|Alt|Option|Cmd|Command|Win)\s*\+\s*)+[A-Za-z0-9]+|(?<![A-Za-z\d])F(?:1[0-2]|[1-9])(?![\dA-Za-z])", re.I)
_NEAR_SECONDS = 60


def _chinese_number(text: str) -> str:
    whole, _, decimal = text.partition("点")
    if not any(unit in whole for unit in "十百千万亿"):
        value = "".join(str(_DIGITS[ch]) for ch in whole)
    else:
        total = section = digit = 0
        for ch in whole:
            if ch in _DIGITS:
                digit = _DIGITS[ch]
            elif ch in _UNITS:
                section += (digit or 1) * _UNITS[ch]
                digit = 0
            else:
                total = (total + section + digit) * (10_000 if ch == "万" else 100_000_000)
                section = digit = 0
        # “三百五”是 350，“一万五”是 15000
        tail = whole[-2:-1]
        if digit and whole[-1] in _DIGITS and tail in ("百", "千", "万") and len(whole) > 2:
            digit *= {"百": 10, "千": 100, "万": 1000}[tail]
        value = str(total + section + digit)
    return value + ("." + "".join(str(_DIGITS[ch]) for ch in decimal) if decimal else "")


def normalize_spoken(text: str) -> str:
    """把字幕和笔记统一成同一种写法：半角、小写、阿拉伯数字。"""
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = re.sub(r"百分之([零〇一二两三四五六七八九十百点\d.]+)", r"\1%", text)
    text = _CN_NUMBER.sub(lambda m: _chinese_number(m.group()), text)
    text = re.sub(r"(?<=\d)[,，](?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=\d)\s*点\s*(?=\d)", ".", text)
    return re.sub(r"\b(?:control|ctl)\b", "ctrl", text)


def _compact(text: str) -> str:
    return re.sub(r"[\s+＋加\-]+", "", text)


def _segment(item: Any) -> tuple[float, float, str]:
    get = item.get if isinstance(item, dict) else lambda key, default=None: getattr(item, key, default)
    start = float(get("start", 0) or 0)
    return start, float(get("end", start) or start), str(get("text", "") or "")


def _spans_text(spans: Any) -> str:
    return "".join(str(span.get("text") or "") for span in spans or [] if isinstance(span, dict))


def _claims(step: dict[str, Any]) -> list[str]:
    """步骤里需要出处的数值和快捷键，按出现顺序去重。"""
    text = "\n".join([_spans_text(step.get("action")), _spans_text(step.get("caution")),
                      *(f"{p.get('name') or ''} {p.get('value') or ''}" for p in step.get("params") or [])])
    text = unicodedata.normalize("NFKC", text)
    claims = [match.group() for match in _SHORTCUT.finditer(text)]
    for match in _VALUE.finditer(_SHORTCUT.sub(" ", text)):
        value, counter = match.groups()
        # “点 2 次”“3 个选项”多半是数出来的，不是原片念出来的参数。
        if counter or value in ("0", "1", "2"):
            continue
        claims.append(value)
    return list(dict.fromkeys(claims))


def unsupported_values(step: dict[str, Any], segments: list[tuple[float, float, str]], context: str = "") -> list[str]:
    start = step.get("start")
    end = step.get("end") if step.get("end") is not None else start
    everything = normalize_spoken(context + "\n" + "\n".join(text for _, _, text in segments))
    nearby = everything if start is None else normalize_spoken(context + "\n" + "\n".join(
        text for a, b, text in segments if b >= start - _NEAR_SECONDS and a <= end + _NEAR_SECONDS))
    numbers = lambda text: {n.rstrip("0").rstrip(".") if "." in n else str(int(n)) for n in _NUMBER.findall(text)}
    near_numbers, all_numbers = numbers(nearby), numbers(everything)
    missing: list[str] = []
    for claim in _claims(step):
        if _NUMBER.fullmatch(claim):
            key = next(iter(numbers(claim)))
            # 位数多的数值在整篇里出现过就算有出处，短数字只看附近，避免碰巧相同。
            if key in near_numbers or (len(key) >= 3 and key in all_numbers):
                continue
        elif _compact(normalize_spoken(claim)) in _compact(everything):
            continue
        missing.append(claim)
    return missing


def find_gaps(doc: dict[str, Any], segments: list[tuple[float, float, str]], limit: int = 5) -> list[dict[str, Any]]:
    """连续讲操作、却没有任何步骤对应的时间段。"""
    steps = sorted((step["start"], step["end"]) for _, _, step in iter_steps(doc) if step.get("start") is not None)
    if not steps or sum(bool(_SOFTWARE.search(text)) for _, _, text in segments) < 5:
        return []
    covered: list[tuple[float, float]] = []
    for index, (start, end) in enumerate(steps):
        # 模型常只给开始时间；后面一步之前的一分钟内都算这一步。
        following = steps[index + 1][0] if index + 1 < len(steps) else start + 60
        covered.append((start - 8, max(end, min(following, start + 60)) + 8))
    loose = [(a, b, text) for a, b, text in segments
             if _OPERATION.search(text) and not any(lo <= (a + b) / 2 <= hi for lo, hi in covered)]
    groups: list[list[tuple[float, float, str]]] = []
    for item in loose:
        # 中间隔着已有步骤时不能并成一段。
        if groups and item[0] - groups[-1][-1][1] <= 30 and not any(
                groups[-1][-1][1] <= lo + 8 <= item[0] for lo, _ in covered):
            groups[-1].append(item)
        else:
            groups.append([item])
    hits = lambda group: sum(len(_OPERATION.findall(text)) for _, _, text in group)
    picked = sorted((group for group in groups if hits(group) >= 3), key=hits, reverse=True)[:limit]
    return [{"start": int(group[0][0]), "end": int(group[-1][1]) + 1,
             "text": " ".join(text.strip() for _, _, text in group)[:80]}
            for group in sorted(picked, key=lambda group: group[0][0])]


def check_tutorial(doc: dict[str, Any], transcript: Iterable[Any], *, context: str = "", visual: bool = False) -> dict[str, Any]:
    """就地写入步骤的待核对说明和笔记末尾的漏步提示。visual：模型看过画面，数值可能出自画面，不核对。"""
    segments = [_segment(item) for item in transcript or []]
    segments = [item for item in segments if item[2].strip()]
    timed = any(end > 0 for _, end, _ in segments)
    if doc.get("note_style") != "tutorial" or not segments or not timed or not any(True for _ in iter_steps(doc)):
        return doc
    if not visual:
        for _, _, step in iter_steps(doc):
            missing = unsupported_values(step, segments, context)
            if missing:
                note = f"字幕里没有 {'、'.join(missing[:4])}"
                step["unclear"] = f"{step['unclear']}；{note}" if step.get("unclear") else note
    gaps = find_gaps(doc, segments)
    if gaps:
        doc["gaps"] = [{"id": f"gap-{gap['start']}", **gap} for gap in gaps]
    else:
        doc.pop("gaps", None)
    return doc
