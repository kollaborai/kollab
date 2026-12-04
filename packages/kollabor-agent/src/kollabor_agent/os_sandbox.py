"""OS process sandbox for agent terminal commands."""

from __future__ import annotations

import atexit
import json
import platform
import shutil
import tempfile
from pathlib import Path
from typing import Mapping, Sequence


class AgentShellSandboxError(RuntimeError):
    """The OS could not enforce the agent shell sandbox."""


_CREDENTIAL_PATHS = (
    ".kollab",
    ".ssh",
    ".aws",
    ".azure",
    ".config/gh",
    ".config/gcloud",
    ".config/op",
    ".docker",
    ".gnupg",
    ".kube",
    ".local/share/keyrings",
    ".password-store",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".gitconfig",
    "Library/Keychains",
)
_SYSTEM_CREDENTIAL_PATHS = (
    "/etc/ssh",
    "/etc/NetworkManager/system-connections",
    "/run/secrets",
    "/var/lib/sss/secrets",
)


def _credential_paths(home: Path) -> list[Path]:
    return [
        *(home / item for item in _CREDENTIAL_PATHS),
        *(Path(path) for path in _SYSTEM_CREDENTIAL_PATHS),
    ]


def _linux_sandbox_argv(
    argv: Sequence[str], cwd: Path, env: Mapping[str, str], network_access: bool
) -> tuple[list[str], dict[str, str]]:
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise AgentShellSandboxError(
            "OS sandbox unavailable: install bubblewrap to run agent shells on Linux"
        )
    home = Path(env.get("HOME") or Path.home()).expanduser().resolve()
    cwd = cwd.expanduser().resolve(strict=True)
    if not cwd.is_dir():
        raise AgentShellSandboxError("OS sandbox requires an existing run folder")

    args = [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-uts",
        "--unshare-ipc",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--bind",
        str(cwd),
        "/dev/shm",
    ]
    if not network_access:
        args.append("--unshare-net")

    parent = cwd.parent
    if parent in {Path("/"), Path("/dev"), Path("/dev/shm")} or any(
        parent == path.resolve() for path in _credential_paths(home) if path.exists()
    ):
        raise AgentShellSandboxError("OS sandbox cannot isolate this run folder")
    # Hide sibling files and directories. Recreate the run folder's original
    # name as a symlink to its isolated mount so absolute workspace paths keep
    # working for shell commands. /dev/shm is only an alternate name for the
    # same run-folder mount, so temporary files remain inside the run folder.
    args.extend(
        (
            "--tmpfs",
            str(parent),
            "--symlink",
            "/dev/shm",
            str(cwd),
        )
    )

    for path in _credential_paths(home):
        if path.is_relative_to(parent):
            continue
        if not path.exists():
            continue
        resolved = path.resolve()
        if cwd == resolved or cwd.is_relative_to(resolved):
            raise AgentShellSandboxError(
                "OS sandbox cannot use a credential store as the run folder"
            )
        if path.is_dir():
            args.extend(("--tmpfs", str(path)))
        else:
            args.extend(("--ro-bind", "/dev/null", str(path)))
    args.extend(("--chdir", str(cwd), "--", *argv))

    sandbox_env = dict(env)
    sandbox_env["HOME"] = "/dev/shm"
    sandbox_env["TMPDIR"] = "/dev/shm"
    return args, sandbox_env


_scratch: Path | None = None


def _scratch_dir() -> Path:
    """One private temp folder per Kollab process: agent shells get it as TMPDIR (here-documents, mktemp)."""
    global _scratch
    if _scratch is None or not _scratch.is_dir():
        _scratch = Path(tempfile.mkdtemp(prefix="kollab-agent-shell-")).resolve()
        atexit.register(shutil.rmtree, _scratch, ignore_errors=True)
    return _scratch


def _seatbelt_profile(cwd: Path, home: Path, scratch: Path, network_access: bool) -> str:
    def sb_path(path: Path) -> str:
        return json.dumps(str(path))

    rules = [
        "(version 1)",
        "(deny default)",
        "(allow process*)",
        "(allow file-read*)",
        # A shell reads kernel information when it starts: without this zsh exits 1 and prints nothing (#1915).
        "(allow sysctl-read)",
        '(allow file-write-data (literal "/dev/null"))',
        f"(allow file-write* (subpath {sb_path(cwd)}))",
        f"(allow file-write* (subpath {sb_path(scratch)}))",
    ]
    # Seatbelt applies the last matching rule, so these come after every allow: a run folder that
    # holds a credential store (the home folder) does not make that store readable or writable.
    for path in _credential_paths(home):
        rules.append(f"(deny file-read* file-write* (subpath {sb_path(path.resolve())}))")
    if network_access:
        rules.append("(allow network*)")
    return "\n".join(rules)


def sandbox_argv(
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    *,
    network_access: bool = False,
) -> tuple[list[str], dict[str, str]]:
    """Wrap argv in the platform sandbox, or fail closed if it is unavailable."""
    system = platform.system()
    if system == "Linux":
        return _linux_sandbox_argv(argv, cwd, env, network_access)
    if system == "Darwin":
        launcher = shutil.which("sandbox-exec")
        if not launcher:
            raise AgentShellSandboxError(
                "OS sandbox unavailable: sandbox-exec is required to run agent shells on macOS"
            )
        cwd = cwd.expanduser().resolve(strict=True)
        home = Path(env.get("HOME") or Path.home()).expanduser().resolve()
        if not cwd.is_dir():
            raise AgentShellSandboxError("OS sandbox requires an existing run folder")
        scratch = _scratch_dir()
        args = [launcher, "-p", _seatbelt_profile(cwd, home, scratch, network_access), *argv]
        sandbox_env = {
            **env,
            "TMPDIR": str(scratch),
            # zsh writes here-documents under TMPPREFIX (default /tmp/zsh), not TMPDIR.
            "TMPPREFIX": str(scratch / "zsh"),
            # ~/.gitconfig is a hidden credential store and git stops at a config file it may
            # not open. The Linux sandbox shows git an empty file there; this does the same.
            "GIT_CONFIG_GLOBAL": "/dev/null",
        }
        return args, sandbox_env
    raise AgentShellSandboxError(
        f"OS sandbox is unavailable on {system or 'this platform'}"
    )
