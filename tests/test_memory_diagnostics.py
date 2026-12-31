import json
import subprocess
import sys
from pathlib import Path


def test_memory_probe_never_needs_credentials_or_downloads(tmp_path, monkeypatch):
    for key in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))
    response = subprocess.run(
        [sys.executable, "-m", "code_analyzer.check_memory", "--json"],
        cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True,
        encoding="utf-8", timeout=15,
    )
    assert response.returncode == 0, response.stderr
    report = json.loads(response.stdout)
    assert report["model_calls"] == 0
    assert report["amendment_kept_retry"] and report["old_timeout_absent"]
    assert report["retrieval"][0]["hits"][0]["turn"] == 1
    assert all(probe["mode"] == "local" for probe in report["retrieval"])
    assert not (tmp_path / ".codemate").exists()
