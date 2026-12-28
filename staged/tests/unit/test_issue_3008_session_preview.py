import json

import pytest

from kollabor_ai.session_parser import parse_session_jsonl


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ([{"type": "tool_use", "name": "search", "input": {}},
          {"type": "text", "text": "The answer is 42."}], "The answer is 42."),
        ([{"type": "text", "text": "First"}, {"type": "tool_use"},
          {"text": "世界"}], "First\n世界"),
        ([None, {"type": "tool_use"}, {"type": "text", "text": "After"}], "After"),
        ([], ""),
        ([{"type": "tool_use"}], ""),
        ("Plain text", "Plain text"),
        ([{"type": "text", "text": "é" * 101}], "é" * 100 + "..."),
    ],
)
def test_session_preview_reconstructs_assistant_text(tmp_path, content, expected):
    session_file = tmp_path / "session.jsonl"
    record = {
        "type": "assistant",
        "timestamp": "2026-12-17T12:00:00Z",
        "message": {"role": "assistant", "content": content},
    }
    session_file.write_text(json.dumps(record) + "\n", encoding="utf-8")

    result = parse_session_jsonl(session_file)

    assert result is not None
    assert result["preview_messages"] == [
        {"role": "assistant", "content": expected, "timestamp": record["timestamp"]}
    ]


def test_session_preview_ignores_non_string_text_blocks(tmp_path):
    session_file = tmp_path / "session.jsonl"
    record = {
        "type": "assistant",
        "timestamp": "2026-12-17T12:00:00Z",
        "message": {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "name": "search", "input": {}},
                {"type": "text", "text": 42},
            ],
        },
    }
    session_file.write_text(json.dumps(record) + "\n", encoding="utf-8")

    result = parse_session_jsonl(session_file)

    assert result is not None
    assert result["preview_messages"] == [
        {"role": "assistant", "content": "", "timestamp": record["timestamp"]}
    ]
