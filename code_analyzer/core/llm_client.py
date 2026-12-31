"""
LLM 通信客户端：基于主流 Agent 框架 LangChain (langchain-openai) 实现底层驱动。
支持 deepseek-flash 与 deepseek-v4-pro 双模型分级调度，集成指数退避与工具绑定 (bind_tools)。
"""

import json
from typing import List, Dict, Any, Optional, Union
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from openai import APIConnectionError, APITimeoutError, RateLimitError, InternalServerError

from langchain_openai import ChatOpenAI
from langchain_core.messages import BaseMessage

from .chat import LLMResponse
from .config import Config
from .memory import to_langchain_messages


class LLMClient:
    """基于 LangChain ChatOpenAI 的大模型客户端"""

    use_langchain_tools = True

    def __init__(self, config: Optional[Config] = None, model: Optional[str] = None):
        self.config = config or Config.from_env()
        self.model = model or self.config.model_name

        # 初始化底层 LangChain ChatOpenAI 驱动
        self.chat_model = ChatOpenAI(
            model=self.model,
            api_key=self.config.api_key or "sk-placeholder",
            base_url=self.config.base_url,
            timeout=self.config.timeout,
            temperature=self.config.temperature,
            max_retries=0,
        )

    def get_chat_model(self) -> ChatOpenAI:
        """获取底层原生 LangChain ChatOpenAI 实例"""
        return self.chat_model

    @staticmethod
    def _convert_to_langchain_messages(messages: List[Union[Dict[str, Any], BaseMessage]]) -> List[BaseMessage]:
        """将通用消息格式转换为 LangChain BaseMessage 序列"""
        return to_langchain_messages(messages)

    def chat_json(self, messages: list[dict[str, Any]], tools: list[Any] | None = None) -> LLMResponse:
        return self.chat(messages=messages, tools=tools, json_output=True)

    @retry(
        retry=retry_if_exception_type((APIConnectionError, APITimeoutError, RateLimitError, InternalServerError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=6),
        reraise=True,
    )
    def chat(
        self,
        messages: List[Union[Dict[str, Any], BaseMessage]],
        tools: Optional[List[Any]] = None,
        temperature: Optional[float] = None,
        *,
        json_output: bool = False,
    ) -> LLMResponse:
        """
        统一大模型交互入口：基于 LangChain 消息协议与工具绑定执行
        """
        temp = temperature if temperature is not None else self.config.temperature
        model = self.chat_model
        if temp != self.config.temperature:
            model = self.chat_model.copy(update={"temperature": temp})

        # 转换为标准 LangChain 消息
        lc_messages = self._convert_to_langchain_messages(messages)

        # 基于 LangChain bind_tools 动态绑定工具
        if tools:
            runnable = model.bind_tools(tools)
        else:
            runnable = model

        # 执行 LangChain 推理调用
        options = {}
        if json_output and self.model == "deepseek-flash":
            # Keep our tool schemas intact. Passing response_format directly to
            # LangChain selects SDK auto-parsing, which requires strict tools.
            options["extra_body"] = {"response_format": {"type": "json_object"}}
        ai_msg = runnable.invoke(lc_messages, **options)

        if getattr(ai_msg, "invalid_tool_calls", None):
            raise ValueError("模型返回了无法解析的工具调用")
        content = str(ai_msg.content or "")
        standardized_tool_calls: List[Dict[str, Any]] = []

        # 提取 LangChain 格式的 tool_calls
        raw_tool_calls = getattr(ai_msg, "tool_calls", None) or []
        for index, tc in enumerate(raw_tool_calls, start=1):
            call_id = tc.get("id") or f"call_{index}"
            fn_name = tc.get("name", "")
            fn_args = tc.get("args", {})
            if isinstance(fn_args, dict):
                fn_args_str = json.dumps(fn_args, ensure_ascii=False)
            else:
                fn_args_str = str(fn_args)

            standardized_tool_calls.append({
                "id": call_id,
                "type": "function",
                "function": {
                    "name": fn_name,
                    "arguments": fn_args_str,
                },
            })

        return LLMResponse(
            content=content,
            tool_calls=standardized_tool_calls,
            raw_message=ai_msg,
        )
