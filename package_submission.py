"""
作业打包辅助脚本：一键将源码与文档打包为符合规范的提交压缩包（如 10086张三.zip）
"""

import os
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path


ROOT_FILES = {
    ".env.example", ".gitignore", "README.md", "Design.md",
    "Desgin.md", "requirements.txt", "web_app.py", "cli.py", "demo_run.py",
    "package_submission.py", "launcher.py", "start_all.bat", "kill_all.bat",
}
SOURCE_DIRS = {"backend", "code_analyzer", "codemate", "samples", "tests"}
MATERIALS = {
    ".streamlit/config.toml", "docs/api_spec.md",
    "docs/WALKTHROUGH.md", "docs/ACCEPTANCE.md",
    "工程笔记/README.md",
    "工程笔记/01-源码读取与审查证据.md",
    "工程笔记/02-静态规则的误报与漏报.md",
    "工程笔记/03-审查记忆的作用域与冲突.md",
    "工程笔记/04-重构预览与原稿恢复.md",
}
OPTIONAL_SCREENSHOTS = {
    "assets/01_workbench_overview.png", "assets/02_order_recheck.png",
    "assets/03_review_memory.png", "assets/02_react_agent_loop.png",
    "assets/03_risk_dashboard_and_diff.png", "assets/04_auto_fix_and_audit_report.png",
}


def _linked(path: Path) -> bool:
    attributes = getattr(path.lstat(), "st_file_attributes", 0)
    return path.is_symlink() or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def submission_files(root_dir: Path):
    """Include reviewed materials and source trees, leaving local records out."""
    for name in sorted(ROOT_FILES | MATERIALS | OPTIONAL_SCREENSHOTS):
        relative = Path(name)
        path = root_dir / relative
        if path.parent.is_dir() and not _linked(path.parent) and path.is_file() and not _linked(path):
            yield relative
    for root, dirs, files in os.walk(root_dir):
        relative_dir = Path(root).relative_to(root_dir)
        if relative_dir == Path("."):
            dirs[:] = sorted(d for d in dirs if d in SOURCE_DIRS and not _linked(Path(root) / d))
            continue
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__"
                         and not _linked(Path(root) / d))
        for name in sorted(files):
            relative_path = relative_dir / name
            if not name.startswith(".") and relative_path.suffix == ".py" and not _linked(root_dir / relative_path):
                yield relative_path


def _write_member(archive: zipfile.ZipFile, path: Path, name: str) -> None:
    """Stream large files. Local timestamps and permissions are not part of the submission."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    info.file_size = path.stat().st_size
    with path.open("rb") as source, archive.open(info, "w") as member:
        shutil.copyfileobj(source, member, length=1024 * 1024)


def package_project(student_id: str, student_name: str, output_dir=None, extra_files=None):
    root_dir = Path(__file__).resolve().parent
    if not student_id.isdecimal() or not student_name.strip() or any(
        c in student_name for c in '\\/:*?"<>|'
    ):
        raise ValueError("学号必须为数字，姓名不能为空且不能包含路径字符")
    archive_name = f"{student_id}{student_name}.zip"
    destination = Path(output_dir).resolve() if output_dir else root_dir
    destination.mkdir(parents=True, exist_ok=True)
    output_path = destination / archive_name
    extras = sorted((Path(p).resolve() for p in (extra_files or [])), key=lambda p: p.name)
    if len({p.name.casefold() for p in extras}) != len(extras):
        raise ValueError("附加视频文件名重复")
    if any(not p.is_file() or p.suffix.lower() != ".mp4" for p in extras):
        raise ValueError("附加提交文件仅支持 MP4 演示视频")

    print(f"开始打包工程为：{archive_name} ...")

    with tempfile.NamedTemporaryFile(dir=destination, suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as zipf:
            for relative_path in submission_files(root_dir):
                _write_member(zipf, root_dir / relative_path, relative_path.as_posix())
            for path in extras:
                _write_member(zipf, path, path.name)
            count = len(zipf.namelist())
        size_kb = temporary.stat().st_size / 1024
        if temporary.stat().st_size >= 200 * 1024 * 1024:
            raise ValueError("提交包必须小于 200 MiB")
        temporary.replace(output_path)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"打包成功！包含 {count} 个文件，压缩包大小为: {size_kb:.2f} KB")
    print(f"生成路径: {output_path}")
    return output_path


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        sid = sys.argv[1]
        sname = sys.argv[2]
    else:
        sid = input("请输入您的学号 (例如 10086): ").strip()
        sname = input("请输入您的姓名 (例如 张三): ").strip()

    if not sid or not sname:
        print("学号和姓名不能为空！")
        sys.exit(1)

    package_project(sid, sname)
