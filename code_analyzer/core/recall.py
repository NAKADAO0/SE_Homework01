"""Rank short user requirements locally. Network access is never needed during retrieval."""

from collections import Counter
from dataclasses import dataclass
from math import log
import re
from unicodedata import normalize

from .semantic import SemanticIndex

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
    method: str = "turn"

    @property
    def label(self) -> str:
        return {"turn": "指定轮次", "concept": "相关概念", "identifier": "标识符",
                "lexical": "关键词", "vector": "向量语义"}[self.method]


def reference(ref: int) -> str:
    return f"第 {ref} 轮" if ref > 0 else f"固定要求 {-ref}"


@dataclass(frozen=True)
class ContextUsage:
    total_turns: int = 0
    recent_turns: int = 0
    recalled: tuple[RecallHit, ...] = ()
    pinned_count: int = 0
    withdrawn: tuple[int, ...] = ()
    suspended_pins: tuple[int, ...] = ()
    conflicts: tuple[tuple[int, int], ...] = ()
    semantic_status: str = "idle"
    partial: tuple[int, ...] = ()

    def notices(self) -> list[str]:
        lines = [f"{reference(a)} 中的取值冲突，已暂停引用。" if a == b else
                 f"{reference(a)} 与 {reference(b)} 冲突，已暂停引用。"
                 for a, b in self.conflicts]
        if self.withdrawn:
            lines.append("已停用 " + "、".join(map(reference, self.withdrawn)))
        if self.partial:
            lines.append("仅保留仍生效的部分：" + "、".join(map(reference, self.partial)))
        if self.suspended_pins:
            lines.append("未采用 " + "、".join(reference(-i) for i in self.suspended_pins))
        if self.semantic_status != "idle":
            lines.append({"vector": "已启用本地向量检索",
                          "local": "未安装向量模型，使用本地关键词和概念匹配",
                          "unavailable": "向量模型不可用，本次使用关键词和概念匹配"}[self.semantic_status])
        return lines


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


# Small vocabulary of programming concepts for the no-model path. A concept can nominate
# a passage for retrieval. It is never evidence that two requirements contradict each other.
_CONCEPTS = {
    "unique": ("去重", "重复记录", "移除重复", "删除重复", "过滤重复", "只留一个", "deduplication"),
    "maximum": ("最大值", "最高分", "最高值", "峰值", "maximum"),
    "minimum": ("最小值", "最低分", "最低值", "minimum"),
    "tie": ("并列", "同分", "得分相同", "打平", "分相同"),
    "empty": ("列表为空", "为空时", "空列表", "空数组", "无数据", "无记录", "没有数据"),
    "order": ("订单", "购买记录", "交易记录", "购物记录"),
    "amount": ("金额", "价格", "单价", "货款", "钱数", "价钱", "开票", "账款"),
    "precision": ("小数位", "精度", "浮点数", "舍入", "四舍五入"),
    "time": ("时区", "时间戳", "协调世界时", "北京时间", "utc", "timestamp"),
    "case": ("大小写", "大写字母", "小写字母", "casefold"),
    "position": ("下标", "索引", "第几个", "位置编号"),
    "sorting": ("排序", "排列顺序", "次序", "正序", "逆序", "升序", "降序"),
    "write": ("保存结果", "导出", "写入文件", "落盘", "存盘"),
    "collision": ("覆盖已有", "覆盖原", "同名文件", "同名文档", "文件冲突"),
    "deadline": ("超时", "逾时", "超出等待", "timeout"),
    "retries": ("重试", "再试", "重新请求", "再次请求", "回源", "retry"),
    "cache": ("缓存", "暂存数据", "cache"),
    "pages": ("分页", "页码", "页面序号", "页号"),
    "anonymous": ("匿名", "游客", "未登录", "访客"),
    "logging": ("日志", "运行记录", "logfile"),
    "encoding": ("编码格式", "字符集", "乱码", "utf-8", "utf8"),
    "concurrency": ("并发", "并行", "多线程", "线程安全"),
}


def concepts(text: str) -> set[str]:
    value = normalize("NFKC", text).casefold()
    return {key for key, aliases in _CONCEPTS.items() if any(alias in value for alias in aliases)}


def retrieve(query: str, candidates: list[RecallHit], excluded: tuple[str, ...] = (), *,
             semantic: SemanticIndex | None = None) -> tuple[RecallHit, ...]:
    """Resolve explicit mentions first, then combine identifiers, local concepts and cosine scores."""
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
    wanted_concepts = concepts(query)
    items = []
    frequency = Counter()
    for hit in reversed(candidates):
        key = hit.text.casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        overlap = wanted & _terms(hit.text)
        # Generic nouns such as 数据 also occur in 数据库. Prefer explicit task concepts.
        if wanted_concepts and not overview:
            overlap.difference_update({"数据", "内容", "结果", "要求"})
        if overview and _CONSTRAINT.search(hit.text):
            overlap.add("requirement")
        items.append((hit, overlap))
        frequency.update(overlap)

    scores = semantic.scores(query, [hit.text for hit, _ in items]) if semantic and not overview else []
    # A weak nearest neighbour alone is not sufficient. Abstain on close low-scoring ties.
    best, second = sorted([*scores, 0.0, 0.0], reverse=True)[:2]
    confident = best >= 0.62 or (best >= 0.53 and best - second >= 0.035)
    ranked = []
    for i, (hit, overlap) in enumerate(items):
        similarity = scores[i] if i < len(scores) else 0.0
        shared = wanted_concepts & concepts(hit.text)
        confident_vector = confident and similarity >= max(0.53, best - 0.045)
        if not overlap and not shared and not confident_vector:
            continue
        identifier = any(t.isascii() and t != "requirement" for t in overlap)
        lexical = sum(1 + log((len(items) + 1) / (frequency[t] + 1)) for t in sorted(overlap))
        weight = lexical + 2.5 * len(shared) + 12 * max(0, similarity - 0.46)
        method = ("identifier" if identifier else "concept" if shared else
                  "lexical" if overlap else "vector")
        ranked.append(((identifier, weight, hit.turn), RecallHit(hit.turn, hit.text, method)))
    return tuple(hit for _, hit in sorted(ranked, key=lambda row: row[0], reverse=True)[:3])
