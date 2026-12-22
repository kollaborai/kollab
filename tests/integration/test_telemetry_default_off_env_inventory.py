"""Pin current child environment builders before telemetry propagation ships.

This is an inventory of real producers, not tests for a future envscrub API.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from kollabor.daemon import restart_env
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor_agent.mcp_integration import MCPServerConnection
from kollabor_agent.process_manager import SubprocessStrategy
from kollabor_agent.shell_executor import ShellExecutor


AMBIENT = {
    "PATH": "/bin:/usr/bin",
    "HOME": "/tmp/telemetry-env-home",
    "TRACEPARENT": "00-11111111111111111111111111111111-2222222222222222-01",
    "TRACESTATE": "vendor=value",
    "BAGGAGE": "sample=yes",
    "OTEL_EXPORTER_OTLP_HEADERS": "x-test-header=synthetic-value",
    "APP_MARKER": "kept",
}


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
def test_shell_executor_filter_is_exact_and_does_not_add_keys(telemetry):
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    actual = ShellExecutor.__new__(ShellExecutor)._filter_env(env)
    assert actual == env
    assert set(actual) == set(env)


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
def test_process_manager_filter_is_exact_and_does_not_add_keys(telemetry):
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    actual = SubprocessStrategy._filter_env(env)
    assert actual == env
    assert set(actual) == set(env)


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
async def test_mcp_stdio_builder_passes_ambient_environment_exactly(monkeypatch, telemetry):
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    monkeypatch.setattr(os, "environ", env)
    captured = {}

    class Pipe:
        async def read(self, *_args):
            return b""

    class Proc:
        stdout = Pipe()
        stderr = Pipe()

    async def spawn(*_args, **kwargs):
        captured.update(kwargs["env"])
        return Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    conn = MCPServerConnection("inventory", "server", extra_env={"EXTRA": "yes"})
    assert await conn.connect()
    assert captured == {**env, "EXTRA": "yes"}
    assert set(captured) == set(env) | {"EXTRA"}


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
def test_acp_safe_env_builder_preserves_current_non_provider_environment(monkeypatch, telemetry):
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    monkeypatch.setattr(os, "environ", env)
    runner = ACPRunner(ACPProfile("inventory", ("/bin/echo",), env={"ACP_MARKER": "yes"}), persist_profile_resolution=False)
    _command, actual, _cwd = runner.profile.resolve(persist_cache=False)
    expected = {**env, "ACP_MARKER": "yes"}
    # _resolve_command owns PATH construction; it is the only ambient value changed.
    expected["PATH"] = actual["PATH"]
    assert actual == expected
    assert set(actual) == set(expected)


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
def test_daemon_restart_environment_only_adds_its_documented_markers(telemetry):
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    actual = restart_env("session-inventory", environ=env)
    from kollabor.daemon import DETACHED_CHILD_ENV, RESUME_SESSION_ENV

    assert actual == {**env, DETACHED_CHILD_ENV: "1", RESUME_SESSION_ENV: "session-inventory"}
    assert set(actual) - set(env) == {DETACHED_CHILD_ENV, RESUME_SESSION_ENV}
