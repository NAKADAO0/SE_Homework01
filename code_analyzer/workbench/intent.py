"""Pure parsing helpers. Importing these functions never initializes Streamlit."""

import ast
import re

COMMANDS = {
    "review": ("review", "审查", "代码审查", "查错", "审计"),
    "refactor": ("refactor", "重构", "代码重构", "优化", "改写"),
    "test": ("test", "测试", "生成测试", "单测", "pytest"),
    "explain": ("explain", "解释", "代码解释", "讲解", "复杂度"),
}
KEYWORDS = {
    "test": ("测试", "单测", "pytest", "用例", "test case", "覆盖率"),
    "refactor": ("重构", "优化结构", "坏味道", "解耦", "设计模式", "提高可读性", "消除冗余", "代码重写"),
    "explain": ("解释", "讲解", "复杂度", "执行流程", "怎么运行", "什么意思", "代码逻辑", "原理"),
}


def parse_user_intent_and_prompt(text: str) -> tuple[str, str, bool]:
    request = text.strip()
    lower = request.lower()
    if lower in ("/", "/?", "/help", "/帮助", "帮助", "help", "指南"):
        return "help", "", True
    if lower.startswith("/"):
        parts = request[1:].split(maxsplit=1)
        for task, aliases in COMMANDS.items():
            if parts and parts[0].lower() in aliases:
                return task, parts[1] if len(parts) > 1 else "", False
    for task, signals in KEYWORDS.items():
        if any(signal in lower for signal in signals):
            return task, request, False
    return "review", request, False


def extract_pasted_code(text: str) -> str | None:
    if not text:
        return None
    fenced = re.search(r"```(?:python|py)?[ \t]*\n(.*?)```", text, re.DOTALL | re.I)
    if fenced:
        return fenced[1].strip() or None
    if "\n" not in text:
        return None
    try:
        tree = ast.parse(text.strip())
    except (SyntaxError, RecursionError):
        return None
    if any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                             ast.Import, ast.ImportFrom, ast.Assign, ast.For)) for node in tree.body):
        return text.strip()
    return None


def _public_api(tree: ast.Module) -> dict:
    """Compare call signatures, class methods and function kinds, not implementations."""
    keys = {}

    def add(nodes, prefix=""):
        for node in nodes:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.name.startswith("_") and node.name != "__init__":
                continue
            name = prefix + node.name
            if isinstance(node, ast.ClassDef):
                keys[name] = "class"
                add(node.body, name + ".")
            else:
                args = node.args
                keys[name] = (
                    type(node), len(args.posonlyargs), tuple(a.arg for a in args.args),
                    tuple(a.arg for a in args.kwonlyargs), len(args.defaults),
                    tuple(d is not None for d in args.kw_defaults),
                    bool(args.vararg), bool(args.kwarg),
                )
    add(tree.body)
    return keys


def extract_best_refactored_code(answer: str, original_code: str) -> str | None:
    """Only make a marked module available for manual review. Never execute it."""
    try:
        required = _public_api(ast.parse(original_code))
    except (SyntaxError, RecursionError):
        return None
    blocks = re.findall(r"```python[ \t]*\n(.*?)```", answer, flags=re.DOTALL | re.I)
    for block in reversed(blocks):
        candidate = block.strip()
        if not candidate or candidate.splitlines()[0].strip() not in (
            "# FULL_REFACTORED_CODE", "# REFACTORED_FULL_CODE"
        ):
            continue
        try:
            tree = ast.parse(candidate)
            compile(tree, "<preview>", "exec", dont_inherit=True)
        except (SyntaxError, RecursionError, ValueError):
            continue
        actual = _public_api(tree)
        if not tree.body or any(actual.get(key) != sig for key, sig in required.items()):
            continue
        if any(isinstance(n, ast.Pass) or (isinstance(n, ast.Constant) and n.value is Ellipsis)
               for n in ast.walk(tree)):
            continue
        return candidate
    return None
