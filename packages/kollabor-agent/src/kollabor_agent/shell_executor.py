"""Shared shell command execution utility.

Used by:
- ShellCommandService (for ! user commands)
- ToolExecutor (for LLM <terminal> tool)

Each caller should create its own ShellExecutor instance to avoid
state conflicts during concurrent execution.
"""

import asyncio
import logging
import os
import platform
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from kollabor_agent.shell_utils import (
    AgentShellError,
    agent_shell,
    windows_path_entries,
)
from kollabor_config import proc_ctl

logger = logging.getLogger(__name__)

# Kill switch F11: [pid, start] of every tool shell this agent started, newest last. Presence carries it so
# a halt also stops what a shell backgrounded (`cmd &`, nohup) after the shell itself exited. Listeners
# (the hub's presence publish) run on every record, so the entry is on disk before the command runs far.
MAX_TOOL_SHELLS = 64
TOOL_SHELLS: List[List[float]] = []
TOOL_SHELL_LISTENERS: List[Callable[[], None]] = []
# ps start times are whole seconds and the record is the agent's clock from just before the spawn
START_DRIFT = 2.0


def _group_alive(pid: int) -> bool:
    """The shell or anything left in its process group still runs (a tool shell leads its group)."""
    if os.name == "nt":
        # No process groups on Windows (only the shell itself is checked), and os.kill(pid, 0)
        # would terminate the process there.
        return proc_ctl.pid_alive(pid)
    for check in (os.kill, os.killpg):
        try:
            check(pid, 0)
            return True
        except PermissionError:
            return True
        except OSError:
            continue
    return False


def _etime_seconds(text: str) -> int | None:
    """``ps -o etime`` ([[dd-]hh:]mm:ss) as seconds; None when it is not one."""
    days, _, rest = text.rpartition("-")
    parts = rest.split(":")
    if not (days == "" or days.isdigit()) or not 2 <= len(parts) <= 3 or not all(x.isdigit() for x in parts):
        return None
    seconds = 0
    for x in parts:
        seconds = seconds * 60 + int(x)
    return seconds + int(days or 0) * 86400


def _pid_starts(pids) -> Dict[int, float]:
    """Epoch start of each pid we still hold a row for, in one ``ps`` call (empty when ps is missing).

    Kill switch F15a: the pid-reuse check for the presence rows. Same etime trick as the hub's
    ``halt_runtime.process_info`` (a package must not import from plugins), whole-second precision.
    """
    if not pids:
        return {}
    try:
        out = subprocess.run(
            ["/bin/ps", "-o", "pid=,etime=", "-p", ",".join(str(p) for p in sorted(pids))],
            capture_output=True, text=True, timeout=10,
            # minimal env: nothing from the environment (secrets included) rides along
            env={"LC_ALL": "C", "PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        )
    except Exception:  # best effort (ps missing, mocked, slow): unseen starts keep their rows
        return {}
    starts: Dict[int, float] = {}
    now = time.time()
    for line in out.stdout.splitlines():
        parts = line.split()
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        elapsed = _etime_seconds(parts[1])
        if elapsed is not None:
            starts[int(parts[0])] = float(int(now) - elapsed)
    return starts


def prune_tool_shells() -> None:
    """Kill switch F15a: drop rows whose shell and group are gone or whose pid a new process reused.

    Runs on every presence publish and before recording a new shell: an idle agent would otherwise
    carry dead pids all night, and a reused pid that now leads a group (other agents' tty-less jobs)
    would have that group swept by a halt. A pid whose start ``ps`` cannot see is kept — only a
    proven mismatch drops it. Keeps the newest ``MAX_TOOL_SHELLS``.
    """
    starts = _pid_starts({int(e[0]) for e in TOOL_SHELLS})
    kept = []
    for entry in TOOL_SHELLS:
        pid, started = int(entry[0]), float(entry[1])
        if not _group_alive(pid):
            continue
        began = starts.get(pid)
        if began is not None and abs(began - started) > START_DRIFT:
            continue
        kept.append(entry)
    TOOL_SHELLS[:] = kept[-MAX_TOOL_SHELLS:]


def record_tool_shell(pid: int, started: float) -> None:
    """Remember a tool shell; drop entries the prune rejects, keep the newest 64."""
    prune_tool_shells()
    # F12: the third field is the shell's parent at record time (this agent); the halt checks it
    TOOL_SHELLS[:] = (list(TOOL_SHELLS) + [[pid, started, os.getpid()]])[-MAX_TOOL_SHELLS:]
    for listener in list(TOOL_SHELL_LISTENERS):
        try:
            listener()
        except Exception as e:  # presence is best effort; the command still runs
            logger.debug(f"tool shell listener failed: {e}")


@dataclass
class ShellResult:
    """Result of shell command execution."""

    success: bool
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False
    cancelled: bool = False
    error: Optional[str] = None
    execution_time: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for event payloads."""
        return {
            "success": self.success,
            "stdout_length": len(self.stdout),
            "stderr_length": len(self.stderr),
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "cancelled": self.cancelled,
            "error": self.error,
            "execution_time": self.execution_time,
        }

    @property
    def combined_output(self) -> str:
        """Get combined stdout + stderr."""
        output = self.stdout
        if self.stderr:
            output += ("\n" if output else "") + self.stderr
        return output.rstrip() or "(no output)"


class ShellExecutor:
    """Async shell command executor with cancellation support.

    Each instance maintains its own execution state. Create one instance
    per service/component to avoid state conflicts.
    """

    def __init__(
        self,
        interactive: bool = False,
        *,
        agent_sandbox: bool = False,
        network_access: bool = False,
    ):
        """Initialize shell executor.

        Args:
            interactive: If True, run shell in interactive mode (-i flag)
                        which sources ~/.zshrc or ~/.bashrc for aliases.
                        May cause slowdowns on first run.
        """
        self._current_process: Optional[asyncio.subprocess.Process] = None
        self._cancelled = False
        self._is_windows = platform.system() == "Windows"
        self._interactive = interactive
        self.agent_sandbox = agent_sandbox
        self.network_access = network_access

    def _sandbox_argv(
        self, argv: Sequence[str], cwd: Path, env: Dict[str, str]
    ) -> tuple[list[str], Dict[str, str]]:
        if not self.agent_sandbox:
            return list(argv), env
        from .os_sandbox import sandbox_argv

        argv, env = sandbox_argv(argv, cwd, env, network_access=self.network_access)
        self._sandbox_env = env  # its temp folder is removed when the command ends
        return argv, env

    async def run(
        self,
        command: str | Sequence[str],
        timeout: int = 30,
        cwd: Optional[Path] = None,
        env: Optional[Dict[str, str]] = None,
        max_output_bytes: int = 10 * 1024 * 1024,  # 10MB default
    ) -> ShellResult:
        """Execute shell command asynchronously.

        Args:
            command: Shell command to execute
            timeout: Timeout in seconds
            cwd: Working directory (defaults to current)
            env: Environment variables (defaults to filtered os.environ)
            max_output_bytes: Max output size before truncation

        Returns:
            ShellResult with stdout, stderr, exit_code, etc.
        """
        import time

        start_time = time.time()

        argv: tuple[str, ...] | None = None
        if isinstance(command, str):
            if not command.strip():
                return ShellResult(
                    success=False, stdout="", stderr="", exit_code=-1, error="Empty command"
                )
        else:
            argv = tuple(command)
            if not argv or any(not isinstance(argument, str) or not argument for argument in argv):
                return ShellResult(
                    success=False, stdout="", stderr="", exit_code=-1, error="Invalid argv"
                )

        cwd = cwd or Path.cwd()
        self._cancelled = False

        # Filter sensitive environment variables
        if env is None:
            env = self._filter_env(os.environ.copy())
        # Accident guard (network-sync-and-control.md section 1): set on every
        # tool child, after the filter, whether the caller passed env or not.
        env = {**env, "KOLLAB_TOOL_SHELL": "1", "KOLLAB_AGENT_PID": str(os.getpid())}
        # A plugin agent run's commands get a scratch HOME, not the user's.
        if tool_home := os.environ.get("KOLLAB_PLUGIN_TOOL_HOME"):
            env["HOME"] = tool_home

        try:
            # Voice-originated commands pass argv sequences and never enter a
            # shell. Existing string callers retain their configured shell path.
            if argv is not None:
                if self._is_windows:
                    self._current_process = await self._create_windows_process_argv(
                        argv, cwd, env
                    )
                else:
                    self._current_process = await self._create_unix_process_argv(
                        argv, cwd, env
                    )
            elif self._is_windows:
                self._current_process = await self._create_windows_process(
                    command, cwd, env
                )
            else:
                self._current_process = await self._create_unix_process(
                    command, cwd, env
                )
            pid = getattr(self._current_process, "pid", None)
            if not self._is_windows and isinstance(pid, int):
                record_tool_shell(pid, start_time)

            try:
                stdout, stderr = await asyncio.wait_for(
                    self._current_process.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                await self._kill_process_group()
                await self._drain_killed()
                return ShellResult(
                    success=False,
                    stdout="",
                    stderr="",
                    exit_code=-1,
                    timed_out=True,
                    error=f"Command timed out after {timeout}s",
                    execution_time=time.time() - start_time,
                )
            except asyncio.CancelledError:
                # Preserve outer task cancellation semantics while still
                # terminating the subprocess group before transports close.
                # An explicit ``cancel()`` sets _cancelled and is reported as
                # a normal cancelled ShellResult; task.cancel() must propagate
                # so callers (and TaskGroup/timeout scopes) can observe it.
                outer_cancelled = not self._cancelled
                if outer_cancelled:
                    try:
                        await asyncio.shield(self._kill_process_group())
                    except asyncio.CancelledError:
                        # The cleanup itself may observe cancellation; the
                        # original cancellation still takes precedence.
                        pass
                    await self._drain_killed()
                    raise

                await self._kill_process_group()
                return ShellResult(
                    success=False,
                    stdout="",
                    stderr="",
                    exit_code=-1,
                    cancelled=True,
                    error="Command cancelled by user",
                    execution_time=time.time() - start_time,
                )

            # Check if cancelled during execution
            if self._cancelled:
                return ShellResult(
                    success=False,
                    stdout="",
                    stderr="",
                    exit_code=-1,
                    cancelled=True,
                    error="Command cancelled by user",
                    execution_time=time.time() - start_time,
                )

            # Decode output with size limit
            stdout_text = self._decode_output(stdout, max_output_bytes)
            stderr_text = self._decode_output(stderr, max_output_bytes)

            returncode = self._current_process.returncode
            sandbox_error = None
            if self.agent_sandbox and returncode != 0 and (
                stderr_text.startswith("bwrap:")
                or "sandbox-exec:" in stderr_text
            ):
                sandbox_error = f"OS sandbox could not start: {stderr_text.strip()}"
            return ShellResult(
                success=(returncode == 0),
                stdout=stdout_text,
                stderr=stderr_text,
                # `returncode or 1` reported every success as exit 1.
                exit_code=1 if returncode is None else returncode,
                error=sandbox_error,
                execution_time=time.time() - start_time,
            )

        except Exception as e:
            logger.error(f"Shell execution failed: {e}")
            return ShellResult(
                success=False,
                stdout="",
                stderr="",
                exit_code=-1,
                error=str(e),
                execution_time=time.time() - start_time,
            )
        finally:
            if self._current_process is not None:
                # Explicitly close transports to prevent Python 3.12
                # asyncio __del__ gc warnings
                for transport in (
                    self._current_process.stdin,
                    self._current_process.stdout,
                    self._current_process.stderr,
                ):
                    if transport and hasattr(transport, "close"):
                        try:
                            transport.close()
                        except Exception as exc:
                            logger.debug(
                                "Could not close %s transport: %s",
                                type(transport).__name__,
                                exc,
                            )
                # stdout and stderr are StreamReader objects; their pipe
                # transports belong to the subprocess transport itself.
                process_transport = getattr(self._current_process, "_transport", None)
                if process_transport is not None:
                    try:
                        process_transport.close()
                    except Exception as exc:
                        logger.debug("Could not close subprocess transport: %s", exc)
                self._current_process = None
            sandbox_env, self._sandbox_env = getattr(self, "_sandbox_env", None), None
            if sandbox_env is not None:
                from .os_sandbox import release_scratch

                release_scratch(sandbox_env)

    async def run_argv(
        self,
        argv: Sequence[str],
        timeout: int = 30,
        cwd: Optional[Path] = None,
        env: Optional[Dict[str, str]] = None,
        max_output_bytes: int = 10 * 1024 * 1024,
    ) -> ShellResult:
        """Execute an already parsed argv sequence without invoking a shell."""
        if isinstance(argv, str):
            return ShellResult(
                success=False,
                stdout="",
                stderr="",
                exit_code=-1,
                error="run_argv requires an argument sequence",
            )
        return await self.run(
            tuple(argv),
            timeout=timeout,
            cwd=cwd,
            env=env,
            max_output_bytes=max_output_bytes,
        )

    async def cancel(self) -> None:
        """Cancel currently running command.

        This should be called by external code that wants to stop execution.
        Sets cancellation flag and kills the process group.
        """
        self._cancelled = True
        await self._kill_process_group()

    async def _create_unix_process(
        self, command: str, cwd: Path, env: Dict[str, str]
    ) -> asyncio.subprocess.Process:
        """Create process with Unix-specific settings using user's shell.

        When interactive=True, sources shell config files for aliases.
        When interactive=False (default), runs faster but no aliases.
        """
        # Get user's shell from environment, fallback to /bin/sh
        user_shell = env.get("SHELL", "/bin/sh")

        # Build shell arguments
        if self._interactive:
            # Interactive mode: -i sources .zshrc/.bashrc for aliases
            # Note: May be slower on first run due to rc file loading
            shell_args = [user_shell, "-i", "-c", command]
        else:
            # Non-interactive: faster but no aliases
            shell_args = [user_shell, "-c", command]

        shell_args, env = self._sandbox_argv(shell_args, cwd, env)

        return await asyncio.create_subprocess_exec(
            *shell_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
            start_new_session=True,  # Create new process group
        )

    async def _create_windows_process(
        self, command: str, cwd: Path, env: Dict[str, str]
    ) -> asyncio.subprocess.Process:
        """Spawn a string command through the resolved agent shell (never cmd.exe)."""
        shell = agent_shell()
        # The child never searches the current folder or relative PATH entries.
        path_value = env.get("PATH", "")
        env = {
            **env,
            "PATH": ";".join(windows_path_entries(path_value, str(cwd))),
        }
        shell_args, env = self._sandbox_argv(
            shell.argv(command, interactive=self._interactive), cwd, env
        )
        try:
            return await asyncio.create_subprocess_exec(
                *shell_args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                ),
            )
        except AgentShellError:
            # agent_shell's message already names KOLLAB_SHELL and its value.
            raise
        except OSError as exc:
            raise RuntimeError(
                f"Agent shell {shell.path} cannot be started: {exc}. "
                "Set KOLLAB_SHELL to the absolute path of bash.exe, pwsh.exe or "
                "powershell.exe."
            ) from exc

    async def _create_unix_process_argv(
        self, argv: Sequence[str], cwd: Path, env: Dict[str, str]
    ) -> asyncio.subprocess.Process:
        """Create a shell-free Unix process from a validated argv sequence."""
        process_argv, env = self._sandbox_argv(argv, cwd, env)
        return await asyncio.create_subprocess_exec(
            *process_argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
            start_new_session=True,
        )

    async def _create_windows_process_argv(
        self, argv: Sequence[str], cwd: Path, env: Dict[str, str]
    ) -> asyncio.subprocess.Process:
        """Create a shell-free Windows process from a validated argv sequence."""
        import subprocess

        process_argv, env = self._sandbox_argv(argv, cwd, env)

        return await asyncio.create_subprocess_exec(
            *process_argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )

    async def _drain_killed(self) -> None:
        """Let the interrupted communicate() finish after a kill, so the pipes and the transport close.

        A process that left the group can still hold a pipe open; it is given one
        second, never an unbounded wait: this runs on the timeout path.
        """
        if self._current_process is None:
            return
        try:
            await asyncio.wait_for(self._current_process.communicate(), timeout=1.0)
        except (asyncio.TimeoutError, OSError, ValueError) as exc:
            logger.debug("Killed command's pipes did not close: %s", type(exc).__name__)

    async def _kill_process_group(self) -> None:
        """Kill process and all its children (platform-specific)."""
        if self._current_process is None:
            return

        try:
            if self._is_windows:
                await self._kill_windows_process_tree()
            else:
                await self._kill_unix_process_group()
        except (ProcessLookupError, PermissionError, OSError) as exc:
            # Process already dead or inaccessible; debug keeps kill-path
            # noise down while the failure stays traceable.
            logger.debug("Process group kill skipped: %s", exc)

    async def _kill_unix_process_group(self) -> None:
        """Kill Unix process group using POSIX signals."""
        process = self._current_process
        if process is None:
            return

        try:
            # The process starts a new session, so its PID is its process-group
            # ID even after the shell exits and cannot be queried with getpgid.
            pgid = process.pid
            os.killpg(pgid, signal.SIGTERM)

            # The shell can exit before its children. Wait for the whole group,
            # not only the session leader, before deciding graceful shutdown worked.
            deadline = asyncio.get_running_loop().time() + 2.0
            while True:
                try:
                    os.killpg(pgid, 0)
                except ProcessLookupError:
                    break

                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    # Force kill any descendants that ignored SIGTERM.
                    os.killpg(pgid, signal.SIGKILL)
                    break
                await asyncio.sleep(min(0.05, remaining))

            # Reap the session leader when it has not already exited.
            try:
                await process.wait()
            except ProcessLookupError:
                pass
        except (ProcessLookupError, PermissionError) as exc:
            # Process already dead or inaccessible; debug keeps kill-path
            # noise down while the failure stays traceable.
            logger.debug("Process kill skipped: %s", exc)

    async def _kill_windows_process_tree(self) -> None:
        """Kill Windows process tree using taskkill."""
        process = self._current_process
        if process is None:
            return

        try:
            # Try gentle termination first
            process.terminate()

            # Wait briefly
            try:
                await asyncio.wait_for(process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                # Force kill with taskkill /F /T
                import subprocess

                try:
                    subprocess.run(
                        [
                            "taskkill",
                            "/F",
                            "/T",
                            "/PID",
                            str(process.pid),
                        ],
                        capture_output=True,
                        timeout=5,
                    )
                except Exception:
                    # Last resort: kill()
                    process.kill()
                    await process.wait()
        except (ProcessLookupError, PermissionError) as exc:
            # Process already dead or inaccessible; debug keeps kill-path
            # noise down while the failure stays traceable.
            logger.debug("Process kill skipped: %s", exc)

    def _filter_env(self, env: Dict[str, str]) -> Dict[str, str]:
        """Remove sensitive environment variables."""
        sensitive_patterns = [
            "API_KEY",
            "SECRET",
            "TOKEN",
            "PASSWORD",
            "CREDENTIAL",
            "AWS_",
            "AZURE_",
            "GCP_",
            "ANTHROPIC_",
            "OPENAI_",
        ]
        return {
            k: v
            for k, v in env.items()
            if not any(pattern in k.upper() for pattern in sensitive_patterns)
        }

    def _decode_output(self, data: bytes, max_bytes: int) -> str:
        """Decode output with size limit and binary detection."""
        if len(data) > max_bytes:
            data = data[:max_bytes]
            truncated = True
        else:
            truncated = False

        # Detect binary content
        if b"\x00" in data[:1024]:
            return "[binary output not displayed]"

        text = data.decode("utf-8", errors="replace")

        if truncated:
            text += f"\n[output truncated at {max_bytes // 1024}KB]"

        return text
