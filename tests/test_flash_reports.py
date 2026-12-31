"""Verify the actual SDK request and the report consumed by the workbench, offline."""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from code_analyzer.core.config import Config
from code_analyzer.query.pipeline import CodePipeline


SOURCE = "def average(values):\n    return sum(values) / len(values)\n"
REPORT = {
    "summary": "空列表会触发除零。",
    "issues": [{
        "line": 2, "category": "ZeroDivisionError", "severity": "CRITICAL",
        "description": "列表长度可能为零。", "suggestion": "先处理空列表。",
    }],
}


@pytest.fixture
def endpoint(monkeypatch):
    """A loopback provider that can request a tool before returning a report."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(payload)
            message = {"role": "assistant", "content": json.dumps(REPORT)}
            if len(requests) == 1:
                message.update(content=None, tool_calls=[{
                    "type": "function", "id": "lint-1",
                    "function": {"name": "lint_code", "arguments": json.dumps({"code": SOURCE})},
                }])
            choice = {"index": 0, "message": message,
                      "finish_reason": "tool_calls" if "tool_calls" in message else "stop"}
            body = json.dumps({"id": "local-response", "model": payload["model"],
                               "object": "chat.completion", "created": 1, "choices": [choice]}).encode()
            self.send_response(200)
            if sys.implementation.name == "cpython" and "br" in self.headers.get("Accept-Encoding", ""):
                import brotli
                body = brotli.compress(body)
                self.send_header("Content-Encoding", "br")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("model", ["deepseek-flash", "other-model"])
def test_review_format_is_scoped_to_flash_and_survives_tool_calls(endpoint, model):
    base_url, requests = endpoint
    config = Config(api_key="local-test", model_name=model, base_url=base_url,
                    read_environment=False, timeout=5)
    pipeline = CodePipeline(config)
    review = pipeline.run_pipeline(SOURCE, task_type="review")
    assert review["success"] and not review["warnings"]
    assert review["phase2"]["llm_issues"][0]["snippet"] == "return sum(values) / len(values)"
    assert len(requests) == 2
    assert requests[1]["messages"][-1]["tool_call_id"] == "lint-1"
    # Give the reviewer the same category key used to deduplicate matching findings.
    hint = review["phase1"]["rule_issues"][0]
    assert hint["category"] in requests[0]["messages"][-1]["content"]
    for request in requests:
        assert any(tool["function"]["name"] == "lint_code" for tool in request["tools"])
        if model == "deepseek-flash":
            assert request.get("response_format") == {"type": "json_object"}
        else:
            assert "response_format" not in request

    assert pipeline.run_pipeline(SOURCE, task_type="explain")["success"]
    assert len(requests) == 3 and "response_format" not in requests[-1]
