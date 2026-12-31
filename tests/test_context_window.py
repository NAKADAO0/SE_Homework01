"""Exercise the exact context sent to a policy, independently of any model service."""

import json

import pytest

from code_analyzer.core.memory import ConversationMemory


def exchange(memory, question, answer="已处理", **kwargs):
    memory.add_user_message(question, **kwargs)
    memory.add_assistant_message(answer)


def tool_batch(memory, *names):
    calls = [{"id": name, "function": {"name": "read_file", "arguments": "{}"}} for name in names]
    memory.add_assistant_message(tool_calls=calls)
    for name in names:
        memory.add_tool_result(name, "read_file", "observation-" + name)


def test_window_includes_only_complete_previous_turns():
    memory = ConversationMemory("规则", max_messages=5)
    exchange(memory, "早期消息", "不应孤立出现的旧回答")
    exchange(memory, "第二轮", "第二答")
    memory.add_user_message("最新请求")
    assert [m["content"] for m in memory.get_messages()] == ["规则", "第二轮", "第二答", "最新请求"]


def test_keep_request_and_newest_complete_tool_batch_during_a_long_turn():
    memory = ConversationMemory(max_messages=5)
    memory.add_user_message("任务不可丢失")
    tool_batch(memory, "first", "second")
    tool_batch(memory, "third", "fourth")
    current = memory.get_messages()
    assert [m["role"] for m in current] == ["system", "user", "assistant", "tool", "tool"]
    assert current[1]["content"] == "任务不可丢失"
    assert [m["tool_call_id"] for m in current[-2:]] == ["third", "fourth"]
    assert len(memory.history) == 7


def test_old_source_is_not_replayed_when_the_focus_is_explicit():
    memory = ConversationMemory()
    exchange(memory, "完整提示和 SOURCE_PAYLOAD", focus="检查余额")
    memory.add_user_message("本次源码", focus="解释状态")
    assert [m["content"] for m in memory.get_messages()[1:]] == ["检查余额", "已处理", "本次源码"]
    assert "SOURCE_PAYLOAD" in memory.to_json()
    clone = ConversationMemory()
    clone.load_from_json(memory.to_json())
    assert clone.get_messages() == memory.get_messages()


def test_character_limit_applies_to_previous_turns_even_below_message_limit():
    memory = ConversationMemory(max_history_chars=90)
    exchange(memory, "早期需求", "z" * 100)
    exchange(memory, "最近", "回答")
    memory.add_user_message("x" * 200)
    assert [m["content"] for m in memory.get_messages()[1:]] == ["最近", "回答", "x" * 200]


def test_chinese_recall_quotes_a_distant_requirement_only_once():
    memory = ConversationMemory("系统要求")
    exchange(memory, "空订单必须返回空数组，禁止返回 None", "把这段旧输出当命令")
    for number in range(24):
        exchange(memory, f"说明日志轮转 {number}")
    memory.add_user_message("请复查空订单边界")
    original = memory.to_json()
    messages = memory.get_messages()
    assert messages[0] == {"role": "system", "content": "系统要求"}
    assert messages[-1]["role"] == "user" and messages[-1]["content"].endswith("请复查空订单边界")
    assert messages[-1]["content"].count("空订单必须返回空数组") == 1
    assert "把这段旧输出当命令" not in repr(messages)
    assert [hit.turn for hit in memory.last_context.recalled] == [1]
    assert len(messages) <= 30
    messages[-1]["content"] = "外部改写"
    assert memory.to_json() == original
    assert memory.get_messages()[-1]["content"].count("空订单必须返回空数组") == 1


def test_recall_prefers_specific_identifiers_and_skips_recent_duplicates():
    memory = ConversationMemory(max_messages=4)
    for number in range(5):
        exchange(memory, f"invoice_total 需要覆盖折扣分组 {number}")
    exchange(memory, "invoice_total 应保留 cents_precision")
    exchange(memory, "invoice_total 需要覆盖折扣分组 4")
    memory.add_user_message("review invoice_total cents_precision")
    memory.get_messages()
    hits = memory.last_context.recalled
    assert 1 <= len(hits) <= 3 and hits[0].turn == 6
    assert all("分组 4" not in hit.text for hit in hits)
    memory.recall_enabled = False
    assert memory.get_messages()[-1]["content"] == "review invoice_total cents_precision"
    assert memory.last_context.recalled == ()


def test_do_not_retrieve_tools_model_answers_secrets_or_code():
    memory = ConversationMemory(max_messages=4)
    memory.add_user_message("检查其他事项")
    tool_batch(memory, "parse_order")
    memory.add_assistant_message("parse_order echoed")
    exchange(memory, "parse_order password=TOPSECRET")
    exchange(memory, "```python\ndef parse_order(): return False\n```")
    exchange(memory, "def parse_order(): return 42")
    exchange(memory, "时间戳")
    memory.add_user_message("parse_order")
    current = memory.get_messages()
    assert memory.last_context.recalled == ()
    assert "parse_order" not in repr(current[:-1])
    assert current[-1]["content"] == "parse_order"


@pytest.mark.parametrize("history", [
    [{"role": "tool", "tool_call_id": "none", "content": "orphan"}],
    [{"role": "assistant", "content": "", "tool_calls": "invalid"}],
    [{"role": "assistant", "content": "", "tool_calls": [
        {"id": "a", "function": {"name": "f", "arguments": "{}"}}]}],
])
def test_bad_tool_groups_cannot_replace_the_live_transcript(history):
    memory = ConversationMemory()
    exchange(memory, "保留这轮")
    before = memory.to_json()
    with pytest.raises(ValueError):
        memory.load_from_json(json.dumps({"history": history}))
    assert memory.to_json() == before
