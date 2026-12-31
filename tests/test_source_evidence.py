"""The batch command must have actually served the target before accepting a review."""

from hashlib import sha256
import json

import pytest

import cli
from code_analyzer.core.chat import LLMResponse
from code_analyzer.core.llm_client import LLMClient

RAW = b"\xef\xbb\xbfdef value():\r\n    x = 1\r\n    return x"


def submit(tmp_path, monkeypatch, capsys, calls, *, final="No change requested."):
    path = tmp_path / "input.py"
    path.write_bytes(RAW)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "local-test-value")
    answers = iter([LLMResponse(tool_calls=[{
        "id": f"tool-{i}", "type": "function",
        "function": {"name": name, "arguments": json.dumps(params)},
    }]) for i, (name, params) in enumerate(calls)] + [LLMResponse(content=final)])
    monkeypatch.setattr(LLMClient, "chat", lambda *args, **kwargs: next(answers))
    dest = tmp_path / "report.json"
    code = cli.main(["review", str(path), "--json", "--report", str(dest)])
    result = json.loads(capsys.readouterr().out)
    assert result == json.loads(dest.read_bytes())
    assert path.read_bytes() == RAW
    return code, result


def read(first=1, last=-1, path="input.py"):
    return "read_file", {"path": path, "start_line": first, "end_line": last}


@pytest.mark.parametrize("calls", [
    [], [read(path="absent.py")], [read(2)], [read(1, 1), read(3, 3)],
    [read(2, 2), read(2, 2)], [read(7)], [read(True)], [read(1, "3")],
    [("lint_code", {"code": "print('unrelated')"})],
    [("lint_code", {"file_path": "input.py"})],
])
def test_unseen_source_cannot_produce_a_success(tmp_path, monkeypatch, capsys, calls):
    rc, result = submit(tmp_path, monkeypatch, capsys, calls)
    assert rc == 1
    assert result["status"] == "incomplete_review"
    assert not result["evidence"]["complete"]
    assert "No change requested" not in result["report"]


@pytest.mark.parametrize("calls", [
    [read()], [read(2, 3), read(1, 2)], [read(path="wrong.py"), read(path="./input.py")],
])
def test_success_requires_all_lines_from_the_snapshot(tmp_path, monkeypatch, capsys, calls):
    rc, result = submit(tmp_path, monkeypatch, capsys, calls)
    assert rc == 0 and result["status"] == "success"
    proof = result["evidence"]
    assert proof["source_sha256"] == sha256(RAW).hexdigest() == result["source_sha256"]
    assert proof["complete"] and proof["lines_read"] == proof["total_lines"] == 3
    assert len(proof["reads"]) == (2 if len(calls) == 2 and calls[0][1]["path"] == "input.py" else 1)
    assert "return x" in next(e["output"] for e in result["events"]
                              if e["event"] == "tool_result" and e["success"])


@pytest.mark.parametrize("answer", ["", "  "])
def test_empty_answer_does_not_count_as_a_review(tmp_path, monkeypatch, capsys, answer):
    code, report = submit(tmp_path, monkeypatch, capsys, [read()], final=answer)
    assert code == 1 and report["status"] == "incomplete_review"
    assert report["evidence"]["complete"]
