# 审查 Agent 的版本记录

## 2.2.0 · 本地通用审查与工作台

本次迭代基于 [PR #1](https://github.com/NAKADAO0/SE_Homework01/pull/1) 的 [61255aa](https://github.com/NAKADAO0/SE_Homework01/commit/61255aa35b270eba39a4fd7b0c44e7c2c47bff73)。首轮运行循环的[自动测试记录](https://github.com/NAKADAO0/SE_Homework01/actions/runs/52884008954)与本轮增量分开保留。

| 提交 | 本轮改动 | 复核入口 |
| --- | --- | --- |
| [02bcd8e](https://github.com/NAKADAO0/SE_Homework01/commit/02bcd8e25dd0299ad4a8eabceadac0f526d7fa00) | 单一审查角色调用只读工具，报告绑定源码字节 | test_static_review.py |
| [57d86c3](https://github.com/NAKADAO0/SE_Homework01/commit/57d86c3fd933b432db4df9419667c7e8c07bb904) | 为 CLI 加入阻断等级，API 只接收内联源码 | test_static_cli.py、test_static_api.py |
| [0180351](https://github.com/NAKADAO0/SE_Homework01/commit/0180351fb3c5aa2eeccd3c454a7d15d6949363e3) | 分离原稿、编辑稿、会话与待确认的预览 | test_workbench_session.py |
| [950fa53](https://github.com/NAKADAO0/SE_Homework01/commit/950fa53b58085d89ead539ed98fb71d218db691b) | 关联源码行号、风险依据与下载报告 | test_workbench_view.py |
| [8df78a6](https://github.com/NAKADAO0/SE_Homework01/commit/8df78a66d4f0c1c154e60e8f8197dcdc7c397521) | 区分同一行的多次文件调用，复查空序列与除零条件 | test_rule_precision.py |
| [513a926](https://github.com/NAKADAO0/SE_Homework01/commit/513a9261fedbd006adb5af4adbe0508896ea2869) | 同一环境下稳定打包，解压后执行命令行 | test_package_submission.py |

从 [订单导出](../samples/order_export.py) 开始。初次审查应显示三处问题。修复第 5 行前，先规定空订单应返回什么，再为该情况写测试。若把文件操作改为上下文管理器且捕获预期异常，复查时应核对原风险是否消失。规则通过后还需检查空输入、正常输出及写入失败时的行为。

## 2.1.0 · 共用运行循环

| 阶段 | 变更 | 验证 |
| --- | --- | --- |
| [18cc6ad](https://github.com/NAKADAO0/SE_Homework01/commit/18cc6ad683c5bc11bf3dbf3c18103d4d23dd0a1f) | CLI 与流水线使用同一份配置解析、消息转换和会话记录 | `test_shared_context.py` |
| [105db8a](https://github.com/NAKADAO0/SE_Homework01/commit/105db8a77ad67d47d4ae11ec10b5143e2035f384) | 按批校验工具调用，处理回调异常与模型失败 | `test_agent_runtime.py`、`test_llm_failures.py` |
| [c7558b5](https://github.com/NAKADAO0/SE_Homework01/commit/c7558b5f4cbdc35554a61630c1e1fa7ad7ccd60b) | 传递真实任务说明，隔离 API 会话，限制写入 | `test_pipeline_sessions.py`、`test_review_regressions.py` |

运行 `python -m pytest tests -q -rs` 检查所有入口。模型响应由测试替身提供，课堂样例实际调用本机工具。没有使用外部模型服务。

## 2.0.0 · 导入基线

本仓库从已有的课程代码 [e86fbdd](https://github.com/NAKADAO0/SE_Homework01/commit/e86fbdd9d14af77c52ea89ac1371d3a161a69b9a) 开始记录。保留在线审查、限定样例演示、命令行、Web、API 和回归测试。课程课件、个人提交包和本地配置独立保存。

```sh
python -m pytest tests -q -rs
python cli.py acm-review samples/cses1643_v1.py --report build/review.json
```

基线验收要求两组用例分别返回 9 和 0。第二组的正确答案为 −3，审查应给出 `changes_requested`。此演示不访问外部模型。
