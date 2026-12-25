"""Keep the Hub Rebirth guide aligned with the runtime context contract."""

from pathlib import Path


def test_rebirth_guide_describes_acknowledged_stream_and_ledger_authority():
    guide = Path("docs/reference/agent-guide/hub.md").read_text(encoding="utf-8")
    rebirth = guide.split("**Rebirth**", maxsplit=1)[1].splitlines()[0]

    assert "historical evidence" in rebirth
    assert "not replayed" in rebirth
    assert "TaskLedger" in rebirth and "current assignments" in rebirth
    assert "plus the last 15 stream entries" not in rebirth
