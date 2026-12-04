"""OS process sandbox for agent terminal commands."""

from __future__ import annotations

import atexit
import json
import os
import platform
import shlex
import shutil
import stat
import subprocess
import tempfile
from functools import lru_cache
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
    ".config/git",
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


def _with_global_git_identity(env: Mapping[str, str]) -> dict[str, str]:
    """Pass only global Git author identity into the sandbox when not caller-set."""
    sandbox_env = dict(env)
    fields = (
        ("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")),
        ("user.email", ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL")),
    )
    for config_key, env_names in fields:
        if all(name in sandbox_env for name in env_names):
            continue
        try:
            result = subprocess.run(
                ["git", "config", "--global", "--get", config_key],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError, UnicodeError):
            continue
        if result.returncode != 0:
            continue
        value = result.stdout.strip()
        if value:
            for name in env_names:
                if name not in sandbox_env:
                    sandbox_env[name] = value
    return sandbox_env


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
        if not path.exists() and not path.is_symlink():
            if not path.is_relative_to(cwd):
                continue
            resolved = path.resolve()
            if not resolved.is_relative_to(cwd):
                raise AgentShellSandboxError(
                    "OS sandbox cannot mask a credential path outside the run folder"
                )
            target = Path("/dev/shm") / resolved.relative_to(cwd)
            args.extend(("--tmpfs", str(target)))
            continue
        resolved = path.resolve()
        if cwd == resolved or cwd.is_relative_to(resolved):
            raise AgentShellSandboxError(
                "OS sandbox cannot use a credential store as the run folder"
            )
        if path.is_relative_to(cwd) and not resolved.is_relative_to(cwd):
            raise AgentShellSandboxError(
                "OS sandbox cannot mask a credential path outside the run folder"
            )
        if resolved.is_relative_to(cwd):
            # Inside the run folder (a home run folder): it is part of the writable
            # mount, so mask it there. The run folder's own name links to this mount.
            target = Path("/dev/shm") / resolved.relative_to(cwd)
        elif path.is_relative_to(parent):
            continue  # hidden with the run folder's siblings
        else:
            target = path
        if path.is_dir() or not resolved.exists():
            args.extend(("--tmpfs", str(target)))
        else:
            args.extend(("--ro-bind", "/dev/null", str(target)))
    args.extend(("--chdir", str(cwd), "--", *argv))

    sandbox_env = dict(env)
    sandbox_env["HOME"] = "/dev/shm"
    sandbox_env["TMPDIR"] = "/dev/shm"
    return args, sandbox_env


_own_scratch: set[Path] = set()


def _scratch_root() -> Path:
    """The folder that holds every agent shell's temp folder. Every profile hides all of it."""
    root = Path(tempfile.gettempdir()).resolve() / f"kollab-agent-shells-{os.getuid()}"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise AgentShellSandboxError("OS sandbox temp folder is not owned by this user")
    root.chmod(0o700)
    return root


def _owner_alive(name: str) -> bool:
    try:
        pid = int(name.split("-", 1)[0])
    except ValueError:
        return True  # not ours to judge
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


@lru_cache(maxsize=1)
def _user_temp_dir() -> Path | None:
    try:
        out = subprocess.run(
            ["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, timeout=5, check=False
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(out) if out else None


def _seed_tool_cache(scratch: Path) -> None:
    """Copy the user's xcrun path cache into a new temp folder.

    Apple's /usr/bin tool shims (git, make, clang) keep that cache in TMPDIR; in an empty folder
    each call runs xcodebuild, which is slow and prints warnings. A copy, never a link: the sandbox
    may rewrite its own cache but must not change the one unsandboxed tools trust.
    """
    user_temp = _user_temp_dir()
    if user_temp is None:
        return
    try:
        shutil.copyfile(user_temp / "xcrun_db", scratch / "xcrun_db")
    except OSError:
        pass  # no cache yet: the first shim call builds one in this folder


def _new_scratch() -> Path:
    """A temp folder for one shell (here-documents, mktemp): no other sandbox can read or write it.

    Removed when the command ends (release_scratch), when Kollab exits, or, after a crash, by the
    next Kollab process that starts a shell.
    """
    root = _scratch_root()
    for child in root.iterdir():
        if not _owner_alive(child.name):
            shutil.rmtree(child, ignore_errors=True)
    scratch = Path(tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=root)).resolve()
    _own_scratch.add(scratch)
    _seed_tool_cache(scratch)
    return scratch


def release_scratch(env: Mapping[str, str]) -> None:
    """Remove the temp folder sandbox_argv made for this environment; anything else is left alone."""
    scratch = Path(env.get("TMPDIR") or "/nonexistent").resolve()
    if scratch in _own_scratch:
        _own_scratch.discard(scratch)
        shutil.rmtree(scratch, ignore_errors=True)


@atexit.register
def _remove_own_scratch() -> None:
    for scratch in list(_own_scratch):
        shutil.rmtree(scratch, ignore_errors=True)


# Kernel values a shell and ordinary tools read at startup: hardware and OS facts. zsh exits 1 and
# prints nothing without hw.pagesize_compat (#1915). Nothing here describes another process.
_SYSCTL_NAMES = (
    "hw.activecpu", "hw.busfrequency_compat", "hw.byteorder", "hw.cacheconfig", "hw.cachelinesize_compat",
    "hw.cpufamily", "hw.cpufrequency_compat", "hw.cpusubtype", "hw.cputype", "hw.l1dcachesize_compat",
    "hw.l1icachesize_compat", "hw.l2cachesize_compat", "hw.l3cachesize_compat", "hw.logicalcpu",
    "hw.logicalcpu_max", "hw.machine", "hw.memsize", "hw.model", "hw.ncpu", "hw.nperflevels", "hw.packages",
    "hw.pagesize", "hw.pagesize_compat", "hw.physicalcpu", "hw.physicalcpu_max", "hw.tbfrequency_compat",
    "hw.vectorunit", "kern.argmax", "kern.boottime", "kern.clockrate", "kern.hostname",
    "kern.iossupportversion", "kern.maxfilesperproc", "kern.maxproc", "kern.ngroups", "kern.osproductversion",
    "kern.osrelease", "kern.ostype", "kern.osvariant_status", "kern.osversion", "kern.secure_kernel",
    "kern.usrstack64", "kern.version", "machdep.cpu.brand_string", "security.mac.lockdown_mode_state",
    "sysctl.proc_cputype", "vm.loadavg",
)  # fmt: skip
_SYSCTL_PREFIXES = ("hw.optional.", "hw.perflevel")


def _seatbelt_profile(cwd: Path, home: Path, scratch: Path, network_access: bool) -> str:
    def sb_path(path: Path) -> str:
        # Seatbelt does not read \u escapes: an accented folder name must stay as it is on disk.
        return json.dumps(str(path), ensure_ascii=False)

    sysctl = " ".join(
        [*(f'(sysctl-name "{name}")' for name in _SYSCTL_NAMES)]
        + [f'(sysctl-name-prefix "{prefix}")' for prefix in _SYSCTL_PREFIXES]
    )
    rules = [
        "(version 1)",
        "(deny default)",
        # Start and stop its own processes, nothing more: a blanket process rule lets a command read
        # the arguments of every other process of the same user.
        "(allow process-fork)",
        "(allow process-exec*)",
        "(deny process-info*)",
        "(allow process-info* (target same-sandbox))",
        "(allow signal (target same-sandbox))",
        "(allow file-read*)",
        f"(allow sysctl-read {sysctl})",
        '(allow file-write-data (literal "/dev/null"))',
        f"(allow file-write* (subpath {sb_path(cwd)}))",
        # Every shell's temp folder sits under one root that every profile hides; then this shell's
        # own folder is opened again. Seatbelt applies the last matching rule.
        f"(deny file-read* file-write* (subpath {sb_path(scratch.parent)}))",
        f"(allow file-read* file-write* (subpath {sb_path(scratch)}))",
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
    if system in {"Linux", "Darwin"}:
        env = _with_global_git_identity(env)
    if system == "Linux":
        sandbox_argv, sandbox_env = _linux_sandbox_argv(argv, cwd, env, network_access)
        run_folder = cwd.expanduser().resolve(strict=True)
        home = Path(env.get("HOME") or Path.home()).expanduser().resolve()
        cleanup_paths: set[Path] = set()
        for path in _credential_paths(home):
            resolved = path.resolve()
            if resolved.is_relative_to(run_folder) and not resolved.exists():
                candidate = resolved
                while candidate != run_folder and not candidate.exists():
                    cleanup_paths.add(candidate)
                    candidate = candidate.parent
        if cleanup_paths:
            cleanup_commands = "\n".join(
                f"    rmdir -- {shlex.quote(str(path))} 2>/dev/null || :"
                for path in sorted(cleanup_paths, key=lambda item: len(item.parts), reverse=True)
            )
            cleanup_script = (
                "cleanup() {\n"
                f"{cleanup_commands}\n"
                "}\n"
                "trap cleanup EXIT\n"
                "trap 'exit 129' HUP\n"
                "trap 'exit 130' INT\n"
                "trap 'exit 143' TERM\n"
                "\"$@\"\n"
                "status=$?\n"
                "exit \"$status\""
            )
            sandbox_argv = ["/bin/sh", "-c", cleanup_script, "kollab-sandbox-cleanup", *sandbox_argv]
        return sandbox_argv, sandbox_env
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
        # The run folder is the writable root. Refuse the disk root, a top-level folder and any
        # folder that holds the home folder; the Linux sandbox refuses the first two as well.
        root = Path(cwd.anchor)
        if cwd == root or cwd.parent == root or (home != cwd and home.is_relative_to(cwd)):
            raise AgentShellSandboxError("OS sandbox cannot isolate this run folder")
        for store in _credential_paths(home):
            resolved = store.resolve()
            if cwd == resolved or cwd.is_relative_to(resolved):
                raise AgentShellSandboxError(
                    "OS sandbox cannot use a credential store as the run folder"
                )
        scratch = _new_scratch()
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
        # git also looks for ignore and attributes files in the hidden ~/.config/git and warns on
        # every command when it may not. Added after any settings the caller already passed.
        count = int(env.get("GIT_CONFIG_COUNT") or 0) if str(env.get("GIT_CONFIG_COUNT") or "0").isdigit() else 0
        for offset, key in enumerate(("core.excludesFile", "core.attributesFile")):
            sandbox_env[f"GIT_CONFIG_KEY_{count + offset}"] = key
            sandbox_env[f"GIT_CONFIG_VALUE_{count + offset}"] = "/dev/null"
        sandbox_env["GIT_CONFIG_COUNT"] = str(count + 2)
        return args, sandbox_env
    raise AgentShellSandboxError(
        f"OS sandbox is unavailable on {system or 'this platform'}"
    )
