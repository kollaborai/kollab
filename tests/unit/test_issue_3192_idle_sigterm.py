"""A detached CLI SIGTERM wakes an idle asyncio selector (#3192)."""

import os
import select
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name == "nt", reason="SIGTERM is POSIX-only")
def test_detached_sigterm_wakes_idle_selector_and_runs_cleanup():
    script = textwrap.dedent(
        """
        import asyncio
        import signal
        import kollabor.cli as cli

        original = signal.getsignal(signal.SIGTERM)

        async def idle_workload():
            # Probe before READY, while the parent cannot yet send SIGTERM.
            # Without a wakeup fd, delivery just before the selector blocks
            # can leave the Python handler pending until unrelated I/O.
            wakeup_fd = signal.set_wakeup_fd(-1)
            signal.set_wakeup_fd(wakeup_fd)
            try:
                print("READY", flush=True)
                await asyncio.Event().wait()
            finally:
                print("CLEANUP", flush=True)
                print("WAKEUP", wakeup_fd >= 0, flush=True)

        cli.async_main = idle_workload
        cli._run_async_main_with_sigterm_cleanup(True)
        print("RESTORED", signal.getsignal(signal.SIGTERM) is original, flush=True)
        print("RELEASED", signal.set_wakeup_fd(-1) == -1, flush=True)
        """
    )
    repo_root = str(Path(__file__).resolve().parents[2])
    package_paths = [os.path.join(repo_root, "packages", name, "src") for name in (
        "kollabor-ai", "kollabor-agent", "kollabor-config", "kollabor-engine",
        "kollabor-events", "kollabor-plugins", "kollabor-tui", "kollabor-webui",
    )]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([repo_root, *package_paths, env.get("PYTHONPATH", "")])
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=repo_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        # CLI imports can be slow on busy hosts. Readiness is separate from
        # the five-second shutdown deadline that starts at SIGTERM.
        readable, _, _ = select.select([proc.stdout], [], [], 30)
        assert readable, "child did not reach the idle workload"
        assert proc.stdout.readline().strip() == "READY"
        proc.send_signal(signal.SIGTERM)
        stdout, stderr = proc.communicate(timeout=5)
        assert proc.returncode == 0, stderr
        assert "CLEANUP" in stdout
        assert "WAKEUP True" in stdout
        assert "RESTORED True" in stdout
        assert "RELEASED True" in stdout
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()
