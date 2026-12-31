"""Run Lab1 in the foreground. Only the parent owns the service handles."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
SERVICES = {
    8000: ["uvicorn", "backend.app:app", "--host", HOST, "--port", "8000"],
    8501: ["streamlit", "run", "web_app.py", "--server.address", HOST,
           "--server.port", "8501", "--server.headless", "true"],
}


def check_ports():
    for port in SERVICES:
        with socket.socket() as sock:
            try:
                sock.bind((HOST, port))
            except OSError as exc:
                raise OSError(f"{HOST}:{port} 不可用，请检查端口占用。") from exc


def _stop_child(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _owner(marker):
    try:
        return marker.read_text(encoding="ascii")
    except FileNotFoundError:
        return None


def _run(root, marker):
    check_ports()
    marker.parent.mkdir(parents=True, exist_ok=True)
    token = uuid4().hex
    try:
        with marker.open("x", encoding="ascii") as f:
            f.write(token)
    except FileExistsError:
        print("本项目已有启动记录。若之前异常关闭，请先运行 kill_all.bat。", file=sys.stderr)
        return 1

    try:
        env = os.environ.copy()
        packages = root / "build" / "site-packages"
        if packages.is_dir():
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(packages), env.get("PYTHONPATH")]))
        # No reload supervisor: each handle refers to a server we started directly.
        with ExitStack() as stack:
            children = []
            for args in SERVICES.values():
                process = subprocess.Popen([sys.executable, "-m", *args], cwd=root, env=env)
                stack.callback(_stop_child, process)
                children.append(process)
            print("正在启动 Web http://127.0.0.1:8501 和 API http://127.0.0.1:8000/docs")
            print("请保留此窗口。按 Ctrl+C 或双击 kill_all.bat 停止本项目。", flush=True)
            while _owner(marker) == token:
                if any(child.poll() is not None for child in children):
                    print("服务提前退出，请检查上方日志和 requirements.txt 依赖。", file=sys.stderr)
                    return 1
                time.sleep(0.25)
    finally:
        if _owner(marker) == token:
            marker.unlink(missing_ok=True)
    return 0


def main(command, root=ROOT):
    marker = root / "build" / "launcher.running"
    try:
        if command == "stop":
            # Never read PIDs or act on processes selected by port.
            if _owner(marker) is None:
                print("本项目没有运行中的启动器。")
            else:
                marker.unlink(missing_ok=True)
                print("已通知本项目的启动器停止服务。")
            return 0
        return _run(root, marker)
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"启动器错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "stop"])
    raise SystemExit(main(parser.parse_args().command))
