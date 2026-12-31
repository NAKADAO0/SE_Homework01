# 审查 Agent 的版本记录

## 2.1.0 · 共用运行循环

| 阶段 | 变更 | 验证 |
| --- | --- | --- |
| [18cc6ad](https://github.com/NAKADAO0/SE_Homework01/commit/18cc6ad683c5bc11bf3dbf3c18103d4d23dd0a1f) | CLI 与流水线使用同一份配置解析、消息转换和会话记录 | `test_shared_context.py` |
| [105db8a](https://github.com/NAKADAO0/SE_Homework01/commit/105db8a77ad67d47d4ae11ec10b5143e2035f384) | 按批校验工具调用，处理回调异常与模型失败 | `test_agent_runtime.py`、`test_llm_failures.py` |
| [c7558b5](https://github.com/NAKADAO0/SE_Homework01/commit/c7558b5f4cbdc35554a61630c1e1fa7ad7ccd60b) | 传递真实任务说明，隔离 API 会话，限制写入 | `test_pipeline_sessions.py`、`test_review_regressions.py` |

运行 `python -m pytest tests -q -rs` 检查所有入口。模型响应由测试替身提供，课堂样例实际调用本机工具。没有使用外部模型服务。

## 2.0.0 · 导入基线

本仓库从已有的课程代码开始记录。保留在线审查、限定样例演示、命令行、Web、API 和回归测试。课程课件、个人提交包和本地配置独立保存。

```sh
python -m pytest tests -q -rs
python cli.py acm-review samples/cses1643_v1.py --report build/review.json
```

基线验收要求两组用例分别返回 9 和 0。第二组的正确答案为 −3，审查应给出 `changes_requested`。此演示不访问外部模型。
