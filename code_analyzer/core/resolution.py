"""Resolve changes by explicit reference or a shared subject and field, never by vector distance."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from .clauses import field_text, is_example, normalized, parts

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


def _subject(prefix: str) -> str:
    prefix = prefix.strip(" 的。,，:。")
    prefix = re.sub(r"(?:的|请求|必须|需要|应当|最多|结果|应该|要|按|改为|改成|设置|保持)+$", "", prefix)
    return re.sub(r"\s+", "", prefix)


def _field(text: str) -> tuple[str, str, str] | None:
    for kind, marker, value_pattern in _FIELDS:
        match = re.search(marker, text)
        if match:
            values = list(re.finditer(value_pattern, text[match.start():]))
            value = values[-1] if values else None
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
    assignment = _ASSIGNMENT.fullmatch(text)
    if assignment:
        subject = _subject(assignment["subject"])
        if subject:
            return subject, "assignment", assignment["value"]
    return None


def signature(raw: str) -> tuple[str, str, str] | None:
    text = field_text(raw)
    if not text or is_example(text) or _NEGATE.search(text):
        return None
    return _field(text)


def incompatible(a: str, b: str) -> bool:
    values = {}
    for raw in (a, b):
        for clause, _ in parts(raw):
            item = signature(clause)
            if item and values.setdefault(item[:2], item[2]) != item[2]:
                return True
    return False


@dataclass(frozen=True)
class Resolution:
    # Positive references are user turns. Negative references are one-based pin numbers.
    withdrawn: tuple[int, ...]
    conflicts: tuple[tuple[int, int], ...]
    suppressed: frozenset[int]
    remaining: dict[int, str]

    @property
    def suspended_pins(self) -> tuple[int, ...]:
        return tuple(sorted(-ref for ref in self.suppressed if ref < 0))


def resolve(questions: list[str], pins: tuple[str, ...], retired: set[int]) -> Resolution:
    fields = defaultdict(dict)
    removed = set()
    inactive = set(retired)
    commands = set()
    fragments = {}
    entries = [(-i, pin) for i, pin in enumerate(pins, 1)]
    entries.extend(enumerate(questions, 1))
    for ref, raw in entries:
        if not raw or ref in retired:
            continue
        text = normalized(raw)
        directive = _REVOKE.match(text)
        if directive and ref > 0 and not is_example(text):
            word = directive[1]
            turn = int(word) if word.isdecimal() else "一二三四五六七八九十".index(word) + 1
            if turn < ref:
                inactive.add(turn)
            raw = text[directive.end():].removeprefix("的要求").lstrip(" ,。;:")
            if not raw:
                commands.add(ref)
                continue
        clauses = parts(raw)
        fragments[ref] = [clause for clause, _ in clauses]
        for index, (clause, changed) in enumerate(clauses):
            item = signature(clause)
            if item is None:
                continue
            slot = fields[item[:2]]
            if ref > 0 and changed:
                removed.update(old for old, prior in slot.items() if prior != item[2])
            slot[ref, index] = item[2]

    conflicts = []
    uncertain = set()
    for slot in fields.values():
        latest = {}
        for address, value in slot.items():
            ref, _ = address
            if address not in removed and ref not in inactive:
                latest[value] = ref
        if len(latest) > 1:
            active = list(latest.values())
            conflicts.extend((older, active[-1]) for older in active[:-1])
            uncertain.update(slot)

    # Mixed turns lose the old assistant/tool exchange, but still contribute valid clauses.
    remaining = {}
    suppressed = inactive | commands
    for ref, clauses in fragments.items():
        if ref in suppressed:
            continue
        kept = [clause for i, clause in enumerate(clauses)
                if (ref, i) not in removed and (ref, i) not in uncertain]
        if not kept:
            suppressed.add(ref)
            if all((ref, i) in removed for i in range(len(clauses))):
                inactive.add(ref)
        elif len(kept) != len(clauses):
            remaining[ref] = "；".join(kept)
    return Resolution(tuple(sorted(r for r in inactive if r > 0)), tuple(dict.fromkeys(conflicts)),
                      frozenset(suppressed), remaining)
