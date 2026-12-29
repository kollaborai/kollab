"""A stop recorded while the wrapper starts its child is not overwritten by the wrapper (#1602).

The wrapper publishes ``status: running`` after it starts the child. If a stop lands
between the wrapper's ``if not stopping`` check and that write (the SIGTERM is still in
flight), the wrapper used to write its own ``desired: running`` over the stop that
``control_service`` had just recorded. ``test_stop_wins_when_wrapper_waits_for_registry_lock``
hit that window on CI. This test holds the window open: it blocks SIGTERM in the wrapper
until the test has read the state file.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not hasattr(signal, "pthread_sigmask"), reason="needs POSIX signal masks to hold the race window open"
)


def _wait_for(path: Path, timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert path.exists(), what


def test_wrapper_does_not_overwrite_a_stop_recorded_while_it_starts_the_child(tmp_path, monkeypatch):
    from kollabor_plugins import services
    from kollabor_plugins.packages import files_sha256

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(sys.path))
    home = tmp_path / ".kollab"
    root = home / "plugins" / "hello"
    root.mkdir(parents=True)
    paused, go, published, checked = (
        tmp_path / "paused-before-running-write",
        tmp_path / "go",
        tmp_path / "state-published",
        tmp_path / "state-checked",
    )
    child_code = "import time; time.sleep(60)"
    manifest = {"id": "hello", "services": {"worker": {
        "command": [sys.executable, "-c", child_code], "stop_timeout_s": 1,
    }}}
    (root / "kollab-plugin.json").write_text(json.dumps(manifest))
    (home / "plugins.json").write_text(json.dumps({"plugins": {"hello": {
        "enabled": True,
        "enabled_path": "/usr/bin:/bin",
        "granted": [],
        "files_sha256": files_sha256(root),
    }}, "dev": {}}))
    run = home / "plugin-data" / "hello" / "run"
    run.mkdir(parents=True)
    # The wrapper pauses with SIGTERM blocked right after it records the child, so the
    # stop's signal cannot set ``stopping`` before the wrapper's next state write. That
    # next write is gated until the test has read the state file.
    source = "\n".join(
        [
            "import signal",
            "import sys",
            "import time",
            "from pathlib import Path",
            "from kollabor_plugins import services",
            "original = services._write_state",
            "phase = {'paused': False, 'published': False}",
            "def wait_for(path):",
            "    deadline = time.monotonic() + 10",
            "    while not path.exists() and time.monotonic() < deadline:",
            "        time.sleep(0.01)",
            "def gated(path, data):",
            "    original(path, data)",
            "    if path.name.endswith('.pid') and data.get('child') and not phase['paused']:",
            "        phase['paused'] = True",
            "        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})",
            f"        Path({str(paused)!r}).touch()",
            f"        wait_for(Path({str(go)!r}))",
            "    elif path.name.endswith('.state') and phase['paused'] and not phase['published']:",
            "        phase['published'] = True",
            f"        Path({str(published)!r}).touch()",
            f"        wait_for(Path({str(checked)!r}))",
            "        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})",
            "services._write_state = gated",
            'services.run_service("hello", "worker", sys.argv[1])',
        ]
    )
    wrapper = None
    try:
        wrapper = subprocess.Popen([sys.executable, "-c", source, "abcd"])
        _wait_for(paused, 10, "wrapper did not start its child")
        services.control_service("hello", "worker", "stop")
        recorded = json.loads((run / "worker.state").read_text())
        assert recorded["desired"] == "stopped", f"stop did not record itself: {recorded!r}"
        go.touch()
        _wait_for(published, 10, "wrapper did not write its state after the stop")
        state = json.loads((run / "worker.state").read_text())
        checked.touch()
        assert state["desired"] == "stopped", f"wrapper overwrote the recorded stop: {state!r}"
        wrapper.wait(timeout=5)
        final = json.loads((run / "worker.state").read_text())
        assert final["desired"] == "stopped"
        assert final["status"] == "stopped"
    finally:
        go.touch()
        checked.touch()
        if wrapper is not None and wrapper.poll() is None:
            wrapper.terminate()
            try:
                wrapper.wait(timeout=5)
            except subprocess.TimeoutExpired:
                wrapper.kill()
                wrapper.wait(timeout=3)


def test_wrapper_preserves_stop_recorded_before_exit_state_publish(tmp_path, monkeypatch):
    from kollabor_plugins import services
    from kollabor_plugins.packages import files_sha256

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(sys.path))
    home = tmp_path / ".kollab"
    root = home / "plugins" / "hello"
    root.mkdir(parents=True)
    manifest = {"id": "hello", "services": {"worker": {"command": [sys.executable, "-c", "pass"]}}}
    (root / "kollab-plugin.json").write_text(json.dumps(manifest))
    (home / "plugins.json").write_text(json.dumps({"plugins": {"hello": {
        "enabled": True,
        "enabled_path": "/usr/bin:/bin",
        "granted": [],
        "files_sha256": files_sha256(root),
    }}, "dev": {}}))
    run = home / "plugin-data" / "hello" / "run"
    run.mkdir(parents=True)
    paused, go = tmp_path / "paused-before-exit-write", tmp_path / "go"
    source = "\n".join(
        [
            "import signal, sys, time",
            "from pathlib import Path",
            "from kollabor_plugins import services",
            "original = services._write_state",
            "def gated(path, data):",
            '    if path.name.endswith(".state") and data.get("status") == "exited":',
            "        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})",
            f"        Path({str(paused)!r}).touch()",
            "        deadline = time.monotonic() + 10",
            f"        while not Path({str(go)!r}).exists() and time.monotonic() < deadline: time.sleep(0.01)",
            "    original(path, data)",
            "services._write_state = gated",
            'services.run_service("hello", "worker", "abcd")',
        ]
    )
    wrapper = subprocess.Popen([sys.executable, "-c", source], env=os.environ.copy())
    try:
        _wait_for(paused, 10, "wrapper did not reach the exit-state publish")
        services.control_service("hello", "worker", "stop")
        recorded = json.loads((run / "worker.state").read_text())
        assert recorded["desired"] == "stopped"
        go.touch()
        wrapper.wait(timeout=5)
        final = json.loads((run / "worker.state").read_text())
        assert final["desired"] == "stopped", f"wrapper overwrote the recorded stop: {final!r}"
        assert final["status"] == "stopped"
    finally:
        go.touch()
        if wrapper.poll() is None:
            wrapper.terminate()
            try:
                wrapper.wait(timeout=5)
            except subprocess.TimeoutExpired:
                wrapper.kill()
                wrapper.wait(timeout=3)
