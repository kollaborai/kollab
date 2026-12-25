from types import SimpleNamespace

from kollabor.state.chat_stream import ChatStreamService


def test_terminal_prompt_title_identifies_tool():
    stream = ChatStreamService(SimpleNamespace())
    stream._on_permission_prompt("session", {"details": {
        "permission_id": "permission", "tool_type": "terminal", "command": "./publish",
    }})
    data = stream._log("session")._events[-1]["data"]["parts"][0]["data"]
    assert data["title"] == "terminal"
