"""Local retrieval of short user requirements. No network, model or disk access."""

from collections import Counter
from dataclasses import dataclass
from math import log
import re
from unicodedata import normalize

MAX_NOTE_CHARS = 240
_CREDENTIAL = re.compile(
    r"(?i)(?<![a-z0-9_])(?:sk-[\w-]{8,}|gh[pousr]_\w{12,}|github[_-]pat[_-]\w+|AKIA[A-Z0-9]{16}|bearer\s+\S+)"
    r"|(?:password|passwd|secret|token|api[_ -]?key|密钥|密码)[\"']?\s*[:=：]\s*\S"
    r"|-----BEGIN [\w ]*PRIVATE KEY|://[^\s/:]+:[^\s@]+@"
)
_CODE = re.compile(
    r"```|~~~|^(?:async\s+)?(?:def|class|import|from|return|raise|print)\b"
    r"|^[\w.]+\s*=(?!=)|^\s*[{\[]|<\|(?:im_start|system)\|>", re.I
)
_TURN = re.compile(r"第\s*([一二三四五六七八九十]|[1-9]\d{0,6})\s*轮|\bturn\s+([1-9]\d{0,6})\b", re.I)
_OVERVIEW = re.compile(r"(?:之前|此前|早先|前面|原来|最初|历史).{0,5}(?:要求|约定|限制|约束)|earlier requirements", re.I)
_CONSTRAINT = re.compile(r"必须|不能|不得|禁止|请记住|应当|应为|需要|约定|务必|\b(?:must|shall|required)\b", re.I)
_WORDS = re.compile(r"[a-z_]\w*|[\u3400-\u9fff]+", re.ASCII)
_COMMON = frozenset("这个 那个 这些 之前 代码 检查 解释 继续 需要 请再 审查 处理 确认 review check this that the and for with please".split())


@dataclass(frozen=True)
class RecallHit:
    turn: int
    text: str


@dataclass(frozen=True)
class ContextUsage:
    total_turns: int = 0
    recent_turns: int = 0
    recalled: tuple[RecallHit, ...] = ()
    pinned_count: int = 0


def requirement(value: str, secret: str = "") -> str:
    """Drop an unsafe or incomplete item rather than storing a partial requirement."""
    text = value.strip()
    if not text or len(text) > MAX_NOTE_CHARS or len(text.splitlines()) != 1:
        return ""
    if not text.isprintable() or (secret and secret in text):
        return ""
    canonical = normalize("NFKC", text)
    if _CREDENTIAL.search(canonical) or _CODE.search(canonical):
        return ""
    return text


def _terms(text: str) -> set[str]:
    terms = set()
    for word in _WORDS.findall(normalize("NFKC", text).casefold()):
        if word.isascii():
            if len(word) > 1:
                terms.add(word)
        else:
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
    return terms - _COMMON


def retrieve(query: str, candidates: list[RecallHit], excluded: tuple[str, ...] = ()) -> tuple[RecallHit, ...]:
    """Rank distinct older requirements by shared identifiers and uncommon Chinese bigrams."""
    seen = {text.casefold() for text in (*excluded, query)}
    explicit = _TURN.search(query)
    if explicit:
        label = explicit[1] or explicit[2]
        turn = int(label) if label.isdecimal() else "一二三四五六七八九十".index(label) + 1
        return tuple(hit for hit in candidates
                     if hit.turn == turn and hit.text and hit.text.casefold() not in seen)

    wanted = _terms(query)
    overview = bool(_OVERVIEW.search(query))
    if not wanted and not overview:
        return ()
    matches = []
    frequency = Counter()
    for hit in reversed(candidates):
        key = hit.text.casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        overlap = wanted & _terms(hit.text)
        if overview and _CONSTRAINT.search(hit.text):
            overlap.add("requirement")
        if overlap:
            matches.append((hit, overlap))
            frequency.update(overlap)

    def score(item):
        hit, overlap = item
        weight = sum(1 + log((len(matches) + 1) / (frequency[t] + 1)) for t in sorted(overlap))
        return weight, hit.turn

    return tuple(hit for hit, _ in sorted(matches, key=score, reverse=True)[:3])
