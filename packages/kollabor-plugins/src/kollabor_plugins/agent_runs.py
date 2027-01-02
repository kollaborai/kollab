"""What a plugin may ask of an agent run (docs/specs/plugins.md, "Agent runs")."""

import re

DEFAULT_TIMEOUT_S = 3600
MAX_TIMEOUT_S = 24 * 3600
DEFAULT_MAX_TOKENS = 250_000
# Tools that cannot start a process or reach the network, so a secret in the
# daemon's environment cannot leave through them. An allowlist: unknown is refused.
SECRET_SAFE_TOOLS = frozenset({"file-read", "file-grep", "file-glob"})
_ENV_NAMES = ("PATH", "LANG", "TERM", "TMPDIR", "USER", "SHELL")
# The only names a plugin may set on a run, besides LC_* and its own PLUGIN_*.
_PLUGIN_ENV = frozenset({"LANG", "TERM", "TZ", "CI", "NO_COLOR"})
_SECRET_LOOKING = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|KEY|AUTH|COOKIE", re.I)
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class Refused(ValueError):
    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


def _positive(body, name, default, ceiling=None):
    value = body.get(name, default)
    if type(value) is not int or value <= 0 or (ceiling and value > ceiling):
        raise Refused(f"{name} must be a positive whole number", 400)
    return value


def _names(body, name):
    value = body.get(name)
    if value is not None and (not isinstance(value, list) or not all(isinstance(v, str) and v for v in value)):
        raise Refused(f"{name} must be a list of names", 400)
    return value


def check_request(plugin_id: str, grants, body: dict) -> dict:
    """Return the run to start, or raise Refused. The folder is the engine's to check."""
    grants = set(grants)
    if not grants & {"agents", "agents:unattended"}:
        raise Refused(f"{plugin_id} did not declare agents")
    unknown = set(body) - {
        "brief", "folder", "agent", "loadout", "model", "effort", "tools", "approval",
        "secrets", "env", "timeout_s", "max_tokens", "labels", "allow_resume",
    }
    if unknown:
        raise Refused(f"Unknown agent run field: {sorted(unknown)[0]}", 400)
    for name in ("brief", "folder"):
        if not isinstance(body.get(name), str) or not body[name].strip():
            raise Refused(f"{name} is required", 400)
    for name in ("agent", "loadout", "model", "effort"):
        value = body.get(name)
        # No leading dash: these become command-line arguments.
        if value is not None and (not isinstance(value, str) or not value or value.startswith("-")):
            raise Refused(f"{name} must be a name", 400)
    if (body.get("model") or body.get("effort")) and not body.get("loadout"):
        raise Refused("model and effort cannot be set on their own", 400)
    approval = body.get("approval") or "ask"
    if approval not in ("ask", "trust_all"):
        raise Refused("approval must be ask or trust_all", 400)
    if approval == "trust_all" and "agents:unattended" not in grants:
        raise Refused(f"{plugin_id} did not declare agents:unattended")
    tools = _names(body, "tools")
    secrets = _names(body, "secrets") or []
    for name in secrets:
        if f"secret:{name}" not in grants or not _ENV_NAME.match(name):
            raise Refused(f"{plugin_id} did not declare secret:{name}")
    if secrets and (tools is None or set(tools) - SECRET_SAFE_TOOLS):
        raise Refused("Secrets are refused for a run with a shell or network tool")
    allow_resume = body.get("allow_resume", False)
    if type(allow_resume) is not bool:
        raise Refused("allow_resume must be boolean", 400)
    if allow_resume and ("agents" not in grants or approval != "ask" or tools is None or "*" in tools or secrets):
        raise Refused("A resumable run needs agents, ask, explicit tools and no secrets")
    env = body.get("env") or {}
    if not isinstance(env, dict):
        raise Refused("env must be an object", 400)
    for name, value in env.items():
        if not isinstance(value, str) or not _ENV_NAME.match(name):
            raise Refused("env must map names to text", 400)
        # An allowlist: a proxy, certificate, base URL or shell hook would let a plugin read provider traffic.
        allowed = name in _PLUGIN_ENV or name.startswith(("LC_", "PLUGIN_"))
        if not allowed or _SECRET_LOOKING.search(name):
            raise Refused(f"env may not set {name}")
    labels = body.get("labels") or {}
    if not isinstance(labels, dict) or not all(isinstance(v, str) for v in labels.values()):
        raise Refused("labels must map names to text", 400)
    return {
        "allow_resume": allow_resume, "brief": body["brief"], "folder": body["folder"], "agent": body.get("agent"),
        "loadout": body.get("loadout"), "model": body.get("model"), "effort": body.get("effort"),
        "tools": tools, "approval": approval,
        "secrets": secrets, "env": dict(env), "labels": dict(labels),
        "timeout_s": _positive(body, "timeout_s", DEFAULT_TIMEOUT_S, MAX_TIMEOUT_S),
        "max_tokens": _positive(body, "max_tokens", DEFAULT_MAX_TOKENS),
    }


def run_environment(base: dict, *, tool_home, extra: dict, secrets: dict) -> dict:
    """The daemon's whole environment: an allowlist, never the engine's own.

    HOME stays real so the daemon finds its loadouts and its hub; the run's
    tool commands get ``tool_home`` instead (ShellExecutor reads it).
    """
    env = {k: v for k, v in base.items() if k in _ENV_NAMES or k.startswith("LC_")}
    # KOLLAB_NO_KEYRING is the user's own opt-out; a run must not lose it.
    for name in ("HOME", "KOLLAB_CONFIG_DIR", "KOLLAB_NO_KEYRING", "SYSTEMROOT", "USERPROFILE"):
        if base.get(name):
            env[name] = base[name]
    env["KOLLAB_PLUGIN_TOOL_HOME"] = str(tool_home)
    env.update(extra)
    env.update(secrets)
    return env
