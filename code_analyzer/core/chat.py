"""Messages shared by the model adapter and deterministic review policies."""

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raw_message: Any = None

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)


class ChatPolicy(Protocol):
    def chat(self, messages: list[dict[str, Any]], tools: list[Any] | None = None) -> LLMResponse:
        ...


@runtime_checkable
class JsonChatPolicy(ChatPolicy, Protocol):
    """Optional transport capability for agents that consume a JSON report."""

    def chat_json(self, messages: list[dict[str, Any]], tools: list[Any] | None = None) -> LLMResponse:
        ...


def live_client(config) -> ChatPolicy:
    # Import the optional SDK only when a caller actually requests a model.
    from .llm_client import LLMClient

    return LLMClient(config)
