import pytest

from kollabor_agent.file_operations_executor import FileOperationsExecutor


@pytest.mark.parametrize(
    ("text", "bounds"),
    [
        ("alpha\nbeta\n", {"offset": 10, "limit": 2}),
        ("alpha\nbeta", {"offset": 2}),
        ("", {"offset": 5, "limit": 1}),
        ("café\n世界", {"offset": 0, "limit": 0}),
    ],
)
def test_empty_page_has_no_line_range(tmp_path, text, bounds):
    (tmp_path / "sample.txt").write_text(text, encoding="utf-8")
    result = FileOperationsExecutor(workspace=tmp_path).execute_operation(
        {"type": "file_read", "file": "sample.txt", **bounds}
    )

    assert result["success"] is True
    header, content = result["output"].split("\n\n", 1)
    assert "Read 0 lines from" in header
    assert "(lines " not in header
    assert content == ""


def test_nonempty_page_keeps_its_range_and_content(tmp_path):
    (tmp_path / "sample.txt").write_text("alpha\ncafé\n世界", encoding="utf-8")
    result = FileOperationsExecutor(workspace=tmp_path).execute_operation(
        {"type": "file_read", "file": "sample.txt", "offset": 1, "limit": 2}
    )

    assert result["success"] is True
    assert "Read 2 lines from" in result["output"]
    assert "(lines 2-3):\n\ncafé\n世界" in result["output"]
