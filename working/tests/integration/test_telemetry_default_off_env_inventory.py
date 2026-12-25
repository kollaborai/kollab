"""Pin current child environment builders before telemetry propagation ships.

This is an inventory of real producers, not tests for a future envscrub API.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.daemon_pool import DaemonPool

from kollabor.daemon import restart_env
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor_agent.mcp_integration import MCPServerConnection
from kollabor_agent.process_manager import SubprocessStrategy
from kollabor_agent.shell_executor import ShellExecutor
from kollabor_plugins import packages as plugin_packages
from kollabor_plugins import services as plugin_services
from plugins.agent_orchestrator.orchestrator import AgentOrchestrator
from plugins.terminal_plugin import _filter_env as terminal_filter_env

AMBIENT = {
    "PATH": "/bin:/usr/bin",
    "HOME": "/tmp/telemetry-env-home",
    "TRACEPARENT": "00-11111111111111111111111111111111-2222222222222222-01",
    "TRACESTATE": "vendor=value",
    "BAGGAGE": "sample=yes",
    "OTEL_EXPORTER_OTLP_HEADERS": "x-test-header=synthetic-value",
    "APP_MARKER": "kept",
}

# Remaining spec 12.2 producers inventoried here:
# - kollabor.apps.service._run_argv inherits the ambient environment (no env kwarg).
# - plugins.terminal_plugin passes _filter_env(os.environ.copy()) plus its root marker.
# - kollabor_plugins.services.run_service builds an allowlisted service env; its
#   supervisor wrapper uses wrapper_env. packages._write_bounded_git_archive
#   delegates to proc_ctl.start_child without env, inheriting ambient state.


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


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
@pytest.mark.asyncio
async def test_apps_child_observes_inherited_synthetic_environment(telemetry, tracing):
    """AppsService._run_argv starts catalog commands without an env override."""
    env = {
        k: v
        for k, v in AMBIENT.items()
        if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}
    }
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    env["PATH"] = os.defpath
    env["PYTHONPATH"] = os.pathsep.join(sys.path)
    env["PYTHONNOUSERSITE"] = "1"
    env["KOLLAB_NO_KEYRING"] = "1"
    keys = sorted(set(env) & (set(AMBIENT) | {"KOLLAB_TELEMETRY"}))
    child_script = "import json,os; print(json.dumps({k:os.environ[k] for k in " + repr(keys) + "}))"
    # The app runner inherits the OS environment, not a monkeypatched Python
    # os.environ mapping. Invoke it in a genuinely synthetic parent process.
    parent_script = (
        "import asyncio,json,sys; from kollabor.apps.service import _run_argv; "
        "print(json.dumps(asyncio.run(_run_argv([sys.executable,'-c'," + repr(child_script) + "]))))"
    )
    parent = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        parent_script,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    output, stderr = await asyncio.wait_for(parent.communicate(), timeout=30)
    assert parent.returncode == 0, stderr.decode(errors="replace")
    code, app_output = json.loads(output)
    assert code == 0, app_output
    assert json.loads(app_output) == {key: env[key] for key in keys}


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
def test_terminal_plugin_filter_keeps_ambient_tracing_and_telemetry(telemetry, tracing):
    """Terminal sessions use their own filter, which keeps these non-secret keys."""
    env = {
        k: v
        for k, v in AMBIENT.items()
        if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}
    }
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry

    actual = terminal_filter_env(env)
    expected = env | {"KOLLAB_OWNER_PID": str(os.getpid())}
    assert actual == expected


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
    runner = ACPRunner(
        ACPProfile("inventory", ("/bin/echo",), env={"ACP_MARKER": "yes"}), persist_profile_resolution=False
    )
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
async def test_config_hook_subprocess_inherits_only_the_synthetic_ambient_environment(telemetry):
    """Config hooks inherit the actual OS environment of an isolated parent."""
    env = {**AMBIENT, **({"KOLLAB_TELEMETRY": telemetry} if telemetry is not None else {})}
    env.update({"PYTHONPATH": os.pathsep.join(sys.path), "PYTHONNOUSERSITE": "1", "KOLLAB_NO_KEYRING": "1"})
    names = sorted(set(AMBIENT) | {"KOLLAB_TELEMETRY"})
    child_source = (
        "import json,os; print(json.dumps({'keys':sorted(os.environ),'synthetic':{k:os.environ.get(k) for k in "
        + repr(names)
        + "}}))"
    )
    parent_source = """import asyncio, json, os, shlex, sys
from kollabor.config_hooks import ConfigHookLoader
async def main():
    observed = {}
    original_spawn = asyncio.create_subprocess_exec
    async def spawn(*args, **kwargs):
        observed['explicit_env'] = 'env' in kwargs
        return await original_spawn(*args, **kwargs)
    asyncio.create_subprocess_exec = spawn
    command = ' '.join(shlex.quote(arg) for arg in (sys.executable, '-c', CHILD_SOURCE))
    parent_keys = sorted(os.environ)
    result = await ConfigHookLoader.__new__(ConfigHookLoader)._run_command(command, '{}', 5)
    assert result[0] == 0, result[2]
    print(json.dumps({'child':json.loads(result[1]), 'parent_keys':parent_keys, **observed}))
asyncio.run(main())
"""
    source = "CHILD_SOURCE = " + repr(child_source) + "\n" + parent_source
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", source, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=10)
    assert proc.returncode == 0, stderr.decode(errors="replace")
    observation = json.loads(stdout)
    assert observation["explicit_env"] is False
    assert observation["child"]["keys"] == observation["parent_keys"]
    assert observation["child"]["synthetic"] == {name: env.get(name) for name in names}


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
async def test_daemon_pool_spawn_captures_real_child_environment(monkeypatch, tmp_path, telemetry, tracing):
    env = {
        k: v
        for k, v in AMBIENT.items()
        if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}
    }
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
    monkeypatch.setattr(
        "kollabor_config.proc_ctl.start_child", lambda *args, **kwargs: captured.update(kwargs) or process
    )
    monkeypatch.setattr(pool, "_await_socket", AsyncMock(return_value="inventory.sock"))
    monkeypatch.setattr("kollabor_engine.daemon_pool.DaemonHandle.connect", AsyncMock(return_value=None))
    await pool.spawn("inventory", workspace=str(tmp_path))
    assert captured["env"] == env | {"MENTIKO_SESSION_ID": "inventory"}


@pytest.mark.asyncio
@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
async def test_acp_runner_start_captures_resolved_child_environment(monkeypatch, telemetry, tracing):
    env = {
        k: v
        for k, v in AMBIENT.items()
        if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}
    }
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    monkeypatch.setattr(os, "environ", env)
    captured = {}
    runner = ACPRunner(
        ACPProfile("inventory", ("/bin/echo",), env={"ACP_MARKER": "yes"}), persist_profile_resolution=False
    )

    async def create(*args, **kwargs):
        captured.update(args=args, kwargs=kwargs)

        async def wait():
            return 0

        return type(
            "Proc", (), {"pid": 98765, "returncode": None, "stdin": None, "stdout": None, "stderr": None, "wait": wait}
        )()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
    monkeypatch.setattr(runner, "_read_exec_status", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "_refresh_process_tree", lambda: None)
    monkeypatch.setattr(runner, "_live_owned_processes", lambda: [])
    monkeypatch.setattr(runner, "_owned_process_group_exists", lambda: False)
    monkeypatch.setattr(runner, "_recover_session_processes", lambda: None)
    connection = type(
        "Connection",
        (),
        {
            "initialize": AsyncMock(return_value=type("Init", (), {"session_id": "inventory"})()),
            "new_session": AsyncMock(return_value=type("Session", (), {"sessionId": "inventory"})()),
        },
    )()
    monkeypatch.setattr("kollabor.llm.acp_bridge.acp.connect_to_agent", lambda *_args: connection)
    # The start offers ACP v2 first (#3429); this adapter accepts it.
    v2 = type(
        "V2",
        (),
        {
            "initialize": AsyncMock(return_value={"capabilities": {}, "meta": {}}),
            "new_session": connection.new_session,
        },
    )()
    monkeypatch.setattr("kollabor.llm.acp_bridge.V2Connection", lambda *_args, **_kwargs: v2)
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
    env = {
        k: v
        for k, v in AMBIENT.items()
        if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}
    }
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
    monkeypatch.setattr("kollabor_config.proc_ctl.start_child", lambda *args, **kwargs: captured.update(kwargs) or fake)
    await orch._create_session("inventory-agent", agent_name="agent")
    assert captured["env"] == env | {
        "KOLLAB_ROOT_SOCKET": "inventory",
        "KOLLAB_AGENT_NAME": "agent",
        "KOLLAB_DETACHED_CHILD": "1",
    }


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
def test_plugin_git_archive_child_inherits_synthetic_environment(tmp_path, telemetry, tracing):
    env = {
        k: v
        for k, v in AMBIENT.items()
        if k not in {"TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"}
    }
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    import shutil
    import subprocess

    real_git = shutil.which("git")
    assert real_git is not None
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([real_git, "init", "-q", str(repo)], env=env, check=True)
    (repo / "marker.txt").write_text("archive")
    for args in (["add", "marker.txt"], ["commit", "-qm", "fixture"]):
        subprocess.run(
            [real_git, "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
            env=env,
            check=True,
        )
    commit = subprocess.check_output([real_git, "-C", str(repo), "rev-parse", "HEAD"], env=env, text=True).strip()

    # Observe the actual inherited environment inside the git archive child,
    # then exec real git. The wrapper is local to this synthetic test run.
    shim = tmp_path / "bin"
    shim.mkdir()
    capture = tmp_path / "observed.json"
    names = sorted(set(AMBIENT) | {"KOLLAB_TELEMETRY"})
    wrapper = shim / "git"
    wrapper.write_text(
        f"#!{sys.executable}\nimport json,os,sys,pathlib\n"
        f"pathlib.Path({str(capture)!r}).write_text(json.dumps({{k:os.environ.get(k) for k in {names!r}}}))\n"
        f"os.execv({real_git!r}, [{real_git!r}, *sys.argv[1:]])\n"
    )
    wrapper.chmod(0o700)
    env["PATH"] = str(shim) + os.pathsep + env["PATH"]
    env["PYTHONPATH"] = os.pathsep.join(sys.path)
    env["PYTHONNOUSERSITE"] = "1"
    env["KOLLAB_NO_KEYRING"] = "1"
    parent = (
        "import io,pathlib; from kollabor_plugins.packages import _write_bounded_git_archive; "
        "output=io.BytesIO(); _write_bounded_git_archive(pathlib.Path("
        + repr(str(repo))
        + "),"
        + repr(commit)
        + ",output); "
        "assert b'marker.txt' in output.getvalue()"
    )
    subprocess.run([sys.executable, "-c", parent], env=env, check=True, timeout=15)
    assert json.loads(capture.read_text()) == {name: env.get(name) for name in names}


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
def test_plugin_service_child_captures_allowlisted_environment(monkeypatch, tmp_path, telemetry, tracing):
    env = {
        "HOME": str(tmp_path),
        "KOLLAB_NO_KEYRING": "1",
        "USER": "synthetic-user",
        "LANG": "C",
        "KOLLAB_PLUGIN_TOKEN": "ambient-untrusted-token",
        "UNDECLARED_SECRET": "ambient-secret",
    }
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    monkeypatch.setattr(os, "environ", env)
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(
        json.dumps(
            {
                "services": {
                    "worker": {
                        "command": [sys.executable, "-c", "pass"],
                        "restart": "never",
                        "secrets": ["PLUGIN_TEST_TOKEN"],
                    }
                }
            }
        )
    )
    (home / "plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    "demo": {
                        "enabled": True,
                        "enabled_path": "/bin",
                        "granted": ["secret:PLUGIN_TEST_TOKEN"],
                        "files_sha256": plugin_packages.files_sha256(root),
                    }
                },
                "dev": {},
            }
        )
    )
    from kollabor_ai.profile_manager import _keyring_set

    assert _keyring_set("\x1fplugin:demo:PLUGIN_TEST_TOKEN", "synthetic-declared-secret")
    captured = {}
    real_start = plugin_services.proc_ctl.start_child

    def capture(*args, **kwargs):
        captured["env"] = kwargs["env"].copy()
        return real_start(*args, **kwargs)

    monkeypatch.setattr(plugin_services.proc_ctl, "start_child", capture)
    assert plugin_services.run_service("demo", "worker", "abcdef0123456789") == 0
    child_env = captured["env"]
    assert child_env["KOLLAB_PLUGIN_TOKEN"] != "ambient-untrusted-token"
    assert child_env["PLUGIN_TEST_TOKEN"] == "synthetic-declared-secret"
    assert "UNDECLARED_SECRET" not in child_env
    for key in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS", "KOLLAB_TELEMETRY"):
        assert key not in child_env


@pytest.mark.parametrize("telemetry", [None, "0"], ids=["default-off", "explicit-off"])
@pytest.mark.parametrize("tracing", [False, True], ids=["no-ambient-tracing", "ambient-tracing"])
def test_plugin_service_wrapper_captures_wrapper_environment(monkeypatch, tmp_path, telemetry, tracing):
    env = {"HOME": str(tmp_path), "KOLLAB_PLUGIN_TOKEN": "synthetic-parent-token"}
    if tracing:
        env.update({k: AMBIENT[k] for k in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS")})
    if telemetry is not None:
        env["KOLLAB_TELEMETRY"] = telemetry
    monkeypatch.setattr(os, "environ", env)
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(
        json.dumps({"services": {"worker": {"command": [sys.executable, "-c", "pass"], "autostart": True}}})
    )
    (home / "plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    "demo": {
                        "enabled": True,
                        "enabled_path": "/bin",
                        "granted": [],
                        "files_sha256": plugin_packages.files_sha256(root),
                    }
                },
                "dev": {},
            }
        )
    )
    monkeypatch.setattr("kollabor.binary.kollab_argv", lambda: ["kollab"])
    monkeypatch.setattr(plugin_services, "_recorded_process_alive", lambda *_: False)
    captured = {}
    monkeypatch.setattr(plugin_services.proc_ctl, "start_child", lambda *a, **kw: captured.update(kw))
    plugin_services.supervisor_tick(engine_url="http://127.0.0.1:8123")
    wrapper_env = captured["env"]
    assert wrapper_env["KOLLAB_ENGINE_URL"] == "http://127.0.0.1:8123"
    assert "KOLLAB_PLUGIN_TOKEN" not in wrapper_env
    for key in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS", "KOLLAB_TELEMETRY"):
        assert wrapper_env.get(key) == env.get(key)
