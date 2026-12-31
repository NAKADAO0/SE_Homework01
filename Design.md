# CodeReviewerAgent 设计文档

## 目标

完成课程要求的简单代码审查 Agent：LLM 调用、角色 Prompt、AST 代码解析、工具集成、循环反馈和 CLI/Web 交互。

## 数据流

```mermaid
flowchart LR
    A[源码或工作区文件] --> B[AST 规则初筛]
    B --> C[按任务选择一个专家 Agent]
    C --> D[在线模型或离线审查策略]
    D --> E{是否有工具调用}
    E -->|是| F[工作区工具 / 可选可信代码执行]
    F --> G[ToolMessage 回填记忆]
    G --> D
    E -->|否| H[最终回答]
    H --> I[审查 JSON 校验及与规则问题去重排序]
    I --> J[统一问题列表、Web 卡片与导出]
```

CLI 使用 `CodeMateAgent` 的模式 Prompt 和相同 LLM/工具实现；Web 直接调用流水线，FastAPI 作为另一个独立入口。Web 不通过 HTTP 调用 FastAPI。四个专家是任务路由角色，不声称并行多 Agent 协作。

## 组件与契约

`ChatPolicy.chat` 接收消息和工具描述，返回统一的 `LLMResponse`。在线适配器使用 LangChain，离线策略只依赖工具定义。离线课堂入口显式关闭环境配置读取，提取可信样例中的 `solve(values)`，通过同一审查角色调用工具，比较实际结果和枚举所有非空区间得到的期望值。

批量在线审查由 `codemate.review.review_file` 负责，只把源文件副本放入临时目录。两条命令在审查前检查报告路径与输入是否引用同一文件。导出模块在目标目录写入临时文件，完成后原子替换。写入失败时保留旧报告。

`Verifier.parse_review` 按原文核对问题行号。布尔值或越界行号会产生警告，源码片段只取自对应行。模型返回的代码片段不会自动替换原文。详见 [回归用例与迭代](docs/ITERATIONS.md)。

`Config` 读取 `.env` 和工作目录；`LLMClient` 用 `ChatOpenAI.bind_tools` 处理模型调用，输出统一 `LLMResponse`。工具注册中心既提供调用入口也提供 LangChain `StructuredTool`，两者均执行相同工作目录策略。

`BaseCodeAgent.run` 维护用户消息、assistant 工具意图和 tool 结果。没有工具调用时完成，否则继续推理，最大轮次后返回失败状态。CLI/Web 保留各自会话记忆，`/clear` 或 Web 清空操作会重置实际记忆。历史以消息窗口截断并移除窗口开头孤立的工具结果；尚无持久化长期记忆和 token 预算。

审查最终输出为 `summary` 和 `issues` 的 JSON 对象。每个问题遵循 `CodeSmellItem`：`line/category/severity/description/suggestion`，模型行号须在源码范围内。无效问题忽略并产生警告；格式失败保留文字回答，说明列表只包含静态线索。去重按行号/类别，排序按 CRITICAL、HIGH、MEDIUM、LOW。

流水线成功输出 `success/task_type/target/issues/warnings/phase1/phase2`。失败包含 `success=false/error/error_type`，可携带静态问题。API 显式区分 code/file_path 并验证只提供一个；模型或轮次失败为 502，输入/语法失败为 400，Pydantic 请求错误为 422。API 使用锁串行处理并清空各专家记忆，防止不同请求之间的数据混入。

## 修复与可靠性

Web 审查只给建议，移除了固定函数名/参数模板和预置购物车代码替换。重构必须提供标记为 `FULL_REFACTORED_CODE` 的完整模块，语法有效、保留模块公开类/函数、不包含 pass/省略号，才能提供用户应用预览。这是初步完整性检查，未证明签名、类方法或业务行为等价。应用后重新审查、测试，不显示“全部已修复”。

AST 规则识别常量零分母以及简单的前置判零/提前 return/raise 防御；重新赋值等会使之前判断失效。它不做完备数据流分析，不保证识别所有控制流、别名、复杂表达式。风险结果必须结合模型和人工确认。

LLM 在连接异常、超时、限流和服务端错误时最多调用三次并指数退避；关闭 SDK 内层重试。鉴权/参数错误不重试。工具未知、参数 JSON 错误、路径越界、执行超时返回明确失败反馈，Agent 可以据此继续推理。

## 安全边界

文件路径 resolve 后必须处于配置工作目录；拒绝凭证和 `.git`，包括经符号链接解析后的越界路径。代码和 pytest 执行默认关闭，仅对可信代码启用。子进程使用环境变量白名单，不继承 API Key；代码片段用临时工作目录和 Python 隔离模式，pytest 保留其测试目录以支持导入。执行超时和 Agent 最大轮次限制提供基本保护，但不能阻止所有子进程后代、内存消耗和文件/网络访问。生产环境运行不可信代码仍需要容器或操作系统级隔离。

打包使用源码与扩展名白名单，跳过符号链接；排除本地凭证、Git、缓存和日志。保留 `.env.example`。

## 验证

运行 `python -m pytest tests/ -q`。覆盖既有功能和审查整改反例；Web 用 Streamlit AppTest 验证失败不会修改源码或标记修复，API 用 TestClient 验证状态码。结果以当前运行输出为准。真实模型演示需要有效配置，独立验证工具调用闭环。
