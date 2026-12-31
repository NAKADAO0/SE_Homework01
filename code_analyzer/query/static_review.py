"""Review a single in-memory Python snapshot with a deterministic tool policy."""

from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..agents import CodeReviewerAgent
from ..core.chat import LLMResponse
from ..core.config import Config
from ..schemas.code_types import CodeSmellItem
from ..tools import ToolRegistry, tool
from .rule_engine import RuleEngine
from .verifier import Verifier

MAX_SOURCE_BYTES = 256 * 1024


class ReviewEvent(BaseModel):
    event: Literal["start", "call_tool", "tool_result", "finish"]
    tool: str | None = None
    success: bool | None = None
    iterations: int | None = None


class Scan(BaseModel):
    syntax_valid: bool
    functions: list[str]
    classes: list[str]
    issues: list[CodeSmellItem]


class StaticReview(Scan):
    source: str
    source_sha256: str
    status: Literal["changes_requested", "no_findings", "syntax_error"]
    summary: str
    events: list[ReviewEvent]
    mode: Literal["offline"] = "offline"
    role: Literal["CodeReviewerAgent"] = "CodeReviewerAgent"
    model_calls: Literal[0] = 0
    executed: Literal[False] = False


def _snapshot_tools(code: str) -> ToolRegistry:
    """The policy can only ask to inspect the supplied text, never a path."""
    registry = ToolRegistry(allow_execution=False)

    @tool(description="仅检查当前提交的 Python 语法与 AST 风险，不执行代码。")
    def inspect_python() -> str:
        result = RuleEngine().analyze_source(code)
        return Scan.model_validate(result).model_dump_json()

    registry.register(inspect_python)
    return registry


class StaticPolicy:
    """Plan a single AST check, then summarize only the observed results."""

    def __init__(self):
        self.scan: Scan | None = None

    def chat(self, messages, tools=None) -> LLMResponse:
        last = messages[-1]
        if last["role"] == "user":
            return LLMResponse(tool_calls=[{
                "id": "inspect-source", "type": "function",
                "function": {"name": "inspect_python", "arguments": {}},
            }])
        if last.get("role") != "tool" or last.get("tool_call_id") != "inspect-source":
            raise ValueError("缺少本次静态检查的工具反馈")
        scan = Scan.model_validate_json(last["content"])
        scan.issues = Verifier.dedup_and_sort(scan.issues)
        self.scan = scan
        if not scan.syntax_valid:
            summary = "语法检查失败，请先修正语法再复查。"
        elif scan.issues:
            summary = f"静态检查发现 {len(scan.issues)} 条风险线索，请逐项核对。"
        else:
            summary = "静态规则未发现风险线索，仍需验证业务行为。"
        return LLMResponse(content=summary + "本次未执行源码。")


def review_bytes(raw: bytes, filename: str = "snippet.py") -> StaticReview:
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("离线审查最多接受 256 KiB 的源码")
    try:
        code = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("请使用 UTF-8 编码的 Python 源文件") from None
    if not code.strip() or "\0" in code:
        raise ValueError("源码不能为空或包含空字符")

    events = []

    def observe(event, data):
        if event in ("start", "call_tool", "tool_result", "finish"):
            events.append(ReviewEvent(event=event, tool=data.get("tool"),
                                      success=data.get("success"), iterations=data.get("iterations")))

    policy = StaticPolicy()
    agent = CodeReviewerAgent(
        config=Config(read_environment=False, max_iterations=2, allow_execution=False),
        llm=policy, tool_registry=_snapshot_tools(code),
    )
    summary = agent.run("仅报告当前 Python 源码的静态线索。", on_step=observe)
    if agent.last_run_status != "success" or policy.scan is None:
        raise ValueError("静态检查工具未返回完整结果，请检查源码规模与嵌套深度")
    scan = policy.scan
    status = "changes_requested" if scan.issues else "no_findings"
    return StaticReview(
        source=Path(filename).name, source_sha256=sha256(raw).hexdigest(),
        status=status if scan.syntax_valid else "syntax_error",
        summary=summary, events=events, **scan.model_dump(),
    )


def review_file(path: Path) -> StaticReview:
    source = path.resolve(strict=True)
    if source.suffix.lower() != ".py" or not source.is_file():
        raise ValueError("请选择 Python 源文件")
    with source.open("rb") as stream:
        return review_bytes(stream.read(MAX_SOURCE_BYTES + 1), source.name)
