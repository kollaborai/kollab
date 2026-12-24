# Skill allowed-tools parsing regression tests.


import logging

import pytest

from kollabor_agent.agent_manager import Skill


@pytest.mark.parametrize(
    ("yaml_value", "expected"),
    [
        ("Read Bash", ["Read", "Bash"]),
        ("[Read, Bash]", ["Read", "Bash"]),
        ("[]", []),
        ('""', []),
    ],
)
def test_valid_allowed_tools(tmp_path, caplog, yaml_value, expected):
    skill_dir = tmp_path / "example"
    skill_dir.mkdir()
    path = skill_dir / "SKILL.md"
    path.write_text(
        f"---\nname: example\ndescription: Test skill\nallowed-tools: {yaml_value}\n---\nInstructions.\n"
    )
    with caplog.at_level(logging.WARNING):
        skill = Skill.from_file(path)
    assert skill is not None
    assert skill.allowed_tools == expected
    assert skill.content == "Instructions.\n"
    assert not caplog.records


@pytest.mark.parametrize(
    "yaml_value", ["null", "42", "true", "{Read: true}", "[Read, 42]", "[Read, null]"]
)
def test_malformed_allowed_tools_are_ignored(tmp_path, caplog, yaml_value):
    skill_dir = tmp_path / "example"
    skill_dir.mkdir()
    path = skill_dir / "SKILL.md"
    path.write_text(
        f"---\nname: example\ndescription: Test skill\nallowed-tools: {yaml_value}\n---\nInstructions.\n"
    )
    with caplog.at_level(logging.WARNING):
        skill = Skill.from_file(path)
    assert skill is not None
    assert skill.allowed_tools == []
    assert skill.description == "Test skill"
    assert skill.content == "Instructions.\n"
    assert "malformed 'allowed-tools'" in caplog.text
