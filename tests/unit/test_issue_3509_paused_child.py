"""A child that is only paused must not stop the event loop on macOS (#3509).

Python 3.14.10 and later wait correctly by themselves. So that the checks show the fault on every system, the program
puts back how Python 3.14.9 waits, and ``os.waitid`` reports a paused child everywhere, as macOS does. It runs in its
own process with a time limit: without the fix its event loop never comes back.
"""

import contextlib
import os
import signal
import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX child processes")

PROGRAM = """
import asyncio, os, signal, sys
from asyncio import unix_events

real_waitid = os.waitid
os.waitid = lambda kind, pid, options: real_waitid(
    kind, pid, options | os.WSTOPPED if options & os.WEXITED else options
)


def wait_like_3_14_9(self, loop, pid, callback, args):
    os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
    loop.call_soon_threadsafe(self._reap_and_notify, loop, pid, callback, args)
    self._threads.pop(pid)


unix_events._ThreadedChildWatcher._do_waitpid = wait_like_3_14_9
{install}


async def paused(command):
    child = await asyncio.create_subprocess_exec("sh", "-c", command, stdout=asyncio.subprocess.PIPE)
    assert await child.stdout.readline() == b"started\\n"
    await asyncio.sleep(0.5)
    return child


async def main():
{body}


loop = asyncio.new_event_loop()
loop._watcher = unix_events._ThreadedChildWatcher()  # the one macOS uses
loop.run_until_complete(asyncio.wait_for(main(), 10))
"""
INSTALL = """
try:
    from kollabor_config.child_wait import keep_loop_running_for_paused_children as keep
except ImportError:
    # The module is absent when this regression test is run against the base.
    keep = lambda: None
real = sys.platform, sys.version_info
sys.platform, sys.version_info = "darwin", (3, 14, 9)
keep()
keep()
sys.platform, sys.version_info = real
"""


def run(body, install=INSTALL, timeout=20):
    source = PROGRAM.format(
        install=install, body=textwrap.indent(textwrap.dedent(body), "    ")
    )
    command = [sys.executable, "-B", "-c", source]
    program = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        output, errors = program.communicate(timeout=timeout)
    finally:  # also ends a child that is still paused
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(program.pid, signal.SIGKILL)
        program.wait()
    return subprocess.CompletedProcess(command, program.returncode, output, errors)


def test_a_paused_child_does_not_stop_the_event_loop_and_can_be_ended():
    result = run("""
        child = await paused("echo started; kill -STOP $$; exit 7")
        try:
            await asyncio.wait_for(child.wait(), 0.5)
        except TimeoutError:
            print("the time limit works")
        child.kill()
        print("exit", await child.wait())
        """)
    assert result.stdout.splitlines() == [
        "the time limit works",
        f"exit {-9}",
    ], result.stderr


def test_a_child_that_goes_on_after_a_pause_reports_its_own_exit_code():
    result = run("""
        child = await paused("echo started; kill -STOP $$; exit 7")
        child.send_signal(signal.SIGCONT)
        print("exit", await child.wait())
        """)
    assert result.stdout.splitlines() == ["exit 7"], result.stderr


def test_a_child_that_was_never_paused_ends_as_before():
    result = run("""
        children = [await asyncio.create_subprocess_exec("sh", "-c", f"exit {n}") for n in range(5)]
        print("exits", *[await child.wait() for child in children])
        """)
    assert result.stdout.splitlines() == ["exits 0 1 2 3 4"], result.stderr


@pytest.mark.parametrize("entry", ["agent", "engine"])
def test_the_agent_and_the_engine_start_with_the_fix(entry):
    """Each entry point is stopped right after its own preparation, before it starts anything."""
    start = {
        "agent": "import kollabor_cli_main as entry\nsys.argv = ['kollab', 'service', '--help']\ncall = entry.cli_main",
        "engine": "import kollabor_engine.__main__ as entry\nsys.argv = ['engine', 'serve']\n"
        "entry._configure_logging = lambda *a: sys.exit(0)\ncall = entry.main",
    }[entry]
    source = (
        f"import sys\n{start}\nfrom kollabor_config import child_wait\ncalls = []\n"
        "child_wait.keep_loop_running_for_paused_children = lambda: calls.append(1)\n"
        "try:\n    call()\nexcept SystemExit:\n    pass\nprint('calls', len(calls))"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", source], capture_output=True, text=True, timeout=60
    )
    assert result.stdout.splitlines()[-1:] == ["calls 1"], result.stdout + result.stderr
