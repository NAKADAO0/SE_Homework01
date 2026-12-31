"""Offline policies must inspect the supplied bytes without executing them."""

import hashlib

import pytest

from code_analyzer.query.static_review import MAX_SOURCE_BYTES, review_bytes


def test_reports_real_lines_and_no_source_in_the_event_log(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_TIMEOUT", "bad-setting")
    monkeypatch.setenv("AGENT_ALLOW_EXECUTION", "1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unused-fixture")
    marker = tmp_path / "ran.txt"
    source = (
        "from pathlib import Path\r\n"
        f"Path({str(marker)!r}).touch()\r\n"
        "def unit_price(total, count):\r\n"
        "    return total / count\r\n"
    ).encode("utf-8-sig")
    report = review_bytes(source, "价格.py")
    assert report.source == "价格.py"
    assert report.source_sha256 == hashlib.sha256(source).hexdigest()
    assert report.status == "changes_requested"
    assert report.functions == ["unit_price"]
    assert report.issues[0].line == 4
    assert report.issues[0].snippet == "return total / count"
    assert report.issues[0].suggestion
    assert report.role == "CodeReviewerAgent"
    assert report.model_calls == 0 and not report.executed
    assert [event.event for event in report.events] == ["start", "call_tool", "tool_result", "finish"]
    assert report.events[1].tool == "inspect_python"
    assert report.events[2].success is True
    assert "touch" not in report.model_dump_json()
    assert "unused-fixture" not in report.model_dump_json()
    assert not marker.exists()


def test_clean_is_a_limited_claim():
    report = review_bytes(b"def add(a, b):\n    return a + b\n")
    assert report.status == "no_findings"
    assert not report.issues and report.syntax_valid
    assert "静态" in report.summary and "未执行" in report.summary


@pytest.mark.parametrize("source", [b"def broken(:", b"return 1", b"break"])
def test_syntax_error_gets_a_structured_diagnostic(source):
    report = review_bytes(source)
    assert report.status == "syntax_error"
    assert report.issues[0].line == 1
    assert not report.syntax_valid
    assert report.issues[0].severity == "CRITICAL"


@pytest.mark.parametrize("source", [b"", b" \t", b"\xff", b"\0", b"x" * (MAX_SOURCE_BYTES + 1)])
def test_bad_files_are_rejected_before_starting_a_role(source):
    with pytest.raises(ValueError):
        review_bytes(source)


def test_keyword_only_mutable_defaults_are_detected_but_safe_constants_are_ignored():
    source = b"async def f(x, /, *, cache={}, value=2):\n    return value\n"
    problems = review_bytes(source).issues
    assert len(problems) == 1
    assert "Mutable Default" in problems[0].category


def test_tool_failure_cannot_turn_into_an_empty_pass(monkeypatch):
    from code_analyzer.query.rule_engine import RuleEngine

    def broken(*args, **kwargs):
        raise RuntimeError("rule execution failed")

    monkeypatch.setattr(RuleEngine, "analyze_source", broken)
    with pytest.raises(ValueError, match="静态检查"):
        review_bytes(b"answer = 42")
