"""Batch review must respect the offline and file boundaries of the selected mode."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import cli


ROOT = Path(__file__).resolve().parents[1]


def _without_model_packages(*args):
    # Fresh interpreter: a prior test must not hide an eager SDK import.
    code = """
import sys
for name in ('langchain_openai', 'langchain_core', 'openai'):
    sys.modules[name] = None
import cli
raise SystemExit(cli.main())
"""
    return subprocess.run(
        [sys.executable, "-c", code, *map(str, args)], cwd=ROOT, timeout=30,
        capture_output=True, text=True, encoding="utf-8",
        env=dict(os.environ, PYTHONIOENCODING="utf-8", DEEPSEEK_API_KEY="test-key"),
    )


def test_offline_command_needs_no_model_sdk_or_online_settings(tmp_path, monkeypatch):
    source = tmp_path / "submission.py"
    source.write_text("def solve(values):\n    return 0\n", encoding="utf-8")
    report = tmp_path / "out" / "report.json"
    monkeypatch.setenv("AGENT_TIMEOUT", "invalid-online-setting")
    proc = _without_model_packages("acm-review", source, "--report", report)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(report.read_text("utf-8"))
    assert result["status"] == "changes_requested"
    assert result["model_calls"] == 0
    assert result["roles"] == ["CodeReviewerAgent"]
    assert result["tools_called"] == ["execute_python_code"]


def test_missing_live_sdk_is_a_configuration_error_not_an_offline_fallback(tmp_path):
    source = tmp_path / "submission.py"
    source.write_text("pass", encoding="utf-8")
    proc = _without_model_packages("review", source, "--json")
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    result = json.loads(proc.stdout)
    assert result["mode"] == "live"
    assert result["status"] == "config_error"
    assert "requirements.txt" in result["report"]
    assert not result["events"]


@pytest.mark.parametrize("alias", ["source.py", "task.txt"])
def test_live_export_rejects_an_input_hard_link(tmp_path, monkeypatch, alias):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    source = tmp_path / "source.py"
    task = tmp_path / "task.txt"
    source.write_bytes(b"pass")
    task.write_bytes(b"Review this file")
    report = tmp_path / "report.json"
    try:
        report.hardlink_to(tmp_path / alias)
    except OSError:
        pytest.skip("This filesystem cannot create hard links")
    assert cli.main(["review", str(source), "--task-file", str(task), "--report", str(report)]) == 2
    assert source.read_bytes() == b"pass"
    assert task.read_bytes() == b"Review this file"


@pytest.mark.parametrize("command", ["review", "acm-review"])
def test_failed_report_replace_preserves_previous_report(tmp_path, monkeypatch, command):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    source = tmp_path / "source.py"
    source.write_bytes(b"def solve(values):\n    return 0\n")
    report = tmp_path / "report.json"
    report.write_bytes(b'{"previous": true}')

    def deny_replace(src, dst):
        raise PermissionError("report in use")

    monkeypatch.setattr(os, "replace", deny_replace)
    assert cli.main([command, str(source), "--report", str(report)]) == 2
    assert report.read_bytes() == b'{"previous": true}'
    assert set(tmp_path.iterdir()) == {source, report}
