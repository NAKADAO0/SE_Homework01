"""Streamlit controls. Domain checks and document transitions live outside the view."""

from difflib import unified_diff
import json
from pathlib import Path

import streamlit as st

from ..core.config import Config
from ..query.pipeline import CodePipeline
from .intent import extract_pasted_code, parse_user_intent_and_prompt
from .presentation import LEVELS, code_html, file_label, header, issue_html, trace_html
from .session import (EXAMPLES, SAMPLES, active_bytes, apply_preview, clear_document,
                      initialize, load_document, process_pending, set_editor_text)
from .style import CSS

TASK_NAMES = {"自动识别": "auto", "审查": "review", "解释": "explain", "测试": "test", "重构": "refactor"}
LOCAL, ONLINE = "本地静态审查", "在线模型"


def _queue(state, *, offline=True, task="review", prompt=""):
    state.pending_task = {"offline": offline, "task_type": task, "prompt": prompt}
    st.rerun()


def _load(state, name, data):
    try:
        load_document(state, name, data)
    except ValueError as exc:
        st.error(str(exc))
        return
    if state.mode == LOCAL:
        _queue(state)
    st.rerun()


def _sources(state):
    with st.popover("载入文件", icon=":material/folder_open:", disabled=state.editing):
        st.caption("选择 UTF-8 编码的 .py 文件，最多 256 KiB。")
        upload = st.file_uploader("上传源码", type=["py"], label_visibility="collapsed", max_upload_size=1,
                                  key=f"upload_{state.document_epoch}")
        if upload is not None and st.button("打开上传文件", key="open_upload", width="stretch"):
            _load(state, upload.name, upload.getvalue())
        st.divider()
        selection = st.selectbox("内置样例", list(EXAMPLES), key="selected_example")
        if st.button("载入样例", key="load_example", width="stretch"):
            name = EXAMPLES[selection]
            _load(state, name, (SAMPLES / name).read_bytes())
        if st.button("新建空白文件", key="new_document", width="stretch"):
            clear_document(state)
            st.rerun()


def _settings(state):
    if state.get("config") is None:
        try:
            state.config = Config.from_env()
        except ValueError as exc:
            st.error(str(exc))
            return False
    config = state.config
    with st.popover("模型设置", icon=":material/tune:"):
        st.caption("密钥只保留在本次会话。切换模型会重置对话。")
        st.text(f"服务地址  {config.base_url}")
        model = st.text_input("模型名称", value=config.model_name, key="model_name")
        key = st.text_input("API Key", type="password", key="session_key",
                            placeholder="已配置，留空保留当前值" if config.has_valid_api_key() else "尚未配置")
        execute = st.toggle("允许执行可信代码", value=config.allow_execution, key="allow_execution")
        st.caption("执行工具使用本机子进程。请只对可信源码开启。")
        if st.button("保存模型设置", key="save_settings"):
            if not model.strip():
                st.error("模型名称不能为空。")
            else:
                config.model_name = model.strip()
                config.api_key = key.strip() or config.api_key
                config.allow_execution = execute
                state.pipeline = CodePipeline(config=config)
                state.chat_messages = []
                state.error = None
                st.rerun()
    return config.has_valid_api_key()


def _controls(state):
    with st.container(horizontal=True, vertical_alignment="center", key="controls"):
        mode = st.segmented_control("审查方式", [LOCAL, ONLINE], default=LOCAL, required=True,
                                    label_visibility="collapsed", key="mode")
        online = mode == ONLINE
        st.space("stretch")
        _sources(state)
        if online:
            ready = _settings(state)
        if not state.editing and st.button("编辑代码", icon=":material/edit:", key="edit"):
            state.editing = True
            st.rerun()
        if not online and not state.editing:
            if st.button("开始审查", type="primary", key="review", icon=":material/play_arrow:",
                         disabled=not state.active_code.strip()):
                _queue(state)
    if online and not state.editing:
        with st.container(key="online"):
            st.caption("在线任务会把源码和要求发给所选服务。支持 /审查、/解释、/重构 和 /测试。")
            if not ready:
                st.info("请在模型设置中填写密钥，或切回本地静态审查。")
            a, b, c = st.columns([1.3, 4, 1.15], vertical_alignment="bottom")
            selection = a.selectbox("任务类型", list(TASK_NAMES), key="task_kind")
            prompt = b.text_input("具体要求", placeholder="例如，检查空订单列表的处理逻辑",
                                  max_chars=4096, key=f"prompt_{state.document_epoch}")
            if c.button("运行任务", type="primary", key="run_live", width="stretch",
                        disabled=not ready or not state.active_code.strip()):
                task, text, help_requested = parse_user_intent_and_prompt(prompt)
                pasted = extract_pasted_code(prompt)
                if pasted:
                    _load(state, "pasted.py", pasted.encode("utf-8"))
                elif help_requested:
                    st.info("选择一个任务类型，输入希望模型关注的内容，再运行任务。")
                else:
                    if TASK_NAMES[selection] != "auto":
                        task, text = TASK_NAMES[selection], prompt
                    _queue(state, offline=False, task=task, prompt=text)


def _editor(state):
    draft = st.text_area("编辑 Python 源码", value=state.active_code, height=405,
                         key=f"draft_{state.document_epoch}", placeholder="在这里粘贴 Python 代码…",
                         label_visibility="collapsed")
    with st.container(horizontal=True):
        if st.button("取消", key="cancel_edit"):
            state.editing = False
            st.rerun()
        st.space("stretch")
        label = "保存并审查" if state.mode == LOCAL else "保存编辑"
        if st.button(label, type="primary", key="save_edit", disabled=not draft.strip()):
            try:
                set_editor_text(state, draft)
            except ValueError as exc:
                st.error(str(exc))
                return
            if state.mode == LOCAL:
                _queue(state)
            st.rerun()


def _source_panel(state):
    changed = state.active_code != state.baseline_code
    with st.container(key="source"):
        st.html(file_label(state.active_file_name, state.active_code, changed))
        if state.editing:
            _editor(state)
            return
        if state.active_code:
            st.html(code_html(state.active_code, state.detected_issues))
        else:
            st.info("载入 Python 文件，或点击编辑代码粘贴源码。")
        with st.container(horizontal=True, vertical_alignment="center"):
            st.download_button("下载源码", data=active_bytes(state), file_name=state.active_file_name,
                               mime="text/x-python", on_click="ignore", key="save_source",
                               icon=":material/download:", disabled=not state.active_code)
            st.space("stretch")
            if st.button("恢复原稿", icon=":material/undo:", disabled=not changed, key="restore"):
                set_editor_text(state, state.baseline_code)
                st.rerun()
    if state.thought_steps:
        with st.expander("审查过程", icon=":material/account_tree:"):
            st.html(trace_html(state.thought_steps))
            if state.analysis_result:
                st.caption("本次源码的 SHA-256")
                st.code(state.analysis_result["source_sha256"], language=None)
    if state.chat_messages:
        with st.expander("会话记录", icon=":material/history:"):
            for message in state.chat_messages:
                st.caption(message["request"] or message["task"])
                st.markdown(message["answer"])
            if st.button("清除会话记忆", key="reset_memory"):
                state.pipeline.reset()
                state.chat_messages = []
                st.rerun()


def _preview(state):
    if not state.refactored_code:
        st.warning("没有可供应用的完整模块。请核对公开接口与语法。")
        return
    diff = unified_diff(state.active_code.splitlines(), state.refactored_code.splitlines(),
                        fromfile="当前版本", tofile="重构预览", lineterm="")
    st.code("\n".join(diff), language="diff", wrap_lines=True)
    st.caption("只检查了语法和部分接口，业务行为仍需复测。应用只会改变当前编辑区。")
    if st.button("应用到编辑区", key="apply_refactor", disabled=state.editing):
        apply_preview(state)
        st.rerun()


def _issue_list(state):
    issues = state.detected_issues
    if not issues:
        if state.last_task == "review":
            st.info("当前报告没有列出问题。仍需用实际输入验证功能。")
        return
    counts = {level: sum(item.severity.value == level for item in issues) for level in LEVELS}
    options = ["全部"] + [f"{LEVELS[key]} · {n}" for key, n in counts.items() if n]
    selected = st.pills("筛选风险等级", options, default="全部", required=True, label_visibility="collapsed",
                        key=f"severity_{state.document_epoch}")
    shown = [i for i in issues if selected in (None, "全部")
             or LEVELS[i.severity.value] == selected.split(" · ")[0]]
    st.html("".join(issue_html(item) for item in shown[:40]))
    if len(shown) > 40:
        st.caption("显示前 40 条，完整记录可下载 JSON 报告。")


def _result_panel(state):
    with st.container(key="findings"):
        report = state.analysis_result
        count = len(state.detected_issues)
        badge = f'<span class="cm-count">{count}</span>' if report and not state.editing else ""
        mode = ("本地静态检查" if report["mode"] == "offline" else "在线模型") if report else ""
        st.html(f'<div class="cm-heading">审查结果{badge}<span class="cm-meta">{mode}</span></div>')
        if state.editing:
            st.info("保存编辑后即可查看当前版本的审查结果。")
            return
        if state.error:
            st.error(state.error)
            return
        if not report:
            st.caption("当前版本尚未审查。运行后将在这里显示行号、风险依据与修改建议。")
            return
        if report["mode"] == "offline":
            st.caption("仅分析源码结构，未运行程序，也未调用在线模型。")
        else:
            st.markdown(report["summary"])
            for warning in report.get("warnings", []):
                st.warning(warning)
            if state.last_task == "refactor":
                _preview(state)
        _issue_list(state)
        st.download_button("导出 JSON 报告", data=json.dumps(report, ensure_ascii=False, indent=2),
                           mime="application/json", icon=":material/download:", key="save_report",
                           file_name=f"{Path(state.active_file_name).stem}-review.json",
                           width="stretch", on_click="ignore")


def main():
    st.set_page_config(page_title="CodeMate · Python 代码审查", layout="wide")
    st.html(CSS)
    state = st.session_state
    first_run = "active_code" not in state
    initialize(state)
    if first_run:
        sample = EXAMPLES["订单导出"]
        load_document(state, sample, (SAMPLES / sample).read_bytes())
        state.pending_task = {"offline": True}
    if state.pending_task:
        with st.spinner("正在分析当前版本…"):
            process_pending(state)
    st.html(header())
    _controls(state)
    source, results = st.columns([1.28, 1], gap="medium")
    with source:
        _source_panel(state)
    with results:
        _result_panel(state)
