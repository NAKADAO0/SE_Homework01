"""Conversation history and the LangChain adapter used by both agent front ends."""

import json
from typing import Any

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


class ConversationMemory:
    """Keep the original transcript for export and window only the model input."""

    def __init__(self, system_prompt: str = "你是一个全能代码智能体助手。", max_messages: int = 30):
        self.system_prompt = system_prompt
        self.max_messages = max(4, max_messages)
        self.history: list[Message] = []

    def set_system_prompt(self, prompt: str) -> None:
        self.system_prompt = prompt

    def add_user_message(self, content: str) -> None:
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

    def get_messages(self) -> list[Message]:
        start = max(0, len(self.history) - self.max_messages + 1)
        # A tool result is useful only with the assistant message that requested it.
        while start < len(self.history) and self.history[start]["role"] == "tool":
            start += 1
        return [{"role": "system", "content": self.system_prompt}, *self.history[start:]]

    def to_json(self) -> str:
        return json.dumps({"system_prompt": self.system_prompt, "history": self.history},
                          ensure_ascii=False, indent=2)

    def load_from_json(self, json_str: str) -> None:
        data = json.loads(json_str)
        if not isinstance(data, dict):
            raise ValueError("会话记录应为 JSON 对象")
        prompt, history = data.get("system_prompt", self.system_prompt), data.get("history", [])
        if not isinstance(prompt, str) or not isinstance(history, list) or not all(
            isinstance(m, dict) and m.get("role") in ("user", "assistant", "tool")
            and isinstance(m.get("content"), str)
            and (m["role"] != "tool" or isinstance(m.get("tool_call_id"), str))
            for m in history
        ):
            raise ValueError("无效的会话记录")
        self.system_prompt, self.history = prompt, history

    def to_langchain_messages(self) -> list[Any]:
        try:
            return to_langchain_messages(self.get_messages())
        except ImportError:
            return self.get_messages()
