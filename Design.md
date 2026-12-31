# Python 代码审查 Agent 设计

## 离线审查与文档状态

```mermaid
sequenceDiagram
    participant UI as CLI、Web 或 API
    participant Agent as CodeReviewerAgent
    participant Policy as StaticPolicy
    participant Tool as inspect_python
    UI->>Agent: 检查单份源码快照
    Agent->>Policy: 请求下一步
    Policy-->>Agent: 调用唯一的只读工具
    Agent->>Tool: 解析当前文本
    Tool-->>Agent: 语法、函数、类与问题
    Agent->>Policy: 交还本次工具结果
    Policy-->>UI: 校验并去重后输出报告
```

[静态策略](code_analyzer/query/static_review.py) 复用运行循环，最多两轮。它只注册捕获本次文本的 `inspect_python`，没有路径参数。工具结果按结构校验，工具失败无法生成“无问题”的报告。语法检查使用解析和编译，不执行源码。静态规则对普通序列和内置函数做有限推断，无法判断自定义对象、被重定义的内置函数或所有跨函数副作用。

[文档会话](code_analyzer/workbench/session.py) 分开保存原始字节、当前编辑文本和候选重构。原稿未变时下载保留 BOM 和换行。候选必须对应当前版本，且包含语法有效的完整模块与兼容的公开接口。应用或恢复会清除过期报告。界面只预览前 500 行和最多 40 条筛选后的问题，完整源码和 JSON 可分别下载。

## 在线审查与工具循环

```mermaid
flowchart TD
    U[Web 或 HTTP 请求] --> S[Source 读取源码]
    S --> A[RuleEngine 分析 AST]
    A -->|语法错误| E[返回行号与原因]
    A -->|语法有效| R[为这次任务选择一个角色]
    R --> P[AgentRuntime]
    C[交互或批量 CLI] --> P
    P --> M[策略与会话记忆]
    M -->|请求工具| V[校验整批工具调用]
    V --> T[工作区工具]
    T -->|逐一回填观察| M
    M -->|审查回答| Q[Verifier 核对源码并去重]
    Q --> O[展示或导出]
    M -->|策略错误或超出轮次| E
```

`CodePipeline` 按任务选择审查、解释、生成测试或重构角色。语法错误会在分派前直接返回。工作台直接调用流水线，FastAPI 是独立入口。命令行的交互和在线文件审查通过 `CodeMateAgent` 复用同一个运行循环，批量审查只提供目标文件的临时副本。

## 核心契约

| 组件 | 职责 | 可验证的约束 |
| --- | --- | --- |
| [Source](code_analyzer/query/request.py) | 区分源码与工作区文件，组合任务关注点与静态线索 | UTF-8 文件可带 BOM。提示中只包含工作区相对路径 |
| [AgentRuntime](code_analyzer/core/runtime.py) | 管理策略、工具、事件和轮次 | 在执行前核对整批调用 ID 和参数类型。观察回调接收副本 |
| [ConversationMemory](code_analyzer/core/memory.py) | 保存原始会话，按窗口取出模型消息 | 系统提示保留，窗口起始处孤立的工具结果移除 |
| [ChatPolicy](code_analyzer/core/chat.py) | 统一在线与确定性策略的返回值 | 在线通过 LangChain 绑定工具。离线课堂演示不加载模型 SDK |
| [Verifier](code_analyzer/query/verifier.py) | 依据源码核查结构化问题 | 越界行号和布尔行号不会归入问题列表。格式错误产生警告 |

模型审查回答包含 `summary` 和 `issues`。每条问题按 [CodeSmellItem](code_analyzer/schemas/code_types.py) 校验。问题片段从源码提取，相同行号和分类合并，优先展示严重程度高的问题。规则仅提供静态线索，仍需结合输入与业务约束判断。

## 运行与失败

1. 会话显式参数优先于环境变量，环境变量优先于项目 `.env`。服务的密钥、地址和模型按同一组读取。载入配置不改写进程环境。
2. 在线请求遇到连接异常、超时、限流或服务端错误时最多尝试三次，鉴权失败直接返回。工具名未知或参数 JSON 无效时，工具会返回失败观察供下一轮处理。
3. 所有工具调用必须能连同请求消息一起放入会话窗口。重复 ID、无效调用结构和模型错误会停止当前请求。超过 `max_iterations` 返回独立的失败状态。
4. API 为每次请求创建新会话。交互命令行及 Web 保留各自的会话，用户可以清空。重构结果须通过完整性检查，由用户预览并确认。完整性检查不能证明行为等价。

## 数据边界

默认审查工具不提供文件写入。文件工具限制在工作区，拒绝 `.git` 和本地凭据文件。执行工具默认关闭。仅可对可信代码显式启用，子进程超时不能提供操作系统隔离。课堂演示只提取限定形式的 `solve(values)`，在子进程运行两个可信样例，用非空区间枚举核对期望值。

导出前会检查报告是否指向输入文件，包括硬链接。写入临时文件成功后才替换目标。打包按目录和扩展名白名单选择源码、测试与说明。验收入口见[版本记录](docs/ITERATIONS.md)。
