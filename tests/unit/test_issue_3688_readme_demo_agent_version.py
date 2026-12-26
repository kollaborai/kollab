"""Issue #3688: the demo agent for the README pictures names the protocol version it really speaks."""

import sys
from pathlib import Path

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

STANDIN = Path(__file__).resolve().parents[2] / "scripts/readme_shots/acp_standin.py"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["claude", "codex"])
async def test_kollab_starts_the_demo_agent_and_gets_an_answer(
    tmp_path, monkeypatch, role
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(
        ACPRunner, "_recover_session_processes", lambda self: None
    )  # it lists every program here
    runner = ACPRunner(
        ACPProfile("demo", (sys.executable, str(STANDIN), role), cwd=str(tmp_path)),
        remember_options=False,
        persist_profile_resolution=False,
    )
    try:
        await runner.start()
        assert runner.protocol_status == "ACP protocol: v1 (transition)"
        assert (
            await runner.prompt(f"You are {role}, an agent on the Kollab mesh.")
        ).text == "Ready."
    finally:
        await runner.close()
