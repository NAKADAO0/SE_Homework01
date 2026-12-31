# Python 代码审查 Agent 设计

## 离线审查与文档状态

```mermaid
sequenceDiagram
    autonumber
    participant In as 审查入口
    participant Run as 审查 Agent
    participant Policy as StaticPolicy
    participant Tool as inspect_python
    In->>Run: 传入请求，绑定只读源码快照
    Run->>Policy: 第一轮，提交审查任务
    Policy-->>Run: 请求检查当前快照
    Run->>Tool: 校验参数后调用工具
    Tool-->>Run: 语法、函数、类和风险行
    Run->>Policy: 第二轮，带入工具结果
    Policy-->>Run: 校验结果、去重并生成摘要
    Run-->>In: 返回摘要与执行状态
    In->>In: 核对结果并组装报告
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

### 在线命令行如何确认读完了文件

以 `python cli.py review samples/simple_demo.py --json` 为例，下图展开一次带有分段读取的批量审查。需要有效的模型配置。模型提出读取请求，工具注册表在本机执行请求，运行循环通过会话记忆把结果送回下一轮。模型可以同时请求多个工具，整批参数通过校验后才开始执行。

```mermaid
sequenceDiagram
    autonumber
    participant C as 终端
    participant CLI as 批量入口
    participant A as CodeMateAgent
    participant M as 会话记忆
    participant L as 在线模型
    participant E as 读取工具
    C->>CLI: review 文件名
    CLI->>E: 绑定本次文件的路径和字节
    CLI->>A: 提交文件名与审查要求
    A->>M: 记录本次问题
    loop 模型请求读取且未达到轮次上限
        A->>M: 取当前上下文
        M-->>A: 历史消息和工具反馈
        A->>L: 发送消息与可用工具
        L-->>A: 请求 read_file 和行范围
        A->>E: 校验后读取对应行
        E-->>A: 返回带行号的文本并记录范围
        A->>M: 按调用 ID 保存反馈
    end
    M-->>A: 下一轮上下文包含工具反馈
    A->>L: 请求审查结论
    L-->>A: 返回不再调用工具的回答
    A-->>CLI: 正文和运行状态
    CLI->>E: 核对读取覆盖率
    E-->>CLI: 总行数、覆盖行数和读取区间
    alt 已读全文且正文非空
        CLI-->>C: success
    else 覆盖不完整或正文为空
        CLI-->>C: incomplete_review
    end
```

图中展示的是模型正常返回的路径。若参数校验失败、模型调用报错或轮次耗尽，入口保留相应失败状态。对一份 15 行的文件，先读取 1 到 10 行，再读取 8 到 12 行，实际只覆盖 12 行。此时即使模型已经给出审查意见，也不能报告成功。补读 13 到 15 行后，完整性检查才能通过。可用[读取覆盖测试](tests/test_source_evidence.py)离线验证。

### 批量审查与证据

[读取工具](codemate/evidence.py)固定本次输入的原始字节摘要，按 UTF-8 解码并保留一份只读行列表。每次成功返回的闭区间在位图中标记，重复调用和区间重叠只算一次。未知工具、错误路径、空区间和内联静态检查不会增加覆盖行数。模型运行正常结束后，[批量入口](codemate/review.py)还会检查覆盖与正文，未通过时不采用模型的结论。网页和 API 已把整份代码放入提示，采用各自的报告校验。

[条件推断](code_analyzer/query/guards.py)记录当前路径排除的值，例如 `n != 1` 可以保护 `1 / (n - 1)`。分支汇合仅保留各可达路径共有的条件。写入、未知调用和跨作用域访问需要重新判断。静态规则不执行输入代码。

## 核心契约

| 组件 | 职责 | 可验证的约束 |
| --- | --- | --- |
| [Source](code_analyzer/query/request.py) | 区分源码与工作区文件，组合任务关注点与静态线索 | UTF-8 文件可带 BOM。提示中只包含工作区相对路径 |
| [AgentRuntime](code_analyzer/core/runtime.py) | 管理策略、工具、事件和轮次 | 在执行前核对整批调用 ID 和参数类型。观察回调接收副本 |
| [ConversationMemory](code_analyzer/core/memory.py) | 从原始会话构建每次请求的上下文 | 保护当前问题，工具请求和结果成组进入窗口 |
| [ReviewNotes](code_analyzer/core/notes.py) | 管理主动固定的要求 | 明确导出或导入，核对作用域，拒绝无关字段 |
| [ChatPolicy](code_analyzer/core/chat.py) | 统一在线与确定性策略的返回值 | 在线通过 LangChain 绑定工具。离线课堂演示不加载模型 SDK |
| [Verifier](code_analyzer/query/verifier.py) | 依据源码核查结构化问题 | 越界行号和布尔行号不会归入问题列表。格式错误产生警告 |

模型审查回答包含 `summary` 和 `issues`。每条问题按 [CodeSmellItem](code_analyzer/schemas/code_types.py) 校验。问题片段从源码提取，相同行号和分类的记录保留最高风险及其建议，风险相同时采用较早的记录。合并列表按风险等级和行号排序。规则仅提供静态线索，仍需结合输入与业务约束判断。

## 会话记忆

[运行循环](code_analyzer/core/runtime.py)每次调用模型前构造一份消息副本。权限写在系统消息里。固定要求与检索到的内容以引用形式加入当前用户消息，保留原始提问并明确本轮要求优先。副本不会写回对话，后续工具调用也不会重复追加引用。

| 层次 | 使用范围 | 选择规则 |
| --- | --- | --- |
| 最近对话 | 当前角色 | 默认至多 30 条消息，含系统消息。保留完整的最近问答，较早轮次合计上限为 16,000 字符。当前请求单独保留。工作流的旧提示只保留用户关注点，避免重复发送整份输入。 |
| 早期要求 | 当前角色，可关闭 | 从窗口外已完成的用户提问中筛选简短单行文本。支持明确轮次、英文标识符、连续两个汉字和“之前的要求”等追问。返回至多 3 条，附原轮次。 |
| 固定要求 | 同一文档中的所有专家 | 用户主动维护。按原文去重，与检索结果去重。清空不会删除已下载或另存的文件。 |

[检索器](code_analyzer/core/recall.py)优先处理明确轮次和标识符，降低常用词权重，并匹配中英文编程概念。它只索引用户的简短要求，最近对话仍可包含模型回答和工具结果。字符预算不能保证符合所有模型的 token 限额。

[向量索引](code_analyzer/core/semantic.py)使用可选的 [BGE 小型中文模型](https://huggingface.co/BAAI/bge-small-zh-v1.5) 和 [量化 ONNX 权重](https://huggingface.co/Xenova/bge-small-zh-v1.5)。显式安装时锁定版本、大小和 SHA-256。查询和最近 128 条去重候选在本机编码，取归一化的首标记向量计算余弦相似度。纯语义候选须有足够的相似度或与第二名拉开差距。关键词仍覆盖更早的候选。每个会话仅缓存至多 256 对文本摘要与向量，不落盘。切换文件或清空记忆会清除缓存。

[冲突处理](code_analyzer/core/resolution.py)先于检索和窗口截取。[分句器](code_analyzer/core/clauses.py)识别显式标点、常见连接词、中文数量和“把、将”等指令。更正只影响同一主体的相关字段，部分生效的历史轮次仅传递剩余要求，同时排除旧的工具调用、结果和回答。指定撤销仍作用于整轮。原始历史和用户导出的固定要求不随这一筛选改写。没有指定优先级的互斥规则会被暂时搁置，用户可以在带入记录中处理冲突。本次输入始终保留。超时、重试、精度、空输入、并列取值、排序和明确赋值按主体与字段比较，时间单位先换算。语义相似本身不能触发撤销。复杂条件与跨句指代可能需要手动停用。固定要求不接受互相矛盾的条目，替换失败会保留原值。

网页以文件名和原始字节生成指纹。命令行以工作区的规范路径生成指纹。指纹用来防止误导入，无法证明文件可信。导入前校验 16 KiB 上限、字段集合、条数、单条长度、重复条目和常见敏感字段。导入失败保留当前状态。低层 `to_json()` 可包含完整源码及工具结果，只用于受信任的进程内传递。网页及命令行的导入功能仅接受固定要求格式。

### 离线复现

运行 `python -m pytest -q tests/test_context_window.py tests/test_semantic_recall.py tests/test_requirement_resolution.py tests/test_compound_requirements.py tests/test_review_notes.py tests/test_memory_cli.py tests/test_pipeline_sessions.py tests/test_workbench_view.py`。测试覆盖 24 轮无关对话后的找回、语义排序与降级、冲突隔离、明确撤销、工具批次截断、不同文件与角色、拒绝无效文件、重启恢复以及网页控件。

## 运行与失败

1. 会话显式参数优先于环境变量，环境变量优先于项目 `.env`。服务的密钥、地址和模型按同一组读取。载入配置不改写进程环境。
2. 在线请求遇到连接异常、超时、限流或服务端错误时最多尝试三次，鉴权失败直接返回。工具名未知或参数 JSON 无效时，工具会返回失败观察供下一轮处理。
3. 所有工具调用必须能连同请求消息一起放入会话窗口。重复 ID、无效调用结构和模型错误会停止当前请求。超过 `max_iterations` 返回独立的失败状态。
4. API 为每次请求创建新会话。交互命令行及 Web 保留各自的会话，用户可以清空。重构结果须通过完整性检查，由用户预览并确认。完整性检查不能证明行为等价。

## 数据边界

默认审查工具不提供文件写入。文件工具限制在工作区，拒绝 `.git`、`.codemate` 和本地凭据文件。执行工具默认关闭。仅可对可信代码显式启用，子进程超时不能提供操作系统隔离。课堂演示只提取限定形式的 `solve(values)`，在子进程运行两个可信样例，用非空区间枚举核对期望值。

导出前会检查报告是否指向输入文件，包括硬链接。写入临时文件成功后才替换目标。打包按目录和扩展名白名单选择源码、测试与说明。离线验收步骤见 [README](README.md)。
