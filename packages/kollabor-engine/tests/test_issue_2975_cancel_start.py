"""#2975: cancelling a voice start that is still preparing must stop it."""

from __future__ import annotations

import asyncio

import pytest
from kollabor_engine.voice_runtime_host import (
    EngineRuntimeHost,
    ResolvedVoiceTarget,
)
from kollabor_engine.voice_types import (
    CreateVoiceSessionRequest,
    RuntimeStatus,
    StopVoiceSessionRequest,
)


class FakeSessionResolver:
    async def resolve(
        self, owner_id: str, control_session_id: str, selected_thread_id: str | None
    ) -> ResolvedVoiceTarget:
        return ResolvedVoiceTarget(
            agent_id="agent-from-engine",
            thread_id=selected_thread_id,
            voice_provider_profile_id="voice-profile-1",
            voice_prompt_revision="voice-prompt-r1",
            service_lease_epoch=7,
        )


class BlockingRuntimeBackend:
    def __init__(self, *, ensure_runtime: bool = False) -> None:
        self.start_entered = asyncio.Event()
        self.release_start = asyncio.Event()
        self.setup_entered = asyncio.Event()
        self.release_setup = asyncio.Event()
        self.start_calls = []
        self.stop_calls = []
        self.starts_cancelled = 0
        self.setups_cancelled = 0
        if ensure_runtime:
            self.ensure_runtime = self._ensure_runtime

    async def _ensure_runtime(self, progress) -> None:
        progress("Installing voice runtime")
        self.setup_entered.set()
        try:
            await self.release_setup.wait()
        except asyncio.CancelledError:
            self.setups_cancelled += 1
            raise

    async def prepare(self) -> RuntimeStatus:
        return RuntimeStatus(
            state="ready",
            component="livekit_server",
            progress=1.0,
            detail="ready",
            retryable=False,
        )

    async def start_session(self, binding):
        self.start_calls.append(binding)
        self.start_entered.set()
        try:
            await self.release_start.wait()
        except asyncio.CancelledError:
            self.starts_cancelled += 1
            raise
        return {"room": f"room-{binding.voice_session_id}-{binding.generation}"}

    async def stop_session(self, binding, handle, reason) -> None:
        self.stop_calls.append((binding, handle, reason))


def _request() -> CreateVoiceSessionRequest:
    return CreateVoiceSessionRequest(selected_thread_id="thread-1")


def _host(backend: BlockingRuntimeBackend) -> EngineRuntimeHost:
    return EngineRuntimeHost(
        session_resolver=FakeSessionResolver(),
        runtime=backend,
        platform_supported=lambda: True,
    )


@pytest.mark.asyncio
async def test_stop_while_starting_cancels_the_start_and_settles_stopped():
    backend = BlockingRuntimeBackend()
    host = _host(backend)
    starting = await host.create_session("owner-1", "session-1", _request())
    await backend.start_entered.wait()

    stopping = await host.stop_session(
        "owner-1",
        starting.voice_session_id,
        StopVoiceSessionRequest(generation=1, reason="user"),
    )
    assert stopping.state == "stopping"

    await host.wait_for_background_tasks()

    stopped = await host.get_status("owner-1", starting.voice_session_id)
    assert stopped.state == "stopped"
    assert stopped.generation == 2
    assert backend.starts_cancelled == 1
    assert backend.stop_calls == []


@pytest.mark.asyncio
async def test_stop_during_runtime_setup_cancels_before_a_worker_starts():
    backend = BlockingRuntimeBackend(ensure_runtime=True)
    host = _host(backend)
    starting = await host.create_session("owner-1", "session-1", _request())
    await backend.setup_entered.wait()

    stopping = await host.stop_session(
        "owner-1",
        starting.voice_session_id,
        StopVoiceSessionRequest(generation=1, reason="user"),
    )
    assert stopping.state == "stopping"

    await host.wait_for_background_tasks()

    stopped = await host.get_status("owner-1", starting.voice_session_id)
    assert stopped.state == "stopped"
    assert backend.setups_cancelled == 1
    assert backend.start_calls == []
    assert backend.stop_calls == []


@pytest.mark.asyncio
async def test_shutdown_cancels_a_pending_start_instead_of_waiting_for_it():
    backend = BlockingRuntimeBackend()
    host = _host(backend)
    starting = await host.create_session("owner-1", "session-1", _request())
    await backend.start_entered.wait()

    await asyncio.wait_for(host.shutdown(), timeout=1)

    stopped = await host.get_status("owner-1", starting.voice_session_id)
    assert stopped.state == "stopped"
    assert backend.starts_cancelled == 1
    assert backend.stop_calls == []


@pytest.mark.asyncio
async def test_a_start_keeps_the_shared_setup_wanted_until_it_ends(tmp_path, monkeypatch):
    """The models load after the installation. The setup ends when nobody waits, so the start says that it waits."""
    from kollabor_engine.voice_livekit import LiveKitRuntime

    monkeypatch.setenv("KOLLAB_VOICE_ROOT", str(tmp_path))
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")
    waiting, mark = asyncio.Event(), tmp_path / "wanted"

    async def server_that_never_starts():
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(runtime, "_worker_command", lambda: (["worker"], {}))
    monkeypatch.setattr(runtime, "_ensure_server", server_that_never_starts)
    start = asyncio.create_task(runtime.start_session(None))
    await asyncio.wait_for(waiting.wait(), 5)
    for _ in range(2):  # said again and again, not once
        async with asyncio.timeout(10):
            while not mark.exists():
                await asyncio.sleep(0.05)
        mark.unlink()
    start.cancel()
    await asyncio.gather(start, return_exceptions=True)
    mark.unlink(missing_ok=True)
    await asyncio.sleep(1.5)
    assert not mark.exists(), "Cancel ends the wait"
