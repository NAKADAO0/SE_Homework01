"""Small paired examples check both silent misses and overconfident warnings."""

import pytest

from code_analyzer.query.static_review import review_bytes


def findings(body):
    source = "def f(xs, ys, n):\n    " + body.replace("\n", "\n    ")
    report = review_bytes(source.encode())
    assert report.syntax_valid
    return [x.category for x in report.issues]


@pytest.mark.parametrize("expr", [
    "sum(xs) / len(xs) if xs else 0", "0 if not xs else max(xs)",
    "min(xs) if 0 < len(xs) else 0", "10 / n if n else 0", "n and 10 / n",
    "not xs or xs[0]", "xs[-1] if len(xs) >= 1 else None",
    "100 / (n - 1) if n != 1 else 0", "100 / (n - 1) if n - 1 else 0",
    "100 / (1 + n) if n != -1 else 0", "10 / (3 - 1)", "10 / (len(xs) + 1)",
    "xs[::n] if n else []", "xs[::2]", "xs[::-1]", "xs[:0]", "[4][0]",
    "xs and xs[0]", "0 if len(xs) == 0 else xs[-1]",
])
def test_guarded_expression_does_not_raise_an_issue(expr):
    assert findings("return " + expr) == []


@pytest.mark.parametrize("expr, category", [
    ("100 / (n - 1)", "ZeroDivisionError"), ("3 // (2 - 2)", "ZeroDivisionError"),
    ("n % (len(xs) - 1)", "ZeroDivisionError"),
    ("100 / (n - 1) if n else 0", "ZeroDivisionError"),
    ("100 / (n - 1) if n != 2 else 0", "ZeroDivisionError"),
    ("3 / n if not n else 0", "ZeroDivisionError"),
    ("sum(xs) / len(xs) if ys else 0", "ZeroDivisionError"),
    ("xs[0]", "IndexError"), ("xs[-1]", "IndexError"),
    ("[][0]", "IndexError"), ("xs[0] if ys else 0", "IndexError"),
    ("xs[::0]", "SliceStep"), ("xs[::n]", "SliceStep"), ("xs[::n - 1]", "SliceStep"),
    ("n and xs[0]", "IndexError"), ("max(xs) if ys else 0", "Empty Sequence"),
])
def test_unguarded_use_survives_unrelated_checks(expr, category):
    assert any(category in name for name in findings("return " + expr))


@pytest.mark.parametrize("body", [
    "divisor = 2\nreturn n / divisor",
    "divisor: int = -2\nreturn n / divisor",
    "if n == 1: return 0\nreturn 1 / (n - 1)",
    "if not xs: return None\nreturn xs[0]",
    "if len(xs) <= 0: return None\nreturn xs[0]",
    "xs = [4, 5]\nreturn xs[0]",
    "if xs and n:\n    return xs[0] / n",
])
def test_nonzero_and_nonempty_facts(body):
    assert not findings(body)


@pytest.mark.parametrize("body", [
    "d = 2\nd = n\nreturn 1 / d",
    "d = 2\nif xs: d = 0\nreturn 1 / d",
    "d = 2\nd -= 2\nreturn 1 / d",
    "if n == 1: return 0\nn = 1\nreturn 1 / (n - 1)",
    "if xs:\n    xs.clear()\n    return xs[0]",
    "if xs:\n    xs = []\n    return xs[0]",
    "if xs: return 0\nreturn xs[0]",
    "if n:\n    def inner(n):\n        return 1 / n\n    return inner(0)",
    "if n: return (lambda n: 1 / n)(0)",
    "value = xs[0] if xs else 0\nreturn xs[0]",
])
def test_changes_or_nested_scope_invalidate_the_proof(body):
    assert findings(body)


@pytest.mark.parametrize("body", [
    "d = 0\nfor x in xs:\n    d = 1\nreturn 1 / d",
    "d = 0\nwhile n:\n    d = 1\n    break\nreturn 1 / d",
    "d = 0\ntry:\n    d = 1\nexcept TypeError:\n    d = 2\nfinally:\n    d = 0\nreturn 1 / d",
    "n = 2\nreturn [1 / n for n in xs]",
    "n = 2\nreturn (1 / n for n in xs)",
    "n = 2\nreturn [1 / (n - 1) for n in xs]",
    "if xs:\n    xs[0:1] = []\n    return xs[0]",
    "if n:\n    n = 0\n    return 1 / n",
    "if n:\n    return 1 / (n * 0)",
])
def test_local_facts_do_not_outlive_the_path_that_produced_them(body):
    assert findings(body)


@pytest.mark.parametrize("body", [
    "if n:\n    other = 1\n    return 1 / n",
    "x = 2\ny = 3\nreturn 10 / x + 20 / y",
    "if n != 1 and xs:\n    return xs[0] / (n - 1)",
    "return [1 / value for value in xs if value]",
    "return sum(1 / x for x in xs if x)",
])
def test_local_checks_remain_effective_in_their_own_scope(body):
    assert not findings(body)
