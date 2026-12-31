"""Offline commands must not send their arguments to a language model."""

from pathlib import Path
from unittest.mock import Mock

import pytest

import cli
from code_analyzer.core.chat import LLMResponse
from code_analyzer.core.config import Config
from codemate.agent import CodeMateAgent
from codemate.note_store import NoteStore
from codemate.tools.policy import resolve_workspace_path


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    return NoteStore(tmp_path / "workspace")


def test_two_cli_sessions_can_explicitly_exchange_only_notes(store, tmp_path, monkeypatch, capsys):
    config = Config(workspace_dir=tmp_path / "workspace", api_key="fixture-key", read_environment=False)
    policy = Mock(use_langchain_tools=False)
    policy.chat.return_value = LLMResponse(content="private reply")
    monkeypatch.setattr(Config, "from_env", staticmethod(lambda: config))
    agents = []

    def make_agent(config, mode):
        agent = CodeMateAgent(config=config, mode=mode, llm=policy)
        agents.append(agent)
        return agent

    monkeypatch.setattr("codemate.agent.CodeMateAgent", make_agent)

    def simulate(commands):
        iterator = iter(commands)
        monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: next(iterator, "/exit"))
        cli.interactive()
        return capsys.readouterr().out

    simulate(["/remember 订单编号必须唯一", "private question", "/save 订单", "/clear"])
    assert agents[0].memory.notes.items == ()
    assert policy.chat.call_count == 1
    assert "订单编号必须唯一" in repr(policy.chat.call_args.kwargs["messages"])
    files = list(Path.home().rglob("*.json"))
    assert len(files) == 1 and not (tmp_path / "workspace").exists()
    assert "private" not in files[0].read_text("utf-8")
    output = simulate(["/memory", "/load 订单", "/mode testing", "/memory", "/recall off",
                       "/forget 1", "/delete 订单", "/remember fixture-key", "/forget xyz", "/save ../a"])
    assert "订单编号必须唯一" in output and "fixture-key" not in output
    assert agents[1].memory.notes.items == () and not agents[1].memory.recall_enabled
    assert not files[0].exists() and policy.chat.call_count == 1


def test_save_does_not_overwrite_or_load_across_workspaces(store, tmp_path):
    from code_analyzer.core.notes import ReviewNotes

    notes = ReviewNotes()
    notes.add("保留既有 API 名称")
    store.save("rules", notes)
    notes.add("字段使用蛇形命名")
    with pytest.raises(ValueError):
        store.save("rules", notes)
    assert store.load("rules").items == ("保留既有 API 名称",)
    with pytest.raises(ValueError):
        NoteStore(tmp_path / "elsewhere").load("rules")
    path = next(Path.home().rglob("*.json"))
    with pytest.raises(PermissionError):
        resolve_workspace_path(path, Path.home())
    path.write_text('{"history":[]}', encoding="utf-8")
    with pytest.raises(ValueError):
        store.load("rules")


@pytest.mark.parametrize("name", ["", "../other", "a:b", r"..\other", "a b", "a" * 33])
def test_bad_names_never_even_create_the_directory(store, name):
    from code_analyzer.core.notes import ReviewNotes

    notes = ReviewNotes()
    notes.add("使用类型提示")
    with pytest.raises(ValueError):
        store.save(name, notes)
    assert not list(Path.home().iterdir())


def test_cli_explains_conflicts_and_local_resolution_without_a_model(capsys):
    policy = Mock(use_langchain_tools=False)
    agent = CodeMateAgent(config=Config(api_key="fixture-key", read_environment=False), llm=policy)
    memory = agent.memory
    for line in ("/remember 导出格式必须为 CSV", "/replace 1 导出格式必须为 JSON",
                 "/replace 1 fixture-key", "/replace 8 内容", "/retire xyz", "/retire 9"):
        assert cli.memory_command(agent, line)
    assert memory.notes.items == ("导出格式必须为 JSON",)
    for rule in ("连接超时为 5 秒", "连接超时为 2 秒"):
        memory.add_user_message(rule)
        memory.add_assistant_message("已记录")
    memory.add_user_message("检查连接的超时设置")
    memory.get_messages()
    memory.add_assistant_message("请明确要求")
    assert cli.memory_command(agent, "/memory")
    output = capsys.readouterr().out
    assert "冲突" in output and "第 1 轮" in output and "第 2 轮" in output
    assert "fixture-key" not in output
    assert cli.memory_command(agent, "/retire 1")
    memory.add_user_message("再次检查")
    sent = repr(memory.get_messages())
    assert "2 秒" in sent and "5 秒" not in sent
    assert cli.memory_command(agent, "/memory")
    assert "已停用" in capsys.readouterr().out
    policy.chat.assert_not_called()
