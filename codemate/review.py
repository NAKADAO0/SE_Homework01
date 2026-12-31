"""Run a single live review independently of CLI parsing and report output."""

import hashlib
from pathlib import Path
import tempfile
import time

from .agent import CodeMateAgent
from .config import Config
from .evidence import SourceEvidence
from .tools import ToolRegistry, lint_code
from .tools.policy import resolve_workspace_path


def review_file(source: Path, task_file: Path | None = None) -> dict:
    source = source.resolve()
    if source.suffix.lower() != ".py":
        raise ValueError("请选择 Python 源文件。")
    from code_analyzer.query.static_review import MAX_SOURCE_BYTES
    with source.open("rb") as stream:
        contents = stream.read(MAX_SOURCE_BYTES + 1)
    if len(contents) > MAX_SOURCE_BYTES:
        raise ValueError("审查最多接受 256 KiB 的源码")
    requirement = "请审查随附的 Python 提交。"
    task_bytes = None
    if task_file:
        task = task_file.resolve()
        resolve_workspace_path(task, task.parent)
        task_bytes = task.read_bytes()
        requirement = task_bytes.decode("utf-8-sig").strip()
        if not requirement:
            raise ValueError("题面文件为空。")
    config = Config.from_env()
    result = {
        "role": "CodeMateAgent (review)", "mode": "live", "model": config.model_name,
        "source": source.name, "source_sha256": hashlib.sha256(contents).hexdigest(),
        "task_sha256": hashlib.sha256(task_bytes).hexdigest() if task_bytes is not None else None,
        "events": [],
    }
    if not config.has_valid_api_key():
        result.update(status="config_error", report="请先配置模型 API Key。")
        return result

    empty_answer = False

    def observe(event, data):
        nonlocal empty_answer
        if event == "finish":
            empty_answer = data["empty"]
        if event in {"call_tool", "tool_result", "finish", "error", "max_iterations"}:
            result["events"].append({"event": event, **{k: v for k, v in data.items() if k not in ("content", "empty")}})

    # lint_code and the range reader share the same submission, never its parent directory.
    with tempfile.TemporaryDirectory(prefix="codemate-review-") as workspace:
        target = Path(workspace) / source.name
        evidence = SourceEvidence(target, contents)
        target.write_bytes(contents)
        config.workspace_dir = Path(workspace)
        config.allow_execution = False
        registry = ToolRegistry(workspace_dir=workspace)
        registry.register(evidence.read)
        registry.register(lint_code)
        try:
            agent = CodeMateAgent(config=config, tool_registry=registry, mode="review")
        except ImportError as exc:
            result.update(status="config_error", report=f"无法加载在线模型依赖 {exc.name}，请按 requirements.txt 安装。")
            return result
        prompt = f"{requirement}\n\n待审查文件：{source.name}。请先用 read_file 读取完整源码，再给出有行号依据的审查意见和修改建议。"
        start = time.perf_counter()
        answer = agent.run(prompt, on_step=observe)
        proof = evidence.summary()
        status = agent.last_run_status
        if status == "success" and not proof["complete"]:
            status = "incomplete_review"
            answer = f"源码读取不完整，已读取 {proof['lines_read']}/{proof['total_lines']} 行，本次审查未完成。"
        elif status == "success" and empty_answer:
            status = "incomplete_review"
            answer = "模型未提供审查正文，本次审查未完成。"
        result.update(status=status, report=answer, evidence=proof,
                      elapsed_seconds=round(time.perf_counter() - start, 3))
    return result
