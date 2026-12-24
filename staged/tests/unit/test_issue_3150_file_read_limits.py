from unittest.mock import Mock

import pytest

from kollabor_agent.file_operations_executor import FileOperationsExecutor


@pytest.mark.parametrize("field", ["offset", "limit"])
@pytest.mark.parametrize("with_context", [False, True])
def test_negative_read_bounds_are_rejected_before_context_lookup(tmp_path, field, with_context):
    (tmp_path / "sample.txt").write_text("zero\none\ntwo\nthree", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)
    context = Mock() if with_context else None
    if context is not None:
        context.file_read_hook.return_value = {"action": "stale", "content": b"cached"}
    executor._get_context_service = Mock(return_value=context)

    result = executor.execute_operation(
        {"type": "file_read", "file": "sample.txt", field: -1}
    )

    assert result["success"] is False
    assert field in result["error"] and "non-negative" in result["error"]
    if context is not None:
        context.file_read_hook.assert_not_called()


@pytest.mark.parametrize(
    ("bounds", "expected"),
    [({}, "zero\none\ntwo\nthree"), ({"offset": 1, "limit": 2}, "one\ntwo"),
     ({"offset": 0, "limit": 0}, ""), ({"offset": 8}, "")],
)
def test_nonnegative_read_bounds_still_work(tmp_path, bounds, expected):
    (tmp_path / "sample.txt").write_text("zero\none\ntwo\nthree", encoding="utf-8")
    executor = FileOperationsExecutor(workspace=tmp_path)
    executor._get_context_service = Mock(return_value=None)

    result = executor.execute_operation({"type": "file_read", "file": "sample.txt", **bounds})

    assert result["success"] is True
    assert result["output"].split("\n\n", 1)[1] == expected
