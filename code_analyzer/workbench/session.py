"""Document lifecycle for one browser tab. All mutations stay in session memory."""

from collections.abc import MutableMapping
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..core.config import Config
from ..core.notes import ReviewNotes
from ..query.pipeline import CodePipeline
from ..query.static_review import MAX_SOURCE_BYTES, review_bytes
from ..schemas.code_types import CodeSmellItem
from .intent import extract_best_refactored_code

State = MutableMapping[str, Any]
SAMPLES = Path(__file__).resolve().parents[2] / "samples"
EXAMPLES = {
    "订单导出": "order_export.py", "折扣结算": "simple_demo.py",
    "购物车": "demo_shopping_cart.py", "异常处理": "buggy_code.py",
    "数学函数": "math_utils.py",
}


def initialize(state: State) -> None:
    for key, default in {
        "active_file_name": "snippet.py", "baseline_code": "", "active_code": "",
        "reviewed": False, "detected_issues": [], "fixed_risk_ids": set(),
        "analysis_result": None, "refactored_code": None, "preview_base": None,
        "error": None, "chat_messages": [], "pending_task": None, "editing": False,
        "document_epoch": 0, "last_task": None, "thought_steps": [],
        "review_notes": ReviewNotes(), "notes_epoch": 0, "memory_usage": None, "recall_enabled": True,
    }.items():
        state.setdefault(key, default)


def _invalidate(state: State) -> None:
    state.update(reviewed=False, detected_issues=[], fixed_risk_ids=set(), analysis_result=None,
                 error=None, refactored_code=None, preview_base=None, thought_steps=[], last_task=None)


def _replace(state: State, text: str) -> None:
    _invalidate(state)
    state.update(active_code=text, editing=False, pending_task=None,
                 document_epoch=state.get("document_epoch", 0) + 1)
    clear_memory(state)


def clear_memory(state: State) -> None:
    state["chat_messages"] = []
    state["memory_usage"] = None
    state["review_notes"].clear()
    state["notes_epoch"] += 1
    if state.get("pipeline") is not None:
        state["pipeline"].reset()


def load_document(state: State, name: str, raw: bytes) -> None:
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("请选择不超过 256 KiB 的 Python 源文件。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("请先将文件保存为 UTF-8 编码。") from None
    if not text.strip() or "\0" in text:
        raise ValueError("请提供非空的 Python 文本。")
    filename = Path(name.replace("\\", "/")).name
    if not filename.lower().endswith(".py"):
        raise ValueError("请选择 .py 文件。")
    _replace(state, text)
    state.update(active_file_name=filename, baseline_code=text, original_bytes=raw)


def set_editor_text(state: State, text: str) -> None:
    if len(text.encode("utf-8")) > MAX_SOURCE_BYTES or "\0" in text:
        raise ValueError("编辑内容应为 256 KiB 以内的 Python 文本。")
    if text != state["active_code"]:
        _replace(state, text)
    state["editing"] = False


def active_bytes(state: State) -> bytes:
    if state.get("original_bytes") is not None and state["active_code"] == state["baseline_code"]:
        return state["original_bytes"]
    return state["active_code"].encode("utf-8")


def apply_preview(state: State) -> None:
    if not state["refactored_code"] or state.get("preview_base") != state["active_code"]:
        raise ValueError("源码已改变，需重新生成重构预览。")
    set_editor_text(state, state["refactored_code"])


def clear_document(state: State) -> None:
    _replace(state, "")
    state.update(active_file_name="snippet.py", baseline_code="", original_bytes=b"", editing=True)


def _run_online(state: State, task: str, prompt: str) -> dict:
    if state.get("config") is None:
        state["config"] = Config.from_env()
    config = state["config"]
    if not config.has_valid_api_key():
        raise ValueError("请先配置在线模型，或选择本地静态审查。")
    if state.get("pipeline") is None:
        state["pipeline"] = CodePipeline(config, notes=state["review_notes"])
    state["pipeline"].recall_enabled = state["recall_enabled"]

    def capture(event, payload):
        # Exclude raw arguments, model prompts and tool output from event exports.
        keys = ("agent_name", "iteration", "iterations", "tool", "success", "call_id")
        state["thought_steps"].append({"event": event, **{k: payload[k] for k in keys if k in payload}})

    response = state["pipeline"].run_pipeline(
        state["active_code"], task_type=task, source_kind="code", instructions=prompt, on_step=capture,
    )
    if not response["success"]:
        raise ValueError(response["error"])
    response.update(mode="live", source=state["active_file_name"], events=state["thought_steps"],
                    source_sha256=sha256(active_bytes(state)).hexdigest(),
                    summary=response["phase2"]["report"], syntax_valid=True)
    return response


def process_pending(state: State) -> None:
    request = state.get("pending_task")
    if not request:
        return
    state["pending_task"] = None
    _invalidate(state)
    task, prompt = request.get("task_type", "review"), request.get("prompt", "")
    try:
        if request.get("offline"):
            report = review_bytes(active_bytes(state), state["active_file_name"])
            result = report.model_dump(mode="json", exclude_none=True)
            state["thought_steps"] = result["events"]
        else:
            result = _run_online(state, task, prompt)
            state["memory_usage"] = state["pipeline"].last_context
            state["chat_messages"].append({"task": task, "request": prompt, "answer": result["summary"]})
    except (OSError, ValueError, ImportError) as error:
        state["error"] = str(error)
        return
    state.update(analysis_result=result, last_task=task,
                 reviewed=task == "review" and result["syntax_valid"],
                 detected_issues=[CodeSmellItem.model_validate(i) for i in result["issues"]])
    if task == "refactor":
        preview = extract_best_refactored_code(result["summary"], state["active_code"])
        if preview is not None:
            state.update(refactored_code=preview, preview_base=state["active_code"])
