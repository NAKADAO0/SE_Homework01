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
