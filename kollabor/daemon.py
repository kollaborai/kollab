"""Daemon-first process management for Kollab.

Every kollab session auto-forks into a daemon + client pair:
  - Daemon: headless process running LLM, plugins, hub socket
  - Client: TUI attach client connected via hub socket

The daemon is identical to --detached mode. The client is identical
to --attach mode. Ctrl+Z detaches the client; daemon keeps running.

Ready signaling uses an os.pipe(): daemon writes its hub socket path
to the pipe once the hub plugin initializes, parent reads it and
connects as an attach client.
"""

import logging
import os
import signal
import sys
import time
from typing import Any

logger = logging.getLogger(__name__)

# Env var the daemon sets so the hub plugin knows to signal readiness
DAEMON_READY_FD_ENV = "KOLLAB_DAEMON_READY_FD"
# The attach client runs as `--attach <identity>`; this keeps the command the
# user launched so /upgrade can relaunch it with a fresh daemon.
LAUNCH_ARGS_ENV = "KOLLAB_LAUNCH_ARGS"
# `kollab service install` runs `kollab --detached` with SERVICE_ENV=1, which
# keeps the daemon in the foreground so systemd or launchd owns it. cli_main
# pops it (agents the daemon spawns with --detached still detach) and sets
# SERVICE_PID_ENV to the one process the manager started; its hub status
# reports `service` from that.
SERVICE_ENV = "KOLLAB_SERVICE"
SERVICE_PID_ENV = "KOLLAB_SERVICE_PID"
# Set when the process is already detached before cli_main, either by
# exec_detached_child or by a supervisor that owns its Popen handle. The CLI
# must not fork again or the supervisor would retain only the exiting parent.
DETACHED_CHILD_ENV = "KOLLAB_DETACHED_CHILD"
# Parent/child startup handshake for a direct ``--detached`` launch.
DETACHED_READY_FD_ENV = "KOLLAB_DETACHED_READY_FD"
DETACHED_STARTUP_TIMEOUT = 60.0
# A restart in place (#968) names the conversation the new image resumes; the new
# image reads it once at boot and drops it, so a later restart names its own.
RESUME_SESSION_ENV = "KOLLAB_RESUME_SESSION"
# Seconds an attached terminal window keeps trying to attach again once its daemon's
# connection ended and the daemon is still alive (a restart in place, #968) before it
# tells the user to run kollab again.
REATTACH_WAIT = 30.0


class DaemonExited(RuntimeError):
    """The daemon exited before it was ready; ``exit_code`` says how."""

    def __init__(self, exit_code: int):
        super().__init__(f"daemon exited with status {exit_code}")
        self.exit_code = exit_code


def report_detached_startup(ready: bool, reason: str = "") -> None:
    """Tell a direct detached launcher that startup succeeded or was refused."""
    fd_str = os.environ.pop(DETACHED_READY_FD_ENV, "")
    if not fd_str:
        return
    try:
        fd = int(fd_str)
    except ValueError:
        return
    try:
        safe_reason = (reason or "startup failed").replace("\n", " ")[:1024]
        payload = "ready" if ready else f"error:{safe_reason}"
        os.write(fd, (payload + "\n").encode())
    except (OSError, ValueError) as exc:
        logger.debug("could not report detached startup: %s", exc)
    finally:
        try:
            os.close(fd)
        except (OSError, ValueError):
            pass
        if os.name == "nt" and fd == 2:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, 2)
            if devnull != 2:
                os.close(devnull)


def wait_for_detached_startup(
    read_fd: int,
    child_pid: int,
    timeout: float = DETACHED_STARTUP_TIMEOUT,
    child_process=None,
) -> str | None:
    """Wait until a detached child is ready, refuses startup, exits, or times out."""
    import select
    deadline = time.monotonic() + timeout
    buf = b""
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if os.name == "nt":
            import ctypes
            import msvcrt

            available = ctypes.c_ulong()
            handle = msvcrt.get_osfhandle(read_fd)
            peek_named_pipe = ctypes.windll.kernel32.PeekNamedPipe
            peek_named_pipe.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.c_void_p,
            ]
            ready = bool(
                peek_named_pipe(
                    handle, None, 0, None, ctypes.byref(available), None
                )
                and available.value
            )
            if not ready:
                time.sleep(min(remaining, 0.1))
        else:
            ready, _, _ = select.select([read_fd], [], [], min(remaining, 0.1))
        if ready:
            try:
                chunk = os.read(read_fd, 4096)
            except OSError:
                return "detached child closed its startup channel"
            if chunk:
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    message = line.decode(errors="replace")
                    if message == "ready":
                        return None
                    if message.startswith("error:"):
                        return message.partition(":")[2] or "startup failed"
                    # Windows reuses stderr as the startup channel. Ignore
                    # ordinary child diagnostics until its protocol line arrives.
        if child_process is not None:
            exit_code = child_process.poll()
            if exit_code is not None:
                raise DaemonExited(exit_code)
        elif os.name != "nt":
            try:
                wpid, status = os.waitpid(child_pid, os.WNOHANG)
                if wpid:
                    raise DaemonExited(os.waitstatus_to_exitcode(status))
            except ChildProcessError:
                pass
    raise TimeoutError(
        f"detached child did not become ready within {timeout:g} seconds"
    )


def detached_command(argv: list[str]) -> list[str]:
    """The command that starts this launch again as a detached agent."""
    from .binary import kollab_argv

    args = [a for a in argv[1:] if a != "--daemon"]
    if "--detached" not in args and "-d" not in args:
        args.insert(0, "--detached")
    return [*kollab_argv(), *args]


def restart_profile_options(profile_manager: Any | None) -> dict[str, str]:
    """Read the active runtime selection for an in-place restart.

    A Web UI profile change belongs to the running agent and is not a saved
    default. Carry its effective profile/model/effort on the restart command
    so replacing the process image does not silently return to launch values.
    """
    if profile_manager is None:
        return {}
    try:
        profile = profile_manager.get_active_profile()
        name = getattr(profile, "name", "") if profile is not None else ""
        if not isinstance(name, str) or not name:
            return {}

        def value(getter_name: str, attribute: str) -> str:
            getter = getattr(profile, getter_name, None)
            selected = getter() if callable(getter) else getattr(profile, attribute, "")
            return selected if isinstance(selected, str) else ""

        return {
            "profile": name,
            "model": value("get_model", "model"),
            "effort": value("get_effort", "effort"),
        }
    except Exception:
        logger.debug("restart: active profile could not be read", exc_info=True)
        return {}


def restart_command(
    argv: list[str],
    *,
    profile: str | None = None,
    model: str | None = None,
    effort: str | None = None,
) -> list[str]:
    """Restart the detached agent with its active model selection and other flags.

    Goes through ``kollab_argv()``, so a binary install starts the file on disk,
    which holds the upgrade, and a source run starts the same interpreter.
    """
    if profile is None:
        return detached_command(argv)

    selected = {"--llm": profile, "--model": model, "--effort": effort}
    args: list[str] = []
    replaced: set[str] = set()
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg == "--daemon":
            index += 1
            continue
        matched = next(
            (flag for flag in selected if arg == flag or arg.startswith(f"{flag}=")),
            None,
        )
        if matched is None:
            args.append(arg)
            index += 1
            continue
        replaced.add(matched)
        if arg == matched:
            index += 1
            if index < len(argv):
                index += 1
        else:
            index += 1
        value = selected[matched]
        if value:
            args.extend((matched, value))

    for flag, value in selected.items():
        if flag not in replaced and value:
            args.extend((flag, value))
    if "--detached" not in args and "-d" not in args:
        args.insert(0, "--detached")
    from .binary import kollab_argv

    return [*kollab_argv(), *args]


def restart_env(session_id: str, environ: dict[str, str] | None = None) -> dict[str, str]:
    """The restarted image's environment: the detached marker (cli_main must not fork again) and the conversation."""
    env = dict(os.environ if environ is None else environ)
    env[DETACHED_CHILD_ENV] = "1"
    if session_id:
        env[RESUME_SESSION_ENV] = session_id
    return env


async def resume_after_restart(state_service, environ: dict[str, str] | None = None) -> bool:
    """Pick the conversation a restart named back up; False when none was named or it could not load."""
    env = os.environ if environ is None else environ
    session_id = env.pop(RESUME_SESSION_ENV, "")
    if not session_id:
        return False
    try:
        await state_service.resume_conversation(session_id)
    except Exception as e:
        logger.warning(f"restart: could not resume conversation {session_id!r}: {e}")
        return False
    return True


async def wait_until_idle(is_busy, poll: float = 0.5, limit: float = 3600.0) -> bool:
    """Wait for the turn in progress to end (never cut it); False if it is still running after ``limit`` seconds."""
    import asyncio

    deadline = time.monotonic() + limit
    while is_busy():
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(poll)
    return True


def spawn_detached_child(argv: list[str], *, wait_for_startup: bool = False):
    """Windows has no fork: start a detached copy, optionally capturing its startup handshake."""
    import subprocess

    from kollabor_config import proc_ctl

    env = {**os.environ, DETACHED_CHILD_ENV: "1"}
    stderr = subprocess.DEVNULL
    if wait_for_startup:
        env[DETACHED_READY_FD_ENV] = "2"
        stderr = subprocess.PIPE
    child = proc_ctl.start_child(
        detached_command(argv),
        detached=True,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=stderr,
    )
    return child if wait_for_startup else child.pid


def exec_detached_child(argv: list[str]) -> bool:
    """Replace a forked, detached child with a fresh kollab; False if exec failed.

    macOS aborts a forked child of a multithreaded parent that touches an
    Objective-C class the parent had not initialized (Keychain reads, ctypes
    into Security), so the child must never keep running Python from the forked
    image. The caller falls back to running in-process when this returns.
    """
    cmd = detached_command(argv)
    os.environ[DETACHED_CHILD_ENV] = "1"
    try:
        os.execv(cmd[0], cmd)
    except OSError as e:
        os.environ.pop(DETACHED_CHILD_ENV, None)
        logger.warning(f"exec of detached child failed, running in-process: {e}")
        return False
    return True  # unreachable once exec succeeds; keeps mocked execv testable


def fork_daemon(argv: list[str]) -> tuple[int, str]:
    """Fork a daemon process and wait for it to signal readiness.

    Returns:
        (daemon_pid, socket_path) on success.

    Raises:
        DaemonExited: If the daemon exited before it was ready.
        RuntimeError: If daemon fails to start within timeout.
    """
    # Create pipe for ready signaling (daemon writes, parent reads)
    read_fd, write_fd = os.pipe()

    pid = os.fork()

    if pid > 0:
        # --- PARENT (becomes client) ---
        os.close(write_fd)

        # Wait for daemon to write socket path (timeout 15s)
        try:
            socket_path = _wait_for_ready(read_fd, pid, timeout=15.0)
        finally:
            os.close(read_fd)

        if not socket_path:
            os.kill(pid, signal.SIGKILL)
            raise RuntimeError(f"daemon hung (killed pid {pid})")

        logger.info(f"daemon ready: pid={pid} socket={socket_path}")
        return pid, socket_path

    else:
        # --- CHILD (becomes daemon) ---
        os.close(read_fd)

        # New session, detach from controlling terminal
        os.setsid()

        # Pass the write fd to the child so hub plugin can signal
        os.environ[DAEMON_READY_FD_ENV] = str(write_fd)
        os.set_inheritable(write_fd, True)  # survives the exec below

        # Redirect stdio AFTER setting up the fd env var
        devnull = os.open(os.devnull, os.O_RDWR)
        os.dup2(devnull, 0)  # stdin
        os.dup2(devnull, 1)  # stdout
        os.dup2(devnull, 2)  # stderr
        os.close(devnull)

        # Exec a fresh kollab (see exec_detached_child); never returns on success.
        exec_detached_child(argv)

        # Exec failed: this image never went through the boot check, so check the halt now
        if _halt_holds_after_exec_failure(argv):
            os._exit(75)
        # run the full app headless in this forked image
        _run_daemon(argv, write_fd)
        sys.exit(0)


def _halt_holds_after_exec_failure(argv: list[str]) -> bool:
    """True when this image must not run: a halt is in force, or the check itself cannot run (fail closed)."""
    try:
        from plugins.hub.halt_runtime import halted_after_exec_failure

        return bool(halted_after_exec_failure(argv))
    except Exception:  # ImportError included: a kill switch that cannot look holds
        logger.exception("daemon: halt check failed after exec failure; holding")
        return True


# A launch that names an agent, a project or a first message asks for a new
# daemon; any other flag leaves the workspace's live one in charge.
_NEW_DAEMON_FLAGS = {"--agent", "-a", "--as", "--daemon", "--project"}
_VALUE_FLAGS = {
    "--llm",
    "--model",
    "--effort",
    "--context",
    "--system-prompt",
    "--skill",
    "-s",
    "--timeout",
}


def _is_bare_launch(argv: list[str]) -> bool:
    args = iter(argv)
    for arg in args:
        flag = arg.split("=", 1)[0]
        if flag in _NEW_DAEMON_FLAGS:
            return False
        if not arg.startswith("-"):
            return False  # query text: the live daemon would never see it
        if flag in _VALUE_FLAGS and "=" not in arg:
            next(args, None)
    return True


def find_workspace_daemon(argv: list[str]) -> tuple[int, str, bool] | None:
    """The window-less daemon serving this workspace, as (pid, socket_path, service).

    A bare relaunch attaches to it. Forking another one doubles the agent: the
    new daemon takes a second designation while the first keeps running with no
    window, and whatever is sent to the first is never seen. A daemon that
    already has a window is in use: a second terminal gets its own agent.
    `service` is true for a daemon systemd or launchd runs (`kollab service`):
    the window attaches to it but never owns it.
    """
    if not _is_bare_launch(argv):
        return None

    import asyncio
    import json

    from plugins.hub.messenger import AgentMessenger
    from plugins.hub.presence import _presence_files, get_presence_dir
    from plugins.hub.project_scope import is_project_scoped

    try:
        records = list(_presence_files(get_presence_dir()))
    except OSError:
        return None
    live = []
    for record in records:
        try:
            data = json.loads(record.read_text())
            pid, sock = int(data["pid"]), str(data["socket_path"])
            started = float(data.get("started_at") or 0)
            # A daemon is its own session leader (fork_daemon and --detached
            # both setsid); an interactive window never is. Raises for a dead pid.
            leader = os.getsid(pid) == pid
            if not is_project_scoped() and data.get("project") != os.getcwd():
                continue
            # Unreachable, or a window already streams it (an older daemon
            # that does not report windows counts as in use). A service
            # daemon under launchd is no session leader; its status says so.
            status = asyncio.run(AgentMessenger.request_status(sock, timeout=1.0))
            service = status.get("service") is True
            if not (leader or service) or status.get("attached") != 0:
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        live.append((not data.get("is_coordinator"), started, pid, sock, service))
    if not live:
        return None
    _, _, pid, sock, service = min(live)
    return pid, sock, service


def stop_daemon(pid: int, grace_seconds: float = 5.0) -> None:
    """SIGTERM an owned daemon and reap it, escalating to SIGKILL after the grace.

    Reaping matters before an exec: an unreaped child stays a zombie, and a
    daemon still shutting down can hold the hub socket the new one needs.
    """
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        try:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return
        except ChildProcessError:
            return  # not our child, or already reaped
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except (ProcessLookupError, ChildProcessError):
        pass


def signal_daemon_ready(socket_path: str) -> None:
    """Signal the parent process that the daemon is ready.

    Called by the hub plugin once the socket server is listening.
    Writes the socket path to the pipe fd, then closes it.
    """
    fd_str = os.environ.get(DAEMON_READY_FD_ENV)
    if not fd_str:
        return  # Not in daemon-fork mode

    try:
        fd = int(fd_str)
        msg = (socket_path + "\n").encode()
        os.write(fd, msg)
        os.close(fd)
        logger.info(f"signaled daemon ready: {socket_path}")
    except (OSError, ValueError) as e:
        logger.error(f"failed to signal daemon ready: {e}")
    finally:
        # Clear the env var so it's not inherited by subprocesses
        os.environ.pop(DAEMON_READY_FD_ENV, None)


def _wait_for_ready(read_fd: int, daemon_pid: int, timeout: float) -> str | None:
    """Wait for daemon to write socket path to pipe.

    Returns socket_path or None on timeout/failure.
    """
    import select

    deadline = time.monotonic() + timeout
    buf = b""

    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break

        # Check if daemon is still alive while we poll for readiness.
        # WNOHANG lets the parent keep waiting on the pipe without blocking,
        # and also reaps the child immediately if it already crashed.
        try:
            wpid, status = os.waitpid(daemon_pid, os.WNOHANG)
            if wpid != 0:
                # Daemon exited before signaling ready (reaped, so not "hung")
                raise DaemonExited(os.waitstatus_to_exitcode(status))
        except ChildProcessError:
            # Already reaped or not our child
            return None

        # Poll the pipe for data
        ready, _, _ = select.select([read_fd], [], [], min(remaining, 0.5))
        if ready:
            try:
                chunk = os.read(read_fd, 4096)
            except OSError:
                return None

            if not chunk:
                # Pipe closed without data: the daemon is exiting. Loop so the
                # waitpid above reports how (DaemonExited), not a "hang".
                time.sleep(0.05)
                continue

            buf += chunk
            if b"\n" in buf:
                line = buf.split(b"\n")[0].decode().strip()
                return line if line else None

    return None


def _run_daemon(argv: list[str], write_fd: int) -> None:
    """Run the full kollabor app headless as a daemon.

    This is the child process after fork. Runs async_main() which
    starts TerminalLLMChat with render loop + input handler pointing
    to /dev/null. The hub plugin signals readiness via write_fd.
    """
    import asyncio

    # Rebuild argv for the child so it re-enters the normal CLI path in
    # detached mode instead of recursively trying to fork another daemon.
    # --detached also disables pipe-mode auto-detection now that stdin is
    # redirected to /dev/null.
    clean_argv = [a for a in argv if a not in ("--daemon",)]
    if "--detached" not in clean_argv:
        clean_argv.insert(1, "--detached")
    sys.argv = clean_argv

    try:
        from kollabor.cli import async_main

        asyncio.run(async_main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.error(f"daemon crashed: {e}")
    finally:
        # Close the write fd in case we crashed before signaling
        try:
            os.close(write_fd)
        except OSError:
            pass
