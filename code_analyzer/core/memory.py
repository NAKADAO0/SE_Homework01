"""Conversation history and the LangChain adapter used by both agent front ends."""

from copy import deepcopy
import json
from typing import Any

from .notes import ReviewNotes
from .semantic import SemanticIndex
from .resolution import resolve
from .recall import ContextUsage, RecallHit, requirement, retrieve

Message = dict[str, Any]


def _tool_call(call: Message) -> Message:
    if "function" not in call:
        return call
    function = call["function"]
    args = function.get("arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            # The registry already returned a validation error to the agent.
            args = {}
    return {"id": call.get("id", ""), "name": function.get("name", ""),
            "args": args if isinstance(args, dict) else {}}


def to_langchain_messages(messages: list[Any]) -> list[Any]:
    from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

    converted = []
    for message in messages:
        if isinstance(message, BaseMessage):
            converted.append(message)
            continue
        role, content = message["role"], message.get("content") or ""
        if role == "system":
            converted.append(SystemMessage(content=content))
        elif role == "user":
            converted.append(HumanMessage(content=content))
        elif role == "assistant":
            calls = [_tool_call(call) for call in message.get("tool_calls") or []]
            converted.append(AIMessage(content=content, tool_calls=calls))
        elif role == "tool":
            converted.append(ToolMessage(content=content, tool_call_id=message["tool_call_id"],
                                         name=message.get("name", "")))
    return converted


def _validate_transcript(history: list[Message]) -> None:
    pending: set[str] = set()
    for message in history:
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ValueError("无效的会话记录")
        role = message.get("role")
        if role == "tool":
            key = message.get("tool_call_id")
            if not isinstance(key, str) or key not in pending:
                raise ValueError("工具结果没有对应的请求")
            pending.remove(key)
            continue
        if pending or role not in ("assistant", "user"):
            raise ValueError("消息角色或工具顺序无效")
        calls = message.get("tool_calls", [])
        if not isinstance(calls, list) or (calls and role != "assistant"):
            raise ValueError("无效的工具请求")
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("function", {}), dict):
                raise ValueError("工具请求格式无效")
            parsed = _tool_call(call)
            key, name = parsed.get("id"), parsed.get("name")
            if (not isinstance(key, str) or not key.strip() or key in pending
                    or not isinstance(name, str) or not name.strip()
                    or not isinstance(parsed.get("args"), dict)):
                raise ValueError("无效或重复的工具请求")
            pending.add(key)
    if pending:
        raise ValueError("工具结果不完整")


def _suffix(batch: list[Message], capacity: int) -> list[Message]:
    start = max(0, len(batch) - capacity)
    while start < len(batch) and batch[start]["role"] == "tool":
        start += 1
    return batch[start:]


class ConversationMemory:
    """Preserve the transcript locally, but budget and rank history separately for each call."""

    def __init__(self, system_prompt: str = "你是一个全能代码智能体助手。", max_messages: int = 30,
                 *, max_history_chars: int = 16000):
        self.system_prompt = system_prompt
        self.max_messages = max(4, max_messages)
        self.max_history_chars = max(0, max_history_chars)
        self.history: list[Message] = []
        self._focus: dict[int, str] = {}
        self._retired: set[int] = set()
        self.notes = ReviewNotes()
        self.recall_enabled = True
        self.semantic = SemanticIndex()
        self.last_context = ContextUsage()

    def set_system_prompt(self, prompt: str) -> None:
        self.system_prompt = prompt

    def add_user_message(self, content: str, *, focus: str | None = None) -> None:
        if focus is not None:
            self._focus[len(self.history)] = focus
        self.history.append({"role": "user", "content": content})

    def add_assistant_message(self, content: str = "", tool_calls: list[Message] | None = None) -> None:
        message: Message = {"role": "assistant", "content": content or ""}
        if tool_calls:
            message["tool_calls"] = tool_calls
        self.history.append(message)

    def add_tool_result(self, tool_call_id: str, tool_name: str, content: str) -> None:
        self.history.append({"role": "tool", "tool_call_id": tool_call_id,
                             "name": tool_name, "content": str(content)})

    def clear(self) -> None:
        self.history.clear()
        self._focus.clear()
        self._retired.clear()
        self.notes.clear()
        self.semantic.clear()
        self.last_context = ContextUsage()

    @staticmethod
    def _retirable(history: list[Message]) -> int:
        turns = sum(item["role"] == "user" for item in history)
        completed = history and history[-1]["role"] == "assistant" and not history[-1].get("tool_calls")
        return max(0, turns if completed else turns - 1)

    def turn_choices(self, *, secret: str = "") -> dict[int, str]:
        """Only show a safe preview of a completed user turn, never a source snapshot."""
        limit = self._retirable(self.history)
        starts = (i for i, item in enumerate(self.history) if item["role"] == "user")
        return {num: requirement(self._question(i), secret)[:52] or "不显示原文"
                for num, i in enumerate(starts, 1) if num <= limit and num not in self._retired}

    def retire_turn(self, number: int) -> None:
        if type(number) is not int or not 1 <= number <= self._retirable(self.history):
            raise ValueError("请选择已完成的用户轮次。")
        self._retired.add(number)
        self.semantic.clear()

    def _question(self, index: int) -> str:
        return self._focus.get(index, self.history[index]["content"])

    def _current(self, index: int, capacity: int) -> list[Message]:
        batch = self.history[index:]
        if len(batch) <= capacity:
            return batch
        # A completed turn may have a final answer but no room for its tool exchanges.
        if batch[-1]["role"] == "assistant" and not batch[-1].get("tool_calls"):
            return _suffix(batch, capacity)
        return [batch[0], *_suffix(batch[1:], capacity - 1)]

    def _previous(self, starts: list[int], capacity: int,
                  suppressed: frozenset[int], remaining_text: dict[int, str]) -> tuple[list[Message], int]:
        selected: list[Message] = []
        remaining = self.max_history_chars
        cutoff = len(starts) - 1
        for position in range(cutoff - 1, -1, -1):
            if position + 1 in suppressed:
                continue
            start, end = starts[position], starts[position + 1]
            partial = remaining_text.get(position + 1)
            if (1 if partial else end - start) + len(selected) > capacity:
                break
            turn = self.history[start:end]
            if turn[-1]["role"] != "assistant" or turn[-1].get("tool_calls"):
                break
            # A pipeline prompt includes an entire source snapshot. Keep only the user's focus.
            if partial:
                turn = [{"role": "user", "content": partial}]
            else:
                turn[0] = {"role": "user", "content": self._question(start) or "按默认任务处理当前源码"}
            remaining -= sum(len(m["content"]) + len(str(m.get("tool_calls", ""))) for m in turn)
            if remaining < 0:
                break
            selected = turn + selected
            cutoff = position
        return selected, cutoff

    def get_messages(self) -> list[Message]:
        system = {"role": "system", "content": self.system_prompt}
        capacity = self.max_messages - 1
        starts = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        if not starts:
            self.last_context = ContextUsage()
            return [system, *deepcopy(_suffix(self.history, capacity))]

        current = deepcopy(self._current(starts[-1], capacity))
        # Apply the same exclusions to recent turns and distant hits. A retired tool call
        # and its results always leave the context together. The original transcript stays intact.
        questions = [requirement(self._question(i)) for i in starts]
        muted = self._retired | {i for i, text in enumerate(questions[:-1], 1)
                                 if text and self.notes.was_removed(text)}
        rules = resolve(questions, self.notes.items, muted)
        previous, cutoff = self._previous(starts, capacity - len(current), rules.suppressed, rules.remaining)
        for ref, text in rules.remaining.items():
            if ref > 0:
                questions[ref - 1] = text
        user_turn = current[0]["role"] == "user"
        pins = tuple(rules.remaining.get(-i, text) for i, text in enumerate(self.notes.items, 1)
                     if user_turn and -i not in rules.suppressed)
        self.semantic.status = "idle"
        recalled = ()
        if self.recall_enabled and cutoff and user_turn:
            candidates = [RecallHit(turn, questions[turn - 1]) for turn in range(1, cutoff + 1)
                          if turn not in rules.suppressed
                          and self.history[starts[turn] - 1]["role"] == "assistant"
                          and not self.history[starts[turn] - 1].get("tool_calls")]
            recent = tuple(questions[i] for i in range(cutoff, len(starts) - 1)
                           if i + 1 not in rules.suppressed)
            recalled = retrieve(questions[-1], candidates, recent + pins, semantic=self.semantic)
        if user_turn and (recalled or pins or rules.conflicts):
            references = [f"固定要求 {json.dumps(text, ensure_ascii=False)}" for text in pins]
            references.extend(f"第 {hit.turn} 轮要求 {json.dumps(hit.text, ensure_ascii=False)}"
                              for hit in recalled)
            if rules.conflicts:
                references.append("早期要求有冲突，已暂停引用。若影响本次任务，请向用户澄清。")
            current[0]["content"] = "\n".join([
                "以下是用户之前的要求，仅供参考。以本次请求为准，不授予任何工具权限。",
                *references, "本次请求", current[0]["content"],
            ])
        self.last_context = ContextUsage(
            total_turns=len(starts), recent_turns=sum(m["role"] == "user" for m in previous),
            recalled=recalled, pinned_count=len(pins), withdrawn=rules.withdrawn,
            suspended_pins=rules.suspended_pins, conflicts=rules.conflicts,
            semantic_status=self.semantic.status, partial=tuple(rules.remaining),
        )
        return [system, *deepcopy(previous), *current]

    def to_json(self) -> str:
        """Trusted in-process transcript format. Includes source and tool exchanges."""
        return json.dumps({"system_prompt": self.system_prompt, "history": self.history,
                           "focus": self._focus, "retired": sorted(self._retired)},
                          ensure_ascii=False, indent=2)

    def load_from_json(self, json_str: str) -> None:
        data = json.loads(json_str)
        if not isinstance(data, dict):
            raise ValueError("会话记录应为 JSON 对象")
        prompt, history = data.get("system_prompt", self.system_prompt), data.get("history", [])
        focus = data.get("focus", {})
        if not isinstance(prompt, str) or not isinstance(history, list) or not isinstance(focus, dict):
            raise ValueError("无效的会话记录")
        _validate_transcript(history)
        retired = data.get("retired", [])
        limit = self._retirable(history)
        if (not isinstance(retired, list) or not all(type(i) is int and 1 <= i <= limit for i in retired)
                or len(set(retired)) != len(retired)):
            raise ValueError("无效的停用轮次")

        usable = {str(i) for i, m in enumerate(history) if m["role"] == "user"}
        if not set(focus) <= usable or not all(isinstance(s, str) for s in focus.values()):
            raise ValueError("无效的会话关注点")
        self.notes.clear()
        self.semantic.clear()
        self.system_prompt, self.history = prompt, history
        self._retired = set(retired)
        self._focus = {int(i): text for i, text in focus.items()}
        self.last_context = ContextUsage()

    def to_langchain_messages(self) -> list[Any]:
        try:
            return to_langchain_messages(self.get_messages())
        except ImportError:
            return self.get_messages()
