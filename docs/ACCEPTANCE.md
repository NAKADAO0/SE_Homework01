# CodeMate 验收矩阵

从[订单导出实操](WALKTHROUGH.md)开始，保存原稿与修改稿各一份报告。检查时先比对文件摘要，再看风险、工具轨迹和实际行为。下表中的测试链接指向可单独运行的文件。

## 审查与复查

| 检查项 | 输入或操作 | 通过条件 | 自动化检查 |
| --- | --- | --- | --- |
| 解析和定位 | 离线审查 [order_export.py](../samples/order_export.py) | 报告为 `changes_requested`，行号为 5、11、14，引用行能在原稿中找到。模型调用为 0，源码未执行 | [静态报告](../tests/test_static_review.py) |
| 保护条件 | 分别检查 `sum(xs) / len(xs) if xs else 0` 和未保护的除法 | 已判空的分支不报同一处空列表风险，缺少保护时仍提示 | [条件表达式](../tests/test_guarded_expressions.py) · [规则边界](../tests/test_rule_precision.py) |
| 命令行阻断 | 在原稿上先正常运行，再加 `--fail-on high`，最后检查语法错误文件 | 退出码依次为 0、3、2。语法错误也有结构化报告，命令行与落盘 JSON 一致 | [CLI](../tests/test_static_cli.py) |
| 网页复查 | 编辑原稿，保存并审查，下载源码和 JSON，再恢复原稿 | 修改稿为 `no_findings`，摘要与下载内容一致。恢复时清除旧报告，重新审查后回到原来的三处 | [界面](../tests/test_workbench_view.py) · [文档状态](../tests/test_workbench_session.py) |
| 行为验证 | 执行实操中的 `check_order.py` | 空订单导出 `0.00`，两笔订单导出 `3.50`，父目录缺失时返回 `False` | [可运行断言](WALKTHROUGH.md) |
| 运行反例 | 对可信的 [最大子数组示例](../samples/cses1643_v1.py) 运行 `acm-review` | 普通输入返回 9，全负数输入实际返回 0、期望为 −3，报告指向第 8 行 | [样例执行](../tests/test_acm_review.py) |
| HTTP 接口 | 用 [API 示例](api_spec.md) 请求 `POST /api/review/static` | 示例定位第 2 行。同一输入与 CLI 结果一致，不能传入服务器路径代替源码 | [API](../tests/test_static_api.py) |

## 工具与记忆

本节的自动化测试使用本地策略、固定回应或测试替身。真实模型的回答会变化，在线复核时以工具记录和对应源码为准。

| 检查项 | 输入或操作 | 通过条件 | 自动化检查 |
| --- | --- | --- | --- |
| 工具交互 | 模拟同轮多个请求、工具异常和非法参数 | 工具结果与调用依次对应，错误能反馈给策略。整批请求校验失败时不执行前面的调用 | [Agent 循环](../tests/test_agent_runtime.py) · [模型异常](../tests/test_llm_failures.py) |
| 在线命令行的阅读范围 | 分段读取同一文件，重叠读取或漏读一行 | 成功读取的重叠行只算一次。只做静态检查、漏读或缺少正文都不能返回 `success` | [读取依据](../tests/test_source_evidence.py) |
| 在线网页和 API | 对同一行同分类给出两种风险等级，再切换角色 | 两个阶段的证据均保留，合并时取较高等级。普通对话按角色隔离 | [流水线](../tests/test_pipeline.py) · [角色会话](../tests/test_pipeline_sessions.py) |
| 长对话检索 | 用不同措辞追问早期约束，再换成无关问题 | 相关轮次可被召回，无关问题不强行匹配。保留完整的工具调用和结果 | [语义召回](../tests/test_semantic_recall.py) · [上下文窗口](../tests/test_context_window.py) |
| 局部更正 | 把“超时 19 秒，重试 3 次”中的超时改为 7 秒 | 下轮保留 7 秒和 3 次，过期的 19 秒、相关旧回答及工具结果不再带入 | [复合要求](../tests/test_compound_requirements.py) · [冲突处理](../tests/test_requirement_resolution.py) |
| 固定要求 | 先固定空订单返回 −1，再添加返回 0，最后显式替换 | 冲突时保留原值，替换后只保留 0。同文件跨角色共享固定要求，切换源码后清空 | [固定要求](../tests/test_review_notes.py) · [本地保存](../tests/test_memory_cli.py) |
| 文件与凭据 | 请求工作目录外的文件、密钥文件或默认关闭的执行工具 | 拒绝访问。生成交付包时只收录选定材料，排除本地凭据和运行记录 | [工具边界](../tests/test_tool_boundaries.py) · [打包](../tests/test_package_submission.py) |

## 复现命令

在仓库根目录安装 [依赖](../requirements.txt) 后运行。前两行可快速定位记忆和阅读覆盖问题，最后一行执行完整测试。

```powershell
python -m code_analyzer.check_memory --json
python -m pytest -q tests/test_source_evidence.py tests/test_compound_requirements.py
python -m pytest tests -q -rs
```

- 记忆诊断中 `model_calls` 应为 0，`amendment_kept_retry` 和 `old_timeout_absent` 应为 `true`。
- 测试出现 `skipped` 时查看 `-rs` 的原因，例如当前账户无法创建符号链接。单独记录未覆盖的平台条件。
- 需要检查真实模型时，按[在线审查说明](../README.md)选择允许外发的文件。保存 `evidence.reads` 和 `status`，逐行核对建议。请勿把密钥或含敏感源码的报告提交到仓库。

[返回使用说明](../README.md) · [架构与时序](../Design.md) · [API 说明](api_spec.md)
