import pytest

from kollabor_agent.file_operations_executor import FileOperationsExecutor


@pytest.fixture
def read_file(tmp_path):
    (tmp_path / "sample.txt").write_text("alpha\nbéta\ngamma\n", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)

    def read(lines):
        return executor.execute_operation(
            {"type": "file_read", "file": "sample.txt", "lines": lines}
        )

    return read


@pytest.mark.parametrize("lines", ["0", "0-1", "0-0", "1-0", " 0 - 2 "])
def test_zero_line_numbers_are_rejected(read_file, lines):
    result = read_file(lines)
    assert result["success"] is False
    assert "Invalid line specification" in result["error"]


@pytest.mark.parametrize(
    ("lines", "expected"),
    [("1", "alpha"), ("1-2", "alpha\nbéta"), ("2-2", "béta")],
)
def test_positive_line_numbers_remain_inclusive(read_file, lines, expected):
    result = read_file(lines)
    assert result["success"] is True
    assert result["output"].endswith(expected)
