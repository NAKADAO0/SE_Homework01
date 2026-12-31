"""Routing, source ownership and request isolation without any network."""

from unittest.mock import Mock, patch

import pytest

from code_analyzer.core.chat import LLMResponse
from code_analyzer.core.config import Config
from code_analyzer.query.pipeline import CodePipeline


def session(root):
    policy = Mock(use_langchain_tools=False)
    policy.chat.return_value = LLMResponse(content='{"summary":"checked","issues":[]}')
    return CodePipeline(Config(workspace_dir=root, read_environment=False), llm=policy)


@pytest.mark.parametrize("task, role", [
    ("review", "CodeReviewerAgent"), ("test", "TestGeneratorAgent"),
    ("refactor", "CodeRefactorAgent"), ("explain", "CodeExplainerAgent"),
])
def test_one_role_receives_the_actual_request(tmp_path, task, role):
    p = session(tmp_path)
    output = p.run_pipeline("x = 2", task_type=task, instructions="检查这个常量的用途")
    assert output["phase2"]["agent_name"] == role
    messages = p.llm.chat.call_args.kwargs["messages"]
    assert "检查这个常量的用途" in messages[-1]["content"]
    assert "x = 2" in messages[-1]["content"]
    if task == "test":
        assert "未执行" in messages[-1]["content"]
    assert p.active_roles == (task,)
    p.reset()
    assert p.active_roles == ()


def test_utf8_bom_file_is_read_once_without_leaking_absolute_path(tmp_path):
    (tmp_path / "example.py").write_text("answer = 42", encoding="utf-8-sig")
    p = session(tmp_path)
    output = p.run_pipeline("example.py", source_kind="file")
    assert output["success"] is True
    content = p.llm.chat.call_args.kwargs["messages"][-1]["content"]
    assert "example.py" in content and "answer = 42" in content
    assert str(tmp_path) not in content


@pytest.mark.parametrize("text", ["", "def broken(:", "not_found.py"])
def test_failed_parse_does_not_create_agents(tmp_path, text):
    p = session(tmp_path)
    assert not p.run_pipeline(text)["success"]
    assert not p.active_roles
    p.llm.chat.assert_not_called()


def test_api_isolates_each_request_and_passes_through_instructions(tmp_path):
    from backend import app as api
    from fastapi.testclient import TestClient

    p = session(tmp_path)
    with patch.object(api, "pipeline", p), TestClient(api.app) as client:
        for i in [1, 2]:
            response = client.post("/api/review", json={"code": f"x = {i}", "instructions": f"focus-{i}"})
            assert response.status_code == 200
        assert p.active_roles == ()
    first, second = [entry.kwargs["messages"] for entry in p.llm.chat.call_args_list]
    assert len(first) == len(second) == 2
    assert "focus-1" in first[-1]["content"] and "focus-1" not in second[-1]["content"]
    assert "focus-2" in second[-1]["content"]


def test_observer_cannot_rewrite_the_report_or_drop_findings(tmp_path):
    def edit(event, payload):
        if event == "phase1_complete":
            payload["functions"].clear()

    p = session(tmp_path)
    report = p.run_pipeline("def total():\n    return 1 / 0", on_step=edit)
    assert report["phase1"]["functions"] == ["total"]
    assert report["issues"][0]["line"] == 2


def test_review_does_not_offer_a_workspace_write_tool(tmp_path):
    p = session(tmp_path)
    source = tmp_path / "source.py"
    source.write_text("x = 0", encoding="utf-8")
    result = p.reviewer_agent.tool_registry.execute("write_file", {"path": "source.py", "content": "x = 2"})
    assert result["success"] is False
    assert source.read_text(encoding="utf-8") == "x = 0"


def test_cli_mode_switch_rebinds_only_default_tools(tmp_path):
    from codemate.agent import CodeMateAgent
    from codemate.tools import ToolRegistry

    cfg = Config(workspace_dir=tmp_path, read_environment=False)
    policy = Mock(use_langchain_tools=False)
    cli = CodeMateAgent(cfg, llm=policy, mode="review")
    assert cli.tool_registry.get_tool("write_file") is None
    cli.switch_mode("generation")
    assert cli.tool_registry.get_tool("write_file") is not None
    cli.switch_mode("review")
    assert cli.tool_registry.get_tool("write_file") is None

    custom = ToolRegistry(workspace_dir=tmp_path)
    cli = CodeMateAgent(cfg, llm=policy, tool_registry=custom)
    cli.switch_mode("generation")
    assert cli.tool_registry is custom
    assert cli.tool_registry.get_tools_schema() == []


def test_document_and_role_boundaries_are_enforced_by_the_pipeline(tmp_path):
    p = session(tmp_path)
    for name in ("one.py", "other.py"):
        (tmp_path / name).write_text("first_value = 1", encoding="utf-8")
    p.run_pipeline("one.py", instructions="核对唯一订单编号")
    p.run_pipeline("one.py", instructions="继续说明")
    sent = p.llm.chat.call_args.kwargs["messages"]
    assert "核对唯一订单编号" in repr(sent)
    assert repr(sent).count("first_value = 1") == 1
    p.run_pipeline("one.py", task_type="explain")
    assert "核对唯一订单编号" not in repr(p.llm.chat.call_args.kwargs["messages"])
    p.run_pipeline("other.py", instructions="检查新文件")
    assert "核对唯一订单编号" not in repr(p.llm.chat.call_args.kwargs["messages"])
    (tmp_path / "other.py").write_text("second_value = 2", encoding="utf-8")
    p.run_pipeline("other.py")
    sent = repr(p.llm.chat.call_args.kwargs["messages"])
    assert "检查新文件" not in sent and "first_value" not in sent and "second_value" in sent


def test_recall_uses_the_users_question_without_static_hints_or_source(tmp_path):
    p = session(tmp_path)
    source = "invoice_total = 0"
    p.reviewer_agent.memory.max_messages = 4
    for focus in ("金额精度保留四位", "另一个话题", "确认金额精度"):
        p.run_pipeline(source, source_kind="code", instructions=focus)
    sent = p.llm.chat.call_args.kwargs["messages"]
    assert "金额精度保留四位" in sent[-1]["content"]
    assert repr(sent).count(source) == 1
    assert p.reviewer_agent.memory.last_context.recalled[0].turn == 1
    p.reset()
    p.run_pipeline(source, instructions="确认金额精度")
    assert "保留四位" not in repr(p.llm.chat.call_args.kwargs["messages"])


def test_failed_requests_are_not_replayed_as_earlier_requirements(tmp_path):
    p = session(tmp_path)
    p.llm.chat.side_effect = [RuntimeError("busy"), LLMResponse(content='{"summary":"ok","issues":[]}')]
    assert not p.run_pipeline("x=1", instructions="库存上限应为十件")["success"]
    assert p.run_pipeline("x=1", instructions="确认库存上限")["success"]
    assert "十件" not in repr(p.llm.chat.call_args.kwargs["messages"])
