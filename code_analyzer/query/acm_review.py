"""Offline CSES 1643 review using CodePipeline and the project's execution tool."""

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path

from ..core.config import Config
from ..core.chat import LLMResponse
from ..report_io import check_report_path, export_report
from .pipeline import CodePipeline
from .rule_engine import RuleEngine


CASES = {"public_sample": [-1, 3, -2, 5, 3, -5, 2, 2], "all_negative": [-8, -3, -5]}
NONEMPTY_FIX = (
    "用 best = ending = values[0] 初始化；从 values[1:] 开始遍历，"
    "用 ending = max(value, ending + value) 更新非空后缀，随后更新 best。"
)


def is_integer_expression(node, locals_):
    """Recognize arithmetic on integers, never on the input container."""
    match node:
        case ast.Constant(value=n):
            return type(n) is int and abs(n) <= 10**9
        case ast.Name(id=name):
            return name in locals_
        case ast.Subscript(value=ast.Name(id="values"), slice=ast.Constant(value=0)):
            return True
        case ast.BinOp(left=a, op=ast.Add() | ast.Sub(), right=b):
            return is_integer_expression(a, locals_) and is_integer_expression(b, locals_)
        case ast.Call(func=ast.Name(id="max" | "min"), args=[a, b], keywords=[]):
            return is_integer_expression(a, locals_) and is_integer_expression(b, locals_)
    return False


def checked_function(source):
    """Extract only solve(values), limited to a single scan over the input."""
    functions = [node for node in ast.parse(source).body
                 if isinstance(node, ast.FunctionDef) and node.name == "solve"]
    if len(functions) != 1:
        raise ValueError("演示需要唯一的顶层函数 solve(values)。")
    fn = functions[0]
    if (ast.unparse(fn.args) != "values" or fn.decorator_list or fn.returns
            or getattr(fn, "type_params", None) or len(list(ast.walk(fn))) > 240):
        raise ValueError("该函数超出单次扫描演示支持的 solve(values) 范围。")
    local_names = set()

    def add_local(node):
        if not isinstance(node, ast.Name) or node.id in {"values", "max", "min"}:
            raise ValueError("演示仅支持赋值到局部整数变量。")
        local_names.add(node.id)

    def check_assignment(stmt):
        if not isinstance(stmt, ast.Assign) or not is_integer_expression(stmt.value, local_names):
            raise ValueError("演示仅支持整数赋值、加减运算和 min/max。")
        for target in stmt.targets:
            add_local(target)

    loop_seen = False
    for stmt in fn.body[:-1]:
        if not isinstance(stmt, ast.For):
            check_assignment(stmt)
            continue
        if loop_seen or stmt.orelse or ast.unparse(stmt.iter) not in {"values", "values[1:]"}:
            raise ValueError("演示仅支持一次遍历 values 或 values[1:]。")
        loop_seen = True
        add_local(stmt.target)
        for child in stmt.body:
            check_assignment(child)
    last = fn.body[-1]
    if not isinstance(last, ast.Return) or not is_integer_expression(last.value, local_names):
        raise ValueError("演示需要返回一个整数表达式。")
    return fn


def expected_sum(values):
    return max(sum(values[left:right]) for left in range(len(values))
               for right in range(left + 1, len(values) + 1))


class OfflineReviewPolicy:
    """A deterministic tool policy plugged into the actual reviewer's message loop."""

    def __init__(self, function):
        self.function = function
        self.cases = []

    def chat(self, messages, tools=None):
        message = messages[-1]
        if message["role"] != "tool":
            harness = (ast.unparse(self.function) + "\nimport json\n"
                       + f"print(json.dumps([solve(v) for v in {list(CASES.values())!r}]))")
            return LLMResponse(tool_calls=[{
                "id": "check-nonempty", "type": "function",
                "function": {"name": "execute_python_code", "arguments": {"code": harness, "timeout": 5}},
            }])
        try:
            actuals = json.loads(message["content"])
        except ValueError as error:
            raise ValueError("候选函数未返回有效运行结果。") from error
        if (not isinstance(actuals, list) or len(actuals) != len(CASES)
                or any(type(value) is not int for value in actuals)):
            raise ValueError("执行工具返回了不完整的整数结果。")
        for (label, values), actual in zip(CASES.items(), actuals):
            expected = expected_sum(values)
            self.cases.append(dict(id=label, input=values, expected=expected, actual=actual, passed=actual == expected))
        failed = [case for case in self.cases if not case["passed"]]
        issues = []
        if failed:
            case = failed[0]
            description = f"输入 {case['input']}，候选返回 {case['actual']}，非空区间枚举得到 {case['expected']}。"
            line = self.function.body[-1].lineno
            suggestion = "检查以当前位置为结尾的非空连续子数组的状态定义，并用该反例复核。"
            zero_clamp = next((node for node in ast.walk(self.function)
                               if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                               and node.func.id == "max" and isinstance(node.args[0], ast.Constant)
                               and node.args[0].value == 0), None)
            if case["id"] == "all_negative" and case["actual"] == 0 and zero_clamp:
                line = zero_clamp.lineno
                description += " max(0, …) 允许清空后缀，使空子段的和 0 进入答案。"
                suggestion = NONEMPTY_FIX
            issues.append(dict(line=line, category="非空最大子段和", severity="HIGH",
                               description=description, suggestion=suggestion))
        summary = f"{len(self.cases) - len(failed)}/{len(self.cases)} 组审查探针通过。"
        return LLMResponse(content=json.dumps(dict(summary=summary, issues=issues), ensure_ascii=False))


def review_candidate(path):
    path = Path(path)
    if path.suffix.lower() != ".py" or path.stat().st_size > 128 * 1024:
        raise ValueError("请选择小于等于 128 KiB 的 Python 演示源码。")
    raw = path.read_bytes()
    source = raw.decode("utf-8-sig")
    policy = OfflineReviewPolicy(checked_function(source))
    config = Config(workspace_dir=str(path.parent), allow_execution=True, read_environment=False)
    pipeline = CodePipeline(config=config, llm=policy)
    # CSES 1643 guarantees n >= 1 only for the input to this entry point.
    pipeline.rule_engine = RuleEngine(nonempty_parameters=frozenset({(policy.function.lineno, "values")}))
    events = []
    result = pipeline.run_pipeline(source, task_type="review", source_kind="code",
                                   on_step=lambda event, data: events.append((event, data)))
    if not result["success"]:
        raise ValueError(result["error"])
    return {
        "project": "SE_Homework01", "task": "CSES 1643", "mode": "offline_deterministic",
        "source": path.name, "candidate_sha256": hashlib.sha256(raw).hexdigest(),
        "roles": [data["agent"] for event, data in events if event == "phase2_dispatch"],
        "tools_called": [data["tool"] for event, data in events if event == "call_tool"],
        "model_calls": 0, "review_only": True, "scope": "solve(values)",
        "oracle": "exhaustive_nonempty_intervals", "cases": policy.cases,
        "status": "probes_passed" if all(case["passed"] for case in policy.cases) else "changes_requested",
        "summary": result["phase2"]["report"], "issues": result["issues"],
    }


def add_arguments(parser):
    parser.add_argument("source", type=Path, help="包含 solve(values) 的 UTF-8 Python 文件")
    parser.add_argument("--report", type=Path, help="导出本次审查的 UTF-8 JSON 报告")


def handle(args):
    try:
        if args.report:
            if args.report.suffix.lower() != ".json":
                raise ValueError("请选择与候选源码不同的 .json 报告路径。")
            check_report_path(args.report, args.source)
        report = review_candidate(args.source)
        if args.report:
            export_report(report, args.report)
    except (OSError, SyntaxError, ValueError) as error:
        print(f"审查失败 · {error}", file=sys.stderr)
        return 2
    print("SE_Homework01 · CSES 1643 最大子段和 · 单角色审查")
    print("CodeReviewerAgent | 离线确定性策略 | 模型调用 0 | 交付审查意见")
    for case in report["cases"]:
        label = "通过" if case["passed"] else "失败"
        print(f"  [{label}] {case['id']} {case['input']}  期望 {case['expected']}，实得 {case['actual']}")
    print(report["summary"])
    for issue in report["issues"]:
        print(f"  L{issue['line']}  {issue['snippet']}\n  {issue['description']}\n  建议 · {issue['suggestion']}")
    if args.report:
        print(f"报告 · {args.report}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    return handle(parser.parse_args(argv))
