import httpx
import pytest
from unittest.mock import MagicMock
from openai import AuthenticationError, APIConnectionError
from langchain_core.messages import AIMessage
from code_analyzer.core.config import Config
from code_analyzer.core.llm_client import LLMClient


def test_authentication_errors_are_not_retried():
    client = LLMClient(Config(api_key="test-key"))
    response = httpx.Response(401, request=httpx.Request("POST", "https://example.test"))
    invoke = MagicMock(side_effect=AuthenticationError("bad key", response=response, body=None))
    client.chat_model = MagicMock(invoke=invoke)
    with pytest.raises(AuthenticationError):
        client.chat([{"role": "user", "content": "hello"}])
    assert invoke.call_count == 1


def test_network_error_recovers_with_retry():
    client = LLMClient(Config(api_key="test-key"))
    client.chat.retry.sleep = lambda seconds: None
    client.chat_model = MagicMock(invoke=MagicMock(side_effect=[
        APIConnectionError(request=httpx.Request("POST", "https://example.test")),
        AIMessage(content="recovered"),
    ]))
    assert client.chat([{"role": "user", "content": "hello"}]).content == "recovered"


def test_invalid_tool_call_from_adapter_is_not_a_completed_review():
    client = LLMClient(Config(api_key="test-key", read_environment=False))
    malformed = AIMessage(content="looks fine", invalid_tool_calls=[
        {"id": "broken", "name": "read_file", "args": "{", "error": "parse error"}
    ])
    client.chat_model = MagicMock(invoke=MagicMock(return_value=malformed))
    with pytest.raises(ValueError, match="工具调用"):
        client.chat([{"role": "user", "content": "check"}])
    client.chat_model.invoke.assert_called_once()


def test_multiple_calls_without_ids_receive_distinct_local_identifiers():
    client = LLMClient(Config(api_key="test-key", read_environment=False))
    batch = AIMessage(content="", tool_calls=[
        {"id": None, "name": "read_file", "args": {"path": filename}}
        for filename in ("x.py", "y.py")
    ])
    client.chat_model = MagicMock(invoke=MagicMock(return_value=batch))
    response = client.chat([{"role": "user", "content": "check"}])
    assert len({call["id"] for call in response.tool_calls}) == 2
