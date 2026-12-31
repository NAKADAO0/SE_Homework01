"""
静态规则引擎 (RuleEngine)：通过 AST 遍历与特征扫描进行零 LLM 的 Phase 1 快速代码分析。
检查常见的除零、资源释放、空序列、异常处理和可变默认参数问题。
"""

import ast
from typing import Dict, Any, List, Optional
from ..schemas.code_types import CodeSmellItem, RiskSeverity


def _nonempty_literal(node: ast.expr) -> bool:
    """At least one element must survive unpacking, without evaluating any expression."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(not isinstance(element, ast.Starred) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(key is not None for key in node.keys)
    return isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and bool(node.value)


def _literal_zero(node: ast.expr) -> bool:
    while isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    return (isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float, complex)) and node.value == 0)


def _named_call(node, name):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


class ASTAnalysisVisitor(ast.NodeVisitor):
    def __init__(self, code_lines: Optional[List[str]] = None):
        self.code_lines: List[str] = code_lines or []
        self.functions: List[str] = []
        self.classes: List[str] = []
        self.smells: List[CodeSmellItem] = []
        self.has_zero_division_risk = False
        self._managed_files = set()
        self._safe_divisors = set()

    @staticmethod
    def _key(node):
        if _named_call(node, "len") and len(node.args) == 1 and isinstance(node.args[0], ast.Name):
            return ("length", node.args[0].id)
        return ast.dump(node, include_attributes=False)

    def _guard(self, test):
        """Return divisor keys known nonzero on true/false branches of simple tests."""
        if isinstance(test, ast.Name):
            # For a normal sequence, truthiness also checks its length.
            return {self._key(test), ("length", test.id)}, set()
        if _named_call(test, "len"):
            return {self._key(test)}, set()
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            yes, no = self._guard(test.operand)
            return no, yes
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            left, right = test.left, test.comparators[0]
            if isinstance(right, ast.Constant) and right.value == 0:
                key = self._key(left)
                op = test.ops[0]
                if isinstance(op, ast.Eq):
                    return set(), {key}
                if isinstance(op, ast.NotEq):
                    return {key}, set()
                if isinstance(op, (ast.Gt, ast.Lt)):
                    return {key}, set()
        return set(), set()

    def _visit_block(self, body):
        for statement in body:
            # Assignment/calls may invalidate previous checks. Deliberately conservative.
            invalidates_after = isinstance(statement, (ast.Assign, ast.AugAssign, ast.AnnAssign))
            if isinstance(statement, (ast.Delete, ast.For, ast.While, ast.Try)):
                self._safe_divisors.clear()
            self.visit(statement)
            if invalidates_after:
                self._safe_divisors.clear()

    def visit_If(self, node):
        self.visit(node.test)
        before = set(self._safe_divisors)
        yes, no = self._guard(node.test)
        self._safe_divisors.update(yes)
        self._visit_block(node.body)
        after_body = set(self._safe_divisors)
        self._safe_divisors = before | no
        self._visit_block(node.orelse)
        if node.body and isinstance(node.body[-1], (ast.Return, ast.Raise)):
            # Only the false path continues, including any mutations on it.
            return
        if node.orelse and isinstance(node.orelse[-1], (ast.Return, ast.Raise)):
            self._safe_divisors = after_body
        else:
            self._safe_divisors &= after_body

    def visit_Module(self, node):
        self._visit_block(node.body)

    def _get_snippet(self, lineno: Optional[int]) -> Optional[str]:
        if lineno is not None and 1 <= lineno <= len(self.code_lines):
            return self.code_lines[lineno - 1].strip()
        return None

    def visit_With(self, node: ast.With):
        # A second open on the same line can be outside the context manager.
        for item in node.items:
            if _named_call(item.context_expr, "open"):
                self._managed_files.add(item.context_expr)
            self.visit(item.context_expr)
        self._visit_block(node.body)

    def visit_FunctionDef(self, node: ast.FunctionDef):
        for expression in (node.decorator_list + node.args.defaults +
                           [d for d in node.args.kw_defaults if d is not None]):
            self.visit(expression)
        for argument in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs):
            if argument.annotation:
                self.visit(argument.annotation)
        if node.returns:
            self.visit(node.returns)
        self.functions.append(node.name)
        num_args = len(node.args.posonlyargs) + len(node.args.args) + len(node.args.kwonlyargs)
        if num_args > 6:
            self.smells.append(CodeSmellItem(
                line=node.lineno,
                category="参数过多 (Long Parameter List)",
                severity=RiskSeverity.MEDIUM,
                description=f"函数 '{node.name}' 拥有 {num_args} 个形参，超出可维护性推荐阈值(6个)。",
                suggestion="重构为参数对象 (Parameter Object) 或使用 dataclass 统一封装。",
                snippet=self._get_snippet(node.lineno),
            ))

        # 检查可变默认形参 (Mutable Default Argument)
        for default in node.args.defaults + node.args.kw_defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self.smells.append(CodeSmellItem(
                    line=default.lineno if hasattr(default, "lineno") else node.lineno,
                    category="⚙️ 可变默认参数陷阱 (Mutable Default)",
                    severity=RiskSeverity.MEDIUM,
                    description=f"函数 '{node.name}' 使用了可变容器作为默认参数值，多次调用可能共用同一个容器。",
                    suggestion="建议将默认值设为 None，并在函数体内做动态判断赋值。",
                    snippet=self._get_snippet(default.lineno),
                ))

        before = self._safe_divisors
        self._safe_divisors = set()
        self._visit_block(node.body)
        self._safe_divisors = before

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef):
        self.classes.append(node.name)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        if node.type is None:
            self.smells.append(CodeSmellItem(
                line=node.lineno,
                category="裸 except 异常吞噬 (Bare Except)",
                severity=RiskSeverity.HIGH,
                description="裸 except 也会捕获 KeyboardInterrupt 和 SystemExit，可能阻止程序正常退出。",
                suggestion="只捕获当前操作能处理的异常，并保留错误信息。",
                snippet=self._get_snippet(node.lineno),
            ))
        elif isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"):
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                self.smells.append(CodeSmellItem(
                    line=node.lineno,
                    category="通用异常静默抑制 (Silent Exception)",
                    severity=RiskSeverity.HIGH,
                    description="捕获通用 Exception 并直接执行 pass，隐瞒了真实线上异常故障。",
                    suggestion="至少记录错误日志或抛出业务特定异常，切勿静默吞噬。",
                    snippet=self._get_snippet(node.lineno),
                ))
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp):
        # The numerator is evaluated before the denominator and may mutate it.
        self.visit(node.left)
        formatting = (isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant)
                      and isinstance(node.left.value, (str, bytes)))
        if not formatting and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
            self.has_zero_division_risk = True
            # 检测分母是否为动态变量或 len(...) 计算
            denom = node.right
            is_risky_denom = False
            denom_desc = "动态分母"

            if isinstance(denom, ast.Call) and isinstance(denom.func, ast.Name) and denom.func.id == "len":
                is_risky_denom = True
                denom_desc = "容器长度 len(...)"
            elif isinstance(denom, ast.Name):
                is_risky_denom = True
                denom_desc = f"变量 '{denom.id}'"

            if _literal_zero(denom):
                is_risky_denom = True
                denom_desc = "常量 0"
            if is_risky_denom and self._key(denom) in self._safe_divisors:
                is_risky_denom = False

            if is_risky_denom:
                self.smells.append(CodeSmellItem(
                    line=node.lineno,
                    category="➗ 除零致命风险 (ZeroDivisionError)",
                    severity=RiskSeverity.CRITICAL,
                    description=f"除法或取模使用{denom_desc}，当前路径没有识别到非零检查。",
                    suggestion=("先检查序列是否为空，再计算结果。为无数据的情况约定返回值。"
                                if _named_call(denom, "len") else "计算前检查除数。若为零，返回约定结果或给出明确错误。"),
                    snippet=self._get_snippet(node.lineno),
                ))
        self.visit(node.right)

    def visit_NamedExpr(self, node: ast.NamedExpr):
        self.visit(node.value)
        self._safe_divisors.clear()

    def visit_Call(self, node: ast.Call):
        # Process arguments in order before applying any effects of the call itself.
        self.generic_visit(node)
        # 1. 检测裸 open(...) 句柄未安全关闭
        if isinstance(node.func, ast.Name) and node.func.id == "open":
            if node not in self._managed_files:
                self.smells.append(CodeSmellItem(
                    line=node.lineno,
                    category="📂 资源句柄未安全释放 (Resource Leak)",
                    severity=RiskSeverity.HIGH,
                    description="这次 open 调用没有直接交给 with 管理。若中途抛出异常，请确认所有路径都会关闭文件。",
                    suggestion="用 with open(...) as f 打开文件，退出代码块时自动关闭。",
                    snippet=self._get_snippet(node.lineno),
                ))

        # 2. 检测空序列直接调用 max() / min() 崩溃风险
        elif isinstance(node.func, ast.Name) and node.func.id in ("max", "min"):
            # 如果只有一个参数且未提供 default 关键字参数
            has_default = any(kw.arg == "default" for kw in node.keywords)
            one_arg = len(node.args) == 1
            guarded = (one_arg and isinstance(node.args[0], ast.Name)
                       and ("length", node.args[0].id) in self._safe_divisors)
            if one_arg and not has_default and not guarded and not _nonempty_literal(node.args[0]):
                self.smells.append(CodeSmellItem(
                    line=node.lineno,
                    category="🔍 空序列崩溃风险 (Empty Sequence Error)",
                    severity=RiskSeverity.CRITICAL,
                    description=f"若传入空序列，{node.func.id}() 在没有默认值时会抛出 ValueError。",
                    suggestion="先检查序列是否为空，或通过 default 指定适合业务的返回值。",
                    snippet=self._get_snippet(node.lineno),
                ))

        # Model only standard len and simple sum calls as reads of an ordinary sequence.
        reads_sequence = (_named_call(node, "sum") and len(node.args) == 1
                          and isinstance(node.args[0], ast.Name) and not node.keywords)
        if not (_named_call(node, "len") or reads_sequence):
            self._safe_divisors.clear()


class RuleEngine:
    """静态规则分析引擎"""

    def analyze_source(self, code: str) -> Dict[str, Any]:
        """对代码进行 Phase 1 快速规则解析"""
        if not code or not code.strip():
            return {
                "syntax_valid": False,
                "error": "代码内容为空",
                "functions": [],
                "classes": [],
                "issues": [],
            }

        code_lines = code.splitlines()

        try:
            tree = ast.parse(code)
            # Parsing alone accepts e.g. a module-level return. Compile, never execute.
            compile(tree, "<review>", "exec", dont_inherit=True)
        except SyntaxError as e:
            return {
                "syntax_valid": False,
                "error": f"语法错误: 第 {e.lineno} 行, {e.msg}",
                "functions": [],
                "classes": [],
                "issues": [CodeSmellItem(
                    line=e.lineno,
                    category="语法错误 (SyntaxError)",
                    severity=RiskSeverity.CRITICAL,
                    description=str(e.msg),
                    suggestion="修正代码语法后重新解析。",
                    snippet=code_lines[e.lineno - 1] if e.lineno and e.lineno <= len(code_lines) else None,
                )],
            }

        visitor = ASTAnalysisVisitor(code_lines=code_lines)
        visitor.visit(tree)

        return {
            "syntax_valid": True,
            "error": None,
            "functions": visitor.functions,
            "classes": visitor.classes,
            "issues": visitor.smells,
            "syntax_issues": visitor.smells,
            "has_division": visitor.has_zero_division_risk,
        }
