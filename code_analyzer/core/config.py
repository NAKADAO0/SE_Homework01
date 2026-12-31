"""Session-local settings shared by every entry point."""

import math
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _environment() -> dict[str, str]:
    from dotenv import dotenv_values

    values = dotenv_values(PROJECT_ROOT / ".env", encoding="utf-8-sig")
    # Keep secrets out of the parent process and future sessions.
    return {k: v for k, v in values.items() if v is not None} | dict(os.environ)


def _positive_integer(name: str, value: str | int) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{name} 必须是正整数")
    try:
        number = int(value)
    except ValueError:
        raise ValueError(f"{name} 必须是正整数") from None
    if number <= 0:
        raise ValueError(f"{name} 必须是正整数")
    return number


class Config:
    """Resolve explicit options, environment, project .env and defaults in that order."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model_name: str | None = None,
        max_iterations: int | None = None,
        temperature: float | None = None,
        timeout: int | None = None,
        workspace_dir: str | Path | None = None,
        allow_execution: bool | None = None,
        *,
        read_environment: bool = True,
    ):
        env = _environment() if read_environment else {}
        use_openai = (not api_key and not env.get("DEEPSEEK_API_KEY", "").strip()
                      and bool(env.get("OPENAI_API_KEY", "").strip()))
        if use_openai:
            provider, endpoint, model = "OPENAI", "https://api.openai.com/v1", "gpt-4o-mini"
        else:
            provider, endpoint, model = "DEEPSEEK", "https://api.deepseek.com/v1", "deepseek-flash"
        self.api_key = (api_key if api_key is not None else env.get(f"{provider}_API_KEY", "")).strip()
        self.base_url = base_url or env.get(f"{provider}_BASE_URL") or endpoint
        self.model_name = model_name or env.get(f"{provider}_MODEL") or model

        self.max_iterations = _positive_integer(
            "AGENT_MAX_ITERATIONS",
            max_iterations if max_iterations is not None else env.get("AGENT_MAX_ITERATIONS", 10),
        )
        self.timeout = _positive_integer(
            "AGENT_TIMEOUT", timeout if timeout is not None else env.get("AGENT_TIMEOUT", 60)
        )
        try:
            self.temperature = float(temperature if temperature is not None else env.get("AGENT_TEMPERATURE", 0.2))
        except (ValueError, TypeError):
            raise ValueError("AGENT_TEMPERATURE 必须是数字") from None
        if not math.isfinite(self.temperature) or not 0 <= self.temperature <= 2:
            raise ValueError("AGENT_TEMPERATURE 应在 0 到 2 之间")
        self.workspace_dir = Path(workspace_dir or env.get("WORKSPACE_DIR") or PROJECT_ROOT).resolve()
        self.allow_execution = (env.get("AGENT_ALLOW_EXECUTION") == "1"
                                if allow_execution is None else allow_execution)

    def has_valid_api_key(self) -> bool:
        return bool(self.api_key.strip() and not self.api_key.startswith("your_"))

    @classmethod
    def from_env(cls) -> "Config":
        return cls()
