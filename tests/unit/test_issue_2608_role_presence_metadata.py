"""Role metadata must survive the presence handoff to remote peers."""

from kollabor_agent.runtime import AgentRuntime


def test_role_metadata_survives_presence_round_trip():
    local = AgentRuntime(name="claims-agent")
    local.display_name = "Claims Specialist"
    local.division = "Claims"

    record = local.to_presence_dict()
    remote = AgentRuntime.from_presence_dict(record)

    assert record.get("display_name") == "Claims Specialist"
    assert record.get("division") == "Claims"
    assert remote.display_name == "Claims Specialist"
    assert remote.division == "Claims"
