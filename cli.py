"""CodeMate 交互终端和单次审查命令。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 适配 Windows 控制台 UTF-8 输出，防止 Emoji 触发 GBK 编码异常
if sys.platform.startswith("win"):
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from typing import Dict, Any, TYPE_CHECKING
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.markdown import Markdown
from rich.prompt import Prompt
from code_analyzer import __version__
from code_analyzer.report_io import check_report_path, export_report

if TYPE_CHECKING:
    from codemate.config import Config
    from codemate.agent import CodeMateAgent


console = Console()


def print_banner(agent: CodeMateAgent):
    """显示本次会话实际使用的角色和权限。"""
    config = agent.config
    info = Table.grid(padding=(0, 2))
    info.add_column(style="bold cyan")
    info.add_column()
    info.add_row("当前角色", Text(f"{agent.name} · {agent.current_mode}"))
    info.add_row("模型", Text(config.model_name))
    info.add_row("密钥", "已配置" if config.has_valid_api_key() else "未配置")
    info.add_row("执行工具", "已启用，仅限可信代码" if config.allow_execution else "已关闭")
    info.add_row("命令", "/mode  /tools  /memory  /clear  /help  /exit")
    console.print(Panel(info, title="CodeMate", border_style="blue"))


def show_offline_hint():
    console.print("请配置 DEEPSEEK_API_KEY 或 OPENAI_API_KEY，或运行离线审查。")
    console.print("python cli.py review samples/demo_shopping_cart.py --offline", markup=False)


def show_tools(agent: CodeMateAgent):
    """显示已注册的工具清单"""
    table = Table(title="🛠️ 当前已注册的智能体工具集", border_style="cyan")
    table.add_column("工具名称", style="bold green")
    table.add_column("功能描述", style="white")
    table.add_column("核心参数", style="yellow")

    for schema in agent.tool_registry.get_tools_schema():
        fn = schema["function"]
        name = fn["name"]
        desc = fn["description"]
        params = list(fn.get("parameters", {}).get("properties", {}).keys())
        table.add_row(name, desc, ", ".join(params) if params else "无")

    console.print(table)


def show_help():
    """显示交互命令及示例。"""
    from codemate.prompts import MODE_PROMPTS

    help_md = f"""
- `/mode <name>` 切换模式，可选 {", ".join(MODE_PROMPTS)}。
- `/tools` 查看已注册的工具。运行 Python 和 pytest 需另行开启执行权限。
- `/remember 要求` 固定一条要求，`/forget 编号` 取消固定。
- `/replace 编号 新要求` 替换一条固定要求，`/retire 轮次` 停用已完成的一轮对话。
- `/memory` 查看固定要求和上次检索依据。`/recall on` 或 `/recall off` 控制早期要求检索。
- `/save 名称` 在本机另存固定要求，`/load 名称` 替换当前要求，`/delete 名称` 删除已保存的要求文件。
- `/clear` 清空本次会话和固定要求，保留主动另存的文件。
- `/help` 查看帮助。
- `/exit` 或 `quit` 退出程序。

### 示例
1. 审查 `samples/buggy_code.py` 的异常处理。
2. 解释 `samples/math_utils.py` 中 `is_prime` 的时间复杂度。
3. 为 `samples/math_utils.py` 编写 pytest 测试，覆盖边界值。
"""
    console.print(Panel(Markdown(help_md), title="帮助指南", border_style="yellow"))


def make_step_callback():
    """在交互终端和示例中呈现相同的工具记录。"""
    def on_step(event_type: str, data: Dict[str, Any]):
        if event_type == "call_tool":
            console.print(
                f"第 {data['iteration']} 轮 · {data['tool']} {data['arguments']}",
                style="bold yellow", markup=False,
            )
        elif event_type == "tool_result":
            output = data.get("output", "")
            preview = output[:300] + ("\n…（已折叠）" if len(output) > 300 else "")
            success = data["success"]
            console.print(Panel(
                Text(preview),
                title=Text(f"{data['tool']} · {'成功' if success else '失败'}"),
                border_style="green" if success else "red",
            ))
        elif event_type == "max_iterations":
            console.print("已达到本次会话的工具调用轮次上限。", style="bold red")
    return on_step


def memory_command(agent: CodeMateAgent, line: str) -> bool:
    """Handle memory commands locally even if no API key is configured."""
    from codemate.note_store import NoteStore

    parts = line.split(maxsplit=1)
    command, value = parts[0].lower(), parts[1] if len(parts) == 2 else ""
    if command not in {"/remember", "/forget", "/replace", "/retire", "/memory",
                       "/recall", "/save", "/load", "/delete"}:
        return False

    memory = agent.memory
    notes = memory.notes
    try:
        if command == "/memory":
            usage = memory.last_context
            status = "开启" if memory.recall_enabled else "关闭"
            console.print(f"早期要求检索已{status} · 固定 {len(notes.items)} 条")
            for number, item in enumerate(notes.items, 1):
                console.print(Text(f"{number}. {item}"))
            if usage.total_turns:
                console.print(f"最近一次请求带入 {usage.recent_turns} 轮对话，"
                              f"检索到 {len(usage.recalled)} 条早期要求。")
                for hit in usage.recalled:
                    console.print(Text(f"第 {hit.turn} 轮 · {hit.label} · {hit.text}"))
                for line in usage.notices():
                    console.print(Text(line))
                if usage.conflicts:
                    console.print("请用 /retire 停用旧轮次，或用 /replace 替换固定要求。")
        elif command == "/replace":
            update = value.split(maxsplit=1)
            if len(update) != 2 or not update[0].isdecimal() or len(update[0]) > 2:
                raise ValueError("请使用 /replace 编号 新要求。")
            notes.update(int(update[0]), update[1], secret=agent.config.api_key)
            console.print(f"已替换第 {update[0]} 条固定要求。")
        elif command == "/retire":
            if not value.isdecimal() or len(value) > 7:
                raise ValueError("请使用 /retire 加已完成的用户轮次。")
            memory.retire_turn(int(value))
            console.print(f"已停用第 {value} 轮。原记录仍保留在本次会话中。")
        elif command == "/remember":
            notes.add(value, secret=agent.config.api_key)
            console.print(f"已固定第 {len(notes.items)} 条要求。")
        elif command == "/forget":
            if not value.isdecimal() or len(value) > 2:
                raise ValueError("请使用 /forget 加固定要求编号。")
            notes.forget(int(value))
            console.print("已移除此条固定要求。")
        elif command == "/recall":
            if value not in ("on", "off"):
                raise ValueError("请使用 /recall on 或 /recall off。")
            memory.recall_enabled = value == "on"
            console.print("早期要求检索已开启。" if memory.recall_enabled else "早期要求检索已关闭。")
        else:
            store = NoteStore(agent.config.workspace_dir)
            if command == "/save":
                store.save(value, notes)
                console.print("固定要求已另存到本机，未保存对话及工具记录。")
            elif command == "/load":
                notes.replace(store.load(value, secret=agent.config.api_key))
                console.print("已替换当前固定要求，请用 /memory 核对。")
            else:
                store.delete(value)
                console.print("已删除本机要求文件。当前会话保持不变。")
    except ValueError as exc:
        console.print(Text(str(exc), style="red"))
    except OSError:
        console.print("无法读写本机要求文件，请检查目录权限。", style="red")
    return True


def interactive():
    from codemate.config import Config
    from codemate.agent import CodeMateAgent
    from codemate.prompts import MODE_PROMPTS

    config = Config.from_env()
    if not config.has_valid_api_key() and sys.stdin.isatty():
        try:
            manual_key = Prompt.ask("请输入 DEEPSEEK_API_KEY，回车跳过", default="", password=True)
        except (EOFError, KeyboardInterrupt):
            return
        if manual_key.strip():
            config.api_key = manual_key.strip()

    agent = CodeMateAgent(config=config, mode="review")
    print_banner(agent)
    on_step_cb = make_step_callback()
    if config.has_valid_api_key():
        console.print("请输入需求，例如“审查 samples/demo_shopping_cart.py”。")
    else:
        show_offline_hint()

    while True:
        try:
            user_input = Prompt.ask(f"[bold cyan]{agent.current_mode} >[/bold cyan]").strip()
            if not user_input:
                continue

            if user_input.lower() in ("/exit", "exit", "quit", ":q"):
                console.print("[bold cyan]感谢使用 CodeMate-Agent，再见！[/bold cyan]")
                break
            elif user_input.lower() == "/help":
                show_help()
                continue
            elif user_input.lower() == "/tools":
                show_tools(agent)
                continue
            elif memory_command(agent, user_input):
                continue
            elif user_input.lower() == "/clear":
                agent.reset()
                console.print("[bold green]✔ 上下文记忆已成功清空。[/bold green]")
                continue
            elif user_input.lower().startswith("/mode"):
                parts = user_input.split()
                if len(parts) > 1 and parts[1].lower() in MODE_PROMPTS:
                    new_mode = parts[1].lower()
                    agent.switch_mode(new_mode)
                    console.print(f"[bold green]✔ 工作模式已切换至：{new_mode}[/bold green]")
                else:
                    console.print("支持的模式有 " + ", ".join(MODE_PROMPTS), style="red")
                continue

            if not config.has_valid_api_key():
                show_offline_hint()
                continue
            with console.status("[bold green]Agent 正在深度推理与执行...[/bold green]", spinner="dots"):
                answer = agent.run(user_input, on_step=on_step_cb)

            console.print("\n[bold blue]🤖 CodeMate-Agent 回复:[/bold blue]")
            console.print(Markdown(answer))
            console.print("-" * 60)

        except EOFError:
            break
        except KeyboardInterrupt:
            console.print("\n[yellow]操作已被用户取消。[/yellow]")
        except Exception as e:
            console.print(f"调用失败，{e}", style="bold red", markup=False)


def review_once(args):
    if args.offline and args.task_file:
        raise ValueError("--task-file 仅供在线审查使用，离线规则不读取自然语言题面。")
    if args.fail_on and not args.offline:
        raise ValueError("--fail-on 只适用于 --offline 的结构化报告。")
    if args.report:
        check_report_path(args.report, args.source, args.task_file)
    if args.offline:
        from code_analyzer.query.static_review import review_file
        return review_file(args.source).model_dump(mode="json", exclude_none=True)
    from codemate.review import review_file
    return review_file(args.source, args.task_file)


def _show_static(result: dict, encoded: str, args) -> int:
    from code_analyzer.query.verifier import Verifier
    if args.json:
        print(encoded)
    else:
        print(f"{result['source']} · 离线审查 · {result['summary']}")
        for issue in result["issues"]:
            print(f"L{issue.get('line', '?')}  {issue['severity']}  {issue['category']}")
            print(f"  {issue['description']}\n  建议  {issue['suggestion']}")
    if not result["syntax_valid"]:
        return 2
    if args.fail_on:
        ranks = Verifier.SEVERITY_ORDER
        threshold = ranks[args.fail_on.upper()]
        if any(ranks[issue["severity"]] <= threshold for issue in result["issues"]):
            return 3
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        try:
            interactive()
        except ImportError as exc:
            print(f"无法加载在线模型依赖 {exc.name}，请按 requirements.txt 安装。", file=sys.stderr)
            return 1
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0
    parser = argparse.ArgumentParser(description="CodeMate 单 Agent 代码审查")
    parser.add_argument("--version", action="version", version=f"CodeMate {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    review = sub.add_parser("review", help="对指定文件执行一次在线或离线审查")
    review.add_argument("source", type=Path)
    review.add_argument("--offline", action="store_true", help="只做本地 Python 静态检查，不调用模型或执行源码")
    review.add_argument("--fail-on", choices=("low", "medium", "high", "critical"),
                        help="离线模式达到指定风险等级时返回退出码 3")
    review.add_argument("--task-file", type=Path, help="UTF-8 题面或审查需求")
    review.add_argument("--json", action="store_true", help="将结果及工具轨迹输出为 JSON")
    review.add_argument("--report", type=Path, help="将同一结果写入 UTF-8 JSON 文件")
    from code_analyzer.query.acm_review import add_arguments, handle

    add_arguments(sub.add_parser("acm-review", help="离线审查 CSES 1643 候选函数并展示反例"))
    args = parser.parse_args(argv)
    if args.command == "acm-review":
        return handle(args)
    try:
        result = review_once(args)
        encoded = export_report(result, args.report)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.offline:
        return _show_static(result, encoded, args)
    print(encoded if args.json else result["report"])
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
