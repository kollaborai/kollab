"""Profile management routes."""

import asyncio
import hashlib
import hmac
import logging
import math
import os
import secrets
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any, Dict, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Query  # type: ignore
from pydantic import AfterValidator, BaseModel, Field

from kollabor_ai import APICommunicationService, LLMProfile, ProfileManager
from kollabor_ai.profile_manager import (
    EFFORT_LEVELS,
    effort_unsupported_reason,
    model_effort_refusal,
    redact_profile_endpoint,
    resolve_effort_provider,
)
from kollabor_ai.providers import (
    AuthenticationError,
    ProviderError,
    ProviderType,
    RateLimitError,
)

from ..workspace_folder import folder_or_400

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/profiles", tags=["profiles"])
_CHOICES_FINGERPRINT_KEYS: dict[Path, bytes] = {}
_ACP_TEST_STARTUP_TIMEOUT_SECONDS = 10.0
_ACP_TEST_PROMPT_TIMEOUT_SECONDS = 30.0


async def _close_acp_test_runner(runner: Any) -> None:
    """Finish bounded adapter cleanup even if the request is cancelled."""
    close_task = asyncio.create_task(runner.close())
    try:
        await asyncio.shield(close_task)
    except asyncio.CancelledError:
        await asyncio.shield(close_task)
        raise


def _acp_test_error(exc: BaseException) -> tuple[str, str]:
    """Map adapter failures to safe UI text without exposing launch inputs."""
    from kollabor.llm.acp_bridge import ACPError

    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "timeout", "The ACP adapter timed out during its connection test."
    if isinstance(exc, ValueError):
        return "adapter_not_configured", "Configure a non-empty ACP adapter command and retry."
    if isinstance(exc, ACPError):
        if exc.error_class == "authentication":
            return "authentication_required", (
                "ACP authentication is required. Log in to the configured harness and retry."
            )
        detail = str(exc).lower()
        if detail.startswith("acp adapter executable not found"):
            return "adapter_not_found", (
                "The configured ACP adapter executable could not be found. Check its installation and command."
            )
        if detail.startswith("adapter did not negotiate acp protocol"):
            return "unsupported_protocol", (
                "The configured adapter does not support ACP protocol version 1."
            )
    return "connection_failed", "The ACP adapter failed to start or complete its connection test."


def _acp_install_command(command: list[str]) -> Optional[str]:
    """Return an install command only for bundled adapters with known installs."""
    from kollabor.llm.acp_bridge import ACPProfile

    executable = command[0] if command else ""
    for adapter in ACPProfile.BUILTIN_PROFILES.values():
        configured = adapter.get("command", ())
        install = adapter.get("install")
        if configured and configured[0] == executable and install:
            return str(install)
    return None


def _choices_fingerprint_key() -> bytes:
    """Load or create the private, stable key used to redact ACP launch inputs."""
    from kollabor_config.private_fs import ensure_private_dir
    from kollabor_engine.auth import _token_file

    path = _token_file().with_name("model-choices-fingerprint.key")
    cached = _CHOICES_FINGERPRINT_KEYS.get(path)
    if cached is not None:
        return cached

    ensure_private_dir(path.parent)

    def read_key() -> bytes:
        if path.is_symlink():
            raise RuntimeError("The model choices fingerprint key cannot be a symlink")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as stream:
            return stream.read()

    try:
        key = read_key()
    except FileNotFoundError:
        key = secrets.token_bytes(32)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(key)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:  # another engine worker published the complete key first
                key = read_key()
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    if len(key) != 32:
        raise RuntimeError("The model choices fingerprint key is invalid")
    _CHOICES_FINGERPRINT_KEYS[path] = key
    return key


def _normalize_effort(value: Optional[str]) -> Optional[str]:
    """Strip/lower effort; reject unknown non-empty values with a 422.

    Empty string means "model default" (the request omits effort entirely).
    Unknown values are rejected here because LLMProfile.get_effort() would
    silently drop them at request time anyway -- failing at write time makes
    the typo visible in the UI instead of a profile that never applies.
    """
    if value is None:
        return None
    value = value.strip().lower()
    if value and value not in EFFORT_LEVELS:
        raise ValueError(
            f"effort must be one of: {', '.join(EFFORT_LEVELS)} (or empty for model default)"
        )
    return value


# Validated in the request models so a bad value never reaches persistence.
EffortField = Annotated[Optional[str], AfterValidator(_normalize_effort)]


# Request/Response Models
class CreateProfileRequest(BaseModel):
    name: str = Field(min_length=1, description="Profile name")
    profile_name: Optional[str] = Field(
        default=None, description="Saved profile used for credentials during a check"
    )
    provider: Optional[str] = Field(
        default=None, min_length=1, description="Provider type (one of GET /profiles providers)"
    )
    model: Optional[str] = Field(default=None, description="Model name")
    copy_from: Optional[str] = Field(
        default=None,
        min_length=1,
        description="Copy an eligible stored profile; hidden fields are copied server-side.",
    )
    api_key: str = Field(default="", description="API key (optional, can use env vars)")
    command: Optional[list[str]] = Field(
        default=None, description="ACP executable and arguments"
    )
    env: Dict[str, str] = Field(
        default_factory=dict, description="ACP environment variable values"
    )
    base_url: str = Field(default="", description="Custom endpoint URL")
    temperature: float = Field(
        default=0.7, ge=0.0, le=2.0, description="Sampling temperature"
    )
    max_tokens: Optional[int] = Field(
        default=None, ge=1, description="Max tokens to generate"
    )
    description: str = Field(default="", description="Human-readable description")
    timeout: int = Field(
        default=0, ge=0, description="Request timeout in milliseconds (0 = no timeout)"
    )
    top_p: Optional[float] = Field(
        default=None, ge=0.0, le=1.0, description="Nucleus sampling"
    )
    effort: EffortField = Field(
        default=None,
        description=(
            "Reasoning effort: low, medium, high, xhigh, max, ultra — or "
            "empty/None for the model default. Sent as Anthropic "
            "output_config.effort / OpenAI reasoning_effort."
        ),
    )
    streaming: bool = Field(default=True, description="Enable streaming responses")
    supports_tools: bool = Field(
        default=True, description="Enable tool/function calling"
    )
    extra_headers: Dict[str, str] = Field(
        default_factory=dict, description="Additional HTTP headers"
    )


class UpdateProfileRequest(BaseModel):
    new_name: Optional[str] = Field(
        default=None, min_length=1, description="New profile name for rename"
    )
    provider: Optional[str] = Field(default=None, min_length=1)
    model: Optional[str] = None
    api_key: Optional[str] = None
    command: Optional[list[str]] = None
    env: Optional[Dict[str, str]] = None
    env_remove: Optional[list[str]] = None
    base_url: Optional[str] = None
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, ge=1)
    description: Optional[str] = None
    timeout: Optional[int] = Field(default=None, ge=0)
    top_p: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    effort: EffortField = None
    streaming: Optional[bool] = None
    supports_tools: Optional[bool] = None
    extra_headers: Optional[Dict[str, str]] = None


def _get_profile_manager() -> ProfileManager:
    """Get a ProfileManager instance.

    ProfileManager reads from ~/.kollab/config.json by default.
    """
    return ProfileManager()


def _folder_profile_manager(raw_workspace: str) -> ProfileManager:
    """The profiles of ``raw_workspace``: its own ``.kollab`` local layer
    overrides the shared ones, so a folder-private profile is listed and can
    run. An empty workspace is the engine's own folder (the shared manager).

    Takes the raw query value: ``folder_or_400`` resolves empty to this
    engine's cwd, and only an actually named folder gets its own manager.
    """
    if not raw_workspace.strip():
        return _get_profile_manager()
    return ProfileManager(local_folder=Path(folder_or_400(raw_workspace.strip())))


def _safe_acp_adapter(command: Any) -> Optional[str]:
    """Return a known adapter or safe executable label, never raw arguments."""
    if not isinstance(command, (list, tuple)) or not command:
        return None

    known_packages = {
        "@agentclientprotocol/claude-agent-acp": "claude-agent-acp",
        "@agentclientprotocol/codex-acp": "codex-acp",
    }
    for part in command:
        if not isinstance(part, str):
            continue
        for package, label in known_packages.items():
            if part == package or part.startswith(f"{package}@"):
                return label

    executable = command[0]
    if not isinstance(executable, str) or not executable:
        return None
    basename = executable.replace(chr(92), "/").rsplit("/", 1)[-1]
    safe_characters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._+-"
    sensitive_words = ("token", "secret", "password", "credential", "apikey")
    if (
        not basename
        or not all(character in safe_characters for character in basename)
        or any(word in basename.lower() for word in sensitive_words)
    ):
        return "ACP adapter configured"
    return basename


_REDACTED_ACP_ARGUMENT = "••••••••"
_ACP_SECRET_FLAGS = frozenset(
    {"token", "api-key", "api-token", "password", "secret", "key"}
)
_ACP_PRIVATE_PATH_FLAGS = frozenset(
    {
        "config",
        "config-dir",
        "config-file",
        "cwd",
        "directory",
        "home",
        "path",
        "prefix",
        "workdir",
        "workspace",
    }
)
_ACP_MASKED_FLAGS = _ACP_SECRET_FLAGS | _ACP_PRIVATE_PATH_FLAGS
_ACP_SAFE_VALUE_FLAGS = frozenset(
    {
        "approval-policy",
        "effort",
        "log-level",
        "max-budget-usd",
        "max-turns",
        "mode",
        "output-format",
        "permission-mode",
        "temperature",
    }
)
_ACP_SAFE_ENUM_VALUES = {
    "approval-policy": frozenset({"always", "auto", "never", "on-request"}),
    "effort": frozenset({"low", "medium", "high", "xhigh"}),
    "log-level": frozenset({"debug", "info", "warning", "error", "critical"}),
    "mode": frozenset({"ask", "plan", "code", "agent", "auto"}),
    "output-format": frozenset({"text", "json", "stream-json"}),
    "permission-mode": frozenset(
        {"default", "acceptedits", "bypasspermissions", "plan", "dontask"}
    ),
}
_ACP_BOOLEAN_FLAGS = frozenset(
    {"debug", "help", "no-color", "quiet", "verbose", "version"}
)
_ACP_SECRET_FLAG_TERMS = (
    "token",
    "key",
    "password",
    "secret",
    "auth",
    "credential",
    "bearer",
    "passwd",
    "passphrase",
    "pwd",
)
def _is_known_safe_acp_option_value(flag: str, value: str) -> bool:
    """Expose only constrained enum or numeric values for known ACP options."""
    normalized = value.strip().lower()
    enum_values = _ACP_SAFE_ENUM_VALUES.get(flag)
    if enum_values is not None:
        return normalized in enum_values
    if flag not in {"max-budget-usd", "max-turns", "temperature"}:
        return False
    if flag == "max-turns":
        return normalized.isdecimal()
    try:
        number = float(normalized)
    except ValueError:
        return False
    if not math.isfinite(number):
        return False
    if flag == "temperature":
        return 0 <= number <= 2
    return number >= 0


def _is_masked_acp_flag(flag: str) -> bool:
    return flag in _ACP_MASKED_FLAGS or any(
        term in flag for term in _ACP_SECRET_FLAG_TERMS
    )


def _redacted_acp_command(command: Any) -> list[str]:
    """Keep known-safe launch options visible and redact unknown argument values."""
    if not isinstance(command, (list, tuple)):
        return []

    arguments = [str(argument) for argument in command]
    if not arguments:
        return []

    redacted = [arguments[0]]
    index = 1
    while index < len(arguments):
        argument = arguments[index]
        if not argument.startswith("-"):
            redacted.append(_REDACTED_ACP_ARGUMENT)
            index += 1
            continue

        flag, separator, _value = argument.partition("=")
        normalized_flag = (
            flag.removeprefix("--").removeprefix("-").lower().replace("_", "-")
        )
        masked_flag = (
            _is_masked_acp_flag(normalized_flag)
            or normalized_flag not in _ACP_SAFE_VALUE_FLAGS
        )
        if separator:
            redacted.append(
                f"{flag}={_REDACTED_ACP_ARGUMENT}"
                if masked_flag or not _is_known_safe_acp_option_value(normalized_flag, _value)
                else argument
            )
            index += 1
            continue

        if any(character.isspace() or character == ":" for character in argument):
            redacted.append(_REDACTED_ACP_ARGUMENT)
            index += 1
            continue

        redacted.append(argument)
        index += 1
        if normalized_flag in _ACP_BOOLEAN_FLAGS:
            continue
        if index < len(arguments) and (
            not arguments[index].startswith("-")
            or masked_flag
            or not _is_known_safe_acp_option_value(normalized_flag, arguments[index])
        ):
            value = arguments[index]
            redacted.append(
                _REDACTED_ACP_ARGUMENT
                if masked_flag
                or not _is_known_safe_acp_option_value(normalized_flag, value)
                else value
            )
            index += 1

    return redacted


def _restore_masked_acp_arguments(command: list[str], existing: Any) -> list[str]:
    """Keep existing hidden values when an editor submits their mask marker."""
    if not isinstance(existing, (list, tuple)):
        return command
    previous = list(existing)
    previous_redacted = _redacted_acp_command(previous)
    previous_flagged: set[int] = set()
    values_by_flag: Dict[str, list[str]] = {}
    for index, argument in enumerate(previous):
        flag, separator, value = argument.partition("=")
        normalized_flag = (
            flag.removeprefix("--").removeprefix("-").lower().replace("_", "-")
        )
        if not argument.startswith("-"):
            continue
        if separator:
            _redacted_flag, _redacted_separator, redacted_value = (
                previous_redacted[index].partition("=")
            )
            if redacted_value == _REDACTED_ACP_ARGUMENT:
                previous_flagged.add(index)
                values_by_flag.setdefault(normalized_flag, []).append(value)
        elif (
            index + 1 < len(previous)
            and previous_redacted[index + 1] == _REDACTED_ACP_ARGUMENT
        ):
            previous_flagged.add(index + 1)
            values_by_flag.setdefault(normalized_flag, []).append(previous[index + 1])

    restored = list(command)
    current_flagged: set[int] = set()
    for index, argument in enumerate(restored):
        flag, separator, value = argument.partition("=")
        normalized_flag = (
            flag.removeprefix("--").removeprefix("-").lower().replace("_", "-")
        )
        if not argument.startswith("-"):
            continue
        hidden_values = values_by_flag.get(normalized_flag, [])
        if separator and value == _REDACTED_ACP_ARGUMENT:
            current_flagged.add(index)
            if hidden_values:
                restored[index] = f"{flag}={hidden_values.pop(0)}"
        elif (
            not separator
            and index + 1 < len(restored)
            and restored[index + 1] == _REDACTED_ACP_ARGUMENT
        ):
            current_flagged.add(index + 1)
            if hidden_values:
                restored[index + 1] = hidden_values.pop(0)

    unflagged_values = [
        argument
        for index, argument in enumerate(previous)
        if previous_redacted[index] == _REDACTED_ACP_ARGUMENT
        and index not in previous_flagged
    ]
    for index, argument in enumerate(restored):
        if (
            argument == _REDACTED_ACP_ARGUMENT
            and index not in current_flagged
            and unflagged_values
        ):
            restored[index] = unflagged_values.pop(0)
    return restored


def _redacted_profile_dict(profile: LLMProfile) -> Dict[str, Any]:
    """Return profile metadata safe for list/get/create/update API responses."""
    result = profile.to_dict()
    if str(getattr(profile, "provider", "")).lower() == "acp":
        from kollabor.llm import acp_discovery

        launch = acp_discovery.launch_fingerprint(profile).encode()
        result["choices_fingerprint"] = hmac.new(
            _choices_fingerprint_key(), launch, hashlib.sha256
        ).hexdigest()
    # The key is dropped below, so the browser cannot resolve an auto profile itself.
    result["effort_provider"] = profile.get_effort_provider()
    for key in (
        "api_key",
        "api_token",
        "access_token",
        "refresh_token",
        "oauth_token",
        "client_secret",
        "secret",
        "password",
        "token",
        "authorization",
        "cookie",
        "api_key_from_env",
    ):
        result.pop(key, None)

    env = result.pop("env", None)
    if isinstance(env, dict):
        result["env_keys"] = sorted(str(key) for key in env)

    extra_headers = result.pop("extra_headers", None)
    if isinstance(extra_headers, dict):
        result["extra_header_names"] = sorted(
            str(key) for key in extra_headers
        )

    command = result.pop("command", None)
    if str(result.get("provider", "")).lower() == "acp":
        result["acp_command"] = _redacted_acp_command(command)
        result["acp_adapter"] = _safe_acp_adapter(command)

    base_url, has_hidden_data = redact_profile_endpoint(result.get("base_url"))
    if "base_url" in result:
        result["base_url"] = base_url
    result["base_url_has_hidden_data"] = has_hidden_data

    # Runtime paths, pass-through variable names, and install text are not
    # needed by the browser; copies preserve them server-side via copy_from.
    for key in ("cwd", "workspace", "pass_env", "install_guidance"):
        result.pop(key, None)
    return result


def _validate_acp_request_fields(body: Any, provider: str, *, creating: bool) -> None:
    """Validate command/env fields against the selected profile provider."""
    fields_set = body.model_fields_set
    for field_name in ("command", "env", "env_remove"):
        if field_name in fields_set and provider.lower() != "acp":
            raise HTTPException(
                status_code=400,
                detail=f"{field_name} is only accepted for ACP providers",
            )

    command = body.command
    if command is not None and (
        not command
        or any(not isinstance(argument, str) or not argument.strip() for argument in command)
    ):
        raise HTTPException(
            status_code=400,
            detail="command must be a non-empty list of non-empty strings",
        )
    if creating and provider.lower() == "acp" and not command:
        raise HTTPException(
            status_code=422,
            detail="command is required for ACP providers",
        )
    if "env" in fields_set and body.env is None:
        raise HTTPException(status_code=400, detail="env must be a name-to-value object")
    env_remove = getattr(body, "env_remove", None)
    if env_remove is not None and any(not isinstance(name, str) or not name.strip() for name in env_remove):
        raise HTTPException(status_code=400, detail="env_remove must contain non-empty variable names")


class _DictConfig:
    """Small config adapter for profile connectivity checks."""

    def __init__(self, data: Dict[str, Any]):
        self._data = data

    def get(self, key: str, default=None):
        return self._data.get(key, default)


class _LayeredConfig:
    """A read-only dotted view (``get("kollabor.llm.loadouts")``) over a folder's user config layers."""

    def __init__(self, data: Dict[str, Any]):
        self._data = data

    def get(self, key: str, default=None):
        from kollabor_events.dict_utils import safe_get

        return safe_get(self._data, key, default)


def _loadout_config(workspace: str = ""):
    """The saved config as the terminal reads it when started in ``workspace``: loadouts and jobs
    live there. The global config, then that folder's project and local config; an empty
    ``workspace`` is the engine's own folder.

    Read from the files, not through a ConfigService: a service polls its file every second until it is
    shut down, and the open web UI lists profiles every few seconds.
    """
    from pathlib import Path

    from kollabor_config.loader import load_layered_user_config

    # Always a concrete folder: with none, the reader behaves as the terminal starting up and, on Windows,
    # claims the folder's project state directory. Listing profiles must never create one.
    folder = Path(workspace).expanduser().resolve() if workspace else Path.cwd()
    return _LayeredConfig(load_layered_user_config(folder))


def _migrate_legacy_profile_keys(workspace: str) -> None:
    from kollabor_ai.jobs import migrate_legacy_keys
    from kollabor_config.config_utils import get_global_config_path

    migrate_legacy_keys(
        _loadout_config(workspace),
        get_global_config_path(),
        project_folder=workspace,
    )


def _default_loadout(pm: ProfileManager, workspace: str = "") -> Optional[Dict[str, str]]:
    """The Default job Profile the terminal starts on in ``workspace``.

    A web session always names a profile, which makes the terminal skip its
    default, so the form needs this to start on it (#957). The default belongs to
    the folder the session starts in: its project and local config can set their
    own, so it is read for ``workspace``, not for the engine's folder. ``None``
    when none is set or its saved name is not a loadout. The name must match
    exactly: the terminal's forgiving lookup would start on a similarly named
    loadout nobody chose once the default is deleted. Never an error, the profile
    list must still answer.
    """
    import dataclasses

    from kollabor_ai.jobs import resolve
    from kollabor_ai.loadout_manager import acp_loadout_model, loadout_sendable_effort

    try:
        loadout = resolve(_loadout_config(workspace), pm, "default")
        profile = pm.get_profile(loadout.provider_profile) if loadout else None
        if loadout is None or profile is None:
            return None
        harness = profile.get_provider() == "acp"
        if harness:
            effort = loadout.effort
        else:
            # A loadout with no level keeps its profile's own, as in the terminal. The form sends what it
            # shows, and an empty level would clear the profile's saved one, so report the one that runs.
            effort = loadout_sendable_effort(pm, loadout) or dataclasses.replace(
                profile, model=loadout.model
            ).get_effort()
        return {
            "name": loadout.name,
            "profile": loadout.provider_profile,
            "provider": profile.get_provider(),
            "model": acp_loadout_model(loadout, profile) if harness else loadout.model,
            "effort": effort,
        }
    except Exception as exc:  # noqa: BLE001 - a broken config must not hide the profiles
        logger.warning("default loadout: could not read it: %s", type(exc).__name__)
        return None


# Annotated, not ``= Query(...)``: a direct call (the unit tests make them) then gets the real default "".
_Workspace = Annotated[str, Query(description="Folder whose Default job applies; empty is the engine's own")]


@router.get("")
async def list_profiles(workspace: _Workspace = ""):
    """List all available profiles."""
    from ..server import _profile_has_configured_api_credentials

    requested_workspace = workspace.strip()
    workspace = await asyncio.to_thread(folder_or_400, requested_workspace)
    if requested_workspace:
        await asyncio.to_thread(_migrate_legacy_profile_keys, workspace)
    pm = await asyncio.to_thread(_folder_profile_manager, requested_workspace)
    profiles = await asyncio.to_thread(pm.list_profiles)
    get_unavailable_models = getattr(pm, "get_unavailable_models", lambda _name: [])
    unavailable_models = await asyncio.gather(
        *(
            asyncio.to_thread(get_unavailable_models, profile.name)
            for profile in profiles
        )
    )
    invalid_profiles = await asyncio.to_thread(
        getattr(pm, "get_invalid_profiles", lambda: {})
    )
    default_loadout = await asyncio.to_thread(_default_loadout, pm, workspace)

    return {
        "profiles": [
            {
                **_redacted_profile_dict(profile),
                "is_builtin": (
                    profile.name in pm.DEFAULT_PROFILES
                    or (
                        profile.name == pm.active_profile_name
                        and bool(getattr(pm, "is_auto_detected", False))
                    )
                ),
                "api_key_set": _profile_has_configured_api_credentials(profile),
                "last_completed_turn": (
                    dict(profile.last_completed_turn)
                    if isinstance(getattr(profile, "last_completed_turn", None), dict)
                    else None
                ),
                "unavailable_models": list(unavailable or []),
            }
            for profile, unavailable in zip(profiles, unavailable_models)
        ],
        "active": pm.active_profile_name,
        "count": len(profiles),
        "providers": [provider.value for provider in ProviderType],
        "invalid_profiles": invalid_profiles,
        "default_loadout": default_loadout,
    }


@router.post("/check")
async def check_provider(body: CreateProfileRequest):
    """Check an unsaved provider and return model ids when available."""
    provider = (body.provider or "").strip().lower()
    api_key = body.api_key
    if not api_key and body.profile_name:
        saved_profile = _get_profile_manager().get_profile(body.profile_name)
        requested_base_url = body.base_url.strip()
        saved_base_url = str(getattr(saved_profile, "base_url", "") or "").strip()
        default_base_url = {
            "anthropic": "https://api.anthropic.com/v1",
            "openai": "https://api.openai.com/v1",
            "openrouter": "https://openrouter.ai/api/v1",
            "gemini": "https://generativelanguage.googleapis.com",
        }.get(provider, "")
        if (
            saved_profile is not None
            and str(getattr(saved_profile, "provider", "")).lower() == provider
            and (
                requested_base_url == saved_base_url
                or (not saved_base_url and requested_base_url == default_base_url)
            )
        ):
            api_key = str(saved_profile.get_api_key(migrate_plaintext=False) or "")
    if provider == "openai_responses":
        raise HTTPException(
            status_code=422,
            detail="This provider must be connected through its sign-in flow",
        )
    if provider == "acp":
        command = list(body.command or [])
        if not command or not command[0].strip():
            return {"success": False, "message": "Enter an ACP command.", "models": []}
        from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

        profile = ACPProfile.from_dict(body.name or "ACP check", {
            "command": command,
            "env": body.env,
        })
        runner = ACPRunner(
            profile,
            remember_options=False,
            operation_timeout=_ACP_TEST_STARTUP_TIMEOUT_SECONDS,
            startup_timeout=_ACP_TEST_STARTUP_TIMEOUT_SECONDS,
            persist_profile_resolution=False,
        )
        runner.stderr_callback = lambda _chunk: None
        try:
            await asyncio.wait_for(runner.start(), timeout=2 * _ACP_TEST_STARTUP_TIMEOUT_SECONDS + 0.25)
        except Exception as exc:  # noqa: BLE001 - convert adapter failures to safe UI data
            error, message = _acp_test_error(exc)
            result = {"success": False, "error": error, "message": message, "models": []}
            if error == "adapter_not_found":
                install = _acp_install_command(command)
                if install:
                    result["install_command"] = install
            return result
        finally:
            await _close_acp_test_runner(runner)
        return {"success": True, "message": "ACP adapter connected.", "models": []}
    if provider == "anthropic":
        base_url = body.base_url.strip() or "https://api.anthropic.com/v1"
        headers = {"anthropic-version": "2023-06-01"}
        if api_key:
            headers["x-api-key"] = api_key
        model_path = "/models"
    elif provider == "gemini":
        base_url = body.base_url.strip() or "https://generativelanguage.googleapis.com"
        headers = {}
        model_path = "/v1beta/models"
    elif provider in {"openai", "openai-compatible", "custom", "openrouter", "azure_openai"}:
        base_url = body.base_url.strip() or {
            "openai": "https://api.openai.com/v1",
            "openrouter": "https://openrouter.ai/api/v1",
        }.get(provider, "")
        if provider == "azure_openai":
            headers = {"api-key": api_key} if api_key else {}
            model_path = "/openai/models?api-version=2024-02-15-preview"
        else:
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            model_path = "/models"
    else:
        base_url = body.base_url.strip()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        model_path = "/models"
    if not base_url:
        return {"success": False, "message": "Enter a base URL to check this provider.", "models": []}

    # Check Connection calls the address the user typed; only http and https with a host go out.
    try:
        parsed_url = urlsplit(base_url)
        valid_url = parsed_url.scheme.lower() in {"http", "https"} and bool(parsed_url.hostname)
    except ValueError:
        valid_url = False
    if not valid_url:
        return {"success": False, "message": "Enter an http or https address.", "models": []}

    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/models"):
        endpoint += model_path
    if provider == "gemini" and api_key:
        endpoint += f"?key={api_key}"
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            response = await client.get(endpoint, headers=headers)
        if response.is_error:
            return {
                "success": False,
                "message": f"Endpoint returned HTTP {response.status_code}.",
                "models": [],
            }
        payload = response.json()
        rows = payload.get("data", payload.get("models", [])) if isinstance(payload, dict) else []
        models = (
            list(dict.fromkeys(
                str(row.get("id") or row.get("name")).removeprefix("models/")
                for row in rows
                if isinstance(row, dict) and (row.get("id") or row.get("name"))
            ))
            if isinstance(rows, list)
            else []
        )
        return {"success": True, "message": "Endpoint is reachable.", "models": models}
    except httpx.TimeoutException:
        return {
            "success": False,
            "message": "The endpoint did not respond before the connection timed out.",
            "models": [],
        }
    except httpx.ConnectError as exc:
        detail = "connection refused" if "refused" in str(exc).lower() else "could not connect"
        return {"success": False, "message": f"The endpoint {detail}.", "models": []}
    except (httpx.HTTPError, ValueError) as exc:
        return {"success": False, "message": f"Could not reach the endpoint: {type(exc).__name__}.", "models": []}


_CATALOG_WAIT_SECONDS = 1.5  # a cold start waits this long, once, for the first catalog refresh


class _CatalogRefresh:
    """The one background refresh of the providers' model catalogs.

    One runs at a time; every request just makes sure one is running. A request
    waits for it only until the first one has finished since the engine started
    (a cold cache would list each profile's own model only); after that every
    answer comes from the cache at once and the refresh runs behind it.
    """

    def __init__(self) -> None:
        self.task: Optional["asyncio.Task[None]"] = None
        self.settled = False  # a refresh has finished since the engine started

    def ensure(self, manager: Any) -> "asyncio.Task[None]":
        loop = asyncio.get_running_loop()
        task = self.task
        if task is not None and not task.done() and task.get_loop() is loop:
            return task

        async def refresh() -> None:
            try:  # a cold or expired catalog lists only each profile's own model
                await asyncio.wait_for(manager.refresh_catalogs(), 8.0)
            except Exception as exc:  # noqa: BLE001 - cached and bundled models still list
                logger.warning("model picker: catalog refresh failed: %s", type(exc).__name__)
            finally:
                self.settled = True

        self.task = loop.create_task(refresh(), name="model-picker-catalogs")
        return self.task


_catalogs = _CatalogRefresh()


def _picker_manager(workspace: str = ""):
    """The picker's LoadoutManager over ``workspace``'s own profiles (empty is the engine's folder)."""
    from kollabor_ai.loadout_manager import LoadoutManager

    # no config handle: the picker lists no saved loadouts, so no layered config read happens here. Profile
    # definitions still come from the config files through ProfileManager, as GET /profiles reads them (#966);
    # a named workspace gets that folder's own manager (#972)
    return LoadoutManager(_folder_profile_manager(workspace))


async def warm_model_choices() -> None:
    """Learn the picker's choices before any page asks (engine start, #953)."""
    from kollabor.llm import acp_discovery

    if not acp_discovery.warming_enabled():
        return
    manager = await asyncio.to_thread(_picker_manager)
    profiles = manager.provider_profiles()
    _catalogs.ensure(manager)
    acp_discovery.warm_in_background(profiles)


async def _discover_on_request(manager: Any, profiles: list) -> dict:
    """The pre-#953 route: wait for every catalog and every ACP harness probe.
    Only with KOLLAB_PICKER_WARM=0."""
    from kollabor.llm.acp_discovery import discover_profiles

    async def refresh_catalogs() -> None:
        try:  # a cold or expired catalog lists only each profile's own model
            await asyncio.wait_for(manager.refresh_catalogs(), 8.0)
        except Exception as exc:  # noqa: BLE001 - cached and bundled models still list
            logger.warning("model picker: catalog refresh failed: %s", type(exc).__name__)

    catalog_task = asyncio.create_task(refresh_catalogs())
    discovery_task = asyncio.create_task(discover_profiles(profiles))
    try:
        _catalog_result, discovered = await asyncio.gather(catalog_task, discovery_task)
    except asyncio.CancelledError:
        catalog_task.cancel()
        discovery_task.cancel()
        await asyncio.gather(catalog_task, discovery_task, return_exceptions=True)
        raise
    return discovered


@router.get("/choices")
async def list_choices(workspace: _Workspace = "", refresh: bool = False):
    """Every provider profile x model x effort to start or switch a session
    on, for the web UI's searchable model picker, for ``workspace``'s own
    profiles (empty is the engine's folder; saved loadouts are not rows, so
    none is read).

    ACP choices come from the engine's background warm cache
    (``kollabor.llm.acp_discovery``): the answer is immediate and never waits
    for a harness. A harness not learned yet reads as "loading" (``more``),
    and the page asks again. ``refresh`` (the picker's Retry) probes again the
    profiles whose list is incomplete."""
    from kollabor.llm import acp_discovery

    manager = await asyncio.to_thread(_picker_manager, workspace)
    profiles = manager.provider_profiles()

    if acp_discovery.warming_enabled():
        refreshing = _catalogs.ensure(manager)
        scope = (
            ""
            if not workspace.strip()
            else str(await asyncio.to_thread(folder_or_400, workspace.strip()))
        )
        try:
            if scope:
                acp_discovery.warm_in_background(profiles, force=refresh, scope=scope)
            else:
                acp_discovery.warm_in_background(profiles, force=refresh)
        except Exception:  # noqa: BLE001 - the answer below still comes from what is known
            logger.warning("model picker: could not start the background warm", exc_info=True)
        native = [p for p in profiles if str(getattr(p, "provider", "")).lower() != "acp"]
        if native and not _catalogs.settled:
            await asyncio.wait({refreshing}, timeout=_CATALOG_WAIT_SECONDS)
        discovered = (
            acp_discovery.known_outcomes(profiles, scope=scope)
            if scope
            else acp_discovery.known_outcomes(profiles)
        )
    else:
        discovered = await _discover_on_request(manager, profiles)

    acp_options = {name: outcome.options for name, outcome in discovered.items()}
    discovery = {
        name: {
            "status": outcome.status,
            "more": outcome.more,
            **({"message": outcome.message} if outcome.message else {}),
        }
        for name, outcome in discovered.items()
    }
    return {"choices": manager.list_choices(acp_options), "discovery": discovery}


@router.get("/{name}")
async def get_profile(name: str):
    """Get detailed info for a specific profile."""
    pm = _get_profile_manager()
    profile = pm.get_profile(name)

    if not profile:
        raise HTTPException(status_code=404, detail=f"Profile '{name}' not found")

    result = _redacted_profile_dict(profile)
    result["env_var_hints"] = {
        k: {"name": v.name, "is_set": v.is_set}
        for k, v in profile.get_env_var_hints().items()
    }
    result["is_active"] = pm.is_active(name)

    return result


@router.post("", status_code=201)
async def create_profile(body: CreateProfileRequest):
    """Create a new profile or copy every stored setting from another profile."""
    pm = _get_profile_manager()
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Profile name cannot be blank")

    if pm.get_profile(name):
        raise HTTPException(status_code=409, detail=f"Profile {name!r} already exists")

    provider = (body.provider or "").strip()
    if not provider and body.copy_from:
        source_profile = pm.get_profile(body.copy_from)
        provider = str(getattr(source_profile, "provider", "") or "")
    _validate_acp_request_fields(
        body, provider, creating=not bool(body.copy_from)
    )

    if body.copy_from:
        overrides = {
            key: value
            for key, value in body.model_dump(
                exclude_unset=True, exclude={"name", "copy_from"}
            ).items()
            if value is not None
        }
        if not str(overrides.get("api_key", "")).strip():
            overrides.pop("api_key", None)
        try:
            profile = pm.duplicate_profile(
                body.copy_from, name, overrides=overrides, save_to_config=True
            )
        except ValueError as exc:
            detail = str(exc)
            status_code = (
                409
                if "already exists" in detail
                else 404
                if "not found" in detail
                else 422
            )
            raise HTTPException(status_code=status_code, detail=detail) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
    else:
        provider = (body.provider or "").strip()
        model = (body.model or "").strip()
        if not provider:
            raise HTTPException(status_code=422, detail="Provider is required")
        is_acp = provider.lower() == "acp"
        if not is_acp and not model:
            raise HTTPException(status_code=422, detail="Model is required")
        profile = LLMProfile(
            name=name,
            provider=provider,
            model=model,
            command=tuple(body.command or ()) if is_acp else (),
            env=dict(body.env) if is_acp else {},
            api_key=body.api_key,
            base_url=body.base_url,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
            description=body.description,
            timeout=body.timeout,
            top_p=body.top_p,
            effort=body.effort or "",
            streaming=body.streaming,
            supports_tools=body.supports_tools,
            extra_headers=body.extra_headers,
        )

        effort_provider = profile.get_effort_provider(migrate_plaintext=False)
        reason = effort_unsupported_reason(effort_provider, body.effort)
        if reason:
            raise HTTPException(status_code=422, detail=reason)
        refusal = model_effort_refusal(effort_provider, model, body.effort)
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)

        if not pm.add_profile(profile, save_to_config=True):
            if pm.get_profile(name) is not None:
                raise HTTPException(
                    status_code=409, detail=f"Profile {name!r} already exists"
                )
            raise HTTPException(
                status_code=500,
                detail=f"Profile {name!r} could not be saved to config",
            )

    result = _redacted_profile_dict(profile)
    result["created"] = True
    return result


@router.put("/{name}")
async def update_profile(name: str, body: UpdateProfileRequest):
    """Update an existing profile. Can also rename via new_name field."""
    pm = _get_profile_manager()

    # Get existing profile
    profile = pm.get_profile(name)
    if not profile:
        raise HTTPException(status_code=404, detail=f"Profile '{name}' not found")

    target_provider = body.provider or profile.provider
    _validate_acp_request_fields(body, target_provider, creating=False)
    target_model = body.model if body.model is not None else profile.model
    resulting_command = body.command if body.command is not None else profile.command
    if target_provider.lower() == "acp" and not resulting_command:
        raise HTTPException(
            status_code=400,
            detail="command is required for ACP providers",
        )
    if target_provider.lower() != "acp" and not str(target_model or "").strip():
        raise HTTPException(
            status_code=422,
            detail="A model is required for non-ACP profiles",
        )

    # A level the provider or model never carries is refused here, not stored
    # and reported. Switching to Anthropic or to a model the registry marks as
    # non-reasoning checks the level the profile already holds too.
    effort_provider = resolve_effort_provider(
        target_provider,
        body.api_key if body.api_key is not None else profile.get_api_key(),
        body.base_url if body.base_url is not None else profile.get_endpoint(),
    )
    effective_effort = body.effort if body.effort is not None else profile.effort
    reason = effort_unsupported_reason(effort_provider, effective_effort)
    if reason:
        raise HTTPException(status_code=422, detail=reason)
    refusal = model_effort_refusal(effort_provider, target_model, effective_effort)
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)

    # Build kwargs for fields that were provided
    kwargs: Dict[str, Any] = {}
    if body.provider is not None:
        kwargs["provider"] = body.provider
    if body.model is not None:
        kwargs["model"] = body.model
    if body.api_key is not None:
        kwargs["api_key"] = body.api_key
    if body.command is not None:
        kwargs["command"] = _restore_masked_acp_arguments(
            body.command, profile.command
        )
    if body.env is not None or body.env_remove:
        environment = dict(profile.env or {})
        environment.update(body.env or {})
        for key in body.env_remove or []:
            environment.pop(key, None)
        kwargs["env"] = environment
    if body.base_url is not None:
        kwargs["base_url"] = body.base_url
    if body.temperature is not None:
        kwargs["temperature"] = body.temperature
    if body.max_tokens is not None:
        kwargs["max_tokens"] = body.max_tokens
    if body.description is not None:
        kwargs["description"] = body.description
    if body.supports_tools is not None:
        kwargs["supports_tools"] = body.supports_tools
    if body.timeout is not None:
        kwargs["timeout"] = body.timeout
    if body.top_p is not None:
        kwargs["top_p"] = body.top_p
    if body.effort is not None:
        # "" clears the stored effort (back to model default) -- mirrors
        # ProfileManager.update_profile's documented ""-clears contract.
        kwargs["effort"] = body.effort
    if body.streaming is not None:
        kwargs["streaming"] = body.streaming
    if body.extra_headers is not None:
        kwargs["extra_headers"] = body.extra_headers

    # Handle rename
    if body.new_name:
        kwargs["new_name"] = body.new_name

    # Update (include save_to_config)
    kwargs["save_to_config"] = True
    try:
        ok = pm.update_profile(name, **kwargs)  # type: ignore[arg-type]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if not ok:
        # Likely a rename collision
        if body.new_name:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot rename: profile '{body.new_name}' already exists",
            )
        raise HTTPException(status_code=400, detail="Update failed")

    # Get updated profile (name may have changed)
    updated_name = body.new_name or name
    updated_profile = pm.get_profile(updated_name)
    assert updated_profile is not None

    result = _redacted_profile_dict(updated_profile)
    result["updated"] = True

    return result


@router.delete("/{name}")
async def delete_profile(name: str):
    """Delete a profile. Cannot delete built-in or active profile."""
    pm = _get_profile_manager()

    # Check if profile exists first
    profile = pm.get_profile(name)
    if not profile:
        raise HTTPException(status_code=404, detail=f"Profile '{name}' not found")

    # Check built-in
    if name in pm.DEFAULT_PROFILES:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete built-in profile: {name}",
        )

    # Check active
    if name == pm.active_profile_name:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete active profile: {name}",
        )

    ok = pm.delete_profile(name)

    if not ok:
        raise HTTPException(status_code=500, detail="Failed to delete profile")

    return {"deleted": True, "name": name}


@router.post("/{name}/test")
async def test_profile(name: str):
    """Test a profile's API key and connectivity."""
    pm = _get_profile_manager()
    profile = pm.get_profile(name)

    if not profile:
        raise HTTPException(status_code=404, detail=f"Profile '{name}' not found")

    start = time.monotonic()
    provider = profile.get_provider()
    warning = None

    try:
        if provider == "acp":
            from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

            acp_profile = ACPProfile.from_dict(name, {
                "command": getattr(profile, "command", None),
                "cwd": getattr(profile, "cwd", None) or None,
                "workspace": getattr(profile, "workspace", None) or None,
                "env": getattr(profile, "env", None) or {},
                "pass_env": getattr(profile, "pass_env", None) or (),
                # A connection check must not start profile tools or persist
                # profile-specific options as a side effect.
                "mcp_servers": (),
                "session_mode": getattr(profile, "session_mode", None) or None,
            })
            runner = ACPRunner(
                acp_profile,
                remember_options=False,
                operation_timeout=_ACP_TEST_STARTUP_TIMEOUT_SECONDS,
                startup_timeout=_ACP_TEST_STARTUP_TIMEOUT_SECONDS,
                persist_profile_resolution=False,
            )
            # Adapter stderr may contain credentials or private paths. The
            # test result carries safe classifications instead.
            runner.stderr_callback = lambda _chunk: None
            try:
                await asyncio.wait_for(
                    runner.start(),
                    timeout=2 * _ACP_TEST_STARTUP_TIMEOUT_SECONDS + 0.25,
                )
                prompt_result = await asyncio.wait_for(
                    runner.prompt("Reply with exactly: OK"),
                    timeout=_ACP_TEST_PROMPT_TIMEOUT_SECONDS,
                )
                if prompt_result.stop_reason != "end_turn":
                    return {
                        "success": False,
                        "profile": name,
                        "error": "prompt_failed",
                        "message": "ACP initialized and created a session, but the test prompt did not complete.",
                    }
            finally:
                await _close_acp_test_runner(runner)

            message = "ACP initialization, session creation, and test prompt succeeded."

        elif provider == "anthropic":
            test_profile = replace(profile, max_tokens=1, streaming=False)
            api_service = APICommunicationService(
                config=_DictConfig({"kollabor.llm.enable_streaming": False}),
                raw_conversations_dir=None,
                profile=test_profile,
            )
            try:
                ok = await api_service.initialize()
                if not ok:
                    raise RuntimeError(
                        api_service._provider_error or "Provider failed to initialize"
                    )
                await api_service.call_llm(
                    conversation_history=[{"role": "user", "content": "Hi"}],
                )
                message = "API key is valid"
            finally:
                await api_service.shutdown()

        elif provider == "openai":
            # List models to verify connection
            base_url = profile.get_endpoint() or "https://api.openai.com/v1"
            headers = {"Authorization": f"Bearer {profile.get_api_key()}"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{base_url}/models", headers=headers)
                resp.raise_for_status()
            message = "API key is valid"

        else:
            # For custom/other providers, just verify the URL is reachable
            base_url = profile.get_endpoint() or "http://localhost:1234/v1"
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(base_url)
            message = "Connected (model validation skipped)"
            warning = "Custom provider does not support model verification"

        latency = (time.monotonic() - start) * 1000

        result = {
            "success": True,
            "profile": name,
            "provider": provider,
            "message": message,
            "model": profile.get_model(),
            "latency_ms": round(latency, 1),
        }

        if warning:
            result["warning"] = warning

        return result

    except (asyncio.TimeoutError, TimeoutError) as e:
        if provider == "acp":
            error, message = _acp_test_error(e)
            return {
                "success": False,
                "profile": name,
                "error": error,
                "message": message,
            }
        logger.warning("Profile test failed for %s (%s)", name, type(e).__name__)
        return {
            "success": False,
            "profile": name,
            "error": "internal_error",
            "message": "The profile test failed unexpectedly. Check the endpoint configuration and application logs.",
        }

    except httpx.HTTPStatusError as e:
        if e.response.status_code == 401:
            return {
                "success": False,
                "profile": name,
                "error": "authentication_failed",
                "message": "Invalid API key",
            }
        if e.response.status_code == 429:
            return {
                "success": False,
                "profile": name,
                "error": "rate_limited",
                "message": "Rate limited - try again later",
            }
        return {
            "success": False,
            "profile": name,
            "error": "api_error",
            "message": f"Provider returned HTTP {e.response.status_code}",
        }

    except (httpx.ConnectError, OSError):
        return {
            "success": False,
            "profile": name,
            "error": "connection_failed",
            "message": "Connection failed. Check the profile endpoint and network.",
        }

    except AuthenticationError:
        return {
            "success": False,
            "profile": name,
            "error": "authentication_failed",
            "message": "Invalid API key",
        }

    except RateLimitError:
        return {
            "success": False,
            "profile": name,
            "error": "rate_limited",
            "message": "Rate limited - try again later",
        }

    except ProviderError:
        return {
            "success": False,
            "profile": name,
            "error": "api_error",
            "message": (
                "Provider test failed. Verify the profile's endpoint, credentials, "
                "and model, then retry."
            ),
        }

    except Exception as e:
        if provider == "acp":
            error, message = _acp_test_error(e)
            return {
                "success": False,
                "profile": name,
                "error": error,
                "message": message,
            }
        logger.warning(
            "Profile test failed for %s (%s)", name, type(e).__name__
        )
        return {
            "success": False,
            "profile": name,
            "error": "internal_error",
            "message": (
                "The profile test failed unexpectedly. Check the endpoint "
                "configuration and application logs."
            ),
        }
