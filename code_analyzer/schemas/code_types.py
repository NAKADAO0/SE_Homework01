"""审查问题、风险等级和审查报告的数据模型。"""

from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class RiskSeverity(str, Enum):
    CRITICAL = "CRITICAL"  # 致命Bug (如 ZeroDivisionError、IndexError、未捕获异常)
    HIGH = "HIGH"          # 高危安全/资源风险 (如文件泄漏、注入、死循环)
    MEDIUM = "MEDIUM"      # 代码中危风险 (如超长函数、过多参数、深层嵌套)
    LOW = "LOW"            # 编码规范与PEP8建议


class CodeSmellItem(BaseModel):
    """代码风险 / 潜在缺陷实体"""
    line: Optional[int] = Field(None, description="问题发生行号")
    category: str = Field(..., description="缺陷分类，如 除零风险/资源泄露/语法错误/参数过多")
    severity: RiskSeverity = Field(RiskSeverity.MEDIUM, description="风险等级")
    description: str = Field(..., description="问题详细分析")
    suggestion: str = Field(..., description="修改或重构建议")
    snippet: Optional[str] = Field(None, description="问题代码切片")
    fix_code: Optional[str] = Field(None, description="推荐修复代码片段")


class ReviewReport(BaseModel):
    """代码审查综合报告"""
    file_path: Optional[str] = Field(None, description="分析的目标文件路径")
    syntax_valid: bool = Field(True, description="语法是否合法")
    summary: str = Field(..., description="整体质量评估摘要")
    issues: List[CodeSmellItem] = Field(default_factory=list, description="代码缺陷与风险列表")
    refactored_code: Optional[str] = Field(None, description="推荐重构后的完整参考代码")
