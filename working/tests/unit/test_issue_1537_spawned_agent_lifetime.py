"""Spawned agents have an independent lifetime by default (#1537)."""

import asyncio

from plugins.agent_orchestrator.models import AgentSession
from plugins.agent_orchestrator.orchestrator import AgentOrchestrator


class StubProcess:
    def __init__(self):
        self.pid = 12345
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def wait(self, timeout=None):
        return self.returncode


def _orchestrator_with_agent(*, stop_spawned_on_shutdown=False):
    options = {"stop_spawned_on_shutdown": True} if stop_spawned_on_shutdown else {}
    orchestrator = AgentOrchestrator(project_name="test", **options)
    process = StubProcess()
    orchestrator.agents["worker"] = AgentSession(
        name="worker",
        full_name="test-worker",
        status="running",
        start_time=0,
        proc=process,
    )
    return orchestrator, process


def test_shutdown_leaves_spawned_agent_running_by_default():
    orchestrator, process = _orchestrator_with_agent()

    asyncio.run(orchestrator.shutdown())

    assert process.poll() is None
    assert not process.terminated
    assert orchestrator.agents == {}


def test_shutdown_stops_spawned_agents_when_configured():
    orchestrator, process = _orchestrator_with_agent(stop_spawned_on_shutdown=True)

    asyncio.run(orchestrator.shutdown())

    assert process.poll() == 0
    assert process.terminated
    assert orchestrator.agents == {}
