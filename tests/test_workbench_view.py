"""Exercise the actual Streamlit script with no provider credentials."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from code_analyzer import __version__
from code_analyzer.core.config import Config
from code_analyzer.schemas.code_types import CodeSmellItem
from code_analyzer.workbench.presentation import code_html, file_label, header, issue_html, trace_html


@pytest.fixture
def app(monkeypatch):
    def offline_config():
        return Config(read_environment=False)

    monkeypatch.setattr(Config, "from_env", staticmethod(offline_config))
    script = Path(__file__).resolve().parents[1] / "web_app.py"
    ui = AppTest.from_file(str(script), default_timeout=20).run()
    assert not ui.exception
    yield ui
    assert not ui.exception


def test_header_identifies_the_tool_without_a_release_number():
    banner = header()
    assert "CodeMate" in banner and "Python 代码审查" in banner
    assert __version__ not in banner


def test_default_screen_reports_only_observed_static_findings(app):
    report = app.session_state["analysis_result"]
    assert report["mode"] == "offline" and report["model_calls"] == 0
    assert not report["executed"] and report["source"] == "order_export.py"
    assert [issue["line"] for issue in report["issues"]] == [5, 11, 14]
    app.pills[0].select("严重 · 1").run()
    assert len(app.session_state["detected_issues"]) == 3  # Filtering keeps the complete report.
    assert "pipeline" not in app.session_state


def test_editor_restores_the_original_and_discards_prior_result(app):
    original = app.session_state["active_code"]
    app.button(key="edit").click().run()
    app.text_area[0].input("total = 1\n").run()
    app.button(key="save_edit").click().run()
    assert app.session_state["analysis_result"]["status"] == "no_findings"
    app.button(key="restore").click().run()
    assert app.session_state["active_code"] == original
    assert app.session_state["analysis_result"] is None
    app.button(key="review").click().run()
    assert len(app.session_state["detected_issues"]) == 3


def test_empty_editor_can_be_cancelled_then_another_example_loaded(app):
    app.button(key="new_document").click().run()
    assert app.button(key="save_edit").disabled
    app.button(key="cancel_edit").click().run()
    assert app.button(key="review").disabled
    app.selectbox(key="selected_example").select("折扣结算").run()
    app.button(key="load_example").click().run()
    assert app.session_state["analysis_result"]["source"] == "simple_demo.py"


def test_online_mode_requires_explicit_submission_and_a_configured_provider(app):
    app.segmented_control(key="mode").select("在线模型").run()
    assert app.button(key="run_live").disabled
    assert "pipeline" not in app.session_state
    app.button(key="load_example").click().run()
    assert app.session_state["analysis_result"] is None


def test_untrusted_markup_is_only_shown_as_text():
    markup = '<img src=x onerror="bad()">'
    issue = CodeSmellItem(line=1, category=markup, severity="HIGH", description=markup,
                          suggestion=markup, snippet=markup)
    for fragment in (file_label(markup + ".py", "a", False), issue_html(issue),
                     code_html(f"print('{markup}')", [issue]),
                     trace_html([{"event": markup, "tool": markup}])):
        assert "<img" not in fragment and "&lt;" in fragment
    assert 'class="cm-row HIGH"' in code_html("print(1)", [issue])


def test_preview_is_bounded_even_for_large_sources():
    html = code_html("value = 1\n" * 505, [])
    assert html.count('class="cm-row ') == 500
    assert "前 500 行" in html


def test_manage_notes_while_offline_without_creating_a_policy(app):
    app.text_input(key="note_text_1").input("金额分支禁止四舍五入")
    app.button(key="pin_requirement").click().run()
    assert app.session_state["review_notes"].items == ("金额分支禁止四舍五入",)
    assert app.session_state["analysis_result"]["model_calls"] == 0
    assert "pipeline" not in app.session_state
    app.button(key="unpin_1").click().run()
    assert app.session_state["review_notes"].items == ()
    app.text_input(key="note_text_1").input("空订单号应被拒绝")
    app.button(key="pin_requirement").click().run()
    app.button(key="load_example").click().run()
    assert app.session_state["review_notes"].items == ()


def test_online_context_and_user_controls_are_local_to_the_open_document(app, monkeypatch):
    from unittest.mock import Mock
    from code_analyzer.core.chat import LLMResponse

    policy = Mock(use_langchain_tools=False)
    policy.chat.return_value = LLMResponse(content='{"summary":"已分析","issues":[]}')
    monkeypatch.setattr("code_analyzer.query.pipeline.live_client", lambda config: policy)
    app.session_state["config"] = Config(api_key="local-fixture", read_environment=False)
    app.segmented_control(key="mode").select("在线模型").run()
    app.text_input(key="note_text_1").input("保留订单行的顺序")
    app.button(key="pin_requirement").click().run()
    assert not policy.chat.called

    def request(text):
        app.text_input(key="prompt_1").input(text)
        app.button(key="run_live").click().run()
        return policy.chat.call_args.kwargs["messages"]

    assert "保留订单行的顺序" in request("退款手续费为五元")[-1]["content"]
    app.session_state["pipeline"].reviewer_agent.memory.max_messages = 4
    request("运单校验")
    message = request("确认退款手续费")
    assert "五元" in message[-1]["content"]
    assert app.session_state["memory_usage"].recalled[0].turn == 1
    assert "五元" not in repr(app.session_state["analysis_result"]["events"])
    app.toggle(key="recall_enabled").set_value(False).run()
    assert "五元" not in repr(request("再次确认退款手续费"))
    app.button(key="reset_memory").click().run()
    assert not app.session_state["chat_messages"]
    assert not app.session_state["review_notes"].items
    assert app.session_state["memory_usage"] is None
    sent = request("审查退款")
    assert len(sent) == 2 and "保留订单行" not in repr(sent)
    assert policy.chat.call_count == 5


def test_invalid_note_is_rejected_without_affecting_the_report(app):
    app.text_input(key="note_text_1").input("token=not-to-store")
    app.button(key="pin_requirement").click().run()
    assert not app.session_state["review_notes"].items
    assert any("密钥" in error.value for error in app.error)
    assert app.session_state["analysis_result"]["model_calls"] == 0


def test_workbench_can_update_pins_and_disambiguate_only_the_active_role(app, monkeypatch):
    from unittest.mock import Mock
    from code_analyzer.core.chat import LLMResponse

    policy = Mock(use_langchain_tools=False)
    policy.chat.return_value = LLMResponse(content='{"summary":"已分析","issues":[]}')
    monkeypatch.setattr("code_analyzer.query.pipeline.live_client", lambda config: policy)
    app.session_state["config"] = Config(api_key="local-fixture", read_environment=False)
    app.segmented_control(key="mode").select("在线模型").run()
    app.text_input(key="note_text_1").input("导出格式必须为 CSV")
    app.button(key="pin_requirement").click().run()
    app.text_input(key="replacement_note").input("导出格式必须为 JSON")
    app.button(key="replace_note").click().run()
    assert app.session_state["review_notes"].items == ("导出格式必须为 JSON",)

    def request(text):
        app.text_input(key="prompt_1").input(text)
        app.button(key="run_live").click().run()
        assert not app.exception
        return repr(policy.chat.call_args.kwargs["messages"])

    request("连接超时为 5 秒")
    request("连接超时为 2 秒")
    assert any("冲突" in item.value for item in app.warning)
    app.selectbox(key="retire_choice").select(1).run()
    app.button(key="retire_turn").click().run()
    assert not app.exception
    sent = request("检查连接超时设置")
    assert "2 秒" in sent and "5 秒" not in sent
    assert "导出格式必须为 JSON" in sent and "导出格式必须为 CSV" not in sent
    app.button(key="reset_memory").click().run()
    assert app.session_state["pipeline"].last_memory is None
    assert policy.chat.call_count == 3
