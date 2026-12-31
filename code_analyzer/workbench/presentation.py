"""HTML fragments for the workbench. Escape all source and model-controlled text."""

from html import escape
from pathlib import Path

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import PythonLexer

from .. import __version__
from ..schemas.code_types import CodeSmellItem
from ..query.verifier import Verifier

LEVELS = {"CRITICAL": "严重", "HIGH": "高", "MEDIUM": "中", "LOW": "低"}
TITLES = {
    "ZeroDivisionError": "除数可能为零",
    "Resource Leak": "文件可能未关闭",
    "Bare Except": "捕获了所有异常",
    "Silent Exception": "异常被静默忽略",
    "Mutable Default": "多次调用共用默认参数",
    "Long Parameter List": "函数参数过多",
    "Empty Sequence Error": "未处理空序列",
    "SyntaxError": "Python 语法错误",
}


def header() -> str:
    return f"""
    <header class="cm-brand">
      <span class="cm-logo" aria-hidden="true"><i></i></span>
      <strong>CodeMate</strong><span class="cm-divider"></span>
      <span class="cm-subtitle">Python 代码审查</span>
      <span class="cm-version">v{__version__}</span>
    </header>"""


def code_html(source: str, issues: list[CodeSmellItem]) -> str:
    """Color each line with the most severe matching issue, never interpolate raw code."""
    risk = {}
    for item in Verifier.dedup_and_sort(issues):
        if item.line is not None:
            risk.setdefault(item.line, item.severity.value)
    # Keep very long submissions responsive. The editor and download still contain all bytes.
    lines = source.splitlines()
    visible = lines[:500]
    preview = "\n".join(visible)
    if len(preview) > 65536:
        colored = [escape(line) for line in visible]
    else:
        colored = highlight(preview, PythonLexer(stripnl=False, ensurenl=False),
                            HtmlFormatter(nowrap=True)).splitlines()
    rows = []
    for index, line in enumerate(visible, start=1):
        content = colored[index - 1] if index <= len(colored) else escape(line)
        level = risk.get(index, "")
        label = f' title="{LEVELS[level]}风险"' if level else ""
        rows.append(f'<div class="cm-row {level}"{label}><span class="cm-lineno">{index}</span>'
                    f'<span class="cm-text">{content or " "}</span></div>')
    if len(lines) > len(visible):
        rows.append('<div class="cm-more">预览前 500 行。完整文件可在编辑区查看。</div>')
    return '<div class="cm-code" tabindex="0" aria-label="带行号的源码"><div>' + "".join(rows) + "</div></div>"


def file_label(filename: str, text: str, edited: bool) -> str:
    name = escape(Path(filename).name)
    marker = '<span class="cm-edited">已编辑</span>' if edited else ""
    return (f'<div class="cm-file"><span class="cm-py">PY</span><strong>{name}</strong>{marker}'
            f'<span class="cm-meta">{len(text.splitlines())} 行 · UTF-8</span></div>')


def issue_html(item: CodeSmellItem) -> str:
    level = item.severity.value
    title = next((name for token, name in TITLES.items() if f"({token})" in item.category), item.category)
    line = f"第 {item.line} 行" if item.line else "模块"
    snippet = escape((item.snippet or "").strip())
    evidence = f'<code>{snippet}</code>' if snippet else ""
    return (
        f'<article class="cm-issue {level}">'
        f'<div class="cm-title"><span class="cm-severity">{LEVELS[level]}</span>'
        f'<strong>{escape(title)}</strong><span class="cm-meta">{line}</span></div>'
        f'{evidence}<div class="cm-suggestion">{escape(item.suggestion)}</div>'
        f'<details><summary>查看依据</summary><p>{escape(item.description)}</p></details></article>'
    )


def trace_html(events: list[dict]) -> str:
    names = {
        "start": "接收任务", "call_tool": "调用工具", "tool_result": "工具返回",
        "finish": "生成报告", "pipeline_start": "读取源码", "phase1_complete": "完成静态初筛",
        "phase2_dispatch": "选择角色", "pipeline_finish": "完成报告校验",
    }
    parts = []
    for event in events:
        kind = event["event"]
        text = event.get("tool") or event.get("agent_name") or ""
        if kind == "tool_result":
            text = "成功" if event.get("success") else "失败"
        if event.get("iterations"):
            text = f'{event["iterations"]} 轮'
        parts.append(f'<li>{escape(names.get(kind, kind))}<code>{escape(str(text))}</code></li>')
    return '<ol class="cm-trace">' + "".join(parts) + "</ol>"
