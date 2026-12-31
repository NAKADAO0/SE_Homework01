# Lab1 · Python 代码审查 Agent

给出一份 Python 源码，先用 AST 提取静态线索，再由一个审查 Agent 调用工具、核对问题并给出建议。支持命令行、Streamlit 和 FastAPI。审查保留输入文件，重构结果需要用户预览并确认。

[架构设计](Design.md) · [API 说明](docs/api_spec.md)

## 本地审查一份 Python 文件

使用 Python 3.12，在仓库根目录安装依赖。下面两条审查命令均不需要密钥。

```powershell
python -m pip install -r requirements.txt
python cli.py review samples/order_export.py --offline
python cli.py review samples/order_export.py --offline --json --report build/static.json
```

[订单导出样例](samples/order_export.py) 有三处值得复核的代码。第 5 行在没有订单时可能除以零，第 11 行的文件需要在异常路径上关闭，第 14 行的裸 `except` 也会拦截键盘中断。修正后再次执行同一命令，检查报告中的行号、原文和源码摘要。

支持 UTF-8 的 `.py` 文件，可含 BOM，最大 256 KiB。报告附有原始字节的 SHA-256、工具调用记录及每条问题的依据和建议。静态审查只解析源码，不导入或运行被审查模块。规则只能识别部分问题，`no_findings` 仍需配合功能测试。

| 离线命令退出码 | 含义 |
| --- | --- |
| 0 | 报告已生成，没有设置阻断等级或没有达到该等级 |
| 2 | 参数、文件或语法错误。语法错误仍有结构化报告 |
| 3 | 有问题达到 `--fail-on` 指定等级，例如对上面的样例加 `--fail-on high` |

`--fail-on` 从低到高可选 `low`、`medium`、`high`、`critical`，包含所选等级。命令行的 `review` 省略 `--offline` 时会选择在线模型。

## 用可信样例复现一个运行错误

```powershell
python cli.py acm-review samples/cses1643_v1.py --report build/review.json
```

| 输入 | 正确结果 | 示例程序实际返回 |
| --- | ---: | ---: |
| `[-1, 3, -2, 5, 3, -5, 2, 2]` | 9 | 9 |
| `[-8, -3, -5]` | −3 | 0 |

第 8 行使用 `max(0, ending + value)`，允许选择空子数组。题目要求子数组非空，所以全负数时应从首元素开始计算。打开报告可查看第 8 行原文、工具轨迹摘要、两个样例和修改建议。

此演示使用离线策略，不读取密钥，不调用模型。它只接受限定形式的 `solve(values)`，提取函数后在子进程中验证两个输入。请只使用可信样例。退出码 0 表示报告生成成功，报告中的 `changes_requested` 表示程序还需修改。

## 用在线模型审查文件

将模型密钥放在本地环境变量或未跟踪的 `.env` 中。参考 [配置示例](.env.example) 设置模型和地址。下列命令会把审查所需内容发给所选服务，运行前请确认文件适合发送。

```powershell
python cli.py review samples/simple_demo.py --json --report build/live-review.json
python demo_run.py
python cli.py
```

可为 `review` 添加 `--task-file task.txt`。单次在线审查仅向工具提供目标文件的临时副本，使用读取和静态检查工具。`demo_run.py` 让模型读取并静态分析 [购物车样例](samples/demo_shopping_cart.py)，演示期间关闭代码执行。缺少密钥时，脚本给出离线命令并返回退出码 2。

交互命令行启动 `CodeMateAgent`，默认进入 `review` 模式。用 `/tools` 查看注册的工具，用 `/clear` 重置历史。跳过密钥输入后仍可使用这些命令，输入审查请求时将提示如何离线运行。

输入 `/mode review` 可切回审查模式。该模式没有文件写入权限。Web 中输入的具体检查要求会和源码一起传给当前角色。API 请求可用 `instructions` 指定相同的关注点。

## Web 和 API

在 Windows 双击 `start_all.bat`，或在命令行执行 `python launcher.py start`。保留启动窗口。打开 [审查工作台](http://127.0.0.1:8501) 或 [API 文档](http://127.0.0.1:8000/docs)。按 Ctrl+C 或双击 `kill_all.bat` 停止这一份工程启动的服务。端口占用时启动器退出，原服务继续运行。

工作台默认用本地静态审查打开订单导出样例。点击风险等级筛选卡片，展开“查看依据”核对原因。“审查过程”记录工具与结果。编辑源码后点击“保存并审查”，导出的 JSON 始终包含完整问题列表。“恢复原稿”会清除旧报告，需要重新审查。

切换到“在线模型”后，通过“模型设置”提供密钥，再选择审查、解释、测试或重构。点击“运行任务”才会提交源码和要求。重构预览通过语法和基本接口检查后，可手动应用到编辑区。每次替换源码都会清除旧结论和会话。默认关闭通用代码执行。子进程有超时限制，不能替代操作系统隔离。

只需一个入口时，可执行 `python -m streamlit run web_app.py`。Windows 启动脚本默认用 PATH 里的 Python，可通过环境变量 `CODEMATE_PYTHON` 指定解释器。

## 验证和打包

```powershell
python -m pytest tests -q -rs
python package_submission.py 10086 张三
```

示例身份仅用于说明命令格式。正式打包请替换为本人学号和姓名。脚本按白名单打包源代码、测试、示例、说明和启动器，排除本地凭据、Git、运行记录和课件。同一环境下相同内容生成的 ZIP 不受文件时间戳影响。可选视频需在调用 `package_project` 时通过 `extra_files` 显式指定。

测试覆盖工具调用、输入和输出边界、报告解析、Web 和 API、启动器、打包失败恢复。模型调用使用测试替身，无需配置密钥。验收时，可用上面的订单样例检查三处风险，再用全负数样例核对审查结论。
