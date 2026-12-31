"""Submission archives contain project sources without local secrets or run output."""

from zipfile import ZipFile
import pytest

import package_submission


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
        "docs/ITERATIONS.md",
        "assets/01_workbench_overview.png",
        "web_app.py",
        ".env.example",
        ".streamlit/config.toml",
        "backend/app.py",
        "docs/api_spec.md",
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
    monkeypatch.setattr(ZipFile, "write", fail_write)
    with pytest.raises(OSError):
        package_submission.package_project("10086", "tester")
    assert previous.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.tmp"))
