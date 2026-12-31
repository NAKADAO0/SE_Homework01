"""A change applies to the whole turn, including recent replies, not the raw history."""

import json
from unittest.mock import Mock

import pytest

from code_analyzer.core.memory import ConversationMemory
from code_analyzer.core.notes import ReviewNotes

FIRST = "peak_index 的并列最大值必须取首次出现的位置。"
LAST = "peak_index 的并列最大值必须取最后一次出现的位置。"
NEW = "撤销旧规则。" + LAST
EMPTY = "peak_index 空列表必须返回 -1。"
QUERY = "peak_index 并列最大值应该返回哪个位置？"


def exchange(m, text, reply="收到"):
    m.add_user_message(text)
    m.add_assistant_message(reply)


def ask(m, text=QUERY):
    m.add_user_message(text)
    return repr(m.get_messages())


@pytest.mark.parametrize("capacity", [4, 30])
def test_explicit_correction_removes_old_turn_from_recent_or_retrieved_context(capacity):
    m = ConversationMemory(max_messages=capacity)
    exchange(m, FIRST, "FIRST_ANSWER")
    exchange(m, EMPTY)
    exchange(m, NEW)
    exchange(m, "查看文件行数")
    sent = ask(m)
    assert FIRST not in sent and "FIRST_ANSWER" not in sent and LAST in sent
    assert EMPTY in sent
    assert 1 in m.last_context.withdrawn and 2 not in m.last_context.withdrawn
    assert not m.last_context.conflicts
    assert FIRST in m.to_json()
    m.add_assistant_message("完成")
    assert FIRST not in ask(m, "请回看第 1 轮的要求")


def test_a_current_correction_already_takes_effect_and_cannot_replay_an_old_tool_group():
    m = ConversationMemory()
    m.add_user_message(FIRST)
    m.add_assistant_message(tool_calls=[{"id": "stale", "name": "reader", "args": {}}])
    m.add_tool_result("stale", "reader", "outdated bytes")
    m.add_assistant_message("过时的工具结论")
    sent = ask(m, NEW)
    assert LAST in sent
    assert all(value not in sent for value in (FIRST, "stale", "outdated bytes", "过时的工具结论"))
    assert [row["role"] for row in m.get_messages()] == ["system", "user"]


def test_questions_and_different_functions_cannot_overwrite_a_requirement():
    m = ConversationMemory()
    exchange(m, FIRST)
    exchange(m, "撤销旧规则。min_index 的并列最大值必须取最后一次出现的位置。")
    exchange(m, "peak_index 的并列最大值是否可以改为最后一次出现的位置？")
    exchange(m, "如果撤销第 1 轮的要求，会影响哪些调用？")
    assert FIRST in ask(m)
    assert not m.last_context.withdrawn and not m.last_context.conflicts


def test_unspecified_conflict_is_held_until_user_selects_a_turn_to_retire():
    m = ConversationMemory()
    exchange(m, FIRST, "old conclusion")
    exchange(m, LAST, "new conclusion")
    sent = ask(m)
    assert FIRST not in sent and LAST not in sent
    assert "冲突" in sent and m.last_context.conflicts == ((1, 2),)
    m.retire_turn(1)
    sent = repr(m.get_messages())
    assert LAST in sent and FIRST not in sent and "old conclusion" not in sent
    assert not m.last_context.conflicts
    revived = ConversationMemory()
    revived.load_from_json(m.to_json())
    assert LAST in repr(revived.get_messages()) and FIRST not in repr(revived.get_messages())
    for bad in [0, -1, 3, 900, True]:
        with pytest.raises(ValueError):
            m.retire_turn(bad)
    before = m.to_json()
    for raw in [[1, 1], [True], [42], ["1"], {}]:
        with pytest.raises(ValueError):
            m.load_from_json(json.dumps({**json.loads(before), "retired": raw}))
        assert m.to_json() == before
    m.clear()
    exchange(m, FIRST)
    assert FIRST in ask(m)


def test_user_can_withdraw_by_turn_without_changing_the_actual_transcript():
    m = ConversationMemory()
    exchange(m, "保留旧版菜单", "指向旧版菜单")
    exchange(m, "撤销第 1 轮的要求")
    assert "旧版菜单" not in ask(m, "继续检查菜单")
    assert "旧版菜单" in m.to_json()
    assert m.last_context.withdrawn == (1,)


def test_pin_replacement_is_atomic_and_forget_suppresses_surviving_duplicates():
    m = ConversationMemory()
    exchange(m, FIRST, "legacy decision")
    m.notes.add(FIRST)
    with pytest.raises(ValueError, match="冲突"):
        m.notes.add(LAST)
    for bad in ("", "密码=private", "invalid\nsecond", "key value"):
        with pytest.raises(ValueError):
            m.notes.update(1, bad, secret="key value")
        assert m.notes.items == (FIRST,)
    m.notes.update(1, LAST)
    assert m.notes.items == (LAST,)
    sent = ask(m)
    assert FIRST not in sent and "legacy decision" not in sent and LAST in sent
    assert FIRST not in m.notes.export("scope").decode()
    m.notes.forget(1)
    assert LAST not in repr(m.get_messages())
    assert FIRST not in repr(m.get_messages())


def test_amendment_can_suspend_a_conflicting_pin_without_mutating_the_saved_list():
    m = ConversationMemory()
    m.notes.add(FIRST)
    m.notes.add(EMPTY)
    exchange(m, NEW)
    sent = ask(m)
    assert FIRST not in sent and LAST in sent and EMPTY in sent
    assert m.last_context.suspended_pins == (1,)
    assert m.notes.items == (FIRST, EMPTY) and m.last_context.pinned_count == 1
    m.notes.update(1, LAST)
    m.get_messages()
    assert not m.last_context.suspended_pins


def test_new_limit_overrides_same_field_only_even_without_vector_model():
    m = ConversationMemory()
    m.recall_enabled = False
    m.semantic = Mock()
    exchange(m, "fetch 请求超时必须设为 5 秒")
    exchange(m, "fetch 最多重试 5 次")
    exchange(m, "fetch 请求超时改为 9 秒")
    sent = ask(m, "检查 fetch")
    assert "5 秒" not in sent and "9 秒" in sent and "5 次" in sent
    m.semantic.scores.assert_not_called()


def test_multiple_compatible_pins_cannot_be_overwritten_by_bad_import():
    n = ReviewNotes()
    n.add(FIRST)
    n.add(EMPTY)
    with pytest.raises(ValueError):
        n.update(2, LAST)
    body = json.loads(n.export("scope"))
    changed = json.dumps({**body, "notes": [FIRST, LAST]}).encode()
    with pytest.raises(ValueError, match="冲突"):
        ReviewNotes.decode(changed, "scope")
    assert n.items == (FIRST, EMPTY)


def test_direct_value_assignment_supports_new_subjects_and_avoids_guessing_on_free_prose():
    m = ConversationMemory()
    exchange(m, "日报导出格式必须为 CSV")
    exchange(m, "周报导出格式必须为 CSV")
    exchange(m, "日报导出格式改为 JSON")
    exchange(m, "展示审批流程")
    exchange(m, "展示导出方式")
    sent = ask(m, "复述日报和周报格式")
    assert "日报导出格式必须为 CSV" not in sent
    assert "周报导出格式必须为 CSV" in sent and "日报导出格式改为 JSON" in sent
    assert m.last_context.withdrawn == (1,)


def test_same_timeout_different_units_and_quoted_revisions_are_not_conflicts():
    m = ConversationMemory()
    exchange(m, "fetch 请求超时必须设为 5 秒")
    exchange(m, "fetch 请求超时必须设为 5000 毫秒")
    exchange(m, "例如，fetch 请求超时改为 20 秒")
    ask(m, "fetch 哪条规则在生效？")
    assert not m.last_context.withdrawn and not m.last_context.conflicts


def test_a_replacement_cannot_erase_an_independent_clause():
    m = ConversationMemory()
    exchange(m, FIRST + "还需要保留版本信息。")
    exchange(m, NEW)
    sent = ask(m)
    assert "保留版本信息" in sent and not m.last_context.withdrawn
