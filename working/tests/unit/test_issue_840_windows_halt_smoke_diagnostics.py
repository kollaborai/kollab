import pytest

from scripts import windows_halt_smoke as smoke


def test_waiter_restart_timeout_includes_presence_halted_and_log_tail(tmp_path):
    presence = tmp_path / "presence"
    presence.mkdir()
    agent = presence / "agent.json"
    agent.write_text('{"pid": 12, "project": "project"}', encoding="utf-8")
    halted = presence / "halted-34.json"
    halted.write_text('{"pid": 34}', encoding="utf-8")
    log = tmp_path / "detached.log"
    log.write_text("waiter started\nwaiter is still waiting\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        smoke.wait_until(
            lambda: False,
            0,
            "the waiter restarted the agent",
            why=lambda: smoke.waiter_diagnostics(presence, log),
        )

    message = str(error.value)
    assert "windows halt smoke: not within 0s: the waiter restarted the agent" in message
    assert "agent.json" in message and "pid=12" in message
    assert "halted-34.json" in message
    assert "waiter is still waiting" in message
