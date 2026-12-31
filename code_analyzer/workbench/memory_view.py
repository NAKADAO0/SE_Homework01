"""Document-scoped, opt-in memory controls. No model or filesystem access."""

from pathlib import Path

import streamlit as st

from ..core.notes import MAX_NOTES, ReviewNotes, document_scope
from ..core.recall import MAX_NOTE_CHARS
from .session import active_bytes, clear_memory


def _pins(state, secret):
    notes = state.review_notes
    st.caption("同一文件的在线任务共享固定要求。更换或编辑源码后清空。")
    for number, item in enumerate(notes.items, 1):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.text(f"{number}. {item}")
            if st.button("移除", key=f"unpin_{number}", help=f"移除第 {number} 条要求"):
                notes.forget(number)
                st.rerun()
    if len(notes.items) < MAX_NOTES:
        with st.form("pin_form", clear_on_submit=True, border=False):
            text = st.text_input("固定一条要求", placeholder="例如，空订单返回空列表",
                                 max_chars=MAX_NOTE_CHARS, key=f"note_text_{state.document_epoch}")
            if st.form_submit_button("固定要求", key="pin_requirement", type="primary"):
                try:
                    notes.add(text, secret=secret)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.rerun()
    st.caption(f"已固定 {len(notes.items)} / {MAX_NOTES} 条。请勿填写源码或密钥。")


def _usage(state):
    st.toggle("检索更早的相关要求", key="recall_enabled")
    st.caption("仅检索同一角色在当前文件中的旧要求。关闭后仍保留最近对话和固定要求。")
    usage = state.memory_usage
    if usage is None:
        st.caption("本文件还没有已完成的在线任务。")
        return
    st.text(f"上次在线任务 · 带入最近 {usage.recent_turns} 轮对话、"
            f"{usage.pinned_count} 条固定要求、{len(usage.recalled)} 条早期要求")
    for hit in usage.recalled:
        st.text(f"第 {hit.turn} 轮 · {hit.text}")


def _portable(state, secret):
    scope = document_scope(state.active_file_name, active_bytes(state))
    notes = state.review_notes
    st.caption("仅导出固定要求与文件指纹。重新打开同名且内容一致的文件时，可手动恢复。")
    st.download_button("导出固定要求", data=notes.export(scope) if notes.items else b"",
                       file_name=f"{Path(state.active_file_name).stem}-notes.json",
                       mime="application/json", icon=":material/download:", key="save_notes",
                       disabled=not notes.items, on_click="ignore")
    upload = st.file_uploader("选择要求文件", type=["json"], max_upload_size=1,
                              key=f"notes_file_{state.document_epoch}_{state.notes_epoch}")
    if upload is None:
        return
    try:
        preview = ReviewNotes.decode(upload.getvalue(), scope, secret=secret)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.caption("请先核对以下内容。导入将替换当前固定要求。")
    for index, text in enumerate(preview.items, 1):
        st.text(f"{index}. {text}")
    if st.button("确认导入并替换", key="import_notes", type="primary"):
        notes.replace(preview)
        state.notes_epoch += 1
        st.rerun()


def memory_controls(state):
    if not state.active_code or state.editing:
        return
    secret = getattr(state.get("config"), "api_key", "")
    with st.popover("审查记忆", icon=":material/bookmarks:", key="review_memory"):
        st.caption("固定要求仅用于在线任务。本地静态审查不读取这些要求。")
        pins, usage, files = st.tabs(["固定要求", "带入记录", "导入与导出"])
        with pins:
            _pins(state, secret)
        with usage:
            _usage(state)
        with files:
            _portable(state, secret)
        if st.button("清除会话记忆", key="reset_memory", icon=":material/delete_sweep:",
                     disabled=not (state.review_notes.items or state.chat_messages or state.get("pipeline"))):
            clear_memory(state)
            st.rerun()
