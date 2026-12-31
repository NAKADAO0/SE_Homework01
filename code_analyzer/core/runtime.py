"""One bounded policy / tool / observation loop for every agent."""

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from .chat import ChatPolicy, JsonChatPolicy, live_client
from .config import Config
from .memory import ConversationMemory
from codemate.tools.registry import ToolRegistry

StepCallback = Callable[[str, dict[str, Any]], None]


def _validate_batch(calls: list[dict], capacity: int) -> None:
    # Validate the entire envelope before the first tool can have a side effect.
    if not isinstance(calls, list) or len(calls) > capacity:
        raise ValueError("工具调用列表无效或超出会话窗口")
    seen = set()
    for call in calls:
        if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
            raise ValueError("缺少工具调用定义")
        identifier, function = call.get("id"), call["function"]
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen:
            raise ValueError("工具调用 ID 缺失或重复")
        if not isinstance(function.get("name"), str) or not function["name"].strip():
            raise ValueError("工具名称不能为空")
        if not isinstance(function.get("arguments"), (dict, str)):
            raise ValueError("工具参数必须是对象或 JSON 字符串")
        seen.add(identifier)


class AgentRuntime:
    """A session owns its history, policy and permission-scoped registry."""

    json_output = False

    def __init__(
        self, *, name: str, config: Config, memory: ConversationMemory,
        registry: ToolRegistry, policy: ChatPolicy | None,
    ):
        self.name = name
        self.config = config
        self.memory = memory
        self.llm = policy if policy is not None else live_client(config)
        self._bind_tools(registry)
        self.last_run_status = "idle"

    def _bind_tools(self, registry: ToolRegistry) -> None:
        self.tool_registry = registry
        self.langchain_tools = (registry.to_langchain_tools()
                                if getattr(self.llm, "use_langchain_tools", False) else [])

    def reset(self) -> None:
        self.memory.clear()
        self.last_run_status = "idle"

    def start_context(self) -> dict[str, str]:
        return {}

    def _redact(self, value: str) -> str:
        key = self.config.api_key
        return value.replace(key, "[REDACTED]") if key else value

    def _observe(self, call: dict, iteration: int, emit: StepCallback) -> None:
        identifier, function = call["id"], call["function"]
        name, arguments = function["name"], function["arguments"]
        emit("call_tool", {"iteration": iteration, "tool": name,
                           "arguments": arguments, "call_id": identifier})
        try:
            result = self.tool_registry.execute(name, arguments)
            success = result.get("success") is True
            output = str(result.get("output", ""))
        except Exception as error:
            success, output = False, f"工具执行失败，{error}"
        output = self._redact(output)
        self.memory.add_tool_result(identifier, name, output)
        emit("tool_result", {"tool": name, "success": success,
                             "output": output, "call_id": identifier})

    def run(self, user_prompt: str, on_step: StepCallback | None = None,
            *, focus: str | None = None) -> str:
        def emit(event: str, data: dict[str, Any]) -> None:
            if on_step is None:
                return
            try:
                # A view must be unable to mutate the arguments about to be executed.
                on_step(event, {"agent_name": self.name, **deepcopy(data)})
            except Exception:
                # A closed view should not interrupt an in-flight batch.
                return

        self.last_run_status = "running"
        user_prompt = self._redact(user_prompt)
        self.memory.add_user_message(user_prompt, focus=self._redact(focus) if focus is not None else None)
        emit("start", {"prompt": user_prompt, **self.start_context()})
        tools = self.langchain_tools or self.tool_registry.get_tools_schema()
        chat = self.llm.chat
        if self.json_output and isinstance(self.llm, JsonChatPolicy):
            chat = self.llm.chat_json
        limit = self.config.max_iterations
        for iteration in range(1, limit + 1):
            messages = self.memory.get_messages()
            if not self.config.allow_execution:
                messages[0]["content"] += "\n当前禁止执行代码或 pytest，不得声称测试已运行或通过。"
            try:
                response = chat(messages=messages, tools=tools or None)
                calls, content = response.tool_calls, response.content or ""
                # Preserve the system policy, current question and calling assistant together.
                _validate_batch(calls, self.memory.max_messages - 3)
                if not isinstance(content, str):
                    raise ValueError("审查响应的正文必须是字符串")
            except Exception as error:
                message = self._redact(f"[{self.name}] 审查策略调用失败，{error}")
                self.last_run_status = "model_error"
                emit("error", {"error": message})
                return f"【系统错误】{message}"

            if not calls:
                answer = self._redact(content) or "（分析完毕，无补充说明）"
                self.memory.add_assistant_message(answer)
                self.last_run_status = "success"
                emit("finish", {"content": answer, "iterations": iteration, "empty": not content.strip()})
                return answer

            self.memory.add_assistant_message(self._redact(content), calls)
            for call in calls:
                self._observe(call, iteration, emit)

        stop = f"[{self.name}] 已达到轮次上限 ({limit})，停止调用工具。"
        self.memory.add_assistant_message(stop)
        self.last_run_status = "max_iterations"
        emit("max_iterations", {"max_iterations": limit})
        return stop
