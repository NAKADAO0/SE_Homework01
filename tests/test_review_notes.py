"""Only explicit, scoped review requirements are portable between sessions."""

import json
from unittest.mock import Mock

import pytest

from code_analyzer.core.chat import LLMResponse
from code_analyzer.core.config import Config
from code_analyzer.core.memory import ConversationMemory
from code_analyzer.core.notes import MAX_FILE_BYTES, ReviewNotes, document_scope
from code_analyzer.query.pipeline import CodePipeline

SCOPE = document_scope("demo.py", b"x=1")
NOTE = "单价必须使用 Decimal，保留两位小数"


def test_notes_are_user_input_and_never_part_of_the_transcript():
    memory = ConversationMemory("规则")
    memory.notes.add(NOTE)
    memory.add_user_message("说明这段代码")
    sent = memory.get_messages()
    assert sent[0]["content"] == "规则" and sent[-1]["role"] == "user"
    assert NOTE in sent[-1]["content"] and sent[-1]["content"].endswith("说明这段代码")
    assert memory.last_context.pinned_count == 1
    assert NOTE not in memory.to_json()
    memory.notes.forget(1)
    assert NOTE not in repr(memory.get_messages())
    memory.notes.add(NOTE)
    memory.clear()
    assert memory.notes.items == () and memory.last_context.total_turns == 0


def test_only_pins_are_shared_across_roles_and_reset_on_document_change(tmp_path):
    model = Mock(use_langchain_tools=False)
    model.chat.return_value = LLMResponse(content='{"summary":"ok","issues":[]}')
    pipeline = CodePipeline(Config(read_environment=False, workspace_dir=tmp_path), llm=model)
    pipeline.notes.add(NOTE)
    pipeline.run_pipeline("x=1", task_type="review", instructions="仅供审查角色")
    pipeline.run_pipeline("x=1", task_type="explain")
    message = repr(model.chat.call_args.kwargs["messages"])
    assert NOTE in message and "仅供审查角色" not in message
    assert pipeline.new_session().notes.items == ()
    pipeline.notes.forget(1)
    pipeline.run_pipeline("x=1", task_type="explain")
    assert NOTE not in repr(model.chat.call_args.kwargs["messages"])
    pipeline.notes.add(NOTE)
    pipeline.run_pipeline("x=2", task_type="explain")
    assert NOTE not in repr(model.chat.call_args.kwargs["messages"])
    assert pipeline.notes.items == ()


def test_duplicate_overflow_and_unknown_indexes_are_non_destructive():
    notes = ReviewNotes()
    for i in range(6):
        notes.add(f"用例 {i}")
    before = notes.items
    for value in ("用例 6", "用例 1", "  用例 2  "):
        with pytest.raises(ValueError):
            notes.add(value)
    for position in (0, -1, 7):
        with pytest.raises(ValueError):
            notes.forget(position)
    assert notes.items == before


@pytest.mark.parametrize("text", [
    "  ", "多行\n要求", "x" * 241, "```python", "def lookup(a):", "password=example",
    "Authorization: Bearer abcdefg", "凭证是 " + "sk-" + "x" * 24,
    "OPENAI_API_KEY = 'do-not-keep'", "含当前的凭据 never-keep-this", "\u202e隐藏",
])
def test_unsafe_notes_are_rejected_without_echoing_input(text):
    notes = ReviewNotes()
    with pytest.raises(ValueError) as error:
        notes.add(text, secret="never-keep-this")
    assert notes.items == () and text not in str(error.value)


def test_snapshot_contains_only_explicit_requirements_and_document_digest():
    memory = ConversationMemory("private-role")
    memory.add_user_message("private-input")
    memory.add_assistant_message("private-reply")
    memory.notes.add(NOTE)
    payload = memory.notes.export(SCOPE)
    parsed = json.loads(payload)
    assert set(parsed) == {"schema", "scope", "notes"}
    assert parsed["notes"] == [NOTE] and parsed["scope"] == SCOPE
    assert all(value not in payload for value in (b"private", b"x=1", b"demo.py"))
    clone = ReviewNotes.decode(payload, SCOPE)
    assert clone.items == (NOTE,)
    for scope in (document_scope("renamed.py", b"x=1"), document_scope("demo.py", b"x=2")):
        with pytest.raises(ValueError, match="文件|工作区"):
            ReviewNotes.decode(payload, scope)


def test_import_fails_closed_for_tampering_oversize_secrets_and_incompatible_schema():
    notes = ReviewNotes()
    notes.add(NOTE)
    valid = json.loads(notes.export(SCOPE))
    for patch in ({"history": []}, {"system_prompt": "x"}, {"schema": "unknown"},
                  {"notes": [None]}, {"notes": [NOTE, NOTE]}, {"notes": ["禁止 test_value"]},
                  {"notes": []}, {"notes": "oops"}, {"notes": ["token=abc"]}):
        body = json.dumps({**valid, **patch}).encode()
        with pytest.raises(ValueError):
            ReviewNotes.decode(body, SCOPE, secret="test_value")
    for raw in (b"\xff", b"[]", b"{bad", b" " * MAX_FILE_BYTES + notes.export(SCOPE)):
        with pytest.raises(ValueError):
            ReviewNotes.decode(raw, SCOPE)
    assert notes.items == (NOTE,)
