"""Paired, real-entrypoint baseline for the default-off telemetry contract.

Run A is an ordinary CLI process. Run B installs only the public no-op facade
in ``sys.modules`` before invoking the same CLI entrypoint. Captures are taken
from the child process and OS APIs; this test does not synthesize telemetry
observations.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ._telemetry_default_off_helpers import NOOP_FACADE_SOURCE

_CHILD = r"""
import json, os, re, signal, socket, sys, threading, time, logging
from pathlib import Path

home = Path.home().resolve()
project = Path.cwd().resolve()
audited = []
connections = []
socket_events = []
telemetry_logs = []

class CaptureLogs(logging.Handler):
    def emit(self, record):
        if record.levelno >= logging.INFO:
            telemetry_logs.append((record.name, record.levelname))

telemetry_logger = logging.getLogger('kollabor_telemetry')
telemetry_logger.setLevel(logging.INFO)
telemetry_logger.addHandler(CaptureLogs())

def record_path(event, value):
    if not isinstance(value, (str, bytes, os.PathLike)):
        return
    try:
        p = Path(os.path.realpath(value))
    except (OSError, TypeError, ValueError):
        return
    for directory, label in ((home, '<HOME>'), (project, '<PROJECT>')):
        if p == directory or directory in p.parents:
            relative = p.relative_to(directory).as_posix()
            if label == '<HOME>':
                pattern = (
                    r'(^\.kollab-dev/Library/LaunchAgents/ai\.kollabor\.kollab-project-)'
                    r'[0-9a-f]{8}(-dev\.plist$)'
                )
                relative = re.sub(pattern, r'\1<PROJECT_ID>\2', relative)
            audited.append((event, label + '/' + relative))
            return

def audit(event, args):
    if event in ('open', 'os.listdir') and args:
        record_path(event, args[0])
    elif event == 'socket.connect':
        address = args[1]
        connections.append(str(address))
        socket_events.append(('connect', str(address)))
    elif event == 'socket.bind':
        socket_events.append(('bind', str(args[1])))

original_stat = os.stat
original_listen = socket.socket.listen

def observed_listen(sock, *args, **kwargs):
    socket_events.append(('listen', str(sock.getsockname())))
    return original_listen(sock, *args, **kwargs)

def observed_stat(path, *args, **kwargs):
    record_path('os.stat', path)
    return original_stat(path, *args, **kwargs)

sys.addaudithook(audit)
os.stat = observed_stat
socket.socket.listen = observed_listen
before_modules = set(sys.modules)
before_threads = {t.ident: t.name for t in threading.enumerate()}
before_signals = {
    int(s): signal.getsignal(s).__name__ if callable(signal.getsignal(s)) else str(signal.getsignal(s))
    for s in signal.valid_signals()
}
before_fds = len(os.listdir('/dev/fd')) if os.path.isdir('/dev/fd') else None
before_sockets = [
    (fd, os.readlink('/proc/self/fd/' + fd))
    for fd in os.listdir('/proc/self/fd')
    if os.path.exists('/proc/self/fd/' + fd) and 'socket:' in os.readlink('/proc/self/fd/' + fd)
] if os.path.isdir('/proc/self/fd') else []
from kollabor_cli_main import cli_main
sys.argv = ['kollab', 'service', 'status']
if os.environ.get('W0_MUTATE_THREAD') == '1':
    thread_started = threading.Event()
    thread_hold = threading.Event()
    def start_mutated_thread():
        thread_started.set()
        thread_hold.wait()
    threading.Thread(target=start_mutated_thread, name='OtelBatchSpanProcessor', daemon=True).start()
    assert thread_started.wait(10)
try:
    cli_main()
except SystemExit as exc:
    exit_code = exc.code if isinstance(exc.code, int) else 0
else:
    exit_code = 0
after_threads = {t.ident: t.name for t in threading.enumerate()}
after_signals = {
    int(s): signal.getsignal(s).__name__ if callable(signal.getsignal(s)) else str(signal.getsignal(s))
    for s in signal.valid_signals()
}
after_sockets = [
    (fd, os.readlink('/proc/self/fd/' + fd))
    for fd in os.listdir('/proc/self/fd')
    if os.path.exists('/proc/self/fd/' + fd) and 'socket:' in os.readlink('/proc/self/fd/' + fd)
] if os.path.isdir('/proc/self/fd') else []
print('__W0_CAPTURE__' + json.dumps({
    'exit_code': exit_code,
    'threads_added': sorted(after_threads[k] for k in set(after_threads)-set(before_threads)),
    'signals_changed': sorted(str(k) for k in before_signals if before_signals[k] != after_signals[k]),
    'modules_added': sorted(set(sys.modules)-before_modules),
    'fd_delta': None if before_fds is None else (len(os.listdir('/dev/fd'))-before_fds),
    'sockets_before': sorted(v for _,v in before_sockets),
    'sockets_after': sorted(v for _,v in after_sockets),
    'audited': sorted(set(tuple(x) for x in audited)),
    'telemetry_logs': telemetry_logs,
    'connections': connections,
    'socket_events': socket_events,
}, sort_keys=True))
"""


def _run(
    tmp_path: Path, *, stub: bool, ambient: bool, mutate_thread: bool = False, config_variant: dict | None = None
) -> dict:
    suffix = "hostile" if config_variant is not None else "plain"
    root = tmp_path / f"{'ambient' if ambient else 'clean'}-{'b' if stub else 'a'}-{suffix}"
    home = root / "home"
    project = root / "project"
    home.mkdir(parents=True)
    project.mkdir()
    if config_variant is not None:
        config_dir = home / ".kollab"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(json.dumps(config_variant), encoding="utf-8")
    prelude = NOOP_FACADE_SOURCE if stub else ""
    # Keep the child detached from real user configuration, secrets, and any
    # inherited Kollab telemetry switch. Only synthetic values enter the probe.
    env = {
        key: os.environ[key]
        for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL")
        if key in os.environ
    }
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "PYTHONPATH": os.pathsep.join([str(Path.cwd()), *sys.path]),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    if ambient:
        env.update(
            {
                "TRACEPARENT": "00-11111111111111111111111111111111-2222222222222222-01",
                "TRACESTATE": "vendor=value",
                "BAGGAGE": "tenant=fixture",
                "OTEL_EXPORTER_OTLP_HEADERS": "x-fixture=value",
            }
        )
    else:
        for key in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"):
            env.pop(key, None)
    if mutate_thread:
        env["W0_MUTATE_THREAD"] = "1"
    else:
        env.pop("W0_MUTATE_THREAD", None)
    result = subprocess.run(
        [sys.executable, "-c", prelude + _CHILD, "--help"],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )
    marker = next(
        (line[len("__W0_CAPTURE__") :] for line in result.stdout.splitlines() if line.startswith("__W0_CAPTURE__")),
        None,
    )
    assert marker is not None, (
        f"real CLI entrypoint emitted no capture; rc={result.returncode}; stderr={result.stderr[-2000:]}"
    )
    capture = json.loads(marker)
    capture["stdout"] = "\n".join(
        line
        for line in result.stdout.replace(str(home), "<HOME>").replace(str(project), "<PROJECT>").splitlines()
        if not line.startswith("__W0_CAPTURE__")
    )
    capture["stderr"] = result.stderr.replace(str(home), "<HOME>").replace(str(project), "<PROJECT>")
    capture["returncode"] = result.returncode
    capture["home_paths"] = sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file())
    configs = {}
    for label, config_path in (("global", home / ".kollab/config.json"), ("project", project / ".kollab/config.json")):
        configs[label] = sorted(json.loads(config_path.read_text(encoding="utf-8"))) if config_path.exists() else []
    capture["config_keys"] = configs
    capture["text_log_lines"] = sum(
        len(p.read_text(errors="replace").splitlines()) for p in home.rglob("*.log") if p.is_file()
    )
    return capture


def test_default_off_paired_real_cli_baseline(tmp_path: Path) -> None:
    for ambient in (False, True):
        normal = _run(tmp_path, stub=False, ambient=ambient)
        no_op = _run(tmp_path, stub=True, ambient=ambient)
        assert normal == no_op
        assert normal["returncode"] == 0
        assert normal["exit_code"] == 0
        assert not normal["threads_added"]
        assert not normal["signals_changed"]
        assert "kollabor_telemetry._otel" not in normal["modules_added"]
        assert not any(name.startswith("opentelemetry") for name in normal["modules_added"])
        assert normal["sockets_after"] == normal["sockets_before"]
        assert not normal["telemetry_logs"]
        assert not normal["connections"]
        assert not normal["socket_events"]
        telemetry_probes = [
            (event, path)
            for event, path in normal["audited"]
            if Path(path).name in {"telemetry.disabled", "telemetry.json"}
        ]
        assert all(
            path in {"<HOME>/.kollab/telemetry.disabled", "<HOME>/.kollab/telemetry.json"}
            for _, path in telemetry_probes
        )
        assert all(event == "os.stat" for event, _ in telemetry_probes)
        assert len(telemetry_probes) <= 2
        assert not any(Path(path).name == "install_key" for _, path in normal["audited"])
        assert not any(
            Path(path).name in {"telemetry", "telemetry.json", "install_key"} for path in normal["home_paths"]
        )


def test_default_off_harness_detects_extra_thread_mutation(tmp_path: Path) -> None:
    mutated = _run(tmp_path, stub=False, ambient=False, mutate_thread=True)
    assert mutated["threads_added"] == ["OtelBatchSpanProcessor"]


@pytest.mark.parametrize(
    "variant",
    [
        {"kollabor.telemetry.enabled": True},
        {"telemetry": {"enabled": True, "endpoint": "http://127.0.0.1:4318"}},
        {"kollabor.telemetry.content": "true", "telemetry.disabled": False},
    ],
    ids=["legacy-flat", "nested-hostile", "mixed-types"],
)
def test_default_off_ignores_hostile_config_keys_and_keeps_log_observation(tmp_path: Path, variant: dict) -> None:
    baseline = _run(tmp_path, stub=False, ambient=False)
    hostile = _run(tmp_path, stub=False, ambient=False, config_variant=variant)
    assert hostile["config_keys"] == {"global": sorted(variant), "project": []}
    assert hostile["text_log_lines"] == baseline["text_log_lines"]
    assert not hostile["telemetry_logs"]
    assert not hostile["connections"]
    assert not hostile["socket_events"]
    assert not any(name.startswith("opentelemetry") for name in hostile["modules_added"])


def test_default_off_sigterm_idle_exit_matches_stub(tmp_path: Path) -> None:
    import select

    import pytest

    if os.name != "posix":
        pytest.skip("POSIX SIGTERM lifecycle")

    # The real detached CLI signal runner enters a controlled async workload.
    # Its readiness is observed after the handler is installed and the task runs.
    script = r"""import asyncio, json, signal, threading, time
from kollabor import cli
before = signal.getsignal(signal.SIGTERM)
threads = {t.ident for t in threading.enumerate()}
async def workload():
    assert signal.getsignal(signal.SIGTERM) is not before
    print('__W0_READY__', flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        print('__W0_CLEANUP__', flush=True)
cli.async_main = workload
cli._run_async_main_with_sigterm_cleanup(True)
print('__W0_EXIT__' + json.dumps({
    'handler_restored': signal.getsignal(signal.SIGTERM) == before,
    'cleanup_finished': time.monotonic(),
    'threads_added': sorted(t.name for t in threading.enumerate() if t.ident not in threads),
}), flush=True)
"""

    def run(stub: bool) -> tuple[float, dict]:
        home = tmp_path / f"sigterm-{'stub' if stub else 'normal'}"
        home.mkdir()
        env = {
            key: os.environ[key]
            for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL")
            if key in os.environ
        }
        env.update(
            {
                "HOME": str(home),
                "USERPROFILE": str(home),
                "PYTHONPATH": os.pathsep.join([str(Path.cwd()), *sys.path]),
                "PYTHONNOUSERSITE": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "KOLLAB_NO_KEYRING": "1",
            }
        )
        for key in ("TRACEPARENT", "TRACESTATE", "BAGGAGE", "OTEL_EXPORTER_OTLP_HEADERS"):
            env.pop(key, None)
        prelude = NOOP_FACADE_SOURCE if stub else ""
        proc = subprocess.Popen(
            [sys.executable, "-c", prelude + script],
            cwd=Path.cwd(),
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            assert proc.stdout is not None
            assert select.select([proc.stdout], [], [], 30)[0], "CLI did not enter workload"
            assert proc.stdout.readline() == "__W0_READY__\n"
            started = time.monotonic()
            proc.send_signal(signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=5)
            elapsed = time.monotonic() - started
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=2)
            raise
        assert proc.returncode == 0, stderr
        lines = stdout.splitlines()
        assert lines[0] == "__W0_CLEANUP__"
        assert lines[1].startswith("__W0_EXIT__")
        observation = json.loads(lines[1].removeprefix("__W0_EXIT__"))
        observation.pop("cleanup_finished")
        assert elapsed < 5
        return elapsed, observation

    normal_elapsed, normal_observation = run(False)
    stub_elapsed, stub_observation = run(True)
    assert normal_elapsed < 5
    assert stub_elapsed < 5
    expected = {"handler_restored": True, "threads_added": []}
    assert normal_observation == expected
    assert stub_observation == expected
    assert normal_observation == stub_observation
