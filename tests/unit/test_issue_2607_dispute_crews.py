"""The requested crews resolve the Dispute Resolution Specialist (#2607)."""

import json
from pathlib import Path

import pytest

from plugins.hub import rosters

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("crew", ["personal-crew", "small-business-crew"])
def test_dispute_specialist_is_available_to_crew(crew, tmp_path, monkeypatch):
    monkeypatch.setattr(rosters, "get_config_directory", lambda: tmp_path / "user")
    library = rosters.load_library(tmp_path)
    assert not library.problems
    persona = next(p for p in library.rosters[crew].personas if p.agent == "dispute-resolution")
    role = json.loads((ROOT / "bundles/agents/dispute-resolution/agent.json").read_text())
    assert persona.display_name == role["display_name"]
    assert "dispute-playbook" in persona.skills
    assert "dispute-playbook" in role["skills"]
