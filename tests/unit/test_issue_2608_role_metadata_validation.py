"""Invalid display metadata must not be treated as absent metadata."""

import json

import pytest

from kollabor_agent.agent_manager import Agent


@pytest.mark.parametrize("field", ["display_name", "division"])
def test_null_role_metadata_is_rejected(tmp_path, field):
    folder = tmp_path / "role"
    folder.mkdir()
    (folder / "system_prompt.md").write_text("Role prompt", encoding="utf-8")
    (folder / "agent.json").write_text(json.dumps({field: None}), encoding="utf-8")
    errors = {}

    assert Agent.from_directory(folder, load_errors=errors) is None
    assert "role" in errors
