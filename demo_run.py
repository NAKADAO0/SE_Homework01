"""运行购物车样例的在线审查，展示读文件和静态分析过程。"""

from rich.markdown import Markdown

import cli
from codemate.agent import CodeMateAgent
from codemate.config import Config


def main() -> int:
    try:
        config = Config.from_env()
        if not config.has_valid_api_key():
            cli.show_offline_hint()
            return 2
        config.allow_execution = False
        agent = CodeMateAgent(mode="review", config=config)
    except ValueError as exc:
        cli.console.print(f"配置错误，{exc}", style="red", markup=False)
        return 2
    except ImportError as exc:
        cli.console.print(f"缺少 {exc.name}，请按 requirements.txt 安装依赖。", style="red")
        return 1

    task = (
        "请调用 read_file 工具读取 samples/demo_shopping_cart.py，"
        "并结合 lint_code 工具静态分析其结构与代码风险，"
        "指出其中的严重 Bug、潜在异常崩溃点，并给出规范的重构建议。"
    )
    cli.console.print(f"购物车审查 · {config.model_name}", style="bold cyan", markup=False)
    cli.console.print(task)
    with cli.console.status("正在审查购物车样例…"):
        result = agent.run(task, on_step=cli.make_step_callback())
    cli.console.print(Markdown(result))
    if agent.last_run_status != "success":
        cli.console.print("演示失败，请查看上面的错误。", style="red")
        return 1
    cli.console.print("审查演示完成。", style="green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
