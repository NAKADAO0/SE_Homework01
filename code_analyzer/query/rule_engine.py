"""
静态规则引擎 (RuleEngine)：通过 AST 遍历与特征扫描进行零 LLM 的 Phase 1 快速代码分析。
检查常见的除零、资源释放、空序列、异常处理和可变默认参数问题。
"""

import ast
from typing import Dict, Any, List, Optional
from ..schemas.code_types import CodeSmellItem, RiskSeverity
from .guards import Fact, guard, key, named_call, nonempty_literal, number, risky


# Source-specific entry facts, keyed by function definition line and parameter name.
NonemptyParameters = frozenset[tuple[int, str]]


class ASTAnalysisVisitor(ast.NodeVisitor):
    def __init__(self, code_lines: Optional[List[str]] = None, *,
                 nonempty_parameters: NonemptyParameters = frozenset()):
        self.nonempty_parameters = nonempty_parameters
        self.code_lines: List[str] = code_lines or []
        self.functions: List[str] = []
        self.classes: List[str] = []
        self.smells: List[CodeSmellItem] = []
        self.has_zero_division_risk = False
        self._managed_files = set()
        self._safe_divisors: set[Fact] = set()

    def _visit_uncertain(self, node):
        # A loop may run zero times and a handler may never be entered.
        self._safe_divisors.clear()
        self.generic_visit(node)
        self._safe_divisors.clear()

    visit_For = visit_AsyncFor = visit_While = _visit_uncertain
    visit_Try = visit_TryStar = visit_Match = _visit_uncertain
    visit_Delete = visit_AugAssign = _visit_uncertain

    def _visit_comprehension(self, node):
        for part in node.generators:
            self.visit(part.iter)
            self._assign(part.target, None)
            for condition in part.ifs:
                self.visit(condition)
                self._safe_divisors.update(guard(condition)[0])
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self._safe_divisors.clear()

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _visit_comprehension

    def _assign(self, target, value):
        if not isinstance(target, ast.Name):
            self._safe_divisors.clear()
            return
        self._safe_divisors = {fact for fact in self._safe_divisors if fact[1] != target.id}
        if number(value) not in (None, 0):
            self._safe_divisors.add(key(target))
        if nonempty_literal(value):
            self._safe_divisors.add(("length", target.id, 0))

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)
            self._assign(target, node.value)

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        self._assign(node.target, node.value)

    def visit_Lambda(self, node):
        self.visit(node.args)
        before = self._safe_divisors
        self._safe_divisors = set()
        self.visit(node.body)
        self._safe_divisors = before

    def visit_IfExp(self, node):
        self.visit(node.test)
        yes, no = guard(node.test)
        before = self._safe_divisors.copy()
        self._safe_divisors.update(yes)
        self.visit(node.body)
        after_body = self._safe_divisors
        self._safe_divisors = before | no
        self.visit(node.orelse)
        self._safe_divisors &= after_body

    def visit_BoolOp(self, node):
        initial = self._safe_divisors.copy()
        for value in node.values:
            self.visit(value)
            initial.intersection_update(self._safe_divisors)
            yes, no = guard(value)
            self._safe_divisors.update(yes if isinstance(node.op, ast.And) else no)
        self._safe_divisors = initial

    def visit_If(self, node):
        self.visit(node.test)
        before = set(self._safe_divisors)
        yes, no = guard(node.test)
        self._safe_divisors.update(yes)
        for stmt in node.body:
            self.visit(stmt)
        after_body = set(self._safe_divisors)
        self._safe_divisors = before | no
        for stmt in node.orelse:
            self.visit(stmt)
        if node.body and isinstance(node.body[-1], (ast.Return, ast.Raise)):
            # Only the false path continues, including any mutations on it.
            return
        if node.orelse and isinstance(node.orelse[-1], (ast.Return, ast.Raise)):
            self._safe_divisors = after_body
        else:
            self._safe_divisors &= after_body

    def visit_Module(self, node):
        for stmt in node.body:
            self.visit(stmt)

    def _get_snippet(self, lineno: Optional[int]) -> Optional[str]:
        if lineno is not None and 1 <= lineno <= len(self.code_lines):
            return self.code_lines[lineno - 1].strip()
        return None

    def visit_With(self, node: ast.With):
        # A second open on the same line can be outside the context manager.
        for item in node.items:
            if named_call(item.context_expr, "open"):
                self._managed_files.add(item.context_expr)
            self.visit(item.context_expr)
        for stmt in node.body:
            self.visit(stmt)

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
        self._safe_divisors = {
            ("length", arg.arg, 0)
            for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            if (node.lineno, arg.arg) in self.nonempty_parameters
        }
        for stmt in node.body:
            self.visit(stmt)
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
            denom = node.right
            if risky(denom, self._safe_divisors):
                if named_call(denom, "len"):
                    denom_desc = "容器长度 len(...)"
                elif isinstance(denom, ast.Name):
                    denom_desc = f"变量 '{denom.id}'"
                elif number(denom) == 0:
                    denom_desc = "常量 0"
                else:
                    denom_desc = "可能为零的表达式"
                self.smells.append(CodeSmellItem(
                    line=node.lineno,
                    category="➗ 除零致命风险 (ZeroDivisionError)",
                    severity=RiskSeverity.CRITICAL,
                    description=f"除法或取模使用{denom_desc}，当前路径没有识别到非零检查。",
                    suggestion=("先检查序列是否为空，再计算结果。为无数据的情况约定返回值。"
                                if named_call(denom, "len") else "计算前检查除数。若为零，返回约定结果或给出明确错误。"),
                    snippet=self._get_snippet(node.lineno),
                ))
        self.visit(node.right)

    def visit_NamedExpr(self, node: ast.NamedExpr):
        self.visit(node.value)
        self._assign(node.target, node.value)

    def visit_Subscript(self, node):
        self.generic_visit(node)
        index, value = node.slice, node.value
        if isinstance(index, ast.Slice):
            if index.step is None or not risky(index.step, self._safe_divisors):
                return
            category = "切片步长可能为零 (SliceStep)"
            reason = "步长为 0 时切片会抛出 ValueError。"
            suggestion = "检查步长不为零，保留负步长表示反向切片。"
        elif (number(index) in (0, -1) and isinstance(value, (ast.Name, ast.List, ast.Tuple))
              and not nonempty_literal(value)):
            if isinstance(value, ast.Name) and ("length", value.id, 0) in self._safe_divisors:
                return
            category = "空序列下标访问 (IndexError)"
            reason = "如果这里是序列且可能为空，直接访问首尾元素会越界。"
            suggestion = "先判断序列非空，再取首尾元素。"
        else:
            return
        self.smells.append(CodeSmellItem(
            line=node.lineno, category=category, severity=RiskSeverity.HIGH,
            description=reason, suggestion=suggestion, snippet=self._get_snippet(node.lineno),
        ))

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
                       and ("length", node.args[0].id, 0) in self._safe_divisors)
            if one_arg and not has_default and not guarded and not nonempty_literal(node.args[0]):
                self.smells.append(CodeSmellItem(
                    line=node.lineno,
                    category="🔍 空序列崩溃风险 (Empty Sequence Error)",
                    severity=RiskSeverity.CRITICAL,
                    description=f"若传入空序列，{node.func.id}() 在没有默认值时会抛出 ValueError。",
                    suggestion="先检查序列是否为空，或通过 default 指定适合业务的返回值。",
                    snippet=self._get_snippet(node.lineno),
                ))

        # Model only standard len and simple sum calls as reads of an ordinary sequence.
        reads_sequence = (named_call(node, "sum") and len(node.args) == 1
                          and isinstance(node.args[0], ast.Name) and not node.keywords)
        if not (named_call(node, "len") or reads_sequence):
            self._safe_divisors.clear()


class RuleEngine:
    """静态规则分析引擎"""

    def __init__(self, *, nonempty_parameters: NonemptyParameters = frozenset()):
        self.nonempty_parameters = nonempty_parameters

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

        visitor = ASTAnalysisVisitor(code_lines=code_lines, nonempty_parameters=self.nonempty_parameters)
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
