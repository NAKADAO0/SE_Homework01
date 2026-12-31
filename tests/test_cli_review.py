import hashlib
import json

import cli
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
