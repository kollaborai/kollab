from kollabor_agent.file_operations_executor import FileOperationsExecutor


def test_file_read_accepts_filename_with_consecutive_dots(tmp_path):
    target = tmp_path / "report..txt"
    target.write_text("report contents", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)

    result = executor.execute_operation({"type": "file_read", "file": target.name})

    assert result["success"]
    assert "report contents" in result["output"]


def test_file_read_rejects_parent_traversal_component(tmp_path):
    outside_file = tmp_path.parent / "outside.txt"
    outside_file.write_text("outside contents", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)

    result = executor.execute_operation(
        {"type": "file_read", "file": "../outside.txt"}
    )

    assert not result["success"]
    assert "Path traversal detected" in result["error"]
