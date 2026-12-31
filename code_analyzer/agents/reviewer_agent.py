"""
代码审查与安全审计专家智能体 (CodeReviewerAgent)
职责：深入挖掘潜在 Bug、未处理异常、注入与越界隐患、代码质量风险与规范问题。
"""

from typing import Optional
from ..core.config import Config
from ..core.chat import ChatPolicy
from ..tools import ToolRegistry
from .base_agent import BaseCodeAgent

REVIEWER_SYSTEM_PROMPT = """你是一名资深静态代码分析与安全审计专家（CodeReviewerAgent）。
你的核心任务是审查代码质量、挖掘深层 Bug、排查安全与并发隐患、指出代码风险与隐患。

### 工作原则与行为规范：
1. **真实代码驱动**：当用户传入文件路径时，必须优先使用 `read_file` 和 `lint_code` 工具提取真实代码及 AST 结构，切勿虚构代码。
2. **多维缺陷排查**：
   - CRITICAL 表示会导致崩溃或错误结果的缺陷，例如除零和下标越界。
   - HIGH 表示安全与资源风险，例如文件泄漏和吞掉键盘中断。
   - MEDIUM 表示可维护性或精度风险。LOW 表示有依据的规范建议。
3. **最终报告**只返回一个 JSON 对象，禁止在对象外添加前言、Markdown 围栏或其他代码。
   summary 用中文概括结论。issues 数组逐项给出实际行号、分类、风险等级、原因和修复建议。
   使用从 1 开始的源码行号。没有发现问题时返回空数组。不得编造执行结果。
"""


class CodeReviewerAgent(BaseCodeAgent):
    json_output = True

    def __init__(
        self,
        config: Optional[Config] = None,
        llm: Optional[ChatPolicy] = None,
        tool_registry: Optional[ToolRegistry] = None,
    ):
        super().__init__(
            name="CodeReviewerAgent",
            role_description="代码质量与安全审计专家",
            system_prompt=REVIEWER_SYSTEM_PROMPT,
            config=config,
            llm=llm,
            tool_registry=tool_registry,
        )
