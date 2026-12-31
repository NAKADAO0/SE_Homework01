import hashlib
import json
import pytest

from code_analyzer.query.acm_review import main, review_candidate


BAD = """def solve(values):
    best = ending = 0
    for value in values:
        ending = max(0, ending + value)
        best = max(best, ending)
    return best
"""
GOOD = BAD.replace("best = ending = 0", "best = ending = values[0]").replace(
    "in values:", "in values[1:]:"
).replace("max(0,", "max(value,")


def test_single_reviewer_checks_actual_candidate_and_exports(tmp_path, capsys):
    source = tmp_path / "v1.py"
    source.write_text(BAD, encoding="utf-8")
    before = source.read_bytes()
    output = tmp_path / "report.json"
    assert main([str(source), "--report", str(output)]) == 0
    report = json.loads(output.read_text("utf-8"))
    assert source.read_bytes() == before
    assert report["candidate_sha256"] == hashlib.sha256(before).hexdigest()
    assert report["roles"] == ["CodeReviewerAgent"]
    assert report["tools_called"] == ["execute_python_code"]
    assert report["model_calls"] == 0
    assert report["review_only"] is True
    assert report["status"] == "changes_requested"
    assert [(case["expected"], case["actual"]) for case in report["cases"]] == [(9, 9), (-3, 0)]
    assert report["issues"][0]["line"] == 4
    assert "values[0]" in report["issues"][0]["suggestion"]
    assert "[-8, -3, -5]" in capsys.readouterr().out


@pytest.mark.parametrize("source,expected", [(GOOD, [9, -3]), ("def solve(values):\n    return 1\n", [1, 1])])
def test_changed_candidate_changes_actual_values(tmp_path, source, expected):
    path = tmp_path / "changed.py"
    path.write_text(source, encoding="utf-8")
    report = review_candidate(path)
    assert [c["actual"] for c in report["cases"]] == expected
    assert (report["status"] == "probes_passed") == (source == GOOD)
    if source == GOOD:
        assert report["issues"] == []
    else:
        assert "空子段" not in report["issues"][0]["description"]


def test_unrecognized_logic_and_duplicate_definitions_are_not_run(tmp_path):
    path = tmp_path / "untrusted.py"
    marker = tmp_path / "executed"
    dangerous = f"open({str(marker)!r}, 'w')"
    for source in (f"def solve(values):\n    {dangerous}", BAD + GOOD):
        path.write_text(source, encoding="utf-8")
        with pytest.raises(ValueError):
            review_candidate(path)
        assert not marker.exists()


def test_module_entrypoint_is_excluded(tmp_path):
    path = tmp_path / "demo.py"
    path.write_text("raise RuntimeError('module ran')\n" + BAD, encoding="utf-8")
    assert review_candidate(path)["status"] == "changes_requested"


def test_report_cannot_replace_source(tmp_path):
    path = tmp_path / "submission.py"
    path.write_text(BAD, encoding="utf-8")
    assert main([str(path), "--report", str(path)]) == 2
    assert path.read_text(encoding="utf-8") == BAD


def test_nonempty_input_contract_is_scoped_to_the_checked_function(tmp_path):
    from code_analyzer.query.rule_engine import RuleEngine

    source = "def other(values):\n    return values[0]\n" + GOOD
    path = tmp_path / "scoped.py"
    path.write_text(source, encoding="utf-8")
    assert [i["line"] for i in review_candidate(path)["issues"]] == [2]
    assert [i.line for i in RuleEngine().analyze_source(source)["issues"]] == [2, 4]
