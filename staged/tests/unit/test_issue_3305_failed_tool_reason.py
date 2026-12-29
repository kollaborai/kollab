"""A failed tool call shows its reason in the live chat (#3305)."""

import pytest

from kollabor.state.chat_stream import ChatStreamService
from kollabor_agent.tool_executor import ToolExecutor
from tests.unit.test_chat_stream_producers import _publish, _snapshot_rows, _State


@pytest.fixture
def live():
    state = _State()
    stream = ChatStreamService(state)
    stream.attach_display_tap()
    return state, stream


def shown(stream):
    _, rows = _snapshot_rows(stream)
    (part,) = next(row for row in rows if row["kind"] == "tool")["parts"]
    return part["is_error"], part["result"]


@pytest.mark.asyncio
async def test_a_tool_the_agent_may_not_use_says_so(live):
    state, stream = live
    executor = ToolExecutor(None, state._event_bus)
    executor.set_bundle_scope(["hub-msg"])
    await executor.execute_tool({"id": "task_approve_0", "type": "task_approve", "task_id": "t-1"})
    failed, text = shown(stream)
    assert failed
    assert "does not have access to the task-approve tool" in text


@pytest.mark.parametrize(
    ("success", "output", "error", "text"),
    [
        (False, "", "No such file", "No such file"),
        (False, None, "No such file", "No such file"),
        (False, "bad flag", "Exit code 2: bad flag", "Exit code 2: bad flag"),
        (False, "copied 3 files", "Timed out after 30s", "Timed out after 30s\n\ncopied 3 files"),
        (False, "it broke", "", "it broke"),
        (True, "done", "", "done"),
    ],
)
def test_the_reason_comes_first_and_the_output_is_kept(live, success, output, error, text):
    state, stream = live
    _publish(state, "tool_result", turn_id="t", tool_id="call", success=success, output=output, error=error)
    assert shown(stream) == (not success, text)
