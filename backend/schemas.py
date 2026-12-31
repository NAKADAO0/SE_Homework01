"""
Backend 请求与响应数据契约 (Pydantic)
"""

from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from code_analyzer.query.static_review import MAX_SOURCE_BYTES


class CodeAnalyzeRequest(BaseModel):
    code: Optional[str] = Field(None, description="源代码内容字符串")
    file_path: Optional[str] = Field(None, description="目标代码文件路径")
    instructions: str = Field("", description="本次审查关注点", max_length=4096)
    task_type: Literal["review", "test", "refactor", "explain"] = "review"

    @model_validator(mode="after")
    def validate_source(self):
        if (self.code is None) == (self.file_path is None):
            raise ValueError("code 和 file_path 必须且只能提供一个")
        if not (self.code if self.code is not None else self.file_path).strip():
            raise ValueError("输入不能为空")
        return self


class StaticReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1, max_length=MAX_SOURCE_BYTES, description="需要本地审查的 Python 源码")


class CommonResponse(BaseModel):
    code: int = Field(200, description="状态码")
    message: str = Field("success", description="状态说明")
    data: Optional[Dict[str, Any]] = Field(None, description="业务数据")
