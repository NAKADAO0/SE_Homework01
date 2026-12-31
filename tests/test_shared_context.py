"""Check that the CLI and the analyzer use exactly the same context."""
import os

import pytest

from code_analyzer.core import config
from code_analyzer.core.memory import ConversationMemory
from codemate.config import Config as CliConfig
from codemate.memory import ConversationMemory as CliMemory


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.startswith(("OPENAI_", "DEEPSEEK_", "AGENT_")) or name == "WORKSPACE_DIR":
            monkeypatch.delenv(name)
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    return tmp_path


def test_cli_and_analyzer_share_one_implementation():
    assert CliConfig is config.Config
    assert CliMemory is ConversationMemory


def test_settings_are_local_to_each_session(isolated_env, monkeypatch):
    file = isolated_env / ".env"
    file.write_text("DEEPSEEK_API_KEY=from-file\nAGENT_TIMEOUT=24\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_TIMEOUT", "9")
    first = CliConfig.from_env()
    assert first.api_key == "from-file" and first.timeout == 9
    assert "DEEPSEEK_API_KEY" not in os.environ
    file.write_text("DEEPSEEK_API_KEY=replaced\n", encoding="utf-8")
    assert config.Config(timeout=5).timeout == 5
    assert config.Config().api_key == "replaced"
    assert first.api_key == "from-file"


def test_openai_key_cannot_pick_up_deepseek_endpoint(isolated_env, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "example")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gateway.example.test/v1")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://unused.example.test")
    monkeypatch.setenv("DEEPSEEK_MODEL", "unused")
    cfg = CliConfig()
    assert cfg.base_url == "https://gateway.example.test/v1"
    assert cfg.model_name == "gpt-4o-mini"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "preferred")
    cfg = config.Config()
    assert cfg.api_key == "preferred"
    assert cfg.base_url == "https://unused.example.test"
    assert cfg.model_name == "unused"


def test_offline_never_reads_environment_or_dotenv(isolated_env, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "environment")
    (isolated_env / ".env").write_text("AGENT_ALLOW_EXECUTION=1\n", encoding="utf-8")
    cfg = CliConfig(read_environment=False)
    assert not cfg.allow_execution
    assert not cfg.has_valid_api_key()


@pytest.mark.parametrize("name,value", [
    ("AGENT_TIMEOUT", "0"), ("AGENT_MAX_ITERATIONS", "-3"),
    ("AGENT_TEMPERATURE", "nan"), ("AGENT_TEMPERATURE", "infinity"),
    ("AGENT_MAX_ITERATIONS", "bad"),
])
def test_unusable_limits_fail_with_setting_name(isolated_env, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        CliConfig()


def test_memory_can_move_between_entry_points_and_preserves_call_ids():
    cli = CliMemory("审查")
    cli.add_user_message("检查文件")
    cli.add_assistant_message(tool_calls=[
        {"id": "a", "function": {"name": "read_file", "arguments": '{"path":"x.py"}'}}
    ])
    cli.add_tool_result("a", "read_file", "pass")
    session = ConversationMemory()
    session.load_from_json(cli.to_json())
    assert session.get_messages() == cli.get_messages()
    assert session.to_langchain_messages()[-1].tool_call_id == "a"


def test_truncated_history_has_no_unpaired_observations():
    session = ConversationMemory(max_messages=4)
    session.add_user_message("check")
    session.add_assistant_message(tool_calls=[
        {"id": i, "function": {"name": "read_file", "arguments": "{}"}} for i in ("a", "b")
    ])
    for key in ("a", "b"):
        session.add_tool_result(key, "read_file", "pass")
    session.add_assistant_message("done")
    assert [m["role"] for m in session.get_messages()] == ["system", "assistant"]


@pytest.mark.parametrize("data", ["[]", '{"history":[{}]}', '{"history":[{"role":"tool","content":"ok"}]}'])
def test_bad_import_keeps_previous_conversation(data):
    session = ConversationMemory("original")
    session.add_user_message("question")
    before = session.to_json()
    with pytest.raises(ValueError):
        session.load_from_json(data)
    assert session.to_json() == before
