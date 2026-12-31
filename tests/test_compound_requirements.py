"""Revise a single field without leaking the previous decision into context."""

import pytest

from code_analyzer.core.memory import ConversationMemory
from code_analyzer.core.notes import ReviewNotes


def record(m, request, response="收到"):
    m.add_user_message(request)
    m.add_assistant_message(response)


def query(m, text="连接超时是多少？"):
    m.add_user_message(text)
    return repr(m.get_messages())


@pytest.mark.parametrize("old,new", [
    ("连接超时为 19 秒。", "把连接超时改为 7 秒。"),
    ("连接超时为十九秒。", "连接超时改为七秒。"),
    ("连接超时为十九秒。", "请将连接超时调整到 7 秒。"),
    ("连接超时为 19 秒。", "把连接的超时时间改成七秒。"),
    ("连接超时为 19 秒。", "请把连接超时从19秒调到7秒。"),
    ("连接超时为 19 秒。", "现在把连接超时设为七秒。"),
    ("连接超时为 19000 毫秒。", "请改用以下要求：连接超时为 7 秒。"),
    ("交易最多重试三次。", "将交易的重试次数修改为四次。"),
    ("日报导出格式必须为 CSV。", "请把日报导出格式改为 JSONL。"),
    ("金额保留两位小数。", "把金额改为保留三位小数。"),
])
def test_natural_replacements(old, new):
    m = ConversationMemory()
    record(m, old, "stale")
    record(m, new)
    context = query(m)
    assert old not in context and "stale" not in context and new in context
    assert m.last_context.withdrawn == (1,) and not m.last_context.conflicts
    assert old in m.to_json()


@pytest.mark.parametrize("joiner", ["。", "，", "；", "，并且", "，同时", "并且"])
@pytest.mark.parametrize("gap", [0, 25])
def test_compound_repair_keeps_other_field_but_hides_obsolete_reply_and_tools(joiner, gap):
    m = ConversationMemory()
    source = "连接超时为 19 秒" + joiner + "重试 3 次。"
    m.add_user_message(source)
    m.add_assistant_message(tool_calls=[{"id": "stale", "name": "reader", "args": {}}])
    m.add_tool_result("stale", "reader", "old tool answer")
    m.add_assistant_message("旧值为 19 秒")
    record(m, "把连接超时改为 7 秒。")
    for i in range(gap):
        record(m, f"第 {i+1} 个无关样例")
    sent = query(m, "连接超时和重试次数现在是多少？")
    assert "重试 3 次" in sent and "7 秒" in sent
    assert all(text not in sent for text in ("stale", "19 秒", "old tool answer"))
    assert not m.last_context.withdrawn and m.last_context.partial == (1,)
    assert source in m.to_json()
    if gap:
        assert {hit.turn for hit in m.last_context.recalled} >= {1, 2}
    m.add_assistant_message("继续")
    m.retire_turn(1)
    assert "重试 3 次" not in query(m, "第 1 轮的要求")


def test_partial_pin_and_two_changes_do_not_modify_the_saved_file():
    m = ConversationMemory()
    m.notes.add("连接超时为 19 秒，重试 3 次。金额保留两位小数。")
    old = m.notes.export("scope")
    record(m, "把连接超时改为 7 秒，并将金额改为保留三位小数。")
    sent = query(m)
    assert "重试 3 次" in sent and "19 秒" not in sent and "两位" not in sent
    assert "三位" in sent and m.last_context.partial == (-1,)
    assert not m.last_context.suspended_pins and m.notes.export("scope") == old
    assert any("固定要求 1" in msg for msg in m.last_context.notices())


def test_independent_clause_remains_when_one_field_requires_clarification():
    m = ConversationMemory()
    record(m, "连接超时为 19 秒；重试 3 次。", "第一次回答")
    record(m, "连接超时为七秒。")
    sent = query(m)
    assert "冲突" in sent and "重试 3 次" in sent and "第一次回答" not in sent
    assert all(word not in sent for word in ("19 秒", "七秒"))
    assert m.last_context.conflicts == ((1, 2),)
    m.add_assistant_message("需要澄清")
    m.retire_turn(2)
    assert "19 秒" in query(m)


def test_pins_compare_every_field_and_reject_internal_contradictions():
    pins = ReviewNotes()
    pins.add("连接超时为 19 秒，重试 3 次。")
    with pytest.raises(ValueError, match="冲突"):
        pins.add("金额保留 2 位，重试 4 次。")
    with pytest.raises(ValueError, match="冲突"):
        pins.add("上传超时为五秒，上传超时为九秒")
    pins.add("上传超时为 4 秒。")
    assert len(pins.items) == 2


@pytest.mark.parametrize("example", [
    "假设把连接超时改为 7 秒。", "例如，连接超时改为 7 秒。", "把连接超时改为 7 秒好吗？",
    "不要把连接超时改为 7 秒。", "上传超时改为七秒。", "连接超时为一万九千毫秒。",
    "请把下载超时改为 7 秒，下载重试改为 2 次。",
])
def test_contextual_markers_are_not_implicit_amendments(example):
    m = ConversationMemory()
    record(m, "连接超时为 19 秒。")
    record(m, example)
    sent = query(m)
    assert "19 秒" in sent
    assert not m.last_context.conflicts and not m.last_context.withdrawn


def test_ordinal_is_not_normalized_as_a_quantity():
    m = ConversationMemory()
    record(m, "并列最大值取第一次出现的位置。")
    record(m, "并列最大值改为最后一次出现的位置。")
    assert "第一次" not in query(m, "索引怎么选？")


def test_two_conflicting_values_in_same_message_require_clarification():
    m = ConversationMemory()
    record(m, "上传超时 1 秒，上传超时 4 秒；最多重试 2 次。")
    sent = query(m)
    assert "冲突" in sent and "1 秒" not in sent and "4 秒" not in sent
    assert "重试 2 次" in sent


def test_a_partial_turn_stays_partial_after_reloading_the_private_transcript():
    m = ConversationMemory()
    record(m, "连接超时为 19 秒，重试 3 次。", "旧答复")
    record(m, "连接超时改为 5 秒。")
    restored = ConversationMemory()
    restored.load_from_json(m.to_json())
    sent = query(restored)
    assert "重试 3 次" in sent and "5 秒" in sent and "19 秒" not in sent and "旧答复" not in sent
