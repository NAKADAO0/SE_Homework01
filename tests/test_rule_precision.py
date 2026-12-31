"""Regression examples for evidence used in live and offline reviews."""

import pytest

from code_analyzer.query.rule_engine import RuleEngine


def findings(source, rule):
    result = RuleEngine().analyze_source(source)
    assert result["syntax_valid"]
    return [item for item in result["issues"] if rule in item.category]


def test_with_manages_only_the_call_in_its_context_expression():
    code = "with open('in') as f: out = open('out', 'w')\n"
    leaks = findings(code, "Resource Leak")
    assert len(leaks) == 1 and leaks[0].line == 1
    assert not findings("with open('in') as f, open('out') as g: pass", "Resource Leak")


@pytest.mark.parametrize("expr", [
    "max([1, 2])", "min((x,))", "min({1: 'one'})", "max({1})", "min('abc')", "min(b'a')",
    "max([*items, first])", "min(items, default=None)", "max(1, 2)",
])
def test_known_nonempty_inputs_do_not_report_empty_sequence_errors(expr):
    assert not findings(expr, "Empty Sequence Error")


@pytest.mark.parametrize("expr", ["min([])", "max(())", "min('')", "max([*seq])", "min({**data})", "max(xs)"])
def test_empty_or_unknown_collections_still_need_a_check(expr):
    assert findings(expr, "Empty Sequence Error")


@pytest.mark.parametrize("expr", ["5 / -0", "7 // +0.0", "4 % -0", "3 / 0j"])
def test_signed_zeroes_are_not_silently_accepted(expr):
    assert findings(expr, "ZeroDivisionError")


def test_a_nonzero_guard_for_a_number_does_not_prove_a_sequence_is_nonempty():
    assert findings("if values != 0:\n    x = 1 / len(values)", "ZeroDivisionError")


def test_a_checked_empty_sequence_does_not_make_mean_fail():
    source = "def average(values):\n    if not values: return None\n    return 1 / len(values)\n"
    assert not findings(source, "ZeroDivisionError")
    changed = source.replace("return 1", "values.clear()\n    return 1")
    assert findings(changed, "ZeroDivisionError")


def test_formatting_is_not_integer_modulo():
    assert not findings("'hello %s' % name", "ZeroDivisionError")
    assert findings("value % count", "ZeroDivisionError")


def test_common_mean_guard_only_suppresses_the_matching_sequence():
    base = "def mean(xs, ys):\n    if not xs: return None\n    return sum(xs) / len({})"
    assert not findings(base.format("xs"), "ZeroDivisionError")
    assert findings(base.format("ys"), "ZeroDivisionError")


def test_call_arguments_are_evaluated_before_the_callee_can_mutate_values():
    assert not findings("if y: print(1 / y)", "ZeroDivisionError")
    assert findings("if y: print(update(), 1 / y)", "ZeroDivisionError")


def test_assignment_expression_cannot_reuse_an_old_divisor_check():
    code = "if y: result = (y := 0) / y"
    assert findings(code, "ZeroDivisionError")


def test_a_guarded_min_call_still_checks_the_correct_input():
    assert not findings("if xs: print(min(xs))", "Empty Sequence Error")
    assert findings("if xs: print(min(ys))", "Empty Sequence Error")
    assert findings("if xs: print(xs.clear(), min(xs))", "Empty Sequence Error")
