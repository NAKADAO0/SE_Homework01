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
