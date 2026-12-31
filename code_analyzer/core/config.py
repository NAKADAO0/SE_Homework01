"""
核心配置模块：管理全局模型参数、API 凭证与工作区环境。
"""

import os
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Config:
    """系统全局配置类"""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        max_iterations: int = 10,
        temperature: float = 0.2,
        timeout: int = 60,
        workspace_dir: Optional[str] = None,
        allow_execution: Optional[bool] = None,
        *,
        read_environment: bool = True,
    ):
        if read_environment:
            from dotenv import load_dotenv
            load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
        env = os.environ if read_environment else {}
        self.api_key = (
            api_key
            or env.get("DEEPSEEK_API_KEY")
            or env.get("OPENAI_API_KEY")
            or ""
        )
        self.base_url = (
            base_url
            or env.get("DEEPSEEK_BASE_URL")
            or (
                "https://api.openai.com/v1"
                if env.get("OPENAI_API_KEY") and not env.get("DEEPSEEK_API_KEY")
                else "https://api.deepseek.com/v1"
            )
        )
        self.model_name = (
            model_name
            or env.get("DEEPSEEK_MODEL")
            or env.get("OPENAI_MODEL")
            or "deepseek-flash"
        )
        self.max_iterations = int(env.get("AGENT_MAX_ITERATIONS", max_iterations))
        self.temperature = float(env.get("AGENT_TEMPERATURE", temperature))
        self.timeout = int(env.get("AGENT_TIMEOUT", timeout))

        raw_workspace = workspace_dir or env.get("WORKSPACE_DIR", str(PROJECT_ROOT))
        self.workspace_dir = Path(raw_workspace).resolve()
        self.allow_execution = (env.get("AGENT_ALLOW_EXECUTION", "0") == "1"
                                if allow_execution is None else allow_execution)

    def has_valid_api_key(self) -> bool:
        return bool(self.api_key and self.api_key.strip() and not self.api_key.startswith("your_"))

    @classmethod
    def from_env(cls) -> "Config":
        return cls()
