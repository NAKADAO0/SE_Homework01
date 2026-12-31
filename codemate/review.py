"""Run a single live review independently of CLI parsing and report output."""

import hashlib
from pathlib import Path
import tempfile
import time

from .agent import CodeMateAgent
from .config import Config
from .tools import ToolRegistry, lint_code, read_file
from .tools.policy import resolve_workspace_path


def review_file(source: Path, task_file: Path | None = None) -> dict:
    source = source.resolve()
    if source.suffix.lower() != ".py":
        raise ValueError("请选择 Python 源文件。")
    contents = source.read_bytes()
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

    def observe(event, data):
        if event in {"call_tool", "tool_result", "finish", "error", "max_iterations"}:
            result["events"].append({"event": event, **{k: v for k, v in data.items() if k != "content"}})

    # 仅把原提交交给审查工具，独立判题与同目录下的其他运行记录保持盲测。
    with tempfile.TemporaryDirectory(prefix="codemate-review-") as workspace:
        (Path(workspace) / source.name).write_bytes(contents)
        config.workspace_dir = Path(workspace)
        config.allow_execution = False
        registry = ToolRegistry(workspace_dir=workspace)
        registry.register(read_file)
        registry.register(lint_code)
        try:
            agent = CodeMateAgent(config=config, tool_registry=registry, mode="review")
        except ImportError as exc:
            result.update(status="config_error", report=f"无法加载在线模型依赖 {exc.name}，请按 requirements.txt 安装。")
            return result
        prompt = f"{requirement}\n\n待审查文件：{source.name}。请读取文件后给出审查意见和修改建议。"
        start = time.perf_counter()
        answer = agent.run(prompt, on_step=observe)
        result.update(status=agent.last_run_status, report=answer,
                      elapsed_seconds=round(time.perf_counter() - start, 3))
    return result
