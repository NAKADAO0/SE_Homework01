"""Review failures, misleading reports and unsafe edits reproduced in the audit."""
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from code_analyzer.core.config import Config
from code_analyzer.core.llm_client import LLMResponse
from code_analyzer.query.pipeline import CodePipeline
from code_analyzer.query.rule_engine import RuleEngine


@pytest.fixture
def pipeline(tmp_path):
    p = CodePipeline(Config(api_key="test-key", workspace_dir=str(tmp_path)))
    p.llm.chat = MagicMock(return_value=LLMResponse(content="审查完成"))
    return p


def test_model_failure_propagates_to_pipeline(pipeline):
    pipeline.llm.chat.side_effect = RuntimeError("connection failed")
    result = pipeline.run_pipeline("print(1)")
    assert result["success"] is False
    assert result["error_type"] == "model_error"


def test_iteration_limit_is_not_success(pipeline):
    pipeline.config.max_iterations = 1
    pipeline.llm.chat.return_value = LLMResponse(tool_calls=[{
        "id": "call_1", "function": {"name": "lint_code", "arguments": '{"code":"print(1)"}'},
    }])
    assert pipeline.run_pipeline("print(1)")["success"] is False


@pytest.mark.parametrize("target", ["missing.py", "", "   "])
def test_invalid_target_is_rejected(pipeline, target):
    assert pipeline.run_pipeline(target)["success"] is False


def test_explicit_source_and_file_are_distinct(pipeline):
    assert pipeline.run_pipeline("package/file.py", source_kind="code")["success"] is True
    assert pipeline.run_pipeline("package/file.py", source_kind="file")["success"] is False


def test_bad_task_type_is_rejected(pipeline):
    assert pipeline.run_pipeline("print(1)", task_type="unknown")["success"] is False


def test_model_issues_are_merged_and_validated(pipeline):
    pipeline.llm.chat.return_value = LLMResponse(content=json.dumps({
        "summary": "缺少键校验", "issues": [{
            "line": 2, "category": "缺失键", "severity": "HIGH",
            "description": "缺少键时抛出 KeyError", "suggestion": "检查键是否存在",
        }, {
            "line": 999, "category": "虚构行号", "severity": "HIGH",
            "description": "invalid", "suggestion": "invalid",
        }],
    }, ensure_ascii=False))
    r = pipeline.run_pipeline('def f(data):\n    return data["name"]\n')
    assert r["success"] is True
    assert [i["category"] for i in r["issues"]] == ["缺失键"]
    assert r["warnings"]


def test_bad_issue_cannot_invent_a_line_or_replace_source_evidence(pipeline):
    issue = {
        "category": "lookup", "severity": "HIGH", "description": "missing key",
        "suggestion": "check key", "snippet": "invented", "fix_code": "replace source",
    }
    response = json.dumps({"summary": "Check lookup", "issues": [
        {**issue, "line": True}, {**issue, "line": 2},
    ]})
    pipeline.llm.chat.return_value = LLMResponse(content=f"```json\n{response}\n```")
    result = pipeline.run_pipeline("x = 1 / 0\ny = data['key']")
    assert result["phase2"]["report"] == "Check lookup"
    assert result["phase2"]["llm_issues"] == [
        {**issue, "line": 2, "snippet": "y = data['key']", "fix_code": None}
    ]
    assert len(result["warnings"]) == 1
    assert result["phase1"]["rule_issues"][0] in result["issues"]


def test_malformed_model_output_keeps_static_findings(pipeline):
    pipeline.llm.chat.return_value = LLMResponse(content='{"summary":"no defects"}')
    result = pipeline.run_pipeline("x = 1 / 0")
    assert result["warnings"]
    assert result["issues"] == result["phase1"]["rule_issues"]
    assert result["issues"] and result["phase2"]["llm_issues"] == []


@pytest.mark.parametrize("op", ["/", "//", "%"])
def test_literal_zero_divisor_detected(op):
    assert RuleEngine().analyze_source(f"x = 1 {op} 0")["issues"]


@pytest.mark.parametrize("code", [
    "def f(x,y):\n    if y == 0:\n        return None\n    return x / y\n",
    "def f(x,y):\n    if y != 0:\n        return x / y\n",
])
def test_guarded_division_does_not_raise_false_alarm(code):
    assert not RuleEngine().analyze_source(code)["issues"]


def test_reassigned_denominator_is_not_treated_as_guarded():
    code = "def f(x,y):\n    if y == 0:\n        return None\n    y = 0\n    return x / y\n"
    assert RuleEngine().analyze_source(code)["issues"]


def test_lint_includes_division_findings():
    from codemate.tools.analysis_tools import lint_code
    assert "除零" in lint_code(code="x = 1 / 0")["output"]


def test_review_does_not_change_source_or_claim_fixes():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(Path(__file__).resolve().parents[1] / "web_app.py", default_timeout=20)
    p = CodePipeline(Config(api_key="test-key"))
    p.llm.chat = MagicMock(side_effect=RuntimeError("offline"))
    original = "def add_item(items=[]):\n    items.append(1)\n    return items\n"
    at.session_state["pipeline"] = p
    at.session_state["config"] = p.config
    at.session_state["active_code"] = original
    at.session_state["baseline_code"] = original
    at.session_state["pending_task"] = {"task_type": "review", "prompt": "审查"}
    at.run()
    assert not at.exception
    assert at.session_state["active_code"] == original
    assert not at.session_state["fixed_risk_ids"]
    assert not at.session_state["reviewed"]


@pytest.mark.parametrize("candidate", [
    "# FULL_REFACTORED_CODE\ndef unrelated():\n    return 1",
    "# FULL_REFACTORED_CODE\ndef add_item(:",
    "# FULL_REFACTORED_CODE\ndef add_item(items):\n    ...",
])
def test_incomplete_refactor_is_not_offered(candidate):
    from web_app import extract_best_refactored_code
    original = "def add_item(items):\n    return items\n"
    assert extract_best_refactored_code(f"```python\n{candidate}\n```", original) is None


def test_api_model_failure_is_not_http_success(monkeypatch):
    from fastapi.testclient import TestClient
    import backend.app as backend
    monkeypatch.setattr(backend.pipeline.llm, "chat", MagicMock(side_effect=RuntimeError("offline")))
    response = TestClient(backend.app).post("/api/review", json={"code": "print(1)"})
    assert response.status_code == 502
    assert response.json()["data"]["success"] is False


def test_api_conflicting_input_is_rejected():
    from fastapi.testclient import TestClient
    from backend.app import app
    response = TestClient(app).post("/api/review", json={"code": "print(1)", "file_path": "a.py"})
    assert response.status_code == 422


@pytest.mark.parametrize("code", [
    "def f(x=1/0):\n    return x\n",
    "with factory(1/0):\n    pass\n",
    "def f(items):\n    if len(items)==0:\n        return None\n    return items.pop()/len(items)\n",
])
def test_divisions_in_evaluated_expressions_are_analyzed(code):
    assert RuleEngine().analyze_source(code)["issues"]


def test_guard_applies_to_assignment_rhs_before_invalidation():
    code = "def f(x,y):\n    if y==0:\n        return None\n    result=x/y\n    return result\n"
    assert not RuleEngine().analyze_source(code)["issues"]


@pytest.mark.parametrize("code", [
    "def f(items):\n    if len(items)==0:\n        return None\n    result=(items.pop(), 1/len(items))\n    return result\n",
    "def f(x,y):\n    if y!=0:\n        y=0\n    else:\n        return None\n    return x/y\n",
    "def f(x,y):\n    if y==0:\n        return None\n    else:\n        y=0\n    return x/y\n",
])
def test_mutations_on_continuing_paths_invalidate_guards(code):
    assert RuleEngine().analyze_source(code)["issues"]


def test_successful_web_review_keeps_source_and_pending_status():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(Path(__file__).resolve().parents[1] / "web_app.py", default_timeout=20)
    p = CodePipeline(Config(api_key="test-key"))
    p.llm.chat = MagicMock(return_value=LLMResponse(content=json.dumps({
        "summary": "仍有风险", "issues": [{"line": 2, "category": "缺失键", "severity": "HIGH",
        "description": "可能 KeyError", "suggestion": "校验键"}],
    }, ensure_ascii=False)))
    original = 'def f(data):\n    return data["name"]\n'
    at.session_state["pipeline"] = p
    at.session_state["config"] = p.config
    at.session_state["active_code"] = original
    at.session_state["baseline_code"] = original
    at.session_state["pending_task"] = {"task_type": "review", "prompt": "重点检查 name 字段为空时的行为"}
    at.run()
    assert not at.exception
    assert "重点检查 name 字段为空时的行为" in p.llm.chat.call_args.kwargs["messages"][-1]["content"]
    assert at.session_state["active_code"] == original
    assert [i.category for i in at.session_state["detected_issues"]] == ["缺失键"]
    assert all("已直接修复" not in m.value and "均已自动应用" not in m.value
               for m in at.markdown)
