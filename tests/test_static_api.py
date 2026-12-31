"""Check that the offline endpoint accepts source text and never uses a live policy."""

from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.app as api
from code_analyzer.query.static_review import review_bytes


def test_api_and_offline_command_share_the_report():
    source = "price = 8 / 0\n"
    with patch.object(api.pipeline, "new_session", side_effect=AssertionError("online session")), \
            TestClient(api.app) as client:
        response = client.post("/api/review/static", json={"code": source})
    assert response.status_code == 200
    assert response.json()["data"] == review_bytes(source.encode()).model_dump(mode="json", exclude_none=True)


def test_api_does_not_read_paths_or_accept_ignored_instructions():
    with TestClient(api.app) as client:
        for body in ({"file_path": "private.py"}, {"code": "pass", "instructions": "do more"}):
            assert client.post("/api/review/static", json=body).status_code == 422
        assert client.post("/api/review/static", json={"code": "  "}).status_code == 400
        response = client.post("/api/review/static", json={"code": "def x("})
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "syntax_error"


def test_static_api_does_not_initialize_the_live_sdk(monkeypatch):
    from pathlib import Path
    import subprocess
    import sys

    monkeypatch.setenv("AGENT_TIMEOUT", "invalid-online-setting")
    entry = """
import sys
for name in ("openai", "langchain_core", "langchain_openai", "dotenv"):
    sys.modules[name] = None
from backend.app import static_review_endpoint
from backend.schemas import StaticReviewRequest
assert static_review_endpoint(StaticReviewRequest(code="n = 1")).data["model_calls"] == 0
"""
    subprocess.run([sys.executable, "-B", "-c", entry], cwd=Path(__file__).resolve().parents[1],
                   check=True, timeout=30)
