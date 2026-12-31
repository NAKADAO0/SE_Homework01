"""Tool calls cannot escape configured workspaces or inherit model credentials."""
from codemate.tools import get_default_tool_registry


def test_file_calls_reject_outside_and_secrets(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "outside.py").write_text("private", encoding="utf-8")
    (root / ".env").write_text("private", encoding="utf-8")
    registry = get_default_tool_registry(workspace_dir=root)
    for path in ["../outside.py", str(tmp_path / "outside.py"), ".env"]:
        assert registry.execute("read_file", {"path": path})["success"] is False
    assert registry.execute("write_file", {"path": "../new.py", "content": "bad"})["success"] is False
    assert not (tmp_path / "new.py").exists()
    assert registry.execute("lint_code", {"file_path": "../outside.py"})["success"] is False


def test_registered_file_tools_use_configured_root(tmp_path):
    (tmp_path / "hello.py").write_text("print('workspace')", encoding="utf-8")
    registry = get_default_tool_registry(workspace_dir=tmp_path)
    assert registry.execute("read_file", {"path": "hello.py"})["success"] is True
    tools = {t.name: t for t in registry.to_langchain_tools()}
    assert tools["read_file"].invoke({"path": "hello.py"})["success"] is True


def test_execution_disabled_by_default(tmp_path):
    registry = get_default_tool_registry(workspace_dir=tmp_path)
    assert not registry.execute("execute_python_code", {"code": "print(1)"})["success"]


def test_enabled_execution_removes_secrets_and_uses_temporary_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy-private-key")
    monkeypatch.setenv("UNRELATED_SECRET", "dummy-private-key")
    registry = get_default_tool_registry(workspace_dir=tmp_path, allow_execution=True)
    result = registry.execute("execute_python_code", {"code":
        "import os, pathlib; print(os.getenv('DEEPSEEK_API_KEY')); "
        "print(os.getenv('UNRELATED_SECRET')); pathlib.Path('generated.txt').write_text('ok')"})
    assert result["success"] is True
    assert "dummy-private-key" not in result["output"]
    assert result["output"].strip() == "None\nNone"
    assert not (tmp_path / "generated.txt").exists()


def test_listing_hides_credentials(tmp_path):
    (tmp_path / ".env").write_text("secret", encoding="utf-8")
    (tmp_path / "code.py").write_text("print(1)", encoding="utf-8")
    registry = get_default_tool_registry(workspace_dir=tmp_path)
    result = registry.execute("list_directory", {"path": "."})
    assert result["success"]
    assert result["output"] == ["code.py"]


def test_secret_path_case_variants_are_rejected(tmp_path):
    (tmp_path / ".ENV").write_text("dummy-secret", encoding="utf-8")
    registry = get_default_tool_registry(workspace_dir=tmp_path)
    assert not registry.execute("read_file", {"path": ".ENV"})["success"]
    assert not registry.execute("read_file", {"path": ".env"})["success"]
