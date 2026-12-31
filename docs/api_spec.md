# REST API 使用说明

启动：`python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000`。交互文档：http://127.0.0.1:8000/docs。

- `GET /api/health`：服务状态、模型名称及是否配置密钥（不返回密钥）。
- `GET /api/tools`：工具名称和参数 schema；执行工具是否允许由运行配置决定。
- `POST /api/pipeline/analyze`：通用分析，task_type 为 review/test/refactor/explain。
- `POST /api/review`、`/api/test/generate`、`/api/refactor`、`/api/explain`：固定任务的快捷入口。

输入 code/file_path 必须且只能提供一个非空字符串，文件须在配置工作目录内：

```json
{"code":"def divide(x, y):\n    return x / y\n","task_type":"review"}
```

成功（HTTP 200）：`{"code":200,"message":"success","data":{"success":true,...}}`。data.issues 是去重排序后的统一风险列表；phase1.rule_issues 保留静态结果；phase2 包含 agent_name/report/raw_report/llm_issues。warnings 表示结构化结果无效或部分问题被忽略，不能省略这些限制。

输入、文件读取或语法错误 HTTP 400；模型失败或轮次耗尽 HTTP 502；缺少输入、冲突字段或无效任务 HTTP 422。400/502 使用 code/message/data，data 包含 success=false、error、error_type；422 使用 FastAPI 默认 detail 校验结果。

API 请求串行处理并在开始时清空专家记忆，不共享不同请求上下文。CLI 和 Web 会话保留自己的记忆。API 不提供身份认证，应仅绑定 localhost；CORS 不是访问控制。代码执行默认关闭，启用后仅用于可信源码，详见 README。
