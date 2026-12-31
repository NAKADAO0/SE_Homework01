"""Document edits must invalidate the previous review and any pending patch."""

from unittest.mock import Mock

import pytest

from code_analyzer.core.chat import LLMResponse
from code_analyzer.core.config import Config
from code_analyzer.query.pipeline import CodePipeline
from code_analyzer.workbench.intent import extract_best_refactored_code, parse_user_intent_and_prompt
from code_analyzer.workbench.session import (
    active_bytes, apply_preview, clear_document, initialize, load_document, process_pending, set_editor_text,
)


def session():
    state = {}
    initialize(state)
    load_document(state, "demo.py", b"def f(x):\n    return x / 0\n")
    return state


def test_replacing_document_removes_history_and_preserves_input_bytes():
    state = session()
    state["pending_task"] = {"offline": True}
    process_pending(state)
    assert state["reviewed"] and state["detected_issues"]
    assert state["analysis_result"]["mode"] == "offline"
    state["chat_messages"].append({"answer": "old"})
    state["pipeline"] = Mock()
    new = "x = 42\r\n".encode("utf-8-sig")
    load_document(state, "nested/new.py", new)
    assert active_bytes(state) == new and state["active_file_name"] == "new.py"
    assert not state["reviewed"] and not state["detected_issues"]
    assert state["analysis_result"] is None and not state["chat_messages"]
    state["pipeline"].reset.assert_called_once()
    set_editor_text(state, "x = 1")
    assert active_bytes(state) == b"x = 1"
    set_editor_text(state, state["baseline_code"])
    assert active_bytes(state) == new


def test_rejecting_a_bad_upload_does_not_destroy_the_active_document():
    state = session()
    before = state.copy()
    for raw in [b"", b"\xff", b"\0"]:
        with pytest.raises(ValueError):
            load_document(state, "bad.py", raw)
        assert before == state


def test_accept_replaces_only_the_editor_copy_and_forces_recheck():
    state = session()
    cfg = Config(api_key="fixture", read_environment=False)
    policy = Mock(use_langchain_tools=False)
    policy.chat.return_value = LLMResponse(content=(
        "```python\n# FULL_REFACTORED_CODE\ndef f(x):\n    return x\n```"))
    state.update(config=cfg, pipeline=CodePipeline(cfg, llm=policy), pending_task={"task_type": "refactor"})
    original = state["active_code"]
    process_pending(state)
    assert state["refactored_code"] and not state["reviewed"]
    assert state["active_code"] == original
    apply_preview(state)
    assert state["active_code"].endswith("return x")
    assert state["baseline_code"] == original
    assert not state["analysis_result"] and not state["refactored_code"]
    clear_document(state)
    assert state["active_code"] == state["baseline_code"] == ""


def test_stale_preview_cannot_overwrite_later_edits():
    state = session()
    state.update(preview_base="previous", refactored_code="candidate")
    with pytest.raises(ValueError):
        apply_preview(state)
    assert state["active_code"] == state["baseline_code"]


@pytest.mark.parametrize("changed", [
    "def f(x, y): return x", "async def f(x): return x", "class f: x = 1",
    "class Data: x = 1", "class Data:\n    def lookup(self, other): return other",
])
def test_changed_public_signatures_never_get_an_apply_button(changed):
    original = ("class Data:\n    def lookup(self, key): return key"
                if changed.startswith("class Data") else "def f(x): return x")
    assert extract_best_refactored_code(f"```python\n# FULL_REFACTORED_CODE\n{changed}\n```", original) is None


def test_slash_command_only_removes_the_command():
    assert parse_user_intent_and_prompt("/解释 x 为 0 时会怎样") == ("explain", "x 为 0 时会怎样", False)
    assert parse_user_intent_and_prompt("检查输入") == ("review", "检查输入", False)
