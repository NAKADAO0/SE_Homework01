"""Submission archives contain project sources without local secrets or run output."""

from pathlib import Path
from zipfile import ZipFile

import pytest

import package_submission


def test_packaged_root_files_are_part_of_the_current_project():
    root = Path(package_submission.__file__).resolve().parent
    missing = {name for name in package_submission.ROOT_FILES if not (root / name).is_file()}
    assert not missing


def test_submission_archive_excludes_secrets_and_generated_files(tmp_path, monkeypatch):
    monkeypatch.setattr(package_submission, "__file__", str(tmp_path / "package_submission.py"))
    files = {
        "README.md": "project guide",
        "launcher.py": "services",
        "samples/cses1643_v1.py": "# example",
        "docs/verification-2026-10-05.md": "local student record",
        "docs/superpowers/plans/2026-10-05-review-fixes.md": "personal notes",
        "docs/.private.md": "local notes",
        "docs/ITERATIONS.md": "development history",
        "assets/01_workbench_overview.png": "documented screenshot",
        "assets/local.png": "unrelated screenshot",
        "web_app.py": "print('app')",
        ".env.example": "DEEPSEEK_API_KEY=your_key",
        ".env": "DEEPSEEK_API_KEY=private",
        ".streamlit/config.toml": "[theme]",
        "backend/app.py": "print('backend')",
        "docs/api_spec.md": "API",
        "docs/WALKTHROUGH.md": "order review",
        "docs/ACCEPTANCE.md": "acceptance tests",
        "工程笔记/README.md": "engineering index",
        "工程笔记/01-源码读取与审查证据.md": "evidence",
        "工程笔记/草稿.md": "private draft",
        "工程笔记/草稿/README.md": "private index",
        "assets/02_order_recheck.png": "second review",
        "assets/03_review_memory.png": "updated requirement",
        "order_log_42.txt": "runtime output",
        "coupon_access_log.txt": "runtime output",
        "order_logs/recent.txt": "runtime output",
        "__pycache__/web_app.pyc": "cache",
        ".git/config": "repository metadata",
    }
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    package_submission.package_project("10086", "tester")

    with ZipFile(tmp_path / "10086tester.zip") as archive:
        names = set(archive.namelist())

    assert names == {
        "README.md",
        "launcher.py",
        "samples/cses1643_v1.py",
        "assets/01_workbench_overview.png",
        "web_app.py",
        ".env.example",
        ".streamlit/config.toml",
        "backend/app.py",
        "docs/api_spec.md",
        "docs/WALKTHROUGH.md",
        "docs/ACCEPTANCE.md",
        "工程笔记/README.md",
        "工程笔记/01-源码读取与审查证据.md",
        "assets/02_order_recheck.png",
        "assets/03_review_memory.png",
    }


def test_submission_output_includes_optional_video(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(package_submission, "__file__", str(project / "package_submission.py"))
    (project / "README.md").write_text("guide", encoding="utf-8")
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"demo-video")
    result = package_submission.package_project(
        "10086", "张三", output_dir=tmp_path / "001Homework1", extra_files=[video],
    )
    assert result.name == "10086张三.zip"
    with ZipFile(result) as archive:
        assert archive.read("demo.mp4") == b"demo-video"
        assert archive.read("README.md") == b"guide"


def test_packager_does_not_follow_source_symlinks(tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("private", encoding="utf-8")
    root = tmp_path / "project"
    (root / "samples").mkdir(parents=True)
    try:
        (root / "samples" / "leak.py").symlink_to(outside)
    except OSError:
        pytest.skip("Windows account cannot create symbolic links")
    assert list(package_submission.submission_files(root)) == []


def test_packaging_error_preserves_previous_delivery(tmp_path, monkeypatch):
    monkeypatch.setattr(package_submission, "__file__", str(tmp_path / "package_submission.py"))
    (tmp_path / "README.md").write_text("guide", encoding="utf-8")
    previous = tmp_path / "10086tester.zip"
    previous.write_bytes(b"previous")
    def fail_write(*args, **kwargs):
        raise OSError("no space")
    monkeypatch.setattr(ZipFile, "open", fail_write)
    with pytest.raises(OSError):
        package_submission.package_project("10086", "tester")
    assert previous.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.tmp"))


def test_source_archive_is_independent_of_file_timestamps(tmp_path, monkeypatch):
    import os

    project = tmp_path / "source"
    project.mkdir()
    monkeypatch.setattr(package_submission, "__file__", str(project / "package_submission.py"))
    guide = project / "README.md"
    guide.write_text("test", encoding="utf-8")
    first = package_submission.package_project("10086", "Test").read_bytes()
    os.utime(guide, (1700000000, 1700000000))
    second = package_submission.package_project("10086", "Test").read_bytes()
    assert first == second


def test_repeated_video_names_do_not_replace_the_last_package(tmp_path, monkeypatch):
    monkeypatch.setattr(package_submission, "__file__", str(tmp_path / "package_submission.py"))
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fixture")
    previous = tmp_path / "10086Test.zip"
    previous.write_bytes(b"previous")
    with pytest.raises(ValueError):
        package_submission.package_project("10086", "Test", extra_files=[video, video])
    assert previous.read_bytes() == b"previous"


def test_extracted_source_can_review_the_included_example(tmp_path):
    import hashlib
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys

    archive = package_submission.package_project("10086", "Test", output_dir=tmp_path)
    root = tmp_path / "clean checkout"
    with ZipFile(archive) as delivery:
        assert delivery.testzip() is None
        names = delivery.namelist()
        assert "code_analyzer/workbench/view.py" in names
        assert ".streamlit/config.toml" in names
        assert "web_app.py" in names and "requirements.txt" in names
        assert not any(name.endswith((".env", ".zip", ".pptx", ".mp4")) for name in names)
        assert not any(name.startswith(("build/", "local-delivery/", ".git/")) for name in names)
        delivery.extractall(root)
    source = root / "samples/order_export.py"
    env = dict(os.environ, PYTHONIOENCODING="utf-8", AGENT_TIMEOUT="invalid")
    # Keep installed dependencies on the path but exclude the original checkout itself.
    checkout = Path(package_submission.__file__).resolve().parent
    env["PYTHONPATH"] = os.pathsep.join(
        value for value in env.get("PYTHONPATH", "").split(os.pathsep)
        if value and Path(value).resolve() != checkout
    )
    result = subprocess.run(
        [sys.executable, "-B", "cli.py", "review", str(source), "--offline", "--json",
         "--report", "build/check.json", "--fail-on", "high"],
        cwd=root, env=env, encoding="utf-8", capture_output=True, timeout=30,
    )
    assert result.returncode == 3, result.stderr
    report = json.loads(result.stdout)
    assert report == json.loads((root / "build/check.json").read_text(encoding="utf-8"))
    assert report["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert [issue["line"] for issue in report["issues"]] == [5, 11, 14]
    assert report["model_calls"] == 0 and not report["executed"]
