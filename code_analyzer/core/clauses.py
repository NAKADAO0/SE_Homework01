"""Conservative segmentation and numeric normalization for short review constraints."""

import re
from unicodedata import normalize

_HEADER = re.compile(
    r"^(?:请)?(?:撤销旧(?:要求|规则|约定)|取消原(?:要求|规则)|改用以下要求|以下要求以此为准)"
    r"[ \u3000，,。:：;；]*"
)
_BOUNDARY = re.compile(r"[，,。;；]+|并且|同时|以及|并(?=将|把)")
_CHANGE = re.compile(
    r"改用|更正为|改成|改为|更新为|调整为|调整到|替换为|以此为准|修改为|调到|改到|"
    r"(?:将|把).{1,60}?(?:设为|设置为)"
)
_EXAMPLE = re.compile(r"[?？]|如果|假如|是否|要不要|能否|可否|能不能|举例|假设|例如|比如|吗[。.]?$")
_DIRECTIVE = re.compile(r"^(?:(?:请记住|新规则|现在|请|规定|把|将|同时|并且)[ ，,。:：]*)+")
_DIGITS = {char: i for i, char in enumerate("零一二三四五六七八九")}
_DIGITS.update({"两": 2, "〇": 0})
_PLACES = {"十": 10, "百": 100, "千": 1000}
_CHINESE = re.compile(r"(?<!第)(?<!最后)[〇零一二两三四五六七八九十百千万]+(?=\s*(?:分钟|毫秒|秒|次|位))")


def _number(match: re.Match) -> str:
    """Parse conventional whole numbers only when followed by a supported unit."""
    raw = match.group()
    if len(raw) > 16:
        return raw
    total = group = 0
    place = 10000
    digit = None
    for char in raw:
        if char in _DIGITS:
            if digit:
                return raw
            digit = _DIGITS[char]
        elif char == "万":
            if total or not (group or digit):
                return raw
            total, group, place, digit = (group + (digit or 0)) * 10000, 0, 10000, None
        else:
            unit = _PLACES[char]
            if unit >= place or (digit is None and (unit != 10 or group)):
                return raw
            group += (digit or 1) * unit
            place, digit = unit, None
    return str(total + group + (digit or 0))


def normalized(text: str) -> str:
    return normalize("NFKC", text).strip().lower()


def is_example(text: str) -> bool:
    return bool(_EXAMPLE.search(text))


def field_text(text: str) -> str:
    return _CHINESE.sub(_number, _DIRECTIVE.sub("", normalized(text)))


def parts(raw: str) -> list[tuple[str, bool]]:
    """Retain the original wording, splitting only on explicit clause boundaries."""
    if is_example(raw):
        return [(raw, False)]
    prefix = _HEADER.match(raw)
    body = raw[prefix.end():] if prefix else raw
    pieces = [s.strip() for s in _BOUNDARY.split(body) if s.strip()]
    return [(s, bool(prefix or _CHANGE.search(s))) for s in pieces] or [(raw, False)]
