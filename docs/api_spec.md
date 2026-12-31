# 本机 API

在仓库根目录执行 `python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000`。打开 [交互文档](http://127.0.0.1:8000/docs) 可查看请求契约。

| 方法与路径 | 用途 |
| --- | --- |
| GET /api/health | 返回服务状态、模型名称和密钥是否已配置 |
| GET /api/tools | 返回工作区可见的工具说明。执行权限仍由会话配置控制 |
| POST /api/pipeline/analyze | 根据 `task_type` 选择 review、test、refactor 或 explain |
| POST /api/review | 审查代码 |
| POST /api/test/generate | 生成测试 |
| POST /api/refactor | 给出重构预览 |
| POST /api/explain | 解释实现 |

## 请求

`code` 和 `file_path` 必须且只能提供一个。传文件时仅能读取工作区内的文件。可选的 `instructions` 最多 4096 个字符。快捷入口固定选择对应任务。

```json
{
  "code": "def divide(x, y):\n    return x / y\n",
  "task_type": "review",
  "instructions": "检查 y 为 0 时函数会怎样退出"
}
```

## 结果

HTTP 200 的 `data.issues` 为校验后去重排序的列表。原始线索位于 `phase1.rule_issues`，回答、原文和模型问题位于 `phase2.report`、`phase2.raw_report`、`phase2.llm_issues`。报告存在 `warnings` 时，需查看哪些问题被忽略。

| HTTP 状态 | 含义 | 读取方式 |
| --- | --- | --- |
| 400 | 读取失败或源代码无效 | data.error_type 与 data.error |
| 422 | 输入缺失、字段冲突、参数超长或任务名无效 | detail |
| 502 | 模型失败或工具轮次耗尽 | data.error_type 与 data.error |

每次请求独立创建会话。API 复用模型客户端，历史消息只保存在本次请求中。服务没有身份认证，应仅绑定本机。调用在线模型前请确认可以发送目标代码。默认禁止执行提交代码。
