"""Capability-scoped context supplied to an engine plugin router."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from kollabor_config.file_lock import locked_file

from .packages import _SERVICE
from .settings import _valid_data_id, save, setting_widgets


class _Settings:
    def __init__(self, context):
        self.context = context

    def get(self):
        values = {
            row["config_path"]: row.get("default")
            for row in setting_widgets(self.context.root, self.context.manifest)
            if isinstance(row, dict) and isinstance(row.get("config_path"), str)
        }
        path = self.context.data / "values.json"
        if path.exists():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise ValueError("Invalid plugin settings") from exc
            if not isinstance(saved, dict):
                raise ValueError("Invalid plugin settings")
            values.update({key: value for key, value in saved.items() if key in values and key != "enabled"})
        values.pop("enabled", None)
        return values

    def save(self, values):
        save(self.context.id, values)


class _Secrets:
    def __init__(self, grants, plugin_id=""):
        self.grants = frozenset(grants)
        self.plugin_id = plugin_id

    def get(self, name):
        if not isinstance(name, str) or f"secret:{name}" not in self.grants:
            raise PermissionError("Plugin does not have this secret grant")
        from kollabor_ai.profile_manager import _keyring_get

        from .packages import secret_key

        return _keyring_get(secret_key(self.plugin_id, name))


class _Agents:
    def __init__(self, runner):
        self._runner = runner

    def _require(self):
        if self._runner is None:
            raise RuntimeError("Plugin agent runs need the engine")
        return self._runner

    async def run(self, **request):
        """Start an agent run; returns {run_id, session_id} at once."""
        return await self._require().start(request)

    async def resume(self, *, previous_run_id, answer_text, idempotency_key):
        """Admit one user-requested continuation on an opted-in retained run."""
        return await self._require().resume(previous_run_id=previous_run_id,
                                           answer_text=answer_text, idempotency_key=idempotency_key)

    def close(self, run_id):
        """Release a completed retained session without discarding its result."""
        return self._require().close(run_id)

    def get(self, run_id):
        return self._require().get(run_id)

    def cancel(self, run_id):
        return self._require().cancel(run_id)


class _Events:
    def __init__(self, plugin_id, publish):
        self.plugin_id = plugin_id
        self._publish = publish

    def publish(self, topic, data):
        if self._publish is None:
            raise RuntimeError("Plugin event publisher is unavailable")
        return self._publish(self.plugin_id, topic, data)


class _Services:
    def __init__(self, context):
        self.context = context

    def status(self):
        from .registry import _service_entries

        services = _service_entries(Path.home() / ".kollab", self.context.id, self.context.manifest)
        if self.context._heartbeat is not None:
            for service in services:
                service["heartbeat"] = self.context._heartbeat(self.context.id, service["name"])
        return services


class PluginWorkspaceSessionError(Exception):
    """A safe, structured refusal from the engine workspace-session capability."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True, repr=False)
class WorkspaceSessionScope:
    """Immutable authorization for one plugin and one selected workspace session."""

    plugin_id: str
    session_id: str
    workspace_root: Path

    def assert_binding(self, plugin_id: str, session_id: str) -> None:
        if self.plugin_id != plugin_id or self.session_id != session_id:
            raise PluginWorkspaceSessionError(
                403,
                "workspace_scope_mismatch",
                "Workspace scope does not match this plugin and session.",
            )

    def __repr__(self) -> str:
        return (
            f"WorkspaceSessionScope(plugin_id={self.plugin_id!r}, "
            f"session_id={self.session_id!r}, workspace_root=<redacted>)"
        )


class PluginContext:
    def __init__(
        self,
        plugin_id: str,
        root: Path,
        data: Path,
        manifest: dict,
        *,
        grants=(),
        publish: Callable | None = None,
        notify: Callable | None = None,
        heartbeat: Callable | None = None,
        local_guard: Callable | None = None,
        token: str | None = None,
        agent_runner=None,
        workspace_sessions=None,
    ):
        if not _valid_data_id(plugin_id):
            raise ValueError("Invalid plugin id")
        self.id = plugin_id
        self.root = Path(root)
        self.data = Path(data)
        self.manifest = manifest
        self.token = token
        self.settings = _Settings(self)
        self.secrets = _Secrets(grants, plugin_id)
        self.events = _Events(plugin_id, publish)
        self.services = _Services(self)
        self.agents = _Agents(agent_runner)
        self.workspace_sessions = workspace_sessions
        self._notify = notify
        self._heartbeat = heartbeat
        self._local_guard = local_guard

    def notify(self, text, button=None):
        if self._notify is None:
            raise RuntimeError("Plugin notification publisher is unavailable")
        return self._notify(self.id, text, button)

    def lock(self, name):
        if not isinstance(name, str) or not _SERVICE.fullmatch(name):
            raise ValueError("Invalid plugin lock name")
        directory = self.data / "locks"
        if directory.is_symlink():
            raise ValueError("Plugin lock directory cannot be a symlink")
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if directory.is_symlink():
            raise ValueError("Plugin lock directory cannot be a symlink")
        return locked_file(directory / f"{name}.lock", private=True)

    def local_only(self, endpoint):
        endpoint.__kollab_local_only__ = True
        return self._local_guard(endpoint) if self._local_guard is not None else endpoint
