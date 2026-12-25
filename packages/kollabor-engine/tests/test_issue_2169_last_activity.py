import json
from datetime import datetime
from unittest.mock import patch

from kollabor_engine.routes.sessions import _last_activity


def test_last_activity_tracks_messages_and_tools_but_not_metadata(tmp_path):
    path = tmp_path / "chat.jsonl"

    def add(kind, timestamp, **extra):
        with path.open("a") as stream:
            stream.write(json.dumps({"type": kind, "timestamp": timestamp, **extra}) + "\n")

    def epoch(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()

    first = "2026-01-01T00:00:00Z"
    second = "2026-01-01T00:01:00Z"
    third = "2026-01-01T00:02:00Z"
    add("user", first, message={"role": "user", "content": "hello"})
    assert _last_activity(path) == epoch(first)
    with patch("pathlib.Path.open", side_effect=AssertionError("unchanged file opened")):
        assert _last_activity(path) == epoch(first)
    add("conversation_metadata", second)
    add("system", second, subtype="settings")
    assert _last_activity(path) == epoch(first)
    add("assistant", second, message={"role": "assistant", "content": "hello"})
    assert _last_activity(path) == epoch(second)
    add("system", third, subtype="tool_result", toolUseID="1", tool_result={})
    assert _last_activity(path) == epoch(third)
