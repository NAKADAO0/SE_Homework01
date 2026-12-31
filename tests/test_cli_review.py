import hashlib
import json
import sys
from io import StringIO
from pathlib import Path

import cli
import demo_run
from codemate.llm import LLMClient, LLMResponse


def test_batch_review_runs_real_read_tool_and_records_source(tmp_path, monkeypatch, capsys):
    source = tmp_path / "sample.py"
    source.write_bytes(b"print(123)\n")
    task = tmp_path / "task.txt"
    task.write_text("Read the attached submission.", encoding="utf-8")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "local-test-value")

    def chat(self, messages, tools):
        if messages[-1]["role"] == "user":
            assert task.read_text(encoding="utf-8") in messages[-1]["content"]
            return LLMResponse(tool_calls=[{
                "id": "read1", "type": "function",
                "function": {"name": "read_file", "arguments": '{"path":"sample.py"}'},
            }])
        assert "1: print(123)" in messages[-1]["content"]
        return LLMResponse(content="Review complete.")

    monkeypatch.setattr(LLMClient, "chat", chat)
    status = cli.main(["review", str(source), "--task-file", str(task), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert status == 0 and result["status"] == "success"
    assert result["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert result["task_sha256"] == hashlib.sha256(task.read_bytes()).hexdigest()
    assert result["report"] == "Review complete."
    assert [e["event"] for e in result["events"]] == ["call_tool", "tool_result", "finish"]


def test_batch_review_missing_key_exits_without_interaction(tmp_path, monkeypatch, capsys):
    source = tmp_path / "x.py"
    source.write_text("pass", encoding="utf-8")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert cli.main(["review", str(source), "--json"]) != 0
    assert json.loads(capsys.readouterr().out)["status"] == "config_error"


def test_version_is_shared_across_cli_and_api(capsys):
    import pytest
    import codemate
    import code_analyzer
    from backend.app import app

    with pytest.raises(SystemExit) as result:
        cli.main(["--version"])
    assert result.value.code == 0
    assert code_analyzer.__version__ == codemate.__version__ == app.version
    assert capsys.readouterr().out.strip() == f"CodeMate {app.version}"


def test_interactive_shows_actual_agent_and_can_change_mode(monkeypatch, capsys):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "local-test-value")
    monkeypatch.setenv("DEEPSEEK_MODEL", "test-model")
    monkeypatch.setenv("AGENT_ALLOW_EXECUTION", "0")
    commands = iter(["/mode testing", "/tools", "/exit"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(commands, "/exit"))
    cli.interactive()
    output = capsys.readouterr().out
    assert "CodeMateAgent" in output and "review" in output
    assert "test-model" in output and "已关闭" in output
    assert "testing" in output and "read_file" in output
    assert "local-test-value" not in output


def test_skipping_key_allows_commands_without_model_calls(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    calls = []

    def chat(*args, **kwargs):
        calls.append(True)
        return LLMResponse(content="unexpected call")

    monkeypatch.setattr(LLMClient, "chat", chat)
    assert demo_run.main() == 2
    demo = capsys.readouterr().out
    assert "DEEPSEEK_API_KEY" in demo and "--offline" in demo
    commands = iter(["", "审查示例", "/tools", "/exit"])
    monkeypatch.setattr(cli.Prompt, "ask", lambda *args, **kwargs: next(commands, "/exit"))
    cli.interactive()
    output = capsys.readouterr().out
    assert "read_file" in output and "--offline" in output
    assert not calls


def test_redirected_commands_do_not_trigger_a_password_prompt(monkeypatch, capsys):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    stream = StringIO("/tools\n/exit\n")
    monkeypatch.setattr(sys, "stdin", stream)

    def ask(*args, **kwargs):
        assert not kwargs.get("password")
        return next(stream, "/exit")

    monkeypatch.setattr(cli.Prompt, "ask", ask)
    cli.interactive()
    assert "read_file" in capsys.readouterr().out


def test_demo_uses_real_read_and_lint_tools(monkeypatch, capsys):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "local-test-value")
    monkeypatch.setenv("WORKSPACE_DIR", str(Path(__file__).resolve().parents[1]))
    results = []

    def chat(self, messages, tools):
        if messages[-1]["role"] == "tool":
            results.extend(msg["content"] for msg in messages if msg["role"] == "tool")
            return LLMResponse(content="Review complete.")
        return LLMResponse(tool_calls=[
            {"id": name, "type": "function", "function": {
                "name": name, "arguments": json.dumps({param: "samples/demo_shopping_cart.py"}),
            }}
            for name, param in (("read_file", "path"), ("lint_code", "file_path"))
        ])

    monkeypatch.setattr(LLMClient, "chat", chat)
    assert demo_run.main() == 0
    source, analysis = results
    assert "class ShoppingCart:" in source
    assert "语法检查通过" in analysis and "ShoppingCart" in analysis
    output = capsys.readouterr().out
    assert "read_file" in output and "lint_code" in output and "Review complete." in output


def test_failed_demo_returns_nonzero_without_exposing_key(monkeypatch, capsys):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "local-test-value")

    def fail(*args, **kwargs):
        raise RuntimeError("local-test-value")

    monkeypatch.setattr(LLMClient, "chat", fail)
    assert demo_run.main() == 1
    output = capsys.readouterr().out
    assert "演示失败" in output and "local-test-value" not in output
