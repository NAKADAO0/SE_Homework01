"""Resolve changes by explicit reference or a shared subject and field, never by vector distance."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re
from unicodedata import normalize

_QUESTION = re.compile(r"[?？]|(?:如果|假如|是否|要不要|能否|可否|能不能|举例|假设|例如|比如)|吗[。.]?$")
_CHANGE = re.compile(r"撤销旧(?:规则|要求|约定)|取消原(?:规则|要求)|改用|更正为|改成|改为|更新为|调整为|替换为|以此为准")
_REVOKE = re.compile(r"^(?:请)?(?:取消|忽略|撤回|撤销|废止|作废|删除)\s*第\s*([一二三四五六七八九十]|[1-9]\d{0,6})\s*轮")
_NUM = r"(-?\d+(?:\.\d+)?)"
_FIELDS = (
    ("timeout", r"(?:超时|等待时长|timeout)", _NUM + r"\s*(毫秒|分钟|秒|ms|s)"),
    ("retry", r"(?:重试|额外调用|retry)", _NUM + r"\s*(次)"),
    ("precision", r"(?:精度|保留|小数)", _NUM + r"\s*(位)"),
    ("empty", r"(?:空(?:列表|数组|输入|集合|字符串)|(?:列表|数组|输入|集合)为空)",
     r"(?:返回|输出|应为|改为|改成)\s*(none|null|true|false|-?\d+|\[\]|空列表|空数组)"),
)
_SCALE_MS = {"分钟": 60000, "秒": 1000, "毫秒": 1, "ms": 1, "s": 1000}
_ASSIGNMENT = re.compile(
    r"(?P<subject>[^,。;!?]{1,60}?)(?:必须为|应为|设为|改为|改成|更新为|调整为|更正为|替换为|必须使用|改用)"
    r"\s*(?P<value>[\w.+-]{1,32})[。.]?$"
)
_TIE = re.compile(r"并列|同分|相同(?:时|的)|多个(?:最大|最小)值")
_ORDER = re.compile(r"降序|升序|倒序|逆序|正序")
_NEGATE = re.compile(r"禁止|不得|不要|不可|不能|不应|不允许")
_ROLE = re.compile(r"^(?:撤销旧(?:要求|规则|约定)|取消原(?:要求|规则)|请记住|新规则|现在|请|规定)[ ，,。:：]*")


def _text(raw: str) -> str:
    return normalize("NFKC", raw).strip().lower()


def _subject(prefix: str) -> str:
    prefix = _ROLE.sub("", prefix).strip(" 的。,，:。")
    prefix = re.sub(r"(?:的|请求|必须|需要|应当|最多|结果|应该|要|按|改为|改成|设置|保持)+$", "", prefix)
    return re.sub(r"\s+", "", prefix)


def _field(text: str) -> tuple[str, str, str] | None:
    for kind, marker, value_pattern in _FIELDS:
        match = re.search(marker, text)
        if match:
            value = re.search(value_pattern, text[match.start():])
            if value:
                result = "".join(value.groups())
                if kind == "timeout":
                    result = str((Decimal(value[1]) * _SCALE_MS[value[2]]).normalize())
                return _subject(text[:match.start()]), kind, result
    tie = _TIE.search(text)
    if tie:
        choices = re.findall(r"最后(?:一次|一个)?|末(?:个|次)|首次|首个|第一(?:次|个)", text[tie.start():])
        if choices:
            kind = "min" if "最小" in text else "max" if "最大" in text else "tie"
            choice = "last" if choices[-1].startswith(("最后", "末")) else "first"
            return _subject(text[:tie.start()]), kind, choice
    order = _ORDER.search(text)
    if order:
        subject = re.split(r"排序|排列|改为|改成|按|必须|需要", text[:order.start()], 1)[0]
        if subject:
            return _subject(subject), "sorting", "ascending" if order[0] in ("正序", "升序") else "descending"
    assignment = _ASSIGNMENT.fullmatch(_ROLE.sub("", text))
    if assignment:
        subject = _subject(assignment["subject"])
        if subject:
            return subject, "assignment", assignment["value"]
    return None


def signature(raw: str) -> tuple[str, str, str] | None:
    text = _text(raw)
    if not text or _QUESTION.search(text) or _NEGATE.search(text):
        return None
    # Avoid suppressing independent clauses in a compound request.
    if len(re.split(r"[。;；]\s*", _ROLE.sub("", text).rstrip("。;；"))) > 1:
        return None
    return _field(_ROLE.sub("", text))


def incompatible(a: str, b: str) -> bool:
    left, right = signature(a), signature(b)
    return bool(left and right and left[:2] == right[:2] and left[2] != right[2])


@dataclass(frozen=True)
class Resolution:
    # Positive references are user turns. Negative references are one-based pin numbers.
    withdrawn: tuple[int, ...]
    conflicts: tuple[tuple[int, int], ...]
    suppressed: frozenset[int]

    @property
    def suspended_pins(self) -> tuple[int, ...]:
        return tuple(sorted(-ref for ref in self.suppressed if ref < 0))


def resolve(questions: list[str], pins: tuple[str, ...], retired: set[int]) -> Resolution:
    fields = defaultdict(dict)
    removed = set()
    commands = set()
    entries = [(-i, pin) for i, pin in enumerate(pins, 1)]
    entries.extend(enumerate(questions, 1))
    for ref, raw in entries:
        if not raw:
            continue
        text = _text(raw)
        directive = _REVOKE.match(text)
        if directive and ref > 0 and not _QUESTION.search(text):
            word = directive[1]
            turn = int(word) if word.isdecimal() else "一二三四五六七八九十".index(word) + 1
            if turn < ref:
                removed.add(turn)
            if not _CHANGE.search(text):
                commands.add(ref)
                continue
        item = signature(raw)
        if not item:
            continue
        subject, kind, value = item
        slot = fields[subject, kind]
        if ref > 0 and _CHANGE.search(text):
            removed.update(old for old, prior in slot.items() if prior != value)
        slot[ref] = value

    removed.update(retired)
    suppressed = removed | commands
    conflicts = []
    for slot in fields.values():
        latest = {}
        for ref, value in slot.items():
            if ref not in removed:
                latest[value] = ref
        if len(latest) > 1:
            active = list(latest.values())
            conflicts.extend((older, active[-1]) for older in active[:-1])
            suppressed.update(slot)
    return Resolution(tuple(sorted(r for r in removed if r > 0)), tuple(conflicts), frozenset(suppressed))
