"""A timed-out command returns promptly even when a process outside its group keeps the pipes open (#1879).

After the kill, the executor lets the interrupted read finish so the pipes close. A child that
moved to its own session survives the group kill and still holds them; the wait for it is bounded.
"""

import asyncio
import os
import signal
import sys
import time
from pathlib import Path

import pytest

from kollabor_agent.shell_executor import ShellExecutor


@pytest.mark.skipif(os.name == "nt", reason="Unix sessions are required")
@pytest.mark.usefixtures("no_unclosed_resources")
def test_timeout_returns_while_a_process_in_another_session_holds_the_pipes(tmp_path: Path):
    pidfile = tmp_path / "stray.pid"
    stray = "import os, time; os.setsid(); time.sleep(1.2)"
    started = time.monotonic()
    result = asyncio.run(
        ShellExecutor().run(f'"{sys.executable}" -c "{stray}" & echo $! > {pidfile}; sleep 30', timeout=1)
    )
    took = time.monotonic() - started
    try:
        assert result.timed_out
        # 1 s timeout, up to 2 s for the group to go, 1 s for the pipes: well under the stray's 30 s.
        assert took < 10, f"the timeout path waited {took:.1f} s on a pipe a stray process holds"
    finally:
        try:
            os.kill(int(pidfile.read_text()), signal.SIGKILL)
        except (ProcessLookupError, ValueError, FileNotFoundError):
            pass
