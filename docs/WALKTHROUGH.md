# 订单导出函数的审查与复查

一份订单报表在没有订单时无法导出。这里约定空列表的平均价为 `0`，报告保留两位小数。如果目标路径不可写，函数应返回 `False`。用同一个[原始样例](../samples/order_export.py)分别核对源码、报告和修改后的实际输出。

截图来自本地 Streamlit 工作台。下面的步骤无需模型密钥。代码由使用者在编辑区修改，静态审查只分析当前文件。

## 1. 生成第一份报告

在仓库根目录用 Python 3.12 运行下列命令。已安装依赖时可跳过第一行。

```powershell
python -m pip install -r requirements.txt
python cli.py review samples/order_export.py --offline --json --report build/order-before.json
python -m streamlit run web_app.py
```

打开[本地工作台](http://127.0.0.1:8501)。首次启动会自动审查 `order_export.py`。若已打开其他文件，在“载入文件”中选择“订单导出”，点击“载入样例”。展开第 5 行的“查看依据”，核对风险和原文。

![订单导出初审，左侧定位第 5、11、14 行，右侧展开空列表除零的依据](../assets/01_workbench_overview.png)

| 原稿位置 | 复现条件 | 本例的处理 |
| --- | --- | --- |
| 第 5 行 | `prices=[]` 时，分母 `len(prices)` 为 0 | 对空列表直接返回 0 |
| 第 11 行 | 文件打开后写入可能失败，原代码没有显式关闭文件 | 用 `with open(...)` 管理文件 |
| 第 14 行 | 裸 `except` 也会吞掉计算错误或键盘中断 | 只捕获文件操作的 `OSError` |

原稿发生除零时会进入裸 `except`，调用者只看到 `False`。这就是为什么排查导出失败要从平均价计算开始。

在“审查过程”中可看到 `inspect_python` 的调用和返回。将“导出 JSON 报告”的 `source_sha256` 与命令行写入的 `build/order-before.json` 对照。两个入口读到同一份原稿时摘要应相同，`status` 均为 `changes_requested`。

## 2. 修改一条已固定的要求

如果项目先前约定空订单返回 `-1`，用下面的步骤改成 `0`。操作只影响当前文档的在线任务上下文。静态规则不读取这些要求。

1. 点“审查记忆”，在“固定一条要求”输入 `订单列表为空时返回 -1`，点“固定要求”。
2. 在同一输入框再添加 `订单列表为空时返回 0`。页面提示与第 1 条冲突，此时生效的仍是原要求。
3. 在“替换哪一条”中选 1，将新要求填入“新的固定要求”。

![固定要求冲突时的真实提示，替换前仍保留原来的负一](../assets/03_review_memory.png)

点“替换要求”，再到“导入与导出”下载固定要求，检查 `notes` 只有 `["订单列表为空时返回 0"]`。如果需要保留这份要求，请在编辑源码前导出。修改正文会重置对应会话，旧文件的要求只能重新导入同名且字节一致的原稿。

普通对话中的局部更正可以独立复现。另开一个终端，在根目录执行以下命令。

```powershell
python -m code_analyzer.check_memory --json
```

| 输入顺序 | 下一次构建上下文时应保留的内容 |
| --- | --- |
| 第 1 轮，连接超时为 19 秒，重试 3 次。 | 超时 19 秒、重试 3 次 |
| 第 2 轮，请把连接超时改为 7 秒。 | 超时 7 秒、重试 3 次 |
| 第 3 轮，现在如何连接？ | 旧的 19 秒退出上下文，重试次数仍为 3 |

检查 `amendment_kept_retry` 和 `old_timeout_absent` 都为 `true`，`model_calls` 为 0。该命令使用内置对话。它和刚才导出的固定要求文件相互独立。

## 3. 修改并复查

关闭“审查记忆”。点击“编辑代码”，用下面的完整实现替换编辑区内容，再点“保存并审查”。原样例文件保留在仓库里。

```python
"""Export a short summary of a day's orders."""


def mean_price(prices):
    if not prices:
        return 0
    return sum(prices) / len(prices)


def export_orders(prices, output_path):
    try:
        average = mean_price(prices)
        with open(output_path, "w", encoding="utf-8") as report:
            report.write(f"Average price: {average:.2f}")
        return True
    except OSError:
        return False
```

![修改后复查为零条，审查过程显示工具返回成功，第二轮生成报告](../assets/02_order_recheck.png)

检查报告中的几项结果，确认编辑区里的改动已经进入本次审查。

| 字段 | 初审 | 复查 |
| --- | --- | --- |
| `status` | `changes_requested` | `no_findings` |
| `issues` 中的行号 | 5、11、14 | 空列表 |
| `source_sha256` | 原稿摘要 | 与原稿不同，与下载的修改稿一致 |
| `model_calls` 与 `executed` | `0` 与 `false` | `0` 与 `false` |

## 4. 用实际输入检查输出

`no_findings` 只表示没有触发当前静态规则。点击“下载源码”，把上方已核对的修改稿保存到一个空目录，命名为 `order_export.py`。将下列代码保存为同目录的 `check_order.py`。这一步会在本机运行该示例，请先检查下载内容。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from order_export import export_orders, mean_price

assert mean_price([]) == 0
assert mean_price([3, 4]) == 3.5
with TemporaryDirectory() as work:
    report = Path(work) / "summary.txt"
    assert export_orders([], report) is True
    assert report.read_text(encoding="utf-8") == "Average price: 0.00"
    assert export_orders([3, 4], report) is True
    assert report.read_text(encoding="utf-8") == "Average price: 3.50"
    assert export_orders([1], Path(work) / "missing" / "x.txt") is False
print("Order export checks passed")
```

在该目录执行 `python check_order.py`，应看到 `Order export checks passed`。回到工作台，点“恢复原稿”，再点“开始审查”。三处风险应重新出现，报告摘要回到原值。

[返回使用说明](../README.md) · [审查时序与记忆设计](../Design.md) · [验收矩阵](ACCEPTANCE.md) · [API 请求样例](api_spec.md)
