"""Silent machine-wide view of the existing per-workspace Hub presence files.

``agents()`` is a local-only directory. It never opens a messaging connection,
starts a model turn, or authorizes a peer. PresenceManager remains the sole
heartbeat writer and cleanup owner; dead/stale entries are pruned from this view,
not deleted from another session's state. No second agent registry is created.

``publishable_agents(workspace, workspace_id)`` is the only remote export: it
requires an explicit workspace, filters before export, and strips local paths,
socket routes, PIDs, task text, logs, and profile configuration. Role display
metadata, a short harness label and its approval-waiting state may accompany an
agent, and the bare name and type of the tool it runs now (never its arguments)
may accompany any. A caller still must authorize the peer before transmitting
that roster or accepting messages.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import stat
import time
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterator

from kollabor_config.config_utils import (
    ProjectStateLocationError,
    _windows_project_state_dir,
    encode_project_path,
    get_config_directory,
)
from kollabor_config.hub_paths import hub_project_socket_key

from .device_names import default_device_name

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
_SOCKET_KEY = re.compile(r"[0-9a-f]{12}\Z")
_STATES = frozenset(
    {
        "booting",
        "ready",
        "working",
        "thinking",
        "blocked",
        "dreaming",
        "suspended",
        "idle",
        "waiting",
        "connecting",
        "registered",
    }
)
_MAX_FILE = 65536


class LocalDirectoryError(ValueError):
    """Unsafe or invalid local directory state; contains no private file data."""


def _directory_fd(path: str | Path, *, parent: int | Path | None = None) -> int | Path:
    if parent is None:
        absolute = Path(path).absolute()
        # /tmp and /var are root-owned platform aliases on macOS. Runtime
        # symlinks owned by a user are not valid discovery roots or ancestors.
        for component in (absolute, *absolute.parents):
            info = component.lstat()
            if stat.S_ISLNK(info.st_mode) and (component == absolute or info.st_uid != 0):
                raise LocalDirectoryError("local runtime paths must not contain user symlinks")
    if os.name == "nt":  # no O_DIRECTORY or dir_fd on Windows: keep the full path, private_fs checks the ACL
        from kollabor_config import private_fs

        full = Path(path) if parent is None else Path(parent) / path
        if not private_fs.owned_private(full, mask=0o022):
            raise LocalDirectoryError("local directory must be owned by this user and not writable by others")
        return full
    from kollabor_config import private_fs

    fd = private_fs.open_nofollow(path, os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
        os.close(fd)
        raise LocalDirectoryError("local directory must be owned by this user and not writable by others")
    return fd


def _read_file(parent: int | Path, name: str, *, limit: int = _MAX_FILE, single_link: bool = True) -> bytes:
    from kollabor_config import private_fs

    if os.name == "nt":  # dir_fd is POSIX-only: open the full path, private_fs refuses reparse points
        fd = private_fs.open_nofollow(Path(parent) / name, os.O_RDONLY)
    else:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if os.name == "nt":  # owner and access list, where POSIX checks the uid and mode below
            if (
                not stat.S_ISREG(info.st_mode)
                or not private_fs.owned_private(Path(parent) / name, info)
                or (single_link and info.st_nlink != 1)
            ):
                raise LocalDirectoryError("local state files must be private regular files owned by this user")
        elif (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077
            or (single_link and info.st_nlink != 1)
        ):
            raise LocalDirectoryError("local state files must be private regular files owned by this user")
        raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise LocalDirectoryError("local state file exceeds size limit")
        return raw


def _json_file(parent: int, name: str) -> dict:
    def unique(items):
        data = {}
        for key, value in items:
            if key in data:
                raise LocalDirectoryError("duplicate local state field")
            data[key] = value
        return data

    value = json.loads(_read_file(parent, name), object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise LocalDirectoryError("local state object required")
    return value


def _short_text(value: object) -> str:
    """A presence string a peer may see (a version, a build id), bounded; anything else is empty.

    A peer refuses a directory row with an unprintable one (#1093), so those are empty too.
    """
    if not isinstance(value, str) or not value[:128].isprintable():
        return ""
    return value[:128]


def _running_tool(value) -> tuple[str, str]:
    """A presence record's ``current_tool`` as (bare name, type); ("", "") between tools."""
    if not isinstance(value, dict):
        return "", ""
    name, kind = value.get("name"), value.get("type", "")
    if not isinstance(name, str) or not isinstance(kind, str):
        return "", ""
    name, kind = name[:64], kind[:64]
    if not name or not name.isprintable() or not kind.isprintable():
        return "", ""
    return name, kind


def _agent_type(value) -> str:
    """A presence record's ``agent_name`` (the bundle it runs); "" unless a short printable name."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    return value if 0 < len(value) <= 128 and value.isprintable() else ""


@dataclass(frozen=True)
class LocalAgent:
    machine_id: str
    workspace_id: str
    agent_id: str
    name: str
    is_coordinator: bool
    state: str
    workspace: str
    workspace_label: str
    socket_path: str
    pid: int
    last_heartbeat: float
    harness: str = ""
    acp_waiting: bool = False
    tool_name: str = ""
    tool_type: str = ""
    agent_type: str = ""
    version: str = ""
    build: str = ""
    display_name: str = ""
    division: str = ""

    @property
    def global_id(self) -> str:
        return f"local:{self.machine_id}:{self.workspace_id}:{self.agent_id}"

    def to_dict(self) -> dict:
        """Local-only output. Never send this dictionary over the network."""
        return {**asdict(self), "global_id": self.global_id, "online": True}


class LocalAgentDirectory:
    """Bounded, no-network adapter over Hub's existing presence records.

    Existing Hub heartbeat files provide live state. The only new persistent
    value is ``~/.kollab/machine-id``: a random identifier scoped to this OS user,
    created atomically with mode 0600, without reading credentials or device keys.
    ``truncated`` reports that the bounded scan did not cover the whole roster.
    Directory work is synchronous file I/O; async callers can use ``to_thread``.
    """

    def __init__(
        self,
        config_dir: Path | None = None,
        *,
        socket_dir: Path | None = None,
        max_entries: int = 4096,
        max_projects: int = 1024,
        stale_after: float = 60.0,
    ):
        if not 1 <= max_entries <= 4096 or not 1 <= max_projects <= 1024:
            raise ValueError("directory bounds exceed supported limits")
        if not 1 <= stale_after <= 300:
            raise ValueError("heartbeat expiry must be between 1 and 300 seconds")
        self.config_dir = Path(config_dir or get_config_directory()).absolute()
        # The hub's per-platform socket root: /tmp/kollabor-hub on POSIX, but
        # <home>/.kollab/hub-sockets on Windows (#439) — a "/tmp" default there
        # resolves to C:\tmp\kollabor-hub, no socket is ever relative to it, and
        # _socket_valid rejects every presence record ("local agent is no
        # longer online"). Use the writer's active root resolver.
        from .presence import socket_dir_root

        self.socket_dir = Path(socket_dir or socket_dir_root()).absolute()
        self.max_entries = max_entries
        self.max_projects = max_projects
        self.stale_after = stale_after
        self.truncated = False
        self.config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Shared /tmp path space: refuse a socket dir another user owns
        # (validated only; a read-side view never creates it).
        from .presence import secure_socket_dir

        try:
            secure_socket_dir(self.socket_dir, create=False)
        except RuntimeError as exc:
            raise LocalDirectoryError(str(exc)) from None
        root = _directory_fd(self.config_dir)
        try:
            self.machine_id = self._machine_id(root)
        finally:
            if os.name != "nt":  # nt keeps a path, not a descriptor
                os.close(root)

    @staticmethod
    def _machine_id(root: int) -> str:
        try:
            value = _read_file(root, "machine-id", limit=64, single_link=False).decode("ascii").strip()
        except FileNotFoundError:
            # Link an already fsynced private file so concurrent readers never
            # observe a partially written identifier. Never overwrite an ID.
            name = f".machine-id-{secrets.token_hex(12)}"
            if os.name == "nt":  # dir_fd is POSIX-only; nt hardlinks are fine
                from kollabor_config import private_fs

                fd = private_fs.open_nofollow(root / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            else:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=root)
            try:
                with os.fdopen(fd, "w") as stream:
                    stream.write(secrets.token_hex(16) + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    if os.name == "nt":
                        os.link(str(root / name), str(root / "machine-id"))
                    else:
                        os.link(name, "machine-id", src_dir_fd=root, dst_dir_fd=root, follow_symlinks=False)
                except FileExistsError:
                    pass
            finally:
                if os.name == "nt":
                    os.unlink(str(root / name))
                else:
                    os.unlink(name, dir_fd=root)
            # The temporary hard link is removed before validation/read.
            value = _read_file(root, "machine-id", limit=64, single_link=False).decode("ascii").strip()
        if not _HEX_ID.fullmatch(value):
            raise LocalDirectoryError("invalid local machine identity")
        return value

    def _presence_dirs(
        self, root: int | Path, workspace: Path | None
    ) -> Iterator[tuple[int | Path, str | None, Path | None, str | None]]:
        """Yield open directory descriptors, never following runtime symlinks."""
        if workspace is None and os.name == "nt":
            # A pre-upgrade cross-drive state directory can be outside the
            # projects tree; include this process's workspace in machine views.
            from .project_scope import resolve_project_root

            current_workspace = resolve_project_root()
        else:
            current_workspace = workspace
        selected = (
            _windows_project_state_dir(current_workspace, self.config_dir, create_new=False)
            if current_workspace is not None and os.name == "nt"
            else None
        )
        external = selected is not None and selected.parent.resolve() != (self.config_dir / "projects").resolve()

        # POSIX presence shares the HOME-independent socket root. Validate it
        # with the same no-follow directory-FD traversal used for HOME records.
        if os.name != "nt":
            try:
                socket_root = _directory_fd(self.socket_dir)
            except (OSError, LocalDirectoryError):
                socket_root = None
            if socket_root is not None:
                try:
                    for directory, _ in self._presence_path(socket_root, (), None):
                        yield directory, None, current_workspace, None

                    if current_workspace is not None:
                        project_keys = [hub_project_socket_key(current_workspace)]
                    else:
                        try:
                            with os.scandir(socket_root) as entries:
                                project_keys = sorted(
                                    entry.name
                                    for entry in entries
                                    if _SOCKET_KEY.fullmatch(entry.name)
                                )
                        except OSError:
                            project_keys = []

                    for number, project_key in enumerate(project_keys):
                        if number >= self.max_projects:
                            self.truncated = True
                            break
                        if not _SOCKET_KEY.fullmatch(project_key):
                            continue
                        for directory, _ in self._presence_path(
                            socket_root, (project_key,), None
                        ):
                            yield directory, None, current_workspace, project_key
                finally:
                    if os.name != "nt":  # nt keeps a path, not a descriptor
                        os.close(socket_root)
        try:
            projects = _directory_fd("projects", parent=root)
        except (OSError, LocalDirectoryError):
            projects = None
        if projects is not None:
            try:
                with ExitStack() as stack:
                    if workspace is not None:
                        names = iter(
                            [] if external else [selected.name if selected else encode_project_path(workspace)]
                        )
                    else:
                        entries = stack.enter_context(os.scandir(projects))
                        names = (entry.name for entry in entries)
                    for number, name in enumerate(names):
                        if number >= self.max_projects:
                            self.truncated = True
                            break
                        for directory, project_name in self._presence_path(projects, (name, "hub", "presence"), name):
                            yield directory, project_name, None, None
            finally:
                if os.name != "nt":  # nt keeps a path, not a descriptor
                    os.close(projects)
        if external:
            try:
                external_root = _directory_fd(selected)
                for directory, _ in self._presence_path(external_root, ("hub", "presence"), None):
                    yield directory, None, current_workspace, None
            except (OSError, LocalDirectoryError):
                pass
        # The configured global-Hub mode uses the same payloads; still filter
        # each payload by its exact workspace when publishing remotely.
        for directory, project_name in self._presence_path(root, ("hub", "presence"), None):
            yield directory, project_name, None, None

    @staticmethod
    def _presence_path(parent: int, parts: tuple[str, ...], project_name: str | None):
        opened = []
        try:
            for part in parts:
                parent = _directory_fd(part, parent=parent)
                opened.append(parent)
            if os.name == "nt":  # nt keeps a path, not a descriptor; private_fs holds the ACL check
                from kollabor_config import private_fs

                if not private_fs.owned_private(parent, mask=0o077):
                    return
            elif stat.S_IMODE(os.fstat(parent).st_mode) & 0o077:
                return
            yield parent, project_name
        except (OSError, LocalDirectoryError):
            return
        finally:
            for fd in reversed(opened):
                if os.name != "nt":  # nt keeps a path, not a descriptor
                    os.close(fd)

    def _workspace_state_parts(self, root: int, workspace: Path) -> list[list[str]]:
        """Directory chains that may hold this workspace's RelayState: the v2
        workspace-record layout first, then the v1 per-folder network dir."""
        digest = hashlib.sha256(str(workspace).encode()).hexdigest()
        chains: list[list[str]] = []
        # v2: workspaces/<digest>/networks/<slug>/state.json (any slug)
        try:
            workspaces = _directory_fd("workspaces", parent=root)
            try:
                workspace_fd = _directory_fd(digest, parent=workspaces)
                try:
                    networks = _directory_fd("networks", parent=workspace_fd)
                    try:
                        slugs = os.listdir(networks)
                    finally:
                        if os.name != "nt":  # nt keeps a path, not a descriptor
                            os.close(networks)
                    for slug in sorted(slugs):
                        chains.append(["workspaces", digest, "networks", slug])
                finally:
                    if os.name != "nt":  # nt keeps a path, not a descriptor
                        os.close(workspace_fd)
            finally:
                if os.name != "nt":  # nt keeps a path, not a descriptor
                    os.close(workspaces)
        except (OSError, LocalDirectoryError):
            pass
        chains.append(["network", digest])  # v1 fallback
        return chains

    def _workspace_id(self, root: int, workspace: Path) -> str:
        for parts in self._workspace_state_parts(root, workspace):
            opened = []
            try:
                directory = root
                for part in parts:
                    directory = _directory_fd(part, parent=directory)
                    opened.append(directory)
                value = _json_file(directory, "state.json").get("workspace_id")
                if isinstance(value, str) and _HEX_ID.fullmatch(value):
                    return value
            except (OSError, ValueError, UnicodeError, RecursionError):
                pass
            finally:
                for fd in reversed(opened):
                    if os.name != "nt":  # nt keeps a path, not a descriptor
                        os.close(fd)
        # (the offline fallback follows)
        # Stable offline identifier without creating networking credentials.
        # Once connected, the existing relay workspace identity takes precedence.
        return hashlib.sha256(f"{self.machine_id}:{workspace}".encode()).hexdigest()[:32]

    def _socket_valid(self, value: str) -> bool:
        opened = []
        try:
            path = Path(value)
            if not path.is_absolute() or ".." in path.parts:
                return False
            relative = path.relative_to(self.socket_dir)
            if not 1 <= len(relative.parts) <= 2:
                return False
            if os.name == "nt":  # no dir_fd on Windows: the hub socket is a local_ipc endpoint file
                from kollabor_config import private_fs

                return private_fs.owned_private(self.socket_dir.joinpath(*relative.parts))
            root = _directory_fd(self.socket_dir)
            opened.append(root)
            for part in relative.parts[:-1]:
                root = _directory_fd(part, parent=root)
                opened.append(root)
            info = os.stat(relative.name, dir_fd=root, follow_symlinks=False)
            return stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid() and not stat.S_IMODE(info.st_mode) & 0o077
        except (OSError, ValueError):
            return False
        finally:
            for fd in reversed(opened):
                if os.name != "nt":  # nt keeps a path, not a descriptor
                    os.close(fd)

    def _record(
        self, root: int, data: dict, filename: str, project_name: str | None,
        workspace: Path | None, now: float, project_key: str | None = None,
    ) -> LocalAgent | None:
        agent_id = data.get("agent_id")
        project = data.get("project")
        pid = data.get("pid")
        heartbeat = data.get("last_heartbeat")
        if (
            not isinstance(agent_id, str)
            or not _ID.fullmatch(agent_id)
            or filename != f"{agent_id}.json"
            or not isinstance(project, str)
            or not project
            or len(project) > 4096
            or not Path(project).is_absolute()
            or ".." in Path(project).parts
            or type(pid) is not int
            or not 0 < pid <= 2**31 - 1
            or type(heartbeat) not in (int, float)
            or not 0 <= heartbeat <= 2**53
            or not math.isfinite(heartbeat)
            or not -5 <= now - heartbeat <= self.stale_after
        ):
            return None
        actual_workspace = Path(project).resolve()
        if workspace is not None and actual_workspace != workspace:
            return None
        if project_key is not None:
            try:
                if hub_project_socket_key(actual_workspace) != project_key:
                    return None
            except (OSError, ValueError):
                return None
        if project_name is not None:
            if os.name == "nt":
                try:
                    state = _windows_project_state_dir(actual_workspace, self.config_dir, create_new=False)
                except ProjectStateLocationError:
                    # A machine-wide scan must not publish an unclaimed or
                    # ambiguously owned presence record from another project.
                    return None
                if state.parent.resolve() != (self.config_dir / "projects").resolve() or state.name != project_name:
                    return None
            elif encode_project_path(actual_workspace) != project_name:
                return None
        if os.name == "nt":  # os.kill(pid, 0) sends Ctrl+C there (#268)
            from kollabor_config import proc_ctl

            if not proc_ctl.pid_alive(pid):
                return None
        else:
            try:
                os.kill(pid, 0)
            except OSError:
                return None
        socket_path = data.get("socket_path")
        if not isinstance(socket_path, str) or not self._socket_valid(socket_path):
            return None
        name = data.get("identity") or data.get("agent_name") or agent_id
        state = data.get("state")
        if (
            not isinstance(name, str)
            or not 1 <= len(name) <= 128
            or not name.isprintable()
            or state not in _STATES
            or type(data.get("is_coordinator")) is not bool
        ):
            return None
        tool_name, tool_type = _running_tool(data.get("current_tool"))
        return LocalAgent(
            self.machine_id,
            self._workspace_id(root, actual_workspace),
            agent_id,
            name,
            data["is_coordinator"],
            state,
            str(actual_workspace),
            actual_workspace.name,
            socket_path,
            pid,
            heartbeat,
            harness=(str((data.get("tags") or {}).get("harness") or "")[:128]
                     if isinstance(data.get("tags"), dict) else ""),
            acp_waiting=bool((data.get("tags") or {}).get("acp_waiting"))
                        if isinstance(data.get("tags"), dict) else False,
            tool_name=tool_name,
            tool_type=tool_type,
            agent_type=_agent_type(data.get("agent_name")),
            version=_short_text(data.get("version")),
            build=_short_text(data.get("build")),
            display_name=_short_text(data.get("display_name")),
            division=_short_text(data.get("division")),
        )

    def agents(self, workspace: Path | None = None) -> list[LocalAgent]:
        """Read live records across workspaces, without messaging any agent."""
        selected = Path(workspace).resolve() if workspace is not None else None
        self.truncated = False
        root = _directory_fd(self.config_dir)
        result: dict[str, LocalAgent] = {}
        scanned = 0
        now = time.time()
        try:
            for directory, project_name, source_workspace, project_key in self._presence_dirs(root, selected):
                with os.scandir(directory) as entries:
                    for entry in entries:
                        scanned += 1
                        if scanned > self.max_entries:
                            self.truncated = True
                            return list(result.values())
                        if not entry.name.endswith(".json"):
                            continue
                        try:
                            row = self._record(
                                root, _json_file(directory, entry.name), entry.name, project_name,
                                selected or source_workspace, now, project_key,
                            )
                        except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
                            continue
                        if row is not None:
                            result[row.global_id] = row
            return list(result.values())
        finally:
            if os.name != "nt":  # nt keeps a path, not a descriptor
                os.close(root)

    def publishable_agents(
        self, workspace: Path, workspace_id: str, device_name: str | None = None
    ) -> list[dict]:
        """Explicitly scoped remote-safe roster; caller must enforce peer grants.

        ``workspace_id`` must be the active relay client's authenticated workspace
        ID. Requiring it prevents use of an offline fallback in remote routing.
        The session's agent_id is opaque, not a display name or local socket path.
        ``device_name`` is this device's human name (agent-network-simple-flow.md
        §4); when omitted it falls back to the derived default for ``workspace``.
        """
        if not isinstance(workspace_id, str) or not _HEX_ID.fullmatch(workspace_id):
            raise LocalDirectoryError("an active relay workspace identity is required")
        if workspace is None:
            raise LocalDirectoryError("an explicit workspace is required for remote publication")
        device = device_name or default_device_name(workspace)
        return [
            {
                "machine_id": item.machine_id,
                "workspace_id": workspace_id,
                "agent_id": item.agent_id,
                "name": item.name,
                "is_coordinator": item.is_coordinator,
                "state": item.state,
                **({"harness": item.harness, "acp_waiting": item.acp_waiting} if item.harness else {}),
                # The bundle it runs: a peer's sidebar draws its type glyph (#662).
                **({"agent_type": item.agent_type} if item.agent_type else {}),
                # Role labels keep the glyph useful when the remote bundle is not installed here.
                **({"display_name": item.display_name} if item.display_name else {}),
                **({"division": item.division} if item.division else {}),
                # The gem on other computers acts it out (presence's current_tool).
                **(
                    {"current_tool": {"name": item.tool_name, "type": item.tool_type}}
                    if item.tool_name
                    else {}
                ),
                **({"version": item.version, "build": item.build} if item.version else {}),
                "device": device,
            }
            for item in self.agents(workspace)
        ]
