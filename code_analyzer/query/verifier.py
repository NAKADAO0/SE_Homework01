"""
结果校验与去重聚合器 (Verifier & Dedup)
"""

import json
import re
from typing import List
from ..schemas.code_types import CodeSmellItem, ReviewReport, RiskSeverity


class Verifier:
    """缺陷去重与严重度定级器"""

    SEVERITY_ORDER = {
        RiskSeverity.CRITICAL: 0,
        RiskSeverity.HIGH: 1,
        RiskSeverity.MEDIUM: 2,
        RiskSeverity.LOW: 3,
    }

    @staticmethod
    def parse_review(answer: str, source: str) -> tuple[ReviewReport, list[str]]:
        """Validate the model's structured findings against the submitted source."""
        text = answer.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
                raise ValueError("缺少 issues 数组")
        except ValueError as exc:
            return ReviewReport(summary=answer), [f"无法解析模型的问题列表，已保留原始回答。列表仅包含静态检查结果（{exc}）。"]

        report = ReviewReport(summary=str(data.get("summary", "审查完成")))
        warnings = []
        lines = source.splitlines()
        for item in data["issues"]:
            try:
                # Pydantic's int coercion would turn JSON true into a reference to line 1.
                if isinstance(item, dict) and isinstance(item.get("line"), bool):
                    raise ValueError("行号不能为布尔值")
                issue = CodeSmellItem.model_validate(item)
                if issue.line is None or not 1 <= issue.line <= len(lines):
                    raise ValueError("行号超出源码范围")
                issue.snippet = lines[issue.line - 1].strip()
                issue.fix_code = None
                report.issues.append(issue)
            except (ValueError, TypeError) as exc:
                warnings.append(f"忽略无效审查问题：{exc}")
        return report, warnings

    @classmethod
    def dedup_and_sort(cls, items: List[CodeSmellItem]) -> List[CodeSmellItem]:
        """每个位置和分类保留最严重的一条及其依据。同级保留先出现的记录。"""
        strongest = {}
        for item in items:
            key = (item.line, item.category)
            saved = strongest.get(key)
            if saved is None or cls.SEVERITY_ORDER[item.severity] < cls.SEVERITY_ORDER[saved.severity]:
                strongest[key] = item
        return sorted(strongest.values(), key=lambda issue: (
            cls.SEVERITY_ORDER[issue.severity], issue.line if issue.line is not None else 99999
        ))
