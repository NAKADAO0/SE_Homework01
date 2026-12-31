"""Check the real command without credentials, SDKs or configured workspaces."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

import cli


def test_sdk_free_report_on_disk_and_stdout_are_identical(tmp_path, monkeypatch):
    source = tmp_path / "函数.py"
    source.write_text("def f(x, y):\n    return x / y\n", encoding="utf-8")
    report = tmp_path / "data" / "report.json"
    monkeypatch.setenv("AGENT_TIMEOUT", "invalid-online-setting")
    entry = """
import sys
for package in ('openai', 'langchain_openai', 'langchain_core', 'dotenv'):
    sys.modules[package] = None
import cli
raise SystemExit(cli.main())
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", entry, "review", str(source),
         "--offline", "--report", str(report), "--json"],
        cwd=Path(__file__).resolve().parents[1], timeout=20,
        capture_output=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == json.loads(report.read_text("utf-8"))
    data = json.loads(proc.stdout)
    assert data["issues"][0]["line"] == 2
    assert data["model_calls"] == 0 and not data["executed"]


@pytest.mark.parametrize("threshold,status", [("low", 3), ("medium", 3), ("high", 0), ("critical", 0)])
def test_quality_threshold_is_explicit_and_inclusive(tmp_path, capsys, threshold, status):
    source = tmp_path / "example.py"
    source.write_text("def append(items=[]):\n    return items", encoding="utf-8")
    assert cli.main(["review", str(source), "--offline", "--fail-on", threshold]) == status
    message = capsys.readouterr().out
    assert "MEDIUM" in message and "L1" in message and "None" in message


def test_syntax_error_still_returns_review_details(tmp_path, capsys):
    source = tmp_path / "error.py"
    source.write_text("if True", encoding="utf-8")
    assert cli.main(["review", str(source), "--offline", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "syntax_error"


def test_reject_ambiguous_offline_requests_without_writing(tmp_path):
    source = tmp_path / "x.py"
    source.write_text("x = 2", encoding="utf-8")
    for option in (["--offline", "--task-file", str(source)], ["--fail-on", "high"],
                   ["--offline", "--report", str(source)]):
        assert cli.main(["review", str(source), *option]) == 2
    assert source.read_text(encoding="utf-8") == "x = 2"
