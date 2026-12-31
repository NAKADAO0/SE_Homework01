"""Interactive mode selection on the same runtime as the analyzer."""

from code_analyzer.core.chat import ChatPolicy
from code_analyzer.core.runtime import AgentRuntime
from .config import Config
from .memory import ConversationMemory
from .prompts import get_system_prompt_for_mode
from .tools import ToolRegistry, get_default_tool_registry


class CodeMateAgent(AgentRuntime):
    def __init__(
        self,
        config: Config | None = None,
        llm: ChatPolicy | None = None,
        memory: ConversationMemory | None = None,
        tool_registry: ToolRegistry | None = None,
        mode: str = "general",
    ):
        self.current_mode = mode
        settings = config or Config.from_env()
        self._owns_registry = tool_registry is None
        registry = tool_registry or self._tools(settings, mode)
        session = memory or ConversationMemory(system_prompt=get_system_prompt_for_mode(mode))
        super().__init__(name="CodeMateAgent", config=settings, memory=session,
                         registry=registry, policy=llm)

    @staticmethod
    def _tools(config: Config, mode: str) -> ToolRegistry:
        return get_default_tool_registry(
            workspace_dir=config.workspace_dir, allow_execution=config.allow_execution,
            allow_writes=mode.lower() in {"general", "generation"},
        )

    def switch_mode(self, mode: str) -> None:
        if self._owns_registry:
            self._bind_tools(self._tools(self.config, mode))
        self.memory.set_system_prompt(get_system_prompt_for_mode(mode))
        self.current_mode = mode

    def start_context(self) -> dict[str, str]:
        return {"mode": self.current_mode}
