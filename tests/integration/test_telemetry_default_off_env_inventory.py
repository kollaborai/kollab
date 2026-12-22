"""Pin current child environment builders before telemetry propagation ships.

This is an inventory of real producers, not tests for a future envscrub API.
"""

from __future__ import annotations

import asyncio
import io
import os
import sys
from pathlib import Path

import pytest
from unittest.mock import AsyncMock

from kollabor.daemon import restart_env
from kollabor.config_hooks import ConfigHookLoader
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor_agent.mcp_integration import MCPServerConnection
from kollabor_agent.process_manager import SubprocessStrategy
from kollabor_agent.shell_executor import ShellExecutor
from kollabor_engine.daemon_pool import DaemonPool
from plugins.agent_orchestrator.orchestrator import AgentOrchestrator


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


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
async def test_daemon_pool_spawn_captures_real_child_environment(monkeypatch, tmp_path, telemetry, tracing):
    env = {k: v for k, v in AMBIENT.items() if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}}
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    monkeypatch.setattr(os, "environ", env)
    captured = {}
    process = type("Process", (), {"poll": lambda self: 0, "wait": lambda self, timeout=None: 0})()
    pool = DaemonPool()
    pool._assign_identity = lambda *_args: "inventory"
    monkeypatch.setattr("kollabor.binary.kollab_argv", lambda: ["kollab"])
    monkeypatch.setattr("kollabor_config.proc_ctl.start_child", lambda *args, **kwargs: (captured.update(kwargs) or process))
    monkeypatch.setattr(pool, "_await_socket", AsyncMock(return_value="inventory.sock"))
    monkeypatch.setattr("kollabor_engine.daemon_pool.DaemonHandle.connect", AsyncMock(return_value=None))
    await pool.spawn("inventory", workspace=str(tmp_path))
    assert captured["env"] == env | {"MENTIKO_SESSION_ID": "inventory"}


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
async def test_acp_runner_start_captures_resolved_child_environment(monkeypatch, telemetry, tracing):
    env = {k: v for k, v in AMBIENT.items() if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}}
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    monkeypatch.setattr(os, "environ", env)
    captured = {}
    runner = ACPRunner(ACPProfile("inventory", ("/bin/echo",), env={"ACP_MARKER": "yes"}), persist_profile_resolution=False)

    async def create(*args, **kwargs):
        captured.update(args=args, kwargs=kwargs)
        async def wait():
            return 0
        return type("Proc", (), {"pid": 98765, "returncode": None, "stdin": None, "stdout": None, "stderr": None, "wait": wait})()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
    monkeypatch.setattr(runner, "_read_exec_status", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "_refresh_process_tree", lambda: None)
    monkeypatch.setattr(runner, "_live_owned_processes", lambda: [])
    monkeypatch.setattr(runner, "_owned_process_group_exists", lambda: False)
    monkeypatch.setattr(runner, "_recover_session_processes", lambda: None)
    connection = type("Connection", (), {
        "initialize": AsyncMock(return_value=type("Init", (), {"session_id": "inventory"})()),
        "new_session": AsyncMock(return_value=type("Session", (), {"sessionId": "inventory"})()),
    })()
    monkeypatch.setattr("kollabor.llm.acp_bridge.acp.connect_to_agent", lambda *_args: connection)
    monkeypatch.setattr(runner, "_drain_queue", AsyncMock())
    monkeypatch.setattr(runner, "_terminate_process", AsyncMock())
    await runner.start()
    child_env = captured["kwargs"]["env"]
    expected = env | {"ACP_MARKER": "yes"}
    expected["PATH"] = child_env["PATH"]  # ACP resolver prepends its executable directory.
    assert {k: v for k, v in child_env.items() if k != "KOLLAB_ACP_OWNER_TOKEN"} == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
async def test_agent_orchestrator_start_child_captures_real_child_environment(monkeypatch, telemetry, tracing):
    env = {k: v for k, v in AMBIENT.items() if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}}
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    monkeypatch.setattr(os, "environ", env)
    captured = {}
    orch = AgentOrchestrator.__new__(AgentOrchestrator)
    orch.project_name = "inventory"
    orch.session_init_delay = 0
    monkeypatch.setattr(orch, "_find_kollab_command", lambda: ["kollab"])
    fake = type("Proc", (), {"pid": 98765, "stdout": io.BytesIO(b""), "poll": lambda self: 0})()
    monkeypatch.setattr("kollabor_config.proc_ctl.start_child", lambda *args, **kwargs: (captured.update(kwargs) or fake))
    await orch._create_session("inventory-agent", agent_name="agent")
    assert captured["env"] == env | {"KOLLAB_ROOT_SOCKET": "inventory", "KOLLAB_AGENT_NAME": "agent", "KOLLAB_DETACHED_CHILD": "1"}
