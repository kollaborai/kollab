"""Regression tests for tmux runner runtime isolation and socket names."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "tests/tmux/lib/test_runner.sh"
CLEANUP_HUB = ROOT / "tests/tmux/lib/cleanup_hub.py"
SPEC_NAME = "phase_4_5_permissions_local"


def _isolated_env(
    tmux_tmpdir: Path, home_tmpdir: Path, probe_dir: Path
) -> dict[str, str]:
    """Build the sanitized environment used for a local tmux runner probe."""
    safe_environment = {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "COLORTERM"}
    env = {
        key: value
        for key, value in os.environ.items()
        if key in safe_environment or key.startswith("LC_")
    }
    outer_home = probe_dir / "outer-home"
    outer_home.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            "HOME": str(outer_home),
            "USERPROFILE": str(outer_home),
            "XDG_CONFIG_HOME": str(outer_home / "config"),
            "XDG_DATA_HOME": str(outer_home / "data"),
            "TMPDIR": str(home_tmpdir),
            "TMUX_TMPDIR": str(tmux_tmpdir),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
            "RUNNER_PROBE_PID_FILE": str(probe_dir / "probe.pid"),
            "RUNNER_PROBE_STOP_FILE": str(probe_dir / "probe.stopped"),
            "RUNNER_PROBE_CHILD_PID_FILE": str(probe_dir / "probe-child.pid"),
            "RUNNER_PROBE_CHILD_STOP_FILE": str(probe_dir / "probe-child.stopped"),
            "KOLLAB_RUNTIME_ORIGINAL_HOME": str(probe_dir / "inherited-runtime-home"),
            "KOLLAB_RUNTIME_CHANNEL": "stable",
            "KOLLAB_RUNTIME_ENV_PREPARED": "1",
            "KOLLAB_CONFIG_DIR": str(probe_dir / "inherited-config"),
            "KOLLAB_VOICE_ROOT": str(probe_dir / "inherited-voice"),
        }
    )
    return env


def _probe_command(script_path: Path, *, prepare_runtime: bool) -> str:
    """Create a short launcher command whose script reports child runtime state."""
    runtime_check = ""
    if prepare_runtime:
        runtime_check = """
os.environ["KOLLAB_RUNTIME_CHANNEL"] = "dev"
from kollabor_cli_main import _prepare_runtime_namespace
_prepare_runtime_namespace()
config_dir = Path(os.environ["KOLLAB_CONFIG_DIR"])
config = json.loads((config_dir / "config.json").read_text(encoding="utf-8"))
print("RUNNER_SEEDED_SETUP=" + str(config["application"]["setup_completed"]).lower(), flush=True)
print("RUNNER_SEEDED_MARKER=" + str((config_dir / "connect-guide-seen").is_file()).lower(), flush=True)
print("RUNNER_SEEDED_DEV_NAMESPACE=" + str(config_dir.parts[-2:] == (".kollab-dev", ".kollab")).lower(), flush=True)
runtime_home = Path(os.environ["KOLLAB_RUNTIME_ORIGINAL_HOME"])
print(
    "RUNNER_SEEDED_TEST_HOME=" + str(runtime_home == config_dir.parents[1]).lower(),
    flush=True,
)
"""
    daemon = ""
    if prepare_runtime:
        daemon = """
child_code = '''import os
import signal
from pathlib import Path

def stop(*_):
    Path(os.environ["RUNNER_PROBE_CHILD_STOP_FILE"]).write_text("stopped", encoding="utf-8")
    raise SystemExit(0)

signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGHUP, stop)
signal.pause()'''
child = subprocess.Popen(
    [sys.executable, "-c", child_code],
    env=os.environ.copy(),
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
Path(os.environ["RUNNER_PROBE_CHILD_PID_FILE"]).write_text(str(child.pid), encoding="utf-8")
"""
    code = f"""import json
import os
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, {str(ROOT)!r})
pid_file = Path(os.environ["RUNNER_PROBE_PID_FILE"])
stop_file = Path(os.environ["RUNNER_PROBE_STOP_FILE"])
pid_file.write_text(str(os.getpid()), encoding="utf-8")

def stop(*_):
    stop_file.write_text("stopped", encoding="utf-8")
    raise SystemExit(0)

signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGHUP, stop)
{runtime_check}
{daemon}
print("RUNNER_APP_READY=1", flush=True)
signal.pause()
"""
    script_path.write_text(code, encoding="utf-8")
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(script_path))}"


def _write_probe_spec(path: Path, *, command: str, name: str = SPEC_NAME) -> Path:
    spec = {
        "name": name,
        "description": "Issue 2829/2830 runner regression probe",
        "config": {
            "command": command,
            "app_init_sleep": 0.05,
            "term_width": 100,
            "term_height": 30,
        },
        "steps": [
            {"action": "start_app", "sleep": 0.05},
            {
                "action": "wait_for",
                "pattern": "RUNNER_APP_READY=1",
                "timeout": 8,
                "interval": 0.05,
                "description": "probe process reached the app runner",
            },
            {"action": "capture", "show": True},
            {
                "action": "assert_contains",
                "pattern": "RUNNER_APP_READY=1",
                "description": "probe process remains visible in its pane",
            },
        ],
    }
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def _run_runner(
    spec_path: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(RUNNER), str(spec_path)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _kill_probe_if_running(pid_file: Path) -> None:
    """Fail-safe cleanup scoped to the PID written by this test's probe."""
    if not pid_file.is_file():
        return
    try:
        os.kill(int(pid_file.read_text(encoding="utf-8")), signal.SIGKILL)
    except (OSError, ValueError):
        pass


def _tmux_socket_base() -> Path:
    """Return a physical temporary root, avoiding macOS /tmp symlink checks."""
    private_tmp = Path("/private/tmp")
    return private_tmp if private_tmp.is_dir() else Path("/tmp").resolve()


def _long_tmux_tmpdir() -> Path:
    """Build a test-owned socket root long enough to break the old socket name."""
    base = _tmux_socket_base()
    component_length = 60 - len(os.fsencode(base)) - 1
    unique = f"k-{secrets.token_hex(4)}"
    assert component_length >= len(unique)
    name = unique + "x" * (component_length - len(unique))
    path = base / name
    path.mkdir(mode=0o700)
    assert len(os.fsencode(path)) == 60
    return path


def test_source_runtime_sees_runner_seeded_state_and_stops_child(
    tmp_path: Path,
) -> None:
    """The source launcher reads the seeded dev namespace and owns its child."""
    if shutil.which("tmux") is None:
        pytest.skip("tmux is required for the runner integration test")

    home_tmpdir = Path(tempfile.gettempdir()).resolve()
    tmux_tmpdir = Path(tempfile.mkdtemp(prefix="kt-", dir=_tmux_socket_base()))
    env = _isolated_env(tmux_tmpdir, home_tmpdir, tmp_path)
    spec_path = _write_probe_spec(
        tmp_path / "runtime-state.json",
        command=_probe_command(tmp_path / "runtime_probe.py", prepare_runtime=True),
    )
    pid_file = tmp_path / "probe.pid"
    stop_file = tmp_path / "probe.stopped"

    try:
        result = _run_runner(spec_path, env)
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "RUNNER_SEEDED_SETUP=true" in output
        assert "RUNNER_SEEDED_MARKER=true" in output
        assert "RUNNER_SEEDED_DEV_NAMESPACE=true" in output
        assert "RUNNER_SEEDED_TEST_HOME=true" in output
        assert stop_file.is_file(), "tmux cleanup must stop the foreground process"
        assert (
            tmp_path / "probe-child.stopped"
        ).is_file(), "runner must find detached dev-HOME children"
    finally:
        _kill_probe_if_running(pid_file)
        _kill_probe_if_running(tmp_path / "probe-child.pid")
        shutil.rmtree(tmux_tmpdir, ignore_errors=True)


def test_hashed_socket_fits_long_tmpdir_and_cleanup_keeps_other_server(
    tmp_path: Path,
) -> None:
    """A long spec name must not exceed AF_UNIX limits or widen cleanup."""
    if shutil.which("tmux") is None:
        pytest.skip("tmux is required for the runner integration test")

    home_tmpdir = Path(tempfile.gettempdir()).resolve()
    tmux_tmpdir = _long_tmux_tmpdir()
    env = _isolated_env(tmux_tmpdir, home_tmpdir, tmp_path)
    spec_path = _write_probe_spec(
        tmp_path / "long-socket.json",
        command=_probe_command(tmp_path / "long_probe.py", prepare_runtime=False),
    )
    pid_file = tmp_path / "probe.pid"
    stop_file = tmp_path / "probe.stopped"
    sentinel_socket = f"sentinel-{os.getpid()}"
    sentinel = subprocess.run(
        [
            "tmux",
            "-L",
            sentinel_socket,
            "new-session",
            "-d",
            "-s",
            "preserve-me",
            "sleep",
            "60",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert sentinel.returncode == 0, sentinel.stdout + sentinel.stderr

    try:
        legacy_socket = f"kollab-test-{os.getpid()}-{SPEC_NAME}"
        legacy_path = tmux_tmpdir / f"tmux-{os.getuid()}" / legacy_socket
        assert len(os.fsencode(legacy_path)) > 108

        result = _run_runner(spec_path, env)
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert f"Tmux spec: {SPEC_NAME}" in output
        match = re.search(r"(?m)^socket:\s+(\S+)$", output)
        assert match is not None, output
        socket_name = match.group(1)
        assert re.fullmatch(r"k-\d+-[0-9a-f]{12}", socket_name), socket_name
        assert socket_name.endswith(hashlib.sha256(SPEC_NAME.encode()).hexdigest()[:12])
        assert len(os.fsencode(tmux_tmpdir / f"tmux-{os.getuid()}" / socket_name)) < 104
        assert stop_file.is_file(), "runner cleanup should stop only its app process"

        sentinel_check = subprocess.run(
            ["tmux", "-L", sentinel_socket, "has-session", "-t", "preserve-me"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert sentinel_check.returncode == 0, (
            sentinel_check.stdout + sentinel_check.stderr
        )
    finally:
        _kill_probe_if_running(pid_file)
        _kill_probe_if_running(tmp_path / "probe-child.pid")
        subprocess.run(
            ["tmux", "-L", sentinel_socket, "kill-server"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        shutil.rmtree(tmux_tmpdir, ignore_errors=True)


def test_cleanup_guard_preserves_dev_runtime_hub_state(tmp_path: Path) -> None:
    """The read-only HOME guard must not miss the source runtime's Hub tree."""
    home = tmp_path / "home"
    project = home / "project"
    socket_root = tmp_path / "sockets"
    dev_hub = home / ".kollab-dev" / ".kollab" / "hub"
    project.mkdir(parents=True)
    socket_root.mkdir()
    dev_hub.mkdir(parents=True)

    result = subprocess.run(
        [sys.executable, str(CLEANUP_HUB), str(home), str(project), str(socket_root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert (
        result.returncode == 1
    ), "dev runtime Hub state must preserve its isolated HOME"
    assert dev_hub.is_dir()


def test_cleanup_guard_preserves_dev_runtime_socket_tree(tmp_path: Path) -> None:
    """The read-only guard must inspect the dev channel's separate socket root."""
    home = tmp_path / "home"
    project = home / "project"
    socket_root = tmp_path / "sockets"
    project.mkdir(parents=True)
    socket_key = hashlib.sha256(
        str(project.resolve()).replace("/", "_").replace("\\", "_").lstrip("_").encode()
    ).hexdigest()[:12]
    dev_socket_dir = socket_root.with_name(f"{socket_root.name}-dev") / socket_key
    dev_socket_dir.mkdir(parents=True)

    result = subprocess.run(
        [sys.executable, str(CLEANUP_HUB), str(home), str(project), str(socket_root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1, "dev runtime sockets must preserve the isolated HOME"
    assert dev_socket_dir.is_dir()
