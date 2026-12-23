import json

import pytest

from kollabor_ai.session_parser import parse_session_jsonl


@pytest.mark.parametrize("invalid_record", [None, [], "record", 42, True])
def test_non_object_jsonl_record_does_not_hide_session(tmp_path, invalid_record):
    session_file = tmp_path / "session.jsonl"
    metadata = {
        "type": "conversation_metadata",
        "startTime": "2026-12-08T12:00:00",
        "cwd": "/tmp/project",
    }
    session_file.write_text(
        "\n".join(
            [
                json.dumps(metadata),
                "{malformed json",
                json.dumps(invalid_record),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    result = parse_session_jsonl(session_file)

    assert result is not None
    assert result["start_time"] == metadata["startTime"]
    assert result["working_directory"] == metadata["cwd"]
