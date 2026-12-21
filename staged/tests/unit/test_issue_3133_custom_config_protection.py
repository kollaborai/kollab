"""File tools protect plugin files in an overridden config directory."""

import pytest

from kollabor_agent.file_operations_executor import FileOperationsExecutor, PathAccessMode


@pytest.mark.parametrize("operation", ["file_read", "file_grep", "file_copy", "file_move"])
@pytest.mark.parametrize("directory", ["plugins", "plugin-data"])
def test_custom_config_plugin_files_are_denied(tmp_path, monkeypatch, operation, directory):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "custom"
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", f"  {root}  ")
    source = root / directory / "example" / "private.py"
    source.parent.mkdir(parents=True)
    source.write_text("private sentinel", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)
    executor.set_path_access_mode(PathAccessMode.ANYWHERE)
    result = executor.execute_operation({
        "type": operation,
        "file": str(source),
        "from": str(source),
        "to": str(tmp_path / "copy"),
        "pattern": "sentinel",
    })
    assert result == {"success": False, "error": "Access to protected file denied"}
    assert source.read_text(encoding="utf-8") == "private sentinel"


def test_custom_config_aliases_and_unrelated_files(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "custom"
    source = root / "plugins" / "example" / "code.py"
    source.parent.mkdir(parents=True)
    source.write_text("private sentinel", encoding="utf-8")
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(alias))
    link = tmp_path / "code-link"
    link.symlink_to(source)
    normal = root / "config.json"
    normal.write_text("normal config", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)
    executor.set_path_access_mode(PathAccessMode.ANYWHERE)
    for path in (source, alias / "plugins/example/code.py", link):
        result = executor.execute_operation({"type": "file_read", "file": str(path)})
        assert result == {"success": False, "error": "Access to protected file denied"}
    assert executor.execute_operation({"type": "file_read", "file": str(normal)})["success"]
