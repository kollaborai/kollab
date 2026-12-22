"""Pin current child environment builders before telemetry propagation ships.

This is an inventory of real producers, not tests for a future envscrub API.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from kollabor.daemon import restart_env
from kollabor.config_hooks import ConfigHookLoader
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
    assert set(captured) == set(env) | {"EXTRA"}
    assert {key: captured[key] for key in env} == env
    assert captured["EXTRA"] == "yes"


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


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
async def test_config_hook_subprocess_inherits_only_the_synthetic_ambient_environment(
    monkeypatch, telemetry
):
    """Config hooks currently rely on asyncio's inherited env (no env kwarg)."""
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    captured = {}
    real_spawn = asyncio.create_subprocess_exec

    async def spawn(*args, **kwargs):
        captured.update(args=args, kwargs=kwargs)
        return await real_spawn(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    runner = ConfigHookLoader.__new__(ConfigHookLoader)
    import shlex
    script = "import json,os; print(json.dumps({'keys':sorted(os.environ),'synthetic':{k:os.environ[k] for k in " + repr(list(AMBIENT) + ["KOLLAB_TELEMETRY"]) + " if k in os.environ}}))"
    command = " ".join(shlex.quote(arg) for arg in (sys.executable, "-c", script))
    result = await runner._run_command(command, "{}", 5)

    assert result[0] == 0
    import json
    inherited = json.loads(result[1])
    assert set(inherited["keys"]) >= set(AMBIENT)
    assert "KOLLAB_TELEMETRY" in inherited["keys"] if telemetry is not None else "KOLLAB_TELEMETRY" not in inherited["keys"]
    expected = {key: os.environ[key] for key in set(AMBIENT) | {"KOLLAB_TELEMETRY"} if key in os.environ}
    assert inherited["synthetic"] == expected
    assert captured["args"] == (sys.executable, "-c", script)
    assert "env" not in captured["kwargs"]
