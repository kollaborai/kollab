"""The requested crews resolve the Dispute Resolution Specialist (#2607)."""

import json
from pathlib import Path

import pytest

from plugins.hub import rosters

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("crew", "router", "route_instruction"),
    [
        (
            "personal-crew",
            "chief-of-staff",
            "Disputes -> the Dispute Resolution Specialist",
        ),
        (
            "small-business-crew",
            "small-business-advisor",
            "Route disputes to the Dispute Resolution Specialist.",
        ),
    ],
)
def test_dispute_specialist_is_available_to_crew(
    crew, router, route_instruction, tmp_path, monkeypatch
):
    monkeypatch.setattr(rosters, "get_config_directory", lambda: tmp_path / "user")
    library = rosters.load_library(tmp_path)
    assert not library.problems
    personas = library.rosters[crew].personas
    persona = next(p for p in personas if p.agent == "dispute-resolution")
    role = json.loads((ROOT / "bundles/agents/dispute-resolution/agent.json").read_text())
    assert persona.display_name == role["display_name"]
    assert "dispute-playbook" in persona.skills
    assert "dispute-playbook" in role["skills"]
    router_persona = next(p for p in personas if p.name == router)
    assert route_instruction in router_persona.prompt
