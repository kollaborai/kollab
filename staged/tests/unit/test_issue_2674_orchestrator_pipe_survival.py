"""Detached orchestrator agents survive closure of the parent's output reader (#2674)."""

import asyncio
import subprocess
import sys

from kollabor_config import proc_ctl
from plugins.agent_orchestrator.models import AgentSession
from plugins.agent_orchestrator.orchestrator import AgentOrchestrator


def test_clean_shutdown_keeps_the_output_pipe_readable_for_spawned_agents():
    child = proc_ctl.start_child(
        [
            sys.executable,
            "-u",
            "-c",
            "import os, signal; os.write(1, b'agent output\\n'); os.write(2, b'write completed\\n'); signal.pause()",
        ],
        detached=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    orchestrator = AgentOrchestrator(project_name="test")
    orchestrator.agents["worker"] = AgentSession(
        name="worker",
        full_name="test-worker",
        status="running",
        start_time=0,
        proc=child,
    )

    try:
        asyncio.run(orchestrator.shutdown())
        child.stdout.close()
        assert child.stderr.readline() == b"write completed\n"
        assert child.poll() is None
    finally:
        if child.poll() is None:
            proc_ctl.kill(child.pid)
        child.wait(timeout=2)
        child.stderr.close()
