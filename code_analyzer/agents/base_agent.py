"""Role-specific prompts on the shared agent runtime."""

from ..core.chat import ChatPolicy
from ..core.config import Config
from ..core.memory import ConversationMemory
from ..core.runtime import AgentRuntime
from ..tools import ToolRegistry, get_analyzer_tool_registry


class BaseCodeAgent(AgentRuntime):
    def __init__(
        self, name: str, role_description: str, system_prompt: str,
        config: Config | None = None,
        llm: ChatPolicy | None = None,
        tool_registry: ToolRegistry | None = None,
    ):
        self.role_description = role_description
        settings = config or Config.from_env()
        registry = tool_registry or get_analyzer_tool_registry(
            workspace_dir=settings.workspace_dir, allow_execution=settings.allow_execution
        )
        super().__init__(name=name, config=settings, policy=llm, registry=registry,
                         memory=ConversationMemory(system_prompt=system_prompt))

    def start_context(self) -> dict[str, str]:
        return {"role": self.role_description}
