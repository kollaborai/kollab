"""Keep the event loop running while a child process is paused (#3509)."""

import contextlib
import os
import sys


def keep_loop_running_for_paused_children() -> None:
    """Give Python before 3.14.10 the correction that 3.14.10 has. Calling it twice is harmless.

    macOS has no pidfds, so ``asyncio`` waits for each child in a thread and then collects it on the event loop with a
    blocking ``waitpid``. On macOS the thread also wakes up when the child is only paused (``SIGSTOP``). The blocking
    call then holds the whole event loop until the child ends. Remove this when 3.14.10 is the oldest supported Python.
    """
    if sys.platform != "darwin" or sys.version_info >= (3, 14, 10):
        return
    from asyncio import unix_events

    watcher = unix_events._ThreadedChildWatcher  # type: ignore[attr-defined]
    collect = watcher._do_waitpid

    def collect_when_ended(self, loop, pid, callback, args):
        # A child that is already collected elsewhere is reported by the original call.
        with contextlib.suppress(ChildProcessError):
            while True:
                child = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
                if child.si_code != os.CLD_STOPPED:
                    break
                # Take the notice of the pause, so that the next call waits.
                os.waitid(os.P_PID, pid, os.WSTOPPED | os.WNOHANG)
        collect(self, loop, pid, callback, args)

    watcher._do_waitpid = collect_when_ended
