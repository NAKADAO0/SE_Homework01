"""Shared JSON output for the two batch review commands."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def check_report_path(report: Path, *inputs: Path | None) -> None:
    """Reject an input alias before running a potentially costly review."""
    for source in inputs:
        if source is None:
            continue
        if report.resolve() == source.resolve() or (report.exists() and report.samefile(source)):
            raise ValueError("报告路径与输入文件不能相同。")


def export_report(result: dict, report: Path | None) -> str:
    """Return exactly the JSON sent to stdout and atomically replace a requested file."""
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if report is None:
        return encoded
    report.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=report.parent, delete=False)
    try:
        with temp:
            temp.write(encoded + "\n")
        os.replace(temp.name, report)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return encoded
