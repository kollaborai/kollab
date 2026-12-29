import pytest

from kollabor_agent.file_operations_executor import FileOperationsExecutor


@pytest.fixture
def read_file(tmp_path):
    (tmp_path / "sample.txt").write_text("first\nsécоnd\nthird\n", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)

    def read(lines):
        return executor.execute_operation(
            {"type": "file_read", "file": "sample.txt", "lines": lines}
        )

    return read


@pytest.mark.parametrize("lines", ["3-1", "2-1", " 3 - 2 "])
def test_reversed_line_range_is_an_error(read_file, lines):
    for _ in range(2):
        result = read_file(lines)
        assert result["success"] is False
        assert "Invalid line specification" in result["error"]


@pytest.mark.parametrize(
    ("lines", "expected"),
    [("1-3", "first\nsécоnd\nthird"), ("2-2", "sécоnd"), ("2", "sécоnd")],
)
def test_ordered_and_single_line_reads_still_work(read_file, lines, expected):
    result = read_file(lines)
    assert result["success"] is True
    assert result["output"].endswith(expected)


def test_malformed_line_range_is_an_error(read_file):
    result = read_file("1-x")
    assert result["success"] is False
    assert "Invalid line specification" in result["error"]
