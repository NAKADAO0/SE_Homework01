"""Branch facts for ordinary numbers and sequences. No evaluation of user code."""

import ast
import operator

# (quantity, variable, excluded value) means the path rules out that value.
Fact = tuple[str, str, int | float]
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}


def named_call(node, name):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def nonempty_literal(node):
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(not isinstance(element, ast.Starred) for element in node.elts)
    if isinstance(node, ast.Dict):
        return any(key is not None for key in node.keys)
    return isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and bool(node.value)


def number(node, depth=0):
    """Fold only small literal expressions, never calls or overloaded operators."""
    if depth > 8:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, complex)):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = number(node.operand, depth + 1)
        if value is not None:
            return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = number(node.left, depth + 1), number(node.right, depth + 1)
        if all(isinstance(v, int) and v.bit_length() <= 63 for v in (left, right)):
            return _OPS[type(node.op)](left, right)
    return None


def key(node, excluded=0):
    if isinstance(node, ast.Name):
        return "value", node.id, excluded
    if named_call(node, "len") and len(node.args) == 1 and isinstance(node.args[0], ast.Name):
        return "length", node.args[0].id, excluded
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        # Reduce a single shift such as n - 1 to the corresponding n != 1 check.
        amount = number(node.right)
        if isinstance(amount, int) and not isinstance(node.left, ast.BinOp):
            offset = amount if isinstance(node.op, ast.Sub) else -amount
            return key(node.left, excluded + offset)
        amount = number(node.left)
        if isinstance(amount, int) and not isinstance(node.right, ast.BinOp):
            value = amount - excluded if isinstance(node.op, ast.Sub) else excluded - amount
            return key(node.right, value)
    return None


def risky(node, known: set[Fact]) -> bool:
    fixed = number(node)
    if fixed is not None:
        return fixed == 0
    fact = key(node)
    if fact and (fact in known or (fact[0] == "length" and fact[2] < 0)):
        return False
    if named_call(node, "len") and len(node.args) == 1 and nonempty_literal(node.args[0]):
        return False
    return isinstance(node, (ast.Name, ast.BinOp)) or named_call(node, "len")


def _compare(test):
    left, right = test.left, test.comparators[0]
    op = type(test.ops[0])
    if number(left) is not None:
        left, right = right, left
        op = {ast.Gt: ast.Lt, ast.Lt: ast.Gt, ast.GtE: ast.LtE, ast.LtE: ast.GtE}.get(op, op)
    value = number(right)
    if not isinstance(value, (int, float)) or key(left) is None:
        return set(), set()
    if op is ast.Eq:
        return set(), {key(left, value)}
    if op is ast.NotEq:
        return {key(left, value)}, set()
    # Which branch would a zero take? Only the opposite branch proves nonzero.
    predicates = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}
    if op in predicates:
        if predicates[op](0, value):
            return set(), {key(left)}
        return {key(left)}, set()
    return set(), set()


def guard(test) -> tuple[set[Fact], set[Fact]]:
    """Facts guaranteed on the true and false paths of a test."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        yes, no = guard(test.operand)
        return no, yes
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        return _compare(test)
    if isinstance(test, ast.BoolOp):
        # A later call or assignment may invalidate an earlier operand's fact.
        combined = set()
        conjunction = isinstance(test.op, ast.And)
        for part in test.values:
            if any(isinstance(n, ast.NamedExpr) or
                   (isinstance(n, ast.Call) and not named_call(n, "len")) for n in ast.walk(part)):
                combined.clear()
            combined.update(guard(part)[0 if conjunction else 1])
        return (combined, set()) if conjunction else (set(), combined)
    fact = key(test)
    if isinstance(test, ast.Name):
        return {fact, ("length", test.id, 0)}, set()
    return ({fact} if fact else set()), set()
