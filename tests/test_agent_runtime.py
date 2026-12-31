"""Run the same behavioral contract against the CLI and the review specialist."""
from unittest.mock import Mock

import pytest

from code_analyzer.agents.reviewer_agent import CodeReviewerAgent
from code_analyzer.core.chat import LLMResponse
from code_analyzer.core.config import Config
from codemate.agent import CodeMateAgent
from codemate.tools.registry import ToolRegistry


@pytest.fixture(params=[CodeMateAgent, CodeReviewerAgent], ids=["cli", "reviewer"])
def agent(request):
    config = Config(api_key="private-value", read_environment=False)
    registry = ToolRegistry()
    registry.register(lambda value: value)
    policy = Mock(use_langchain_tools=False)
    return request.param(config=config, llm=policy, tool_registry=registry)


def call(ident="one", name="<lambda>", value="observed"):
    return {"id": ident, "type": "function",
            "function": {"name": name, "arguments": {"value": value}}}


def test_ordered_tool_results_survive_a_broken_observer(agent):
    events = []

    def observe(event, data):
        events.append(event)
        if event == "call_tool":
            data["arguments"]["value"] = "modified by callback"
        if event == "tool_result":
            raise RuntimeError("view is closed")

    agent.llm.chat.side_effect = [
        LLMResponse(tool_calls=[call(), call("two", value="next")]),
        LLMResponse(content="finished"),
    ]
    assert agent.run("prompt", on_step=observe) == "finished"
    messages = agent.llm.chat.call_args.kwargs["messages"]
    assert [m["content"] for m in messages[-2:]] == ["observed", "next"]
    assert [m["tool_call_id"] for m in messages[-2:]] == ["one", "two"]
    assert "禁止执行" in messages[0]["content"]
    assert events == ["start", "call_tool", "tool_result", "call_tool", "tool_result", "finish"]
    assert agent.last_run_status == "success"
    agent.reset()
    assert agent.last_run_status == "idle"
    assert not agent.memory.history


@pytest.mark.parametrize("bad_call", [
    {}, call(ident=""), call(ident="one"), call(ident="two", name=""),
    {"id": "second", "function": {"name": "read_file", "arguments": []}},
])
def test_bad_second_call_rejects_batch_before_any_tool_runs(agent, bad_call):
    agent.llm.chat.return_value = LLMResponse(tool_calls=[call(), bad_call])
    agent.tool_registry.execute = Mock()
    events = []
    agent.run("check", lambda name, data: events.append(name))
    assert agent.last_run_status == "model_error"
    agent.tool_registry.execute.assert_not_called()
    assert events == ["start", "error"]
    assert [m["role"] for m in agent.memory.history] == ["user"]


def test_bad_tool_is_an_observation_and_policy_can_recover(agent):
    agent.llm.chat.side_effect = [
        LLMResponse(tool_calls=[call(name="missing")]),
        LLMResponse(content="explain failed check"),
    ]
    events = []
    assert agent.run("check", lambda name, data: events.append((name, data))) == "explain failed check"
    result = next(data for event, data in events if event == "tool_result")
    assert result["success"] is False
    assert "missing" in result["output"]


def test_tool_errors_cannot_expose_the_model_key(agent):
    agent.tool_registry.execute = Mock(side_effect=RuntimeError("private-value"))
    agent.llm.chat.side_effect = [LLMResponse(tool_calls=[call()]), LLMResponse(content="stopped")]
    events = []
    agent.run("check", lambda event, data: events.append((event, data)))
    assert "private-value" not in repr(events) + agent.memory.to_json()
    assert next(data for name, data in events if name == "tool_result")["success"] is False


def test_policy_errors_do_not_expose_the_key(agent):
    agent.llm.chat.side_effect = RuntimeError("unauthorized private-value")
    events = []
    answer = agent.run("prompt", lambda event, data: events.append((event, data)))
    assert agent.last_run_status == "model_error"
    assert "private-value" not in answer + repr(events)
    assert events[-1][0] == "error"


def test_tool_batch_must_fit_the_context_window(agent):
    agent.memory.max_messages = 4
    agent.llm.chat.return_value = LLMResponse(tool_calls=[call(str(i)) for i in range(3)])
    agent.tool_registry.execute = Mock()
    agent.run("check")
    assert agent.last_run_status == "model_error"
    agent.tool_registry.execute.assert_not_called()
