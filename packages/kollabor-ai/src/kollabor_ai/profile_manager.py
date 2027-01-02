"""
LLM Profile Manager.

Manages named LLM configuration profiles that define:
- Provider type (OpenAI, Anthropic, Azure, Custom)
- Model name
- Temperature and other parameters
- API key

Profiles can be defined in config.json under core.llm.profiles.
"""

import copy
import json
import logging
import math
import os
import re
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from kollabor_ai.model_registry import declares_vision, openai_default_model
from kollabor_config.atomic_write import write_text_atomic
from kollabor_config.config_utils import (
    get_existing_global_config_path,
    get_global_config_path,
    get_global_config_path_candidates,
    get_local_config_path,
    get_local_config_path_candidates,
    get_provider_env_value,
)
from kollabor_config.file_lock import locked_file

logger = logging.getLogger(__name__)
_NO_API_KEY_UPDATE = object()


def _safe_profile_load_diagnostic(profile_data: Any, error: Exception) -> str:
    """Keep profile-load errors actionable without echoing configured secrets."""
    message = str(error) or type(error).__name__
    sensitive_values: set[str] = set()
    short_sensitive_value_found = False
    sensitive_markers = (
        "api_key",
        "api_token",
        "access_token",
        "refresh_token",
        "client_secret",
        "secret",
        "password",
        "authorization",
        "cookie",
        "credential",
        "token",
    )

    def add_value(value: Any) -> None:
        nonlocal short_sensitive_value_found
        if isinstance(value, str) and value:
            if len(value) < 3:
                short_sensitive_value_found = True
            else:
                sensitive_values.add(value)

    def collect_values(value: Any) -> None:
        if isinstance(value, dict):
            for nested in value.values():
                collect_values(nested)
        elif isinstance(value, (list, tuple, set)):
            for nested in value:
                collect_values(nested)
        else:
            add_value(value)

    def collect(value: Any) -> None:
        if not isinstance(value, dict):
            collect_values(value)
            return
        for key, nested in value.items():
            normalized = str(key).lower().replace("-", "_")
            if normalized == "base_url":
                if isinstance(nested, str):
                    add_value(nested)
                    try:
                        from urllib.parse import parse_qsl, urlsplit

                        parsed = urlsplit(nested)
                        add_value(parsed.username)
                        add_value(parsed.password)
                        add_value(parsed.fragment)
                        _safe_path, _hidden, path_values = _redact_endpoint_path(
                            parsed.path
                        )
                        for path_value in path_values:
                            add_value(path_value)
                        for _name, query_value in parse_qsl(
                            parsed.query, keep_blank_values=True
                        ):
                            add_value(query_value)
                    except ValueError:
                        pass
                else:
                    collect_values(nested)
            elif normalized in {
                "env",
                "extra_headers",
                "headers",
                "command",
                "cwd",
                "workspace",
                "install_guidance",
            } or any(marker in normalized for marker in sensitive_markers):
                collect_values(nested)
            elif isinstance(nested, (dict, list, tuple, set)):
                collect(nested)

    collect(profile_data)
    if short_sensitive_value_found:
        return (
            f"Invalid profile configuration ({type(error).__name__}); "
            "configured values were suppressed"
        )
    for sensitive_value in sorted(sensitive_values, key=len, reverse=True):
        message = message.replace(sensitive_value, "[redacted]")
    message = re.sub(r"(?i)(https?://)[^/@\s]+@", r"\1[redacted]@", message)
    message = re.sub(
        r"(?i)([?&](?:token|access_token|api_key|key|secret|password)=)[^&#\s]+",
        r"\1[redacted]",
        message,
    )
    return message[:500] or type(error).__name__

# Sentinel prefix for keys stored in OS keyring
KEYRING_SENTINEL_PREFIX = "secret:keyring:"

# Reasoning effort levels, cheapest first. none and minimal are OpenAI-shaped:
# Anthropic does not take them (providers/tuning.py leaves them out). Anthropic
# documents low..max; the ChatGPT codex backend also advertises "ultra" on its
# top tiers (see query_codex_model_details). Providers 400 on anything else.
EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")

# Levels Anthropic's output_config.effort does not take (it documents low..max).
# They stay in EFFORT_LEVELS for the OpenAI-shaped fields; an Anthropic profile
# refuses them when written, never offers them and never reports them as set.
ANTHROPIC_UNSUPPORTED_EFFORT = frozenset({"none", "minimal"})

# Profiles already warned about a stored unsent level, so a long session logs once.
_warned_unsent_effort: set = set()


def resolve_effort_provider(
    provider: Optional[str], api_key: str = "", base_url: str = ""
) -> str:
    """The provider a request is built for: ``auto`` resolved like the request does.

    A profile with ``provider: "auto"`` (the shipped ``default``) becomes Anthropic
    from its key or endpoint, so the effort rules must see that, not the word
    ``auto``. An ``auto`` that detects nothing stays ``auto``.
    """
    name = (provider or "").strip().lower()
    if name != "auto":
        return name
    try:
        from kollabor_ai.providers.registry import detect_provider_from_profile

        detected = detect_provider_from_profile(
            {
                "provider": "auto",
                "api_key": api_key or "",
                "api_base": base_url or "",
            }
        )
    except Exception:
        return name
    return str(getattr(detected, "value", detected)).lower()


def effort_unsupported_reason(provider: Optional[str], effort: Optional[str]) -> str:
    """Why ``provider`` never receives ``effort``; empty when it can.

    Used wherever a level is written (profile route, copy, launch flag) so the
    typo or wrong-provider pick fails there instead of storing a level that no
    request carries.
    """
    level = (effort or "").strip().lower()
    if (
        level in ANTHROPIC_UNSUPPORTED_EFFORT
        and (provider or "").strip().lower() == "anthropic"
    ):
        return (
            f"Anthropic has no reasoning effort {level!r}; choose one of: "
            + ", ".join(
                x for x in EFFORT_LEVELS if x not in ANTHROPIC_UNSUPPORTED_EFFORT
            )
            + " (or empty for model default)"
        )
    return ""


def model_effort_refusal(
    provider: Optional[str], model: Optional[str], effort: Optional[str]
) -> str:
    """Why ``model`` never carries ``effort``; empty when it does or the registry does not say.

    The model half of ``effort_unsupported_reason``: the registry knows some
    models take no reasoning effort at all (``supports_thinking: false``) and
    others only specific levels (``effort_levels``). A level the request would
    drop is refused at every write boundary, mirroring the provider rule above.
    """
    level = (effort or "").strip().lower()
    if not level:
        return ""
    levels = accepted_efforts((provider or "").strip().lower(), model or "")
    if levels is None or level in levels:
        return ""
    if not levels:
        return (
            f"Model {model!r} takes no reasoning effort; leave effort empty "
            "(or empty for model default)"
        )
    return (
        f"Model {model!r} takes reasoning effort levels: {', '.join(levels)} "
        "(or empty for model default)"
    )


def sendable_effort(provider: Optional[str], effort: Optional[str]) -> str:
    """``effort`` when ``provider`` sends it, else empty.

    A stored loadout level is applied through this, so one that the provider
    never receives (``minimal`` on a loadout whose profile moved to Anthropic)
    reads back as unset, as it does on a profile, and the rest of the preset
    still applies.
    """
    if not effort or effort_unsupported_reason(provider, effort):
        return ""
    return effort


def _vault_call(
    key_name: str, value: Optional[str] = None, *, delete: bool = False
) -> Optional[str]:
    """Read (value None), store, or delete a secret in the encrypted vault file.

    Thin wrapper over :func:`_vault_op` that drops the "closed" flag.
    """
    return _vault_op(key_name, value, delete=delete)[0]


def _vault_op(
    key_name: str, value: Optional[str] = None, *, delete: bool = False
) -> tuple[Optional[str], bool]:
    """Read (value None), store, or delete a secret in the encrypted vault file.

    The vault is where a key goes when the OS keyring cannot take it
    (KOLLAB_NO_KEYRING, no Secret Service, a container): AES-256-GCM in
    ~/.kollab/vault/secrets.enc. Its password is the random one kept owner-only
    in ~/.kollab/vault/vault.key when that file exists, otherwise
    KOLLAB_KEY_ENCRYPTION_PASSWORD; a new vault gets a vault.key only when the
    variable is unset. So the key file records which password a vault uses,
    and pipe mode and --detached never prompt. Returns the value read, or the
    value stored; for a delete the removed value, or "" when the vault holds
    none. None when the vault is unavailable or cannot be decrypted --
    an unreadable vault is never rewritten, so a wrong password loses nothing.
    Returns ``(result, closed)``; ``closed`` is True when ``secrets.enc``
    exists but this process could not open it (no password, wrong password,
    corrupt file), so a caller can tell that from a vault that opened and
    simply lacks the entry (#610).
    A read or delete never creates the vault, and a vault that exists is never
    given a new vault.key: without its password it stays closed (#610).
    """
    import secrets as _secrets

    from kollabor_ai.providers.security import (
        CRYPTOGRAPHY_AVAILABLE,
        EncryptedFileKeyStorage,
    )
    from kollabor_config.config_utils import get_config_directory
    from kollabor_config.file_lock import locked_file
    from kollabor_config.private_fs import ensure_private_dir

    vault_file = None
    try:
        vault_dir = get_config_directory() / "vault"
        vault_file = vault_dir / "secrets.enc"
        if not CRYPTOGRAPHY_AVAILABLE:
            return None, vault_file.exists()
        writing = value is not None and not delete
        if not writing and not vault_file.exists():
            return ("" if delete else None), False
        ensure_private_dir(vault_dir)
        with locked_file(vault_dir / "vault.lock", private=True):
            password = ""
            key_file = vault_dir / "vault.key"
            if key_file.exists():
                with locked_file(key_file, "r", private=True) as f:
                    password = f.read().strip()
            else:
                password = os.environ.get("KOLLAB_KEY_ENCRYPTION_PASSWORD", "")
            if not password:
                if vault_file.exists() or not writing:
                    logger.warning(
                        "Password vault is locked: set KOLLAB_KEY_ENCRYPTION_PASSWORD"
                    )
                    return None, True
                password = _secrets.token_urlsafe(32)
                with locked_file(key_file, "w", private=True) as f:
                    f.write(password)
            storage = EncryptedFileKeyStorage(vault_file, password)
            keystore = storage._load_keystore()
            if delete:
                found = keystore.pop(key_name, None)
                if found is None:
                    return "", False
                storage._save_keystore(keystore)
                return found, False
            if value is None:
                return keystore.get(key_name), False
            keystore[key_name] = value
            storage._save_keystore(keystore)
            return value, False
    except Exception as e:
        # The type only: an exception's text can carry the key being stored.
        logger.warning(f"Password vault unavailable ({type(e).__name__})")
        try:
            closed = vault_file is not None and vault_file.exists()
        except OSError:
            closed = False
        return None, closed


def _project_secret_name(profile_name: str, config_path: Path) -> str:
    """Secret-store name for a key saved into one project's config.

    Profiles merge by name, but a project's profile can hold a different key
    than the global one or another project's. A shared name would let one
    project's save replace the key the others run on, so each project config
    gets an entry of its own (#610).
    """
    import hashlib

    digest = hashlib.sha256(str(config_path.resolve()).encode("utf-8")).hexdigest()
    return f"{profile_name}@{digest[:12]}"


def accepted_efforts(provider: str, model: str) -> Optional[List[str]]:
    """The levels a request on ``provider``/``model`` carries; None for any.

    One rule for requests (``LLMProfile.get_effort``) and the web UI's model
    picker, so a pick never offers a level its request drops (#553).
    """
    from kollabor_ai.model_registry import effort_levels
    from kollabor_ai.providers.tuning import EFFORT_SUPPORTED_PROVIDERS

    provider = (provider or "").lower()
    if provider not in EFFORT_SUPPORTED_PROVIDERS:
        # Its requests carry no effort (an ACP harness keeps its own).
        return []
    levels = effort_levels(model)
    if levels is None and provider == "anthropic":
        # Claude answers a level its model does not take with a 400, and some
        # take none (Sonnet 4.5): a model the registry does not list runs at
        # its own default.
        return []
    return levels


def _keyring_get(key_name: str) -> Optional[str]:
    """Retrieve a value from OS keyring, then the vault (sync, graceful fallback).

    Uses the same service name as APIKeyManager from security.py
    so keys are interchangeable between the async and sync paths.
    The keyring is skipped entirely when disabled (KOLLAB_NO_KEYRING, tests) --
    on macOS a lookup of a missing entry pops a Keychain dialog. A
    ``secret:keyring:`` reference resolves from either store (#610). A key
    lives in one store at a time (see _keyring_set), and the vault is read
    first because a process without the keyring cannot clear a keyring copy.
    A vault that exists but this process cannot open ends the lookup with
    None: the keyring copy may be older than a key that vault holds, and a
    stale key used in silence is worse than the loud "sentinel found but
    keyring lookup failed" path.
    """
    in_vault, vault_closed = _vault_op(key_name)
    if in_vault:
        return in_vault
    if vault_closed:
        logger.warning(
            "The vault cannot be opened; not using a keyring copy that may be older"
        )
        return None
    try:
        import keyring

        from kollabor_ai.providers.security import APIKeyManager, keyring_enabled

        if keyring_enabled():
            found = keyring.get_password(APIKeyManager.service_name(), key_name)
            if found:
                return str(found)
    except Exception:
        pass
    return None


# (profile name, plaintext key) pairs get_api_key() already tried to migrate.
_KEYRING_MIGRATION_TRIED: set[tuple[str, str]] = set()


def _keyring_set(key_name: str, value: str) -> bool:
    """Store a value in OS keyring, else the encrypted vault (sync, graceful fallback).

    Returns True on success, False if neither store took it. A False return
    keeps the caller on its plaintext path. With the keyring disabled
    (KOLLAB_NO_KEYRING, tests) the keyring is never touched, so no prompt;
    the key goes to the vault file instead (#610). A keyring write removes the
    vault's copy, so a reference never resolves to a stale key; when a vault
    exists that this process cannot open, the write counts as failed, since
    the stale copy could not be cleared.
    """
    try:
        import keyring

        from kollabor_ai.providers.security import APIKeyManager, keyring_enabled

        if keyring_enabled():
            keyring.set_password(APIKeyManager.service_name(), key_name, value)
            if _vault_call(key_name, delete=True) is None:
                logger.warning(
                    "The vault holds a copy this process cannot open; "
                    "not writing a reference"
                )
                return False
            return True
    except Exception:
        pass
    return _vault_call(key_name, value) is not None


def _delete_keyring_entry(key_name: str) -> None:
    """Delete a profile's stored key from the keyring and encrypted vault."""
    _vault_call(key_name, delete=True)
    try:
        import keyring

        from kollabor_ai.providers.security import APIKeyManager, keyring_enabled

        if keyring_enabled():
            try:
                keyring.delete_password(APIKeyManager.service_name(), key_name)
            except keyring.errors.PasswordDeleteError:
                pass
    except Exception as exc:
        logger.debug("Could not remove keyring entry for a removed profile: %s", exc)


@dataclass
class EnvVarHint:
    """Information about a profile's env var."""

    name: str  # e.g., "KOLLAB_CLAUDE_TOKEN"
    is_set: bool  # True if env var exists and is non-empty


def _redact_endpoint_path(path: str) -> tuple[str, bool, tuple[str, ...]]:
    """Redact token-like path segments while keeping useful endpoint labels."""
    from urllib.parse import unquote

    sensitive_markers = (
        "token",
        "secret",
        "password",
        "credential",
        "signature",
        "api_key",
        "api-key",
        "api_keys",
        "api-keys",
        "apikey",
        "access_token",
        "access-token",
        "access_key",
        "access-key",
        "auth",
    )
    path_labels = {
        "token",
        "tokens",
        "key",
        "keys",
        "secret",
        "secrets",
        "password",
        "passwords",
        "credential",
        "credentials",
        "signature",
        "signatures",
        "api_key",
        "api-key",
        "api_keys",
        "api-keys",
        "apikey",
        "access_token",
        "access-token",
        "access_key",
        "access-key",
        "auth",
        "authorization",
        "oauth",
        "tenant",
        "tenants",
        "organization",
        "organizations",
        "project",
        "projects",
        "deployment",
        "deployments",
    }
    safe_path_segments = {
        "api",
        "v1",
        "v2",
        "v3",
        "v1beta",
        "v1beta1",
        "v1beta2",
        "v1alpha",
        "v1alpha1",
        "anthropic",
        "openai",
        "openrouter",
        "claude",
        "models",
        "model",
        "chat",
        "completions",
        "completion",
        "messages",
        "embeddings",
        "responses",
        "generate",
        "generatecontent",
        "streamgeneratecontent",
        "contents",
        "files",
        "audio",
        "images",
        "batches",
        "batch",
        "moderations",
        "rerank",
        "search",
        "health",
        "status",
        "compatible",
        "version",
        "default",
        "redacted",
    }
    safe_segments: list[str] = []
    redacted_values: list[str] = []
    hide_next = False
    hidden = False

    for segment in path.split("/"):
        decoded = unquote(segment)
        lower = decoded.lower()
        if not decoded or lower == "[redacted]":
            safe_segments.append(segment)
            continue
        if hide_next:
            safe_segments.append("[redacted]")
            redacted_values.extend((segment, decoded))
            hide_next = False
            hidden = True
            continue
        if "=" in decoded:
            key, value = decoded.split("=", 1)
            key_lower = key.lower()
            if any(marker in key_lower for marker in sensitive_markers):
                safe_segments.append(
                    f"{key}=[redacted]" if key_lower in path_labels else "[redacted]"
                )
                redacted_values.extend((segment, value))
                hidden = True
                continue
        if lower in path_labels:
            safe_segments.append(segment)
            hide_next = True
            hidden = True
            continue
        if (
            lower in safe_path_segments
            or re.fullmatch(r"v\d+(?:beta\d*|alpha\d*|preview\d*)?", lower)
        ):
            safe_segments.append(segment)
            continue
        # Unknown endpoint path components can be opaque tokens or tenant IDs.
        # Preserve only known API route labels so short/random path credentials
        # do not escape when they lack a marker word.
        safe_segments.append("[redacted]")
        redacted_values.extend((segment, decoded))
        hidden = True

    if hide_next:
        safe_segments.append("[redacted]")
        hidden = True
    return "/".join(safe_segments), hidden, tuple(redacted_values)


def redact_profile_endpoint(value: Any) -> tuple[Any, bool]:
    """Return a display-safe endpoint and whether URL data was hidden."""
    if value is None or value == "":
        return value, False
    if not isinstance(value, str):
        return "[configured endpoint]", True

    try:
        from urllib.parse import urlsplit, urlunsplit

        parsed = urlsplit(value)
        if not parsed.scheme or not parsed.netloc or not parsed.hostname:
            raise ValueError("not an absolute endpoint")
        hostname = parsed.hostname
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        if parsed.port is not None:
            hostname = f"{hostname}:{parsed.port}"
        safe_path, path_hidden, _redacted_path_values = _redact_endpoint_path(
            parsed.path
        )
        safe_value = urlunsplit(
            (parsed.scheme, hostname, safe_path, "", "")
        )
        hidden = bool(
            parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or path_hidden
        )
        return safe_value, hidden
    except ValueError:
        safe_value = re.sub(
            r"(?i)^([a-z][a-z0-9+.-]*://)[^/@\s]+@", r"\1", value
        )
        safe_value = re.sub(r"[?#].*$", "", safe_value)
        if "@" in safe_value:
            safe_value = safe_value.rsplit("@", 1)[-1]
        try:
            fallback = urlsplit(safe_value)
            if fallback.scheme and fallback.netloc:
                safe_path, path_hidden, _redacted_path_values = _redact_endpoint_path(
                    fallback.path
                )
                safe_value = urlunsplit(
                    (fallback.scheme, fallback.netloc, safe_path, "", "")
                )
            else:
                safe_value, path_hidden, _redacted_path_values = _redact_endpoint_path(
                    safe_value
                )
        except ValueError:
            safe_value, path_hidden, _redacted_path_values = _redact_endpoint_path(
                safe_value
            )
        return safe_value or "[configured endpoint]", safe_value != value or path_hidden


@dataclass
class LLMProfile:
    """
    Configuration profile for LLM settings.

    Attributes:
        name: Profile identifier
        provider: Provider type (openai, anthropic, azure_openai, gemini,
            openai_responses, openrouter, custom)
        model: Model name/identifier
        temperature: Sampling temperature (0.0-1.0)
        max_tokens: Maximum tokens to generate (None = no limit)
        timeout: Request timeout in SECONDS (0 = use the provider default).
            Seconds, not milliseconds -- the value is passed straight to
            ProviderConfig.timeout and on to the HTTP client.
        description: Human-readable description
        extra_headers: Additional HTTP headers to include
        api_key: API key for provider

    API keys are resolved via environment variables using pattern:
    KOLLAB_{PROFILE_NAME}_API_KEY (e.g., KOLLAB_CLAUDE_API_KEY)
    or stored directly in config.json.
    """

    name: str
    provider: str  # "openai", "anthropic", "azure_openai", "gemini", "openai_responses", "openrouter", "custom", "acp"
    # ACP adapter fields are portable profile data; resolved executable paths stay local.
    command: tuple[str, ...] = ()
    cwd: str = ""
    workspace: str = ""
    pass_env: tuple[str, ...] = ()
    session_mode: str = ""
    env: Dict[str, str] = field(default_factory=dict, repr=False)
    install_guidance: str = ""
    model: str = ""
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    timeout: int = 0
    description: str = ""
    extra_headers: Dict[str, str] = field(default_factory=dict)
    hidden_models: tuple[str, ...] = ()  # switched off in Providers: pickers leave them out (#2343)
    api_key: str = field(default="", repr=False)
    api_key_env: str = ""
    base_url: str = ""  # For custom providers
    top_p: Optional[float] = None  # Nucleus sampling (0.0-1.0)
    effort: str = ""  # Reasoning effort: low|medium|high|xhigh|max|ultra
    streaming: bool = True  # Enable streaming responses
    supports_tools: bool = True  # Enable tool/function calling
    auth_type: str = ""  # "oauth" for OAuth tokens, empty for api_key
    api_key_from_env: bool = False
    # A profile whose provider or endpoint changed must not reuse its old
    # profile-scoped credential, even when that value still exists in env.
    api_key_invalidated: bool = False
    is_provisioned: bool = False
    context_window: Optional[int] = None
    organization: Optional[str] = None
    api_version: Optional[str] = None
    azure_endpoint: Optional[str] = None
    deployment_id: Optional[str] = None
    http_referer: Optional[str] = None
    x_title: Optional[str] = None
    project_id: Optional[str] = None
    location: Optional[str] = None
    store_responses: Optional[bool] = None
    # Bumped by ProfileManager.update_profile on every edit. Not serialized: a
    # caller that awaits (such as a model lookup) compares it to see an edit.
    revision: int = field(default=0, compare=False, repr=False)
    # What was chosen for this session only (a pick, a launch flag, a Profile it started with), where
    # that is not what the config said. Not serialized; a save ends it.
    session_choice: Dict[str, Any] = field(
        default_factory=dict, compare=False, repr=False
    )
    # Runtime history is persisted separately from profile values so recording
    # a turn never runs the profile/keyring save path.
    last_completed_turn: Optional[Dict[str, str]] = field(
        default=None, compare=False, repr=False
    )
    unsupported_models: Dict[str, float] = field(
        default_factory=dict, compare=False, repr=False
    )

    def _get_env_key(self, field: str) -> str:
        """Generate env var key for this profile and field.

        Normalizes profile name: strip whitespace, all non-alphanumeric chars become underscore.
        Examples:
            my-local-llm -> KOLLAB_MY_LOCAL_LLM_{FIELD}
            my.profile   -> KOLLAB_MY_PROFILE_{FIELD}
            My Profile!  -> KOLLAB_MY_PROFILE__{FIELD}
            "  fast  "   -> KOLLAB_FAST_{FIELD}
        """
        # Strip whitespace, replace all non-alphanumeric with underscore, then uppercase
        name_stripped = self.name.strip()
        name_normalized = re.sub(r"[^a-zA-Z0-9]", "_", name_stripped).upper()
        return f"KOLLAB_{name_normalized}_{field}"

    def _get_env_value(self, field: str) -> Optional[str]:
        """Get env var value, treating empty/whitespace-only as unset.

        Returns:
            The env var value if set and non-empty, None otherwise.
            Note: "0" is a valid value and will be returned (not treated as falsy).
        """
        env_key = self._get_env_key(field)
        env_val = (
            get_provider_env_value(env_key)
            if field.endswith(("API_KEY", "AUTH_TOKEN", "ACCESS_TOKEN", "REFRESH_TOKEN", "CLIENT_SECRET"))
            else os.environ.get(env_key)
        )
        # Check for None (unset) or empty/whitespace-only
        if env_val is None or not env_val.strip():
            return None
        return env_val

    @staticmethod
    def _get_global_env_value(field: str) -> Optional[str]:
        """Get global KOLLAB_{FIELD} env var value (no profile name).

        This allows users to set overrides like KOLLAB_MODEL=gpt-5.4
        that apply to whatever profile is active, without needing to know
        the profile name.

        Resolution order in getters:
            KOLLAB_{NAME}_{FIELD} > KOLLAB_{FIELD} > config value > default

        Returns:
            The env var value if set and non-empty, None otherwise.
        """
        env_key = f"KOLLAB_{field}"
        env_val = (
            get_provider_env_value(env_key)
            if field.endswith(("API_KEY", "AUTH_TOKEN", "ACCESS_TOKEN", "REFRESH_TOKEN", "CLIENT_SECRET"))
            else os.environ.get(env_key)
        )
        if env_val is None or not env_val.strip():
            return None
        return env_val

    def get_model(self) -> str:
        """Get model, checking env var first. REQUIRED field."""
        env_val = self._get_env_value("MODEL")
        if env_val:
            return env_val
        global_val = self._get_global_env_value("MODEL")
        if global_val:
            return global_val
        if self.model:
            return self.model
        # This getter is also used while rendering the status bar. Keep it
        # quiet so a missing model does not create a log entry on every frame.
        return ""

    def get_max_tokens(self) -> Optional[int]:
        """Get max tokens, checking env var first. OPTIONAL field."""
        env_key = self._get_env_key("MAX_TOKENS")
        env_val = self._get_env_value("MAX_TOKENS")
        if env_val:
            try:
                return int(env_val)
            except ValueError:
                logger.warning(
                    f"Profile '{self.name}': {env_key}='{env_val}' is not a valid integer, using config value"
                )
        global_val = self._get_global_env_value("MAX_TOKENS")
        if global_val:
            try:
                return int(global_val)
            except ValueError:
                logger.warning(
                    f"KOLLAB_MAX_TOKENS='{global_val}' is not a valid integer, using config value"
                )
        return self.max_tokens  # Returns None if not configured (uses API default)

    def get_temperature(self) -> float:
        """Get temperature, checking env var first. OPTIONAL field (default: 0.7)."""
        env_key = self._get_env_key("TEMPERATURE")
        env_val = self._get_env_value("TEMPERATURE")
        if env_val:
            try:
                return float(env_val)
            except ValueError:
                logger.warning(
                    f"Profile '{self.name}': {env_key}='{env_val}' is not a valid float, using config value"
                )
        global_val = self._get_global_env_value("TEMPERATURE")
        if global_val:
            try:
                return float(global_val)
            except ValueError:
                logger.warning(
                    f"KOLLAB_TEMPERATURE='{global_val}' is not a valid float, using config value"
                )
        return self.temperature if self.temperature is not None else 0.7

    def get_timeout(self) -> int:
        """Get timeout in SECONDS, checking env var first.

        0 means "use the provider default" (ProviderConfig.timeout, 120s) --
        create_config_from_profile drops falsy values rather than sending 0.

        Seconds, not milliseconds. The docstrings used to claim ms while every
        consumer read seconds, so an env-var profile silently got a 30000
        second (8.3 hour) timeout and a hung connection never died.
        """
        env_key = self._get_env_key("TIMEOUT")
        env_val = self._get_env_value("TIMEOUT")
        if env_val is not None:
            try:
                return int(env_val)
            except ValueError:
                logger.warning(
                    f"Profile '{self.name}': {env_key}='{env_val}' is not a valid integer, using config value"
                )
        global_val = self._get_global_env_value("TIMEOUT")
        if global_val is not None:
            try:
                return int(global_val)
            except ValueError:
                logger.warning(
                    f"KOLLAB_TIMEOUT='{global_val}' is not a valid integer, using config value"
                )
        # 0 is valid (inherit provider default), only fall back if truly None
        if self.timeout is not None:
            return self._sane_timeout(self.timeout)
        return 0

    @staticmethod
    def _sane_timeout(value: int) -> int:
        """Warn on values that look like milliseconds fed into a seconds field.

        Nothing legitimately waits an hour on a single HTTP request. A value
        this large is almost always someone following the old (wrong) ms
        documentation, and the symptom -- a request that hangs for hours
        instead of failing -- is nearly impossible to diagnose from the UI.
        """
        if value > 3600:
            logger.warning(
                f"Timeout of {value}s (~{value / 3600:.1f}h) is suspiciously "
                f"large. Timeouts are in SECONDS, not milliseconds -- did you "
                f"mean {value // 1000}s?"
            )
        return value

    def get_endpoint(self) -> str:
        """Get the configured endpoint for provider requests."""
        env_val = self._get_env_value("BASE_URL")
        if env_val:
            return env_val
        global_val = self._get_global_env_value("BASE_URL")
        if global_val:
            return global_val
        return self.base_url or ""

    def get_display_endpoint(self) -> str:
        """Get a safe endpoint label without URL credentials or query data."""
        endpoint, _hidden = redact_profile_endpoint(self.get_endpoint())
        return str(endpoint or "")

    def get_api_key(self, *, migrate_plaintext: bool = True) -> str:
        """Get API key with tiered resolution.

        Resolution order:
        1. Profile-specific env var (KOLLAB_{NAME}_API_KEY)
        2. For provisioned profiles, the private enrolled credential
        3. Global env var (KOLLAB_API_KEY) for ordinary profiles
        4. Sentinel in config -> resolve from OS keyring or the vault file
        5. Keyring lookup by profile name (auto-migration path)
        6. Plaintext from config (backwards compat fallback)
        """
        # An explicitly selected variable is the sole source of truth.
        if self.api_key_env:
            return os.environ.get(self.api_key_env, "").strip()

        # 1-2. Environment variables (highest priority)
        env_val = (
            None if self.api_key_invalidated else self._get_env_value("API_KEY")
        )
        if env_val:
            return env_val
        raw = "" if self.api_key_invalidated else (self.api_key or "")
        if self.is_provisioned:
            # A global key may belong to a different provider/account. A named
            # provisioned profile must use its scoped private credential unless
            # the operator supplies this profile's explicit environment key.
            # It also must never migrate an enrolled key into the OS keyring.
            return raw
        global_val = self._get_global_env_value("API_KEY")
        if global_val:
            return global_val

        # 3. Sentinel string -> resolve from keyring
        if raw.startswith(KEYRING_SENTINEL_PREFIX):
            keyring_key = raw[len(KEYRING_SENTINEL_PREFIX) :]
            resolved = _keyring_get(keyring_key)
            if resolved:
                return resolved
            logger.warning(
                f"Profile '{self.name}': sentinel found but keyring lookup failed"
            )
            return ""

        # 4. Plaintext key in config -- try to auto-migrate to keyring once per
        # process. Profiles are rebuilt often (the engine every few seconds), so
        # the mark lives at module level, not on the object. An OAuth access
        # token is not an API key: it refreshes and never goes to the keyring.
        if raw:
            if (
                self.api_key_from_env
                or self.auth_type == "oauth"
                or not migrate_plaintext
            ):
                return raw
            if (self.name, raw) not in _KEYRING_MIGRATION_TRIED:
                _KEYRING_MIGRATION_TRIED.add((self.name, raw))
                # Profiles are keyed by name only: a project's plaintext key must
                # not replace the vault entry the global profile points to.
                in_vault = _vault_call(self.name)
                if in_vault and in_vault != raw:
                    logger.info(
                        f"Profile '{self.name}': another key is stored under this "
                        "name; leaving this one in config"
                    )
                elif self.name.isprintable() and _keyring_set(self.name, raw):  # not a plugin's slot (#2357)
                    logger.info(
                        f"Profile '{self.name}': auto-migrated API key to OS keyring"
                    )
            return raw

        return ""

    def get_top_p(self) -> Optional[float]:
        """Get top_p, checking env var first. OPTIONAL field."""
        env_val = self._get_env_value("TOP_P")
        if env_val:
            try:
                return float(env_val)
            except ValueError:
                pass
        global_val = self._get_global_env_value("TOP_P")
        if global_val:
            try:
                return float(global_val)
            except ValueError:
                pass
        return self.top_p

    def get_effort(self) -> str:
        """Get reasoning effort, checking env var first. OPTIONAL field.

        Empty means "don't send it" -- the model uses its own default. An
        unrecognized value is dropped with a warning rather than sent, since
        providers reject unknown effort levels with a 400.
        """
        value = (
            (
                self._get_env_value("EFFORT")
                or self._get_global_env_value("EFFORT")
                or self.effort
                or ""
            )
            .strip()
            .lower()
        )
        if not value:
            return ""
        if value not in EFFORT_LEVELS:
            logger.warning(
                f"Profile '{self.name}': effort '{value}' is not one of {'/'.join(EFFORT_LEVELS)} — ignoring"
            )
            return ""
        if effort_unsupported_reason(self.get_effort_provider(), value):
            # stored by hand or by an env var: report it as unset, since the
            # request would not carry it either
            if self.name not in _warned_unsent_effort:
                _warned_unsent_effort.add(self.name)
                logger.warning(
                    f"Profile '{self.name}': Anthropic has no effort '{value}' — not sent"
                )
            return ""
        levels = accepted_efforts(self.get_effort_provider(), self.get_model())
        if levels is not None and value not in levels:
            return ""
        return value

    def get_streaming(self) -> bool:
        """Get streaming setting, checking env var first. Default: True."""
        env_val = self._get_env_value("STREAMING")
        if env_val is not None:
            return env_val.lower() in ("true", "1", "yes", "on")
        global_val = self._get_global_env_value("STREAMING")
        if global_val is not None:
            return global_val.lower() in ("true", "1", "yes", "on")
        return self.streaming

    def get_supports_tools(self) -> bool:
        """Get supports_tools setting, checking env var first. Default: True."""
        env_val = self._get_env_value("SUPPORTS_TOOLS")
        if env_val is not None:
            return env_val.lower() in ("true", "1", "yes", "on")
        global_val = self._get_global_env_value("SUPPORTS_TOOLS")
        if global_val is not None:
            return global_val.lower() in ("true", "1", "yes", "on")
        return self.supports_tools

    def get_env_var_hints(self) -> Dict[str, EnvVarHint]:
        """Get env var names and status for this profile.

        Includes both profile-specific (KOLLAB_{NAME}_{FIELD}) and
        global (KOLLAB_{FIELD}) env var hints. Global vars use the
        key prefix "global_" (e.g., "global_model").
        """
        fields = [
            "MODEL",
            "PROVIDER",
            "BASE_URL",
            "API_KEY",
            "MAX_TOKENS",
            "TEMPERATURE",
            "TIMEOUT",
            "TOP_P",
            "EFFORT",
            "STREAMING",
            "SUPPORTS_TOOLS",
            "DESCRIPTION",
            "EXTRA_HEADERS",
        ]
        hints = {}
        for field in fields:  # noqa: F402
            # Profile-specific hint
            hints[field.lower()] = EnvVarHint(
                name=self._get_env_key(field),
                is_set=self._get_env_value(field) is not None,
            )
            # Global hint
            hints[f"global_{field.lower()}"] = EnvVarHint(
                name=f"KOLLAB_{field}",
                is_set=self._get_global_env_value(field) is not None,
            )
        return hints

    def get_provider(self) -> str:
        """Get provider, checking env var first. OPTIONAL field (default: openai).

        Supported values: openai, anthropic, azure_openai, gemini, openai_responses, openrouter, custom
        """
        env_val = self._get_env_value("PROVIDER")
        if env_val:
            return env_val.lower()
        global_val = self._get_global_env_value("PROVIDER")
        if global_val:
            return global_val.lower()
        return self.provider or "openai"

    def get_effort_provider(self, *, migrate_plaintext: bool = True) -> str:
        """``get_provider()`` with ``auto`` resolved to the provider requests use."""
        provider = self.get_provider()
        if provider != "auto":
            return provider
        return resolve_effort_provider(
            provider,
            self.get_api_key(migrate_plaintext=migrate_plaintext),
            self.get_endpoint(),
        )

    def get_provider_type(self) -> str:
        """
        Get provider type from profile.

        Returns:
            Provider type string from the profile's provider field.
            (Uses get_provider() which checks env var first.)
        """
        return self.get_provider()

    def to_dict(self) -> Dict[str, Any]:
        """Convert profile to dictionary representation.

        Always uses provider format (all profiles must have provider field).
        Uses getter methods to resolve env var overrides.
        """
        result = {
            "name": self.name,
            "provider": self.get_provider(),
            "model": self.get_model(),
            "temperature": self.get_temperature(),
            "max_tokens": self.get_max_tokens(),
            "timeout": self.get_timeout(),
            "description": self.description,
        }
        if self.get_provider() == "acp":
            result["command"] = list(self.command)
            if self.cwd:
                result["cwd"] = self.cwd
            if self.workspace:
                result["workspace"] = self.workspace
            if self.session_mode:
                result["session_mode"] = self.session_mode
            if self.pass_env:
                result["pass_env"] = list(self.pass_env)
            if self.env:
                result["env"] = dict(self.env)
            if self.install_guidance:
                result["install_guidance"] = self.install_guidance

        # Include api_key (resolved from env var if set)
        api_key = self.get_api_key()
        if api_key:
            result["api_key"] = api_key

        # Include base_url for custom providers
        base_url = self.get_endpoint()
        if base_url:
            result["base_url"] = base_url

        # Include optional fields
        top_p = self.get_top_p()
        if top_p is not None:
            result["top_p"] = top_p

        effort = self.get_effort()
        if effort:
            result["effort"] = effort

        if self.extra_headers:
            result["extra_headers"] = self.extra_headers
        if self.hidden_models:
            result["hidden_models"] = list(self.hidden_models)

        if self.api_key_invalidated:
            result["api_key_invalidated"] = True
        if self.api_key_env:
            result["api_key_env"] = self.api_key_env

        for field_name in (
            "context_window",
            "organization",
            "api_version",
            "azure_endpoint",
            "deployment_id",
            "http_referer",
            "x_title",
            "project_id",
            "location",
            "store_responses",
        ):
            value = getattr(self, field_name)
            if value is not None:
                result[field_name] = value

        # Feature flags
        result["streaming"] = self.get_streaming()
        result["supports_tools"] = self.get_supports_tools()
        result["supports_vision"] = declares_vision(
            self.get_model(), self.get_provider()
        )

        # Auth type (oauth profiles)
        if self.auth_type:
            result["auth_type"] = self.auth_type

        return result

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "LLMProfile":
        """
        Create profile from dictionary.

        Silently ignores unknown fields for forward compatibility.

        Args:
            name: Profile name
            data: Profile configuration dictionary (must have provider field)

        Returns:
            LLMProfile instance

        Raises:
            ValueError: If provider field is missing
        """
        # Provider field is required
        provider = data.get("provider")
        if not provider:
            raise ValueError(f"Profile '{name}' is missing required 'provider' field")
        command = data.get("command", ())
        pass_env = data.get("pass_env", ())
        if provider == "acp":
            if not isinstance(command, (list, tuple)) or not command or not all(
                isinstance(item, str) and item.strip() for item in command
            ):
                raise ValueError(f"ACP profile '{name}' requires a non-empty string command")
            if not isinstance(pass_env, (list, tuple)) or not all(
                isinstance(item, str) and item.strip() for item in pass_env
            ):
                raise ValueError(f"ACP profile '{name}' pass_env must be string names")
            for field_name in ("cwd", "workspace", "session_mode"):
                value = data.get(field_name, "")
                if value and not isinstance(value, str):
                    raise ValueError(f"ACP profile '{name}' {field_name} must be a string")
        else:
            command, pass_env = (), ()

        timeout = data.get("timeout", 0)
        if timeout is not None and (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)):
            logger.warning("Profile %r: invalid timeout; using provider default", name)
            timeout = 0

        return cls(
            name=name,
            provider=provider,
            command=tuple(command),
            cwd=data.get("cwd", "") if provider == "acp" else "",
            workspace=data.get("workspace", "") if provider == "acp" else "",
            pass_env=tuple(pass_env),
            session_mode=data.get("session_mode", "") if provider == "acp" else "",
            env={str(key): str(value) for key, value in (data.get("env") or {}).items()} if provider == "acp" else {},
            install_guidance=data.get("install_guidance", "") if provider == "acp" else "",
            api_key=data.get("api_key", ""),
            api_key_env=data.get("api_key_env", ""),
            model=data.get("model", ""),
            temperature=data.get("temperature", 0.7),
            max_tokens=data.get("max_tokens"),
            timeout=timeout,
            description=data.get("description", ""),
            extra_headers=data.get("extra_headers", {}),
            hidden_models=(
                tuple(m for m in data["hidden_models"] if isinstance(m, str) and m)
                if isinstance(data.get("hidden_models"), (list, tuple))
                else ()
            ),
            base_url=data.get("base_url", ""),
            top_p=data.get("top_p"),
            effort=data.get("effort", ""),
            streaming=data.get("streaming", True),
            supports_tools=data.get("supports_tools", True),
            auth_type=data.get("auth_type", ""),
            api_key_from_env=data.get("api_key_from_env", False),
            api_key_invalidated=data.get("api_key_invalidated", False),
            is_provisioned=data.get("is_provisioned", False),
            context_window=data.get("context_window"),
            organization=data.get("organization"),
            api_version=data.get("api_version"),
            azure_endpoint=data.get("azure_endpoint"),
            deployment_id=data.get("deployment_id"),
            http_referer=data.get("http_referer"),
            x_title=data.get("x_title"),
            project_id=data.get("project_id"),
            location=data.get("location"),
            store_responses=data.get("store_responses"),
        )


class ProfileManager:
    """
    Manages LLM configuration profiles.

    Features:
    - Built-in fallback profile (default)
    - User-defined profiles from config.json
    - Active profile switching
    - Adapter instantiation for profiles
    """

    # Standard provider env vars -> auto-profile defaults
    # Order matters: first match wins when multiple keys are set
    PROVIDER_ENV_MAP: List[Dict[str, Any]] = [
        {
            "env_var": "ANTHROPIC_API_KEY",
            "env_vars": ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"],
            "model_env": "ANTHROPIC_MODEL",
            "model_envs": ["ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL"],
            "provider": "anthropic",
            "model": "claude-sonnet-5",
            "profile_name": "anthropic-auto",
            "description": "Auto-detected from Anthropic-compatible env vars",
            "base_url_env": "ANTHROPIC_BASE_URL",
        },
        {
            "env_var": "OPENAI_API_KEY",
            "model_env": "OPENAI_MODEL",
            "provider": "openai",
            "model": openai_default_model(),
            "profile_name": "openai-auto",
            "description": "Auto-detected from OPENAI_API_KEY",
        },
        {
            "env_var": "AZURE_OPENAI_API_KEY",
            "model_env": "AZURE_OPENAI_MODEL",
            "provider": "azure_openai",
            # Azure serves models under a user-chosen deployment name, so this
            # is only a starting point -- AZURE_OPENAI_MODEL overrides it.
            "model": "gpt-5.6-terra",
            "profile_name": "azure-auto",
            "description": "Auto-detected from AZURE_OPENAI_API_KEY",
            "requires_env": "AZURE_OPENAI_ENDPOINT",
        },
        {
            "env_var": "GEMINI_API_KEY",
            "model_env": "GEMINI_MODEL",
            "provider": "gemini",
            "model": "gemini-3.6-flash",
            "profile_name": "gemini-auto",
            "description": "Auto-detected from GEMINI_API_KEY",
        },
        {
            "env_var": "OPENROUTER_API_KEY",
            "model_env": "OPENROUTER_MODEL",
            "provider": "openrouter",
            "model": "deepseek/deepseek-v3.2",
            "profile_name": "openrouter-auto",
            "description": "Auto-detected from OPENROUTER_API_KEY",
        },
        {
            "env_var": "XAI_API_KEY",
            "model_env": "XAI_MODEL",
            "provider": "custom",
            "model": "grok-4-1-fast-reasoning",
            "base_url": "https://api.x.ai/v1",
            "profile_name": "xai-auto",
            "description": "Auto-detected from XAI_API_KEY",
        },
        {
            "env_var": "ZAI_API_KEY",
            "model_env": "ZAI_MODEL",
            "provider": "custom",
            "model": "glm-5",
            "base_url": "https://api.z.ai/api/paas/v4",
            "profile_name": "zai-auto",
            "description": "Auto-detected from ZAI_API_KEY",
        },
        {
            "env_var": "MOONSHOT_API_KEY",
            "model_env": "MOONSHOT_MODEL",
            "provider": "custom",
            "model": "kimi-k2.5",
            "base_url": "https://api.moonshot.ai/v1",
            "profile_name": "kimi-auto",
            "description": "Auto-detected from MOONSHOT_API_KEY",
        },
    ]

    # Keep only the runtime fallback as a built-in. Provider-specific profiles
    # are created by /setup; they are user configuration, not templates to
    # expose or mutate from the profile manager.
    DEFAULT_PROFILES: Dict[str, Dict[str, Any]] = {
        "default": {
            "provider": "auto",
            "model": "",
            "temperature": 0.7,
            "description": "Auto-detect from env vars, fallback to local LLM",
        },
        "claude-code": {
            "provider": "acp",
            "command": ["claude-agent-acp"],
            "description": "Claude Code over ACP",
            "install_guidance": (
                "Install with: npm install --prefix "
                "~/.local/share/kollab/acp-adapters/claude-0.119.2 --no-save "
                "@agentclientprotocol/claude-agent-acp@0.119.2"
            ),
        },
        "codex-cli": {
            "provider": "acp",
            "command": ["codex-acp"],
            "description": "Codex over ACP",
            "install_guidance": (
                "Install with: npm install --prefix "
                "~/.local/share/kollab/acp-adapters/codex-2.5.0 --no-save "
                "@agentclientprotocol/codex-acp@2.5.0"
            ),
        },
    }

    # The project config file that kept its older copy of the last saved profile (#3604).
    folder_kept_old: Optional[Path] = None

    def __init__(
        self,
        config=None,
        cli_profile: Optional[str] = None,
        local_folder: Optional[Path] = None,
    ):
        """
        Initialize profile manager.

        Args:
            config: Configuration object with get() method
            cli_profile: CLI --llm override (auto-detected profiles are
                registered but never activated over it)
            local_folder: another folder whose own ``.kollab`` local layer
                overrides the shared ones when reading profiles (the web UI
                lists the chosen workspace). None is this process's
                working directory.
        """
        self.config = config
        self._local_folder = local_folder
        self._profiles: Dict[str, LLMProfile] = {}
        self._invalid_profile_errors: Dict[str, str] = {}
        self._active_profile_name: str = "default"
        # Treat a CLI --llm selection as "explicitly set" so the
        # oauth auto-activation path below won't override it. The actual
        # activation happens later via set_active_profile(cli_profile)
        # in application.py __init__.
        self._profile_explicitly_set: bool = bool(cli_profile)
        self._is_auto_detected: bool = False
        self._auto_detected_source: Optional[str] = None
        self._load_profiles()

        # Always register OAuth profiles -- they're discoverable via the
        # token file regardless of whether the user asked for one. The
        # auto-activation guard inside _detect_oauth_provider checks
        # _profile_explicitly_set (which we just flipped to True above
        # when cli_profile is set) so it won't clobber a CLI selection.
        # Env detection follows the same rule: it always registers its
        # ephemeral profiles and only activates one when nothing was
        # explicitly selected, so `--llm anthropic-auto` can resolve.
        #
        # Bug history: both detections were once gated behind
        # `not cli_profile`, which meant `--llm openai-oauth` (and later
        # `--llm anthropic-auto`) skipped registration -- the profile did
        # not exist in the registry, set_active_profile fell back to
        # "default", and the explicit flag was silently ignored.
        self._detect_oauth_provider()

        # Now that oauth profiles are registered, apply the persisted
        # active_profile from config. Previously _load_profiles tried to
        # apply it directly but oauth profiles weren't registered yet,
        # so "openai-oauth" in active_profile was silently dropped and
        # env detection won the race.
        self._apply_pending_active_profile()

        self._detect_env_provider()
        self._load_profile_runtime_state()
        # Note: Default profile initialization is now handled by config_utils.initialize_config()
        # which runs earlier in app startup and creates global/local config with profiles

    def reload(self) -> None:
        """Reload profiles from config file.

        Order matches __init__: load files, register oauth, apply the
        persisted active_profile (which may BE an oauth profile), then
        env detection. The persisted active_profile must be applied
        AFTER oauth registration so oauth-only profile names resolve.
        """
        self._profiles.clear()
        self._is_auto_detected = False
        self._auto_detected_source = None
        self._load_profiles()
        self._detect_oauth_provider()
        self._apply_pending_active_profile()
        self._detect_env_provider()
        self._load_profile_runtime_state()
        logger.info("Profiles reloaded from config")

    def as_saved(self) -> "ProfileManager":
        """The profiles as the config has them now. Nothing this manager holds changes."""
        return ProfileManager(self.config, local_folder=self._local_folder)

    def hold_profile(self, profile: LLMProfile) -> None:
        """Use this version of a profile from now on, in memory only."""
        self._profiles[profile.name] = profile

    def saved_profile_names(self) -> set[str]:
        """Names currently saved in the shared and project configs."""
        names: set[str] = set()
        for path in self._profile_runtime_config_paths():
            data = self._read_profile_runtime_config(path)
            profiles = self._profile_runtime_llm_config(data or {}).get("profiles")
            if isinstance(profiles, dict):
                names.update(profiles)
        return names

    def _profile_runtime_config_paths(self) -> tuple[Path, Optional[Path]]:
        """Return the shared and selected workspace config paths."""
        global_path = get_existing_global_config_path()
        if not global_path.exists():
            global_path = get_global_config_path()
        local_path = next(
            (
                path
                for path in get_local_config_path_candidates(self._local_folder)
                if path.exists()
            ),
            get_local_config_path() if self._local_folder is None else None,
        )
        return global_path, local_path

    @staticmethod
    def _read_profile_runtime_config(path: Optional[Path]) -> Optional[Dict[str, Any]]:
        if path is None or not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning(
                "Unable to read profile runtime state (%s)", type(exc).__name__
            )
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _profile_runtime_llm_config(data: Dict[str, Any]) -> Dict[str, Any]:
        kollabor = data.get("kollabor")
        if not isinstance(kollabor, dict):
            return {}
        llm = kollabor.get("llm")
        return llm if isinstance(llm, dict) else {}

    def _load_profile_runtime_state(self) -> None:
        global_path, local_path = self._profile_runtime_config_paths()
        global_data = self._read_profile_runtime_config(global_path) or {}
        local_data = self._read_profile_runtime_config(local_path) or {}
        global_llm = self._profile_runtime_llm_config(global_data)
        local_llm = self._profile_runtime_llm_config(local_data)
        global_state = global_llm.get("profile_state")
        local_state = local_llm.get("profile_state")
        local_profiles = local_llm.get("profiles")
        if not isinstance(global_state, dict):
            global_state = {}
        if not isinstance(local_state, dict):
            local_state = {}
        if not isinstance(local_profiles, dict):
            local_profiles = {}

        for name, profile in self._profiles.items():
            profile.last_completed_turn = None
            profile.unsupported_models = {}
            state_map = local_state if name in local_profiles else global_state
            state = state_map.get(name)
            if not isinstance(state, dict):
                continue

            completed = state.get("last_completed_turn")
            if isinstance(completed, dict):
                model = completed.get("model")
                effort = completed.get("effort")
                completed_at = completed.get("completed_at")
                if (
                    isinstance(model, str)
                    and model.strip()
                    and isinstance(effort, str)
                    and isinstance(completed_at, str)
                    and completed_at.strip()
                ):
                    profile.last_completed_turn = {
                        "model": model,
                        "effort": effort,
                        "completed_at": completed_at,
                    }

            unsupported = state.get("unsupported_models")
            if isinstance(unsupported, dict):
                for model, revision in unsupported.items():
                    if (
                        not isinstance(model, str)
                        or not model.strip()
                        or not isinstance(revision, (int, float))
                        or isinstance(revision, bool)
                    ):
                        continue
                    try:
                        revision_value = float(revision)
                    except (OverflowError, ValueError):
                        continue
                    if math.isfinite(revision_value) and revision_value >= 0:
                        profile.unsupported_models[model] = revision_value

    def _persist_profile_runtime_state(self, profile_name: str) -> bool:
        profile = self._profiles.get(profile_name)
        if profile is None:
            return False

        global_path, local_path = self._profile_runtime_config_paths()
        local_data = self._read_profile_runtime_config(local_path) or {}
        local_profiles = self._profile_runtime_llm_config(local_data).get("profiles")
        if (
            local_path is not None
            and isinstance(local_profiles, dict)
            and profile_name in local_profiles
        ):
            path = local_path
        else:
            path = global_path

        try:
            lock_path = path.with_name(f"{path.name}.lock")
            with locked_file(lock_path, private=True):
                # Read the current bytes only after taking the shared config lock;
                # profile state shares this file with settings and profile writers.
                data = self._read_profile_runtime_config(path)
                if data is None:
                    return False
                kollabor = data.setdefault("kollabor", {})
                if not isinstance(kollabor, dict):
                    return False
                llm = kollabor.setdefault("llm", {})
                if not isinstance(llm, dict):
                    return False
                profile_state = llm.setdefault("profile_state", {})
                if not isinstance(profile_state, dict):
                    return False

                state: Dict[str, Any] = {}
                if profile.last_completed_turn:
                    state["last_completed_turn"] = dict(profile.last_completed_turn)
                if profile.unsupported_models:
                    state["unsupported_models"] = dict(profile.unsupported_models)
                if state:
                    profile_state[profile_name] = state
                else:
                    profile_state.pop(profile_name, None)
                if not profile_state:
                    llm.pop("profile_state", None)

                write_text_atomic(
                    path, json.dumps(data, indent=2, ensure_ascii=False) + "\n"
                )
        except Exception as exc:
            logger.warning(
                "Unable to persist profile runtime state (%s)", type(exc).__name__
            )
            return False
        return True

    def record_completed_turn(
        self,
        profile_name: str,
        model: str,
        effort: str,
        *,
        completed_at: Optional[str] = None,
    ) -> bool:
        profile = self._profiles.get(profile_name)
        if profile is None or not isinstance(model, str) or not model.strip():
            return False
        completed_at = completed_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        profile.last_completed_turn = {
            "model": model,
            "effort": effort if isinstance(effort, str) else "",
            "completed_at": completed_at,
        }
        return self._persist_profile_runtime_state(profile_name)

    def mark_model_unsupported(self, profile_name: str, model: str) -> bool:
        profile = self._profiles.get(profile_name)
        if profile is None or not isinstance(model, str) or not model.strip():
            return False
        from kollabor_ai.model_catalog import cached_provider_models_updated_at

        revision = cached_provider_models_updated_at(profile, max_age=float("inf"))
        if not math.isfinite(revision) or revision < 0:
            revision = 0.0
        profile.unsupported_models[model] = float(revision)
        return self._persist_profile_runtime_state(profile_name)

    def get_unavailable_models(self, profile_name: str) -> List[str]:
        profile = self._profiles.get(profile_name)
        if profile is None or not profile.unsupported_models:
            return []
        from kollabor_ai.model_catalog import (
            cached_provider_models,
            cached_provider_models_updated_at,
        )

        catalog = cached_provider_models(profile, max_age=float("inf"))
        revision = cached_provider_models_updated_at(profile, max_age=float("inf"))
        available = {
            str(entry.get("id"))
            for entry in catalog
            if isinstance(entry, dict) and entry.get("id")
        }
        changed = False
        for model, failed_revision in list(profile.unsupported_models.items()):
            if revision > failed_revision and model in available:
                del profile.unsupported_models[model]
                changed = True
        if changed:
            self._persist_profile_runtime_state(profile_name)
        return sorted(profile.unsupported_models)

    @property
    def is_auto_detected(self) -> bool:
        """True if the active profile was auto-detected from a provider env var."""
        return self._is_auto_detected

    @property
    def auto_detected_source(self) -> Optional[str]:
        """The env var name that triggered auto-detection, or None."""
        return self._auto_detected_source

    @staticmethod
    def _provider_env_names(provider_info: Dict[str, Any]) -> List[str]:
        """Return provider API key env var names in priority order."""
        names = provider_info.get("env_vars")
        if names:
            return list(names)
        env_var = provider_info.get("env_var")
        return [env_var] if env_var else []

    @staticmethod
    def _provider_model_env_names(provider_info: Dict[str, Any]) -> List[str]:
        """Return provider model env var names in priority order."""
        names = provider_info.get("model_envs")
        if names:
            return list(names)
        model_env = provider_info.get("model_env")
        return [model_env] if model_env else []

    @staticmethod
    def _first_set_env(names: List[str]) -> tuple[Optional[str], str]:
        """Return the first non-empty env var from names."""
        for name in names:
            value = os.environ.get(name, "").strip()
            if value:
                return name, value
        return None, ""

    def _detect_env_provider(self) -> None:
        """Auto-detect LLM providers from standard env vars.

        Registers an ephemeral auto-profile for EVERY provider env var
        found in the environment, so users can pick any of them via
        /profile set. The first match (in PROVIDER_ENV_MAP priority
        order) is also auto-activated, but only when no profile has
        been explicitly selected (CLI flag or persisted config).

        Guard conditions (all must pass to do anything):
          - KOLLAB_NO_AUTO_DETECT not set
          - config kollabor.llm.auto_detect_provider is true (default)
          - KOLLAB_MODEL not set (global overrides handle that case)
        """
        # Guard: opt-out env var
        if os.environ.get("KOLLAB_NO_AUTO_DETECT"):
            logger.debug("Auto-detect skipped: KOLLAB_NO_AUTO_DETECT is set")
            return

        # Guard: config opt-out
        if self.config:
            auto_detect = self.config.get("kollabor.llm.auto_detect_provider", True)
            if not auto_detect:
                logger.debug("Auto-detect skipped: auto_detect_provider is false")
                return

        # Guard: KOLLAB_MODEL is set (global overrides apply instead)
        if os.environ.get("KOLLAB_MODEL", "").strip():
            logger.debug("Auto-detect skipped: KOLLAB_MODEL is set")
            return

        # Scan all provider env vars. Register each match as a profile
        # so /profile list shows them; only activate the first one when
        # nothing else is already selected.
        first_registered: Optional[str] = None
        first_registered_env: Optional[str] = None

        for provider_info in self.PROVIDER_ENV_MAP:
            env_var, api_key = self._first_set_env(
                self._provider_env_names(provider_info)
            )
            if not api_key:
                continue

            # Check required companion env vars (e.g., Azure needs endpoint)
            requires_env = provider_info.get("requires_env")
            if requires_env and not os.environ.get(requires_env, "").strip():
                logger.debug(
                    f"Auto-detect skipped {env_var}: required {requires_env} not set"
                )
                continue

            # Build auto-profile
            profile_name = provider_info["profile_name"]
            model_env, model = self._first_set_env(
                self._provider_model_env_names(provider_info)
            )
            model = model or provider_info["model"]
            profile_data = {
                "provider": provider_info["provider"],
                "model": model,
                "api_key": api_key,
                "description": provider_info.get(
                    "description",
                    f"Auto-detected from {env_var}",
                ),
            }
            if api_key:
                profile_data["api_key_from_env"] = True

            # Azure needs base_url from AZURE_OPENAI_ENDPOINT
            if requires_env and provider_info["provider"] == "azure_openai":
                profile_data["base_url"] = os.environ.get(requires_env, "").strip()

            # Openrouter uses a known base_url
            if provider_info["provider"] == "openrouter":
                profile_data["base_url"] = "https://openrouter.ai/api/v1"

            # Pass through base_url from provider info (xAI, Z.AI, Kimi, etc.)
            if "base_url" in provider_info:
                profile_data["base_url"] = provider_info["base_url"]

            # Optional per-provider base_url env var override
            # (e.g. ANTHROPIC_BASE_URL for proxies / self-hosted gateways)
            base_url_env = provider_info.get("base_url_env")
            if base_url_env:
                override = os.environ.get(base_url_env, "").strip()
                if override:
                    profile_data["base_url"] = override

            # Register ephemeral profile (don't persist). Skip if a
            # user-defined profile with the same name already exists --
            # their config wins.
            if profile_name in self._profiles:
                if first_registered is None:
                    first_registered = profile_name
                    first_registered_env = env_var
                logger.debug(
                    f"Auto-detect: {profile_name} already in registry, using existing profile as env-detected candidate"
                )
                continue

            profile = LLMProfile.from_dict(profile_name, profile_data)
            self._profiles[profile_name] = profile
            logger.info(
                f"Registered auto-profile from {env_var}: {profile_name} ({model})"
            )

            if first_registered is None:
                first_registered = profile_name
                first_registered_env = env_var

        if first_registered is None:
            logger.debug("Auto-detect: no provider env vars found")
            return

        # Only auto-activate when the user hasn't made a real selection
        # (CLI flag or persisted non-default active_profile). A persisted
        # "default" profile still means provider=auto and should respect
        # provider env vars such as OPENROUTER_API_KEY.
        if self._profile_explicitly_set:
            logger.debug(
                "Auto-detect: registered profiles but skipping activation (profile explicitly set by user)"
            )
            return

        self._active_profile_name = first_registered
        self._is_auto_detected = True
        self._auto_detected_source = first_registered_env
        logger.info(
            f"Auto-detected provider from {first_registered_env}: profile={first_registered}"
        )

    def _detect_oauth_provider(self) -> None:
        """Register OAuth profiles from stored tokens.

        Always registers the oauth profile if valid tokens exist,
        so it appears in /profile list. Only auto-activates if no
        other profile was already detected or explicitly set.

        ChatGPT OAuth tokens are used against chatgpt.com/backend-api/codex
        (NOT api.openai.com). The raw OIDC access_token works as Bearer
        on the ChatGPT backend, with ChatGPT-Account-Id header.
        """
        # Check for stored OAuth tokens (file-based, no async needed)
        try:
            import json

            from kollabor_ai.oauth.openai_oauth import (
                CODEX_API_BASE_URL,
                OAuthTokens,
            )
            from kollabor_ai.oauth.token_storage import OAuthTokenStorage

            storage = OAuthTokenStorage()
            token_path = storage._token_path("openai")

            if not token_path.exists():
                logger.debug("OAuth detect: no stored OpenAI tokens")
                return

            try:
                raw = token_path.read_text(encoding="utf-8")
                data = json.loads(raw)
                tokens = OAuthTokens.from_dict(data)
            except (json.JSONDecodeError, KeyError, OSError) as e:
                logger.debug(f"OAuth detect: corrupt token file: {e}")
                return

            if tokens.is_expired and not tokens.refresh_token:
                logger.debug("OAuth detect: tokens expired, no refresh token")
                return

            # Build extra headers for ChatGPT backend API
            extra_headers = {
                "originator": "kollab",
            }
            if tokens.account_id:
                extra_headers["ChatGPT-Account-Id"] = tokens.account_id

            # Register or update the oauth profile
            # If user already saved customizations (model, temp, etc.) via
            # /profile edit + Ctrl+S, those are loaded by _load_profiles()
            # and we must NOT overwrite them -- only refresh auth fields.
            profile_name = "openai-oauth"
            existing = self._profiles.get(profile_name)

            if existing:
                # Profile was loaded from config -- only refresh OAuth fields
                existing.api_key = tokens.access_token
                existing.extra_headers = extra_headers
                existing.auth_type = "oauth"
                existing.api_key_invalidated = False
                # Ensure provider and base_url stay correct for OAuth
                existing.provider = existing.provider or "openai_responses"
                existing.base_url = existing.base_url or CODEX_API_BASE_URL
                logger.info(
                    f"Refreshed OAuth tokens for existing profile: {profile_name}"
                )
            else:
                # No saved profile -- create fresh with defaults
                profile = LLMProfile(
                    name=profile_name,
                    provider="openai_responses",
                    # Must be a slug the codex backend actually serves (see
                    # query_codex_model_details); bare "gpt-5.6" is not one.
                    model=openai_default_model(),
                    api_key=tokens.access_token,
                    base_url=CODEX_API_BASE_URL,
                    extra_headers=extra_headers,
                    description="OpenAI OAuth (ChatGPT account)",
                    temperature=0.7,
                    auth_type="oauth",
                )
                self._profiles[profile_name] = profile
                logger.info(f"Registered new OAuth profile: {profile_name}")

            # Auto-activate only if nothing else is set
            if (
                not self._is_auto_detected
                and not self._profile_explicitly_set
                and not os.environ.get("KOLLAB_MODEL", "").strip()
            ):
                self._active_profile_name = profile_name
                self._is_auto_detected = True
                self._auto_detected_source = "oauth:openai"
                logger.info(f"Auto-activated OAuth profile: {profile_name}")

        except ImportError:
            logger.debug("OAuth detect: oauth module not available")
        except Exception as e:
            logger.debug(f"OAuth detect failed: {e}")

    @property
    def is_oauth_profile(self) -> bool:
        """True if the active profile was auto-detected from OAuth tokens."""
        return self._auto_detected_source == "oauth:openai"

    def _load_profiles(self) -> None:
        """Load profiles from defaults and config file.

        Reads directly from config FILE (not cached config object) to ensure
        we always get the latest saved values.

        Stores the persisted active_profile name on self for later
        application. It's NOT applied here because oauth-registered
        profiles like "openai-oauth" aren't in self._profiles yet --
        _detect_oauth_provider runs AFTER _load_profiles. The init path
        applies self._pending_active_profile after detection finishes.
        """
        # Start with built-in defaults
        for name, data in self.DEFAULT_PROFILES.items():
            self._profiles[name] = LLMProfile.from_dict(name, data)

        # Read profiles directly from config file (not cached config object)
        # This ensures we get the latest saved values after save_profile_values_to_config
        user_profiles, active_profile, default_profile = self._read_profiles_from_file()

        self._invalid_profile_errors = {}
        if user_profiles is not None and not isinstance(user_profiles, dict):
            reason = "profile configuration must be an object"
            self._invalid_profile_errors["<profiles>"] = reason
            logger.warning("Skipping invalid LLM profiles: %s", reason)
            user_profiles = {}

        for name, data in (user_profiles or {}).items():
            # Control characters are refused: plugin secrets are stored under names that start with one (#2357).
            if not isinstance(name, str) or not name.strip() or not name.isprintable():
                invalid_name = (
                    name if isinstance(name, str) and name.strip() else "<blank-name>"
                )
                reason = "profile name must be a non-empty string"
                self._invalid_profile_errors[str(invalid_name)] = reason
                logger.warning("Skipping invalid LLM profile: %s", reason)
                continue
            if not isinstance(data, dict):
                reason = "profile configuration must be an object"
                self._invalid_profile_errors[name] = reason
                logger.warning("Skipping invalid LLM profile %r: %s", name, reason)
                continue
            try:
                profile = LLMProfile.from_dict(name, data)
            except Exception as exc:
                reason = _safe_profile_load_diagnostic(data, exc)
                self._invalid_profile_errors[name] = reason
                logger.warning("Skipping invalid LLM profile %r: %s", name, reason)
                continue

            self._profiles[name] = profile
            self._invalid_profile_errors.pop(name, None)
            logger.debug(f"Loaded user profile: {name}")

        # Heal persisted auto-profiles: if a user-saved profile shares a
        # name with an auto-profile entry (e.g. "openrouter-auto") and the
        # provider env var is set in the environment, inject the env key
        # at load time. This recovers from older bugs that persisted masked
        # api_key values, and makes rotating the env var Just Work.
        for provider_info in self.PROVIDER_ENV_MAP:
            profile_name = provider_info["profile_name"]
            loaded = self._profiles.get(profile_name)
            if loaded is None:
                continue

            _, env_api_key = self._first_set_env(
                self._provider_env_names(provider_info)
            )
            if env_api_key:
                loaded.api_key = env_api_key
                loaded.api_key_from_env = True

            _, env_model = self._first_set_env(
                self._provider_model_env_names(provider_info)
            )
            if env_model:
                loaded.model = env_model
            elif env_api_key:
                loaded.model = provider_info["model"]

            base_url_env = provider_info.get("base_url_env")
            if base_url_env:
                env_base_url = os.environ.get(base_url_env, "").strip()
                if env_base_url:
                    loaded.base_url = env_base_url

        # Stash the persisted active_profile name so the init path can
        # apply it AFTER oauth detection registers oauth-only profiles.
        # We don't touch self._active_profile_name here -- it stays at
        # "default" until _apply_pending_active_profile runs.
        self._pending_active_profile: Optional[str] = active_profile
        self._pending_default_profile: Optional[str] = default_profile

        logger.info(
            f"Loaded {len(self._profiles)} profiles (pending active: {active_profile or 'default'})"
        )

    def _apply_pending_active_profile(self) -> None:
        """Activate the persisted active_profile saved by _load_profiles.

        Runs AFTER _detect_oauth_provider so oauth-registered profiles
        like "openai-oauth" are present in self._profiles when we check
        whether to activate them. This fixes the bug where the persisted
        active_profile was silently dropped because oauth detection
        hadn't registered the profile yet at _load_profiles time.
        """
        active = getattr(self, "_pending_active_profile", None)
        default = getattr(self, "_pending_default_profile", None)

        active_found = bool(active and active in self._profiles)
        default_found = bool(
            default and default != "default" and default in self._profiles
        )

        if active and not active_found:
            logger.warning(
                "Persisted active profile %r not found in registry", active
            )
        if default and default != "default" and not default_found:
            logger.warning(
                "Persisted default profile %r not found in registry", default
            )

        if active_found:
            self._active_profile_name = active
            if active != "default":
                self._profile_explicitly_set = True
            logger.info(f"Activated persisted profile: {active}")
        elif default_found:
            self._active_profile_name = default
            self._profile_explicitly_set = True
            logger.info(f"Activated persisted default profile: {default}")

    def _read_profiles_from_file(self) -> tuple:
        """Read profiles from global and local config files.

        Local config overrides global config when both exist.

        Returns:
            Tuple of (profiles_dict, active_profile, default_profile)
        """

        def _read_config(path: Path) -> Dict[str, Any]:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except Exception as e:
                logger.warning(f"Failed to read config from {path}: {e}")
                return {}

        global_profiles: Dict[str, Any] = {}
        local_profiles: Dict[str, Any] = {}
        active = None
        default = "default"

        global_config = get_existing_global_config_path()
        if global_config.exists():
            config_data = _read_config(global_config)
            llm_config = config_data.get("kollabor", {}).get("llm", {})
            global_profiles = llm_config.get("profiles", {}) or {}
            active = llm_config.get("active_profile") or active
            _dp = llm_config.get("default_profile", default)
            default = _dp.get("name") if isinstance(_dp, dict) else _dp
            if global_profiles:
                logger.debug(f"Loaded profiles from: {global_config}")

        local_config = next(
            (
                path
                for path in get_local_config_path_candidates(self._local_folder)
                if path.exists()
            ),
            # A chosen folder with no own config reads no local layer: falling
            # back to this engine folder's own config would list its private
            # profiles for the chosen workspace (#972). None keeps today's
            # behavior for the engine's own folder.
            get_local_config_path() if self._local_folder is None else None,
        )
        if local_config and local_config.exists():
            config_data = _read_config(local_config)
            llm_config = config_data.get("kollabor", {}).get("llm", {})
            local_profiles = llm_config.get("profiles", {}) or {}
            # Local overrides global for active/default if present
            if llm_config.get("active_profile"):
                active = llm_config.get("active_profile")
            if llm_config.get("default_profile"):
                _dp_local = llm_config.get("default_profile")
                default = (
                    _dp_local.get("name") if isinstance(_dp_local, dict) else _dp_local
                )
            if local_profiles:
                logger.debug(f"Loaded profiles from: {local_config}")

        if global_profiles or local_profiles:
            merged_profiles = {**global_profiles, **local_profiles}
        elif self.config:
            # Fallback to config object if config files are unavailable.
            merged_profiles = self.config.get("kollabor.llm.profiles", {})
            active = self.config.get("kollabor.llm.active_profile")
            default = self.config.get("kollabor.llm.default_profile", "default")
        else:
            merged_profiles = {}

        if not isinstance(merged_profiles, dict):
            merged_profiles = {}
        if active is not None and not isinstance(active, str):
            logger.warning("Invalid active_profile; using the default profile")
            active = None
        if default is not None and not isinstance(default, str):
            logger.warning("Invalid default_profile; using the default profile")
            default = "default"
        return self._add_provisioned_profiles(merged_profiles), active, default

    @staticmethod
    def _add_provisioned_profiles(profiles: Dict[str, Any]) -> Dict[str, Any]:
        """Overlay installed profiles without shadowing user config profiles."""
        try:
            from kollabor_config.provisioned_state import ProvisionedStateFile

            state = ProvisionedStateFile().read()
        except Exception as exc:
            logger.warning("Could not read private provisioned profiles: %s", exc)
            return profiles

        merged = dict(profiles)
        for enrollment_id in sorted(state["installs"]):
            record = state["installs"][enrollment_id]
            provisioned = record["profile"]
            if provisioned is None or record["profile_disabled"]:
                continue
            profile_name = provisioned["name"]
            if profile_name in merged:
                continue

            profile_data = dict(provisioned)
            profile_data.update(record["profile_overrides"])
            profile_data["is_provisioned"] = True
            if profile_data.get("auth_type") == "oauth":
                token_set = None
                if not record["oauth_tokens_disabled"]:
                    for credential in record["credentials"]:
                        if (
                            credential["profile_name"] == profile_name
                            and credential["category"]
                            == "provider:openai:oauth_tokens"
                        ):
                            token_set = record["oauth_tokens_override"] or credential[
                                "secret"
                            ]
                            break
                profile_data["api_key"] = (
                    token_set["access_token"] if token_set is not None else ""
                )
                if token_set is not None:
                    headers = {"originator": "kollab"}
                    if token_set.get("account_id"):
                        headers["ChatGPT-Account-Id"] = token_set["account_id"]
                    profile_data["extra_headers"] = headers
            elif profile_data.get("auth_type") == "api_key":
                if record["api_key_disabled"]:
                    profile_data["api_key"] = ""
                elif record["api_key_override"] is not None:
                    profile_data["api_key"] = record["api_key_override"]
                else:
                    for credential in record["credentials"]:
                        if (
                            credential["profile_name"] == profile_name
                            and credential["category"].endswith(":api_key")
                        ):
                            profile_data["api_key"] = credential["secret"]
                            break
            merged[profile_name] = profile_data
        return merged

    @staticmethod
    def _persist_provisioned_profile(
        profile: LLMProfile,
        *,
        api_key_update: str | object = _NO_API_KEY_UPDATE,
    ) -> bool:
        """Save profile edits only to the private enrollment overlay."""
        from kollabor_config.provisioned_state import ProvisionedStateFile

        preferences = {
            "model": profile.model,
            "temperature": profile.temperature,
            "max_tokens": profile.max_tokens,
            "timeout": profile.timeout,
            "description": profile.description,
            "extra_headers": dict(profile.extra_headers),
            "hidden_models": list(profile.hidden_models),
            "base_url": profile.base_url or None,
            "top_p": profile.top_p,
            "effort": profile.effort or None,
            "streaming": profile.streaming,
            "supports_tools": profile.supports_tools,
            "context_window": profile.context_window,
            "organization": profile.organization,
            "api_version": profile.api_version,
            "azure_endpoint": profile.azure_endpoint,
            "deployment_id": profile.deployment_id,
            "http_referer": profile.http_referer,
            "x_title": profile.x_title,
            "project_id": profile.project_id,
            "location": profile.location,
            "store_responses": profile.store_responses,
        }
        try:
            state_file = ProvisionedStateFile()
            if api_key_update is _NO_API_KEY_UPDATE:
                return state_file.update_profile_preferences(profile.name, preferences)
            return state_file.update_profile_preferences(
                profile.name, preferences, api_key_update=api_key_update
            )
        except Exception:
            # State validation errors must not print private credential values.
            logger.error("Could not save private provisioned profile changes")
            return False

    @staticmethod
    def _disable_provisioned_profile(name: str) -> bool:
        from kollabor_config.provisioned_state import ProvisionedStateFile

        try:
            return ProvisionedStateFile().disable_profile(name)
        except Exception:
            logger.error("Could not remove private provisioned profile")
            return False

    def get_profile(self, name: str) -> Optional[LLMProfile]:
        """
        Get a profile by name.

        Args:
            name: Profile name

        Returns:
            LLMProfile or None if not found
        """
        return self._profiles.get(name)

    def get_active_profile(self) -> LLMProfile:
        """
        Get the currently active profile.

        Returns:
            Active LLMProfile (falls back to "default" if needed)
        """
        profile = self._profiles.get(self._active_profile_name)
        if not profile:
            logger.warning(
                f"Active profile '{self._active_profile_name}' not found, falling back to 'default'"
            )
            profile = self._profiles.get("default")
            if not profile:
                # Create minimal default profile
                profile = LLMProfile(
                    name="default",
                    provider="custom",
                    base_url="http://localhost:1234",
                    model="default",
                )
        return profile

    def set_active_profile(
        self,
        name: str,
        persist: bool = True,
        *,
        log_not_found: bool = True,
    ) -> bool:
        """
        Set the active profile.

        If profile doesn't exist but env vars are set (KOLLAB_{NAME}_MODEL),
        auto-creates the profile from env vars.

        If profile exists AND env vars are set, env vars override only the fields
        they name; every other field keeps its stored value.

        Args:
            name: Profile name to activate
            persist: If True, save the selection to config for next startup
            log_not_found: If False, suppress the missing-profile error log

        Returns:
            True if successful, False if profile not found and can't be created
        """
        # Portable ACP profiles own their command and must not be replaced by
        # native model env synthesis (for example KOLLAB_CLAUDE_CODE_MODEL).
        existing = self._profiles.get(name)
        if existing is not None and existing.provider == "acp":
            logger.debug("Preserving ACP profile '%s' over model env overrides", name)
        elif self._try_create_profile_from_env(name):
            logger.info(f"Profile '{name}' loaded from environment variables")
        elif name not in self._profiles:
            if log_not_found:
                logger.error(f"Profile not found: {name}")
            return False

        old_profile = self._active_profile_name
        self._active_profile_name = name
        logger.info(f"Switched profile: {old_profile} -> {name}")

        # Persist to config so it survives restart
        if persist:
            self._save_active_profile_to_config(name)

        return True

    def _try_create_profile_from_env(self, name: str) -> bool:
        """
        Try to create a profile from environment variables.

        Looks for KOLLAB_{NAME}_* env vars and creates profile if found.
        Required: at least MODEL must be set.

        Supported env vars:
            KOLLAB_{NAME}_MODEL          - Model name (required)
            KOLLAB_{NAME}_PROVIDER       - Provider type (default: custom)
            KOLLAB_{NAME}_BASE_URL       - API endpoint URL
            KOLLAB_{NAME}_API_KEY        - API key/token
            KOLLAB_{NAME}_MAX_TOKENS     - Max tokens (integer)
            KOLLAB_{NAME}_TEMPERATURE    - Temperature (float, 0.0-2.0)
            KOLLAB_{NAME}_TIMEOUT        - Timeout in seconds (integer)
            KOLLAB_{NAME}_TOP_P          - Nucleus sampling (float, 0.0-1.0)
            KOLLAB_{NAME}_EFFORT         - Reasoning effort (low..max, ultra)
            KOLLAB_{NAME}_STREAMING      - Enable streaming (true/false)
            KOLLAB_{NAME}_SUPPORTS_TOOLS - Enable tool calling (true/false)
            KOLLAB_{NAME}_DESCRIPTION    - Human-readable description
            KOLLAB_{NAME}_EXTRA_HEADERS  - JSON object of extra headers
            KOLLAB_{NAME}_AZURE_ENDPOINT - Azure OpenAI resource URL
            KOLLAB_{NAME}_API_VERSION    - Azure OpenAI or Anthropic API version
            KOLLAB_{NAME}_DEPLOYMENT_ID  - Azure OpenAI deployment name

        Args:
            name: Profile name to create

        Returns:
            True if profile was created successfully
        """
        import os
        import re

        # Normalize name for env var lookup
        name_normalized = re.sub(r"[^a-zA-Z0-9]", "_", name.strip()).upper()
        prefix = f"KOLLAB_{name_normalized}_"

        # Check for required field (MODEL)
        model = os.environ.get(f"{prefix}MODEL", "").strip()
        if not model:
            return False

        # Fields the env names; a stored profile keeps every field not in here (#326)
        set_fields: dict = {"model": model}

        # Get string fields
        base_url = os.environ.get(f"{prefix}BASE_URL", "").strip()
        if base_url:
            set_fields["base_url"] = base_url
        api_key = (get_provider_env_value(f"{prefix}API_KEY") or "").strip()
        if api_key:
            set_fields["api_key"] = api_key
        provider_env = os.environ.get(f"{prefix}PROVIDER", "").strip()
        provider = provider_env or "custom"
        if provider_env:
            set_fields["provider"] = provider_env
        description = os.environ.get(f"{prefix}DESCRIPTION", "").strip()
        if description:
            set_fields["description"] = description
        for field_name in ("azure_endpoint", "api_version", "deployment_id"):
            value = os.environ.get(f"{prefix}{field_name.upper()}", "").strip()
            if value:
                set_fields[field_name] = value

        # Parse numeric fields
        max_tokens = None
        max_tokens_str = os.environ.get(f"{prefix}MAX_TOKENS", "").strip()
        if max_tokens_str:
            try:
                max_tokens = int(max_tokens_str)
                set_fields["max_tokens"] = max_tokens
            except ValueError:
                logger.warning(f"Invalid MAX_TOKENS value: {max_tokens_str}")

        temperature = 0.7
        temp_str = os.environ.get(f"{prefix}TEMPERATURE", "").strip()
        if temp_str:
            try:
                temperature = float(temp_str)
                set_fields["temperature"] = temperature
            except ValueError:
                logger.warning(f"Invalid TEMPERATURE value: {temp_str}")

        # 0 = inherit the provider default (120s). Hardcoding 30000 here gave
        # every env-var profile an 8.3 hour HTTP timeout.
        timeout = 0
        timeout_str = os.environ.get(f"{prefix}TIMEOUT", "").strip()
        if timeout_str:
            try:
                timeout = int(timeout_str)
                set_fields["timeout"] = timeout
            except ValueError:
                logger.warning(f"Invalid TIMEOUT value: {timeout_str}")

        top_p = None
        top_p_str = os.environ.get(f"{prefix}TOP_P", "").strip()
        if top_p_str:
            try:
                top_p = float(top_p_str)
                set_fields["top_p"] = top_p
            except ValueError:
                logger.warning(f"Invalid TOP_P value: {top_p_str}")

        effort = os.environ.get(f"{prefix}EFFORT", "").strip().lower()
        if effort:
            set_fields["effort"] = effort

        # Parse boolean fields
        streaming = True
        streaming_str = os.environ.get(f"{prefix}STREAMING", "").strip().lower()
        if streaming_str:
            streaming = streaming_str in ("true", "1", "yes", "on")
            set_fields["streaming"] = streaming

        supports_tools = True
        tools_str = os.environ.get(f"{prefix}SUPPORTS_TOOLS", "").strip().lower()
        if tools_str:
            supports_tools = tools_str in ("true", "1", "yes", "on")
            set_fields["supports_tools"] = supports_tools

        # Parse extra headers (JSON)
        extra_headers = {}
        headers_str = os.environ.get(f"{prefix}EXTRA_HEADERS", "").strip()
        if headers_str:
            try:
                extra_headers = json.loads(headers_str)
                if not isinstance(extra_headers, dict):
                    extra_headers = {}
                    logger.warning("EXTRA_HEADERS must be a JSON object")
                else:
                    set_fields["extra_headers"] = extra_headers
            except json.JSONDecodeError:
                # Headers carry tokens: name the variable, never log its value.
                logger.warning("Invalid %sEXTRA_HEADERS JSON (value not logged)", prefix)

        stored = self._profiles.get(name)
        if stored is not None:
            # Env vars override only the fields they name; the rest keeps its
            # stored value (#326).
            from dataclasses import replace

            self._profiles[name] = replace(stored, **set_fields)
            logger.info(f"Profile '{name}': env vars override {sorted(set_fields)}")
            return True

        # Create the profile
        profile = LLMProfile(
            name=name,
            provider=provider,
            model=model,
            base_url=base_url,
            api_key=api_key,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
            top_p=top_p,
            effort=effort,
            streaming=streaming,
            supports_tools=supports_tools,
            description=description or "Created from env vars",
            extra_headers=extra_headers,
            azure_endpoint=set_fields.get("azure_endpoint"),
            api_version=set_fields.get("api_version"),
            deployment_id=set_fields.get("deployment_id"),
        )

        self._profiles[name] = profile
        logger.info(
            f"Created profile '{name}' from env vars: model={model}, provider={provider}"
        )
        return True

    def _save_active_profile_to_config(self, name: str) -> bool:
        """
        Save the active profile name to global config.json.

        Profiles are user-wide settings, so they're saved to global config
        (~/.kollab/config.json) to be available across all projects.

        Args:
            name: Profile name to save as active

        Returns:
            True if saved successfully
        """
        try:
            # Profiles are user-wide, always save to global config
            config_path = get_global_config_path()
            read_path = get_existing_global_config_path()

            lock_path = config_path.with_name(f"{config_path.name}.lock")
            with locked_file(lock_path, private=True):
                if not read_path.exists():
                    logger.warning(f"Config file not found: {read_path}")
                    return False

                config_data = json.loads(read_path.read_text(encoding="utf-8"))

                # Ensure core.llm exists
                if "kollabor" not in config_data:
                    config_data["kollabor"] = {}
                if "llm" not in config_data["kollabor"]:
                    config_data["kollabor"]["llm"] = {}

                # Save active profile
                config_data["kollabor"]["llm"]["active_profile"] = name

                write_text_atomic(
                    config_path, json.dumps(config_data, indent=2, ensure_ascii=False)
                )

            logger.debug(f"Saved active profile to config: {name}")
            return True

        except Exception as e:
            logger.error(f"Failed to save active profile to config: {e}")
            return False

    def save_profile_values_to_config(
        self,
        profile: "LLMProfile",
        *,
        new: bool = False,
    ) -> bool:
        """
        Save a profile's values to config.json.

        Always saves to global config. Also updates local project config
        if it already exists and contains LLM profiles. When that file holds
        this profile and cannot be written, the save still counts, and
        ``folder_kept_old`` names the file: it comes first in its folder.

        Args:
            profile: Profile to save
            new: Refuse a name that is already in either config. Another
                window may have saved a profile under it since this one read
                the file.

        Returns:
            True if saved successfully
        """
        self.folder_kept_old = None
        if profile.is_provisioned:
            saved = self._persist_provisioned_profile(profile)
            if saved:
                profile.session_choice = {}
            return saved
        try:
            # Look up auto-profile metadata if this profile is an
            # env-sourced auto-profile (openrouter-auto, anthropic-auto,
            # etc.) -- we need to skip persisting the api_key and the
            # env-driven base_url so config.json stays free of secrets
            # and ANTHROPIC_BASE_URL stays env-controlled.
            auto_info = next(
                (p for p in self.PROVIDER_ENV_MAP if p["profile_name"] == profile.name),
                None,
            )

            def _build_profile_dict(secret_name: str) -> dict:
                profile_dict = {
                    "provider": profile.provider,
                    "model": profile.model,
                    "temperature": profile.temperature,
                    "timeout": profile.timeout,
                    "description": profile.description,
                }
                if profile.api_key_env:
                    profile_dict["api_key_env"] = profile.api_key_env
                if profile.api_key_invalidated:
                    profile_dict["api_key_invalidated"] = True
                if profile.max_tokens is not None:
                    profile_dict["max_tokens"] = profile.max_tokens

                # base_url: skip if this profile's base_url is env-driven
                skip_base_url = False
                if auto_info and auto_info.get("base_url_env"):
                    env_base_url = os.environ.get(auto_info["base_url_env"], "").strip()
                    if env_base_url and profile.base_url == env_base_url:
                        skip_base_url = True
                if profile.base_url and not skip_base_url:
                    profile_dict["base_url"] = profile.base_url

                # Persist secrets for named profiles so config works without env vars.
                # Use get_api_key() so env/global/sentinel/plaintext resolution matches runtime.
                raw_stored = (profile.api_key or "").strip()
                resolved_key = profile.get_api_key()
                if getattr(profile, "auth_type", None) == "oauth":
                    pass  # OAuth tokens refreshed from token storage
                elif profile.api_key_from_env or profile.api_key_env:
                    pass  # Environment-backed credentials stay in the environment
                elif auto_info:
                    # Auto-profile from a provider env var -- never persist the key.
                    # The provider env var stays the source of truth.
                    pass
                elif raw_stored.startswith(KEYRING_SENTINEL_PREFIX) and (
                    raw_stored == f"{KEYRING_SENTINEL_PREFIX}{secret_name}"
                    or not resolved_key
                ):
                    # The reference already names this config's own entry (or
                    # cannot be resolved, so there is nothing to re-store):
                    # keep it stable on save
                    profile_dict["api_key"] = raw_stored
                elif resolved_key:
                    # A plain key, or a reference to another entry (another
                    # project's, or the profile this one was copied from).
                    # Sharing that entry would let a later save of the other
                    # change this config's key, so store it under its own name.
                    key_val = resolved_key
                    if secret_name.isprintable() and _keyring_set(secret_name, key_val):  # not a plugin's slot (#2357)
                        sentinel = f"{KEYRING_SENTINEL_PREFIX}{secret_name}"
                        profile_dict["api_key"] = sentinel
                        logger.info(
                            f"Profile '{profile.name}': stored API key in OS keyring or vault, "
                            "writing sentinel to config"
                        )
                    elif raw_stored.startswith(KEYRING_SENTINEL_PREFIX):
                        # No store takes a new entry: keep the reference rather
                        # than write the key to a config file
                        profile_dict["api_key"] = raw_stored
                        logger.warning(
                            f"Profile '{profile.name}': keyring and vault unavailable, "
                            "keeping the existing reference"
                        )
                    else:
                        # Keyring and vault unavailable -- fall back to plaintext
                        profile_dict["api_key"] = key_val
                        logger.warning(
                            f"Profile '{profile.name}': keyring and vault unavailable, API key saved in plaintext"
                        )
                if profile.api_key_env:
                    _delete_keyring_entry(secret_name)
                    if raw_stored.startswith(KEYRING_SENTINEL_PREFIX):
                        _delete_keyring_entry(
                            raw_stored[len(KEYRING_SENTINEL_PREFIX) :]
                        )
                if profile.top_p is not None:
                    profile_dict["top_p"] = profile.top_p
                if profile.effort:
                    profile_dict["effort"] = profile.effort
                if not profile.streaming:
                    profile_dict["streaming"] = profile.streaming
                if not profile.supports_tools:
                    profile_dict["supports_tools"] = profile.supports_tools
                if profile.extra_headers:
                    profile_dict["extra_headers"] = profile.extra_headers
                if profile.hidden_models:
                    profile_dict["hidden_models"] = list(profile.hidden_models)
                for field_name in (
                    "context_window",
                    "organization",
                    "api_version",
                    "azure_endpoint",
                    "deployment_id",
                    "http_referer",
                    "x_title",
                    "project_id",
                    "location",
                    "store_responses",
                ):
                    value = getattr(profile, field_name, None)
                    if value is not None:
                        profile_dict[field_name] = value
                if getattr(profile, "auth_type", None):
                    profile_dict["auth_type"] = profile.auth_type
                if profile.provider == "acp":
                    profile_dict["command"] = list(profile.command or ())
                    if profile.cwd is not None:
                        profile_dict["cwd"] = profile.cwd
                    if profile.workspace is not None:
                        profile_dict["workspace"] = profile.workspace
                    if profile.session_mode:
                        profile_dict["session_mode"] = profile.session_mode
                    if profile.pass_env:
                        profile_dict["pass_env"] = list(profile.pass_env)
                    if profile.env:
                        profile_dict["env"] = dict(profile.env)
                    if profile.install_guidance:
                        profile_dict["install_guidance"] = profile.install_guidance
                return profile_dict

            def _write_profile_config(
                config_path: Path, location: str, secret_name: str
            ) -> bool:
                config_path.parent.mkdir(parents=True, exist_ok=True)

                if config_path.exists():
                    config_data = json.loads(config_path.read_text(encoding="utf-8"))
                else:
                    config_data = {}

                if "kollabor" not in config_data:
                    config_data["kollabor"] = {}
                if "llm" not in config_data["kollabor"]:
                    config_data["kollabor"]["llm"] = {}
                if "profiles" not in config_data["kollabor"]["llm"]:
                    config_data["kollabor"]["llm"]["profiles"] = {}

                saved_profiles = config_data["kollabor"]["llm"]["profiles"]
                if new and profile.name in saved_profiles:
                    raise ValueError(f"'{profile.name}' was saved in the meantime")
                saved_profiles[profile.name] = _build_profile_dict(secret_name)

                write_text_atomic(
                    config_path,
                    json.dumps(config_data, indent=2, ensure_ascii=False),
                )

                logger.info(
                    f"Saved profile '{profile.name}' to {location} config: {config_path}"
                )
                return True

            global_path = get_global_config_path()
            local_path = next(
                (path for path in get_local_config_path_candidates() if path.exists()),
                get_local_config_path(),
            )
            use_local = local_path.exists() and local_path.resolve() != global_path.resolve()
            # Hold both locks across the collision check and writes. Otherwise a
            # project collision could leave a new shared profile behind.
            with ExitStack() as locks:
                paths = (global_path, local_path) if use_local else (global_path,)
                refused = None  # a read-only folder takes no lock file either
                for path in sorted(paths, key=lambda item: str(item.resolve())):
                    try:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        locks.enter_context(locked_file(path.with_name(f"{path.name}.lock"), private=True))
                    except OSError as exc:
                        if path == global_path:
                            raise
                        refused = exc
                if new and use_local:
                    local_data = json.loads(local_path.read_text(encoding="utf-8"))
                    local_profiles = local_data.get("kollabor", {}).get("llm", {}).get("profiles", {})
                    if profile.name in local_profiles:
                        raise ValueError(f"'{profile.name}' was saved in the meantime")
                _write_profile_config(global_path, "global", profile.name)
                if use_local:
                    local_profiles = None
                    try:
                        local_data = json.loads(local_path.read_text(encoding="utf-8"))
                        local_profiles = local_data.get("kollabor", {}).get("llm", {}).get("profiles")
                        if local_profiles:
                            if refused:
                                raise refused
                            _write_profile_config(
                                local_path, "local", _project_secret_name(profile.name, local_path)
                            )
                    except Exception as e:
                        if local_profiles and profile.name in local_profiles:
                            self.folder_kept_old = local_path
                            logger.warning(
                                f"Saved profile '{profile.name}', but {local_path} keeps its older copy: {e}"
                            )
                        else:
                            logger.debug(f"Skipping local config update: {e}")

            profile.session_choice = {}
            return True

        except Exception as e:
            logger.error(f"Failed to save profile to config: {e}")
            return False

    def get_invalid_profiles(self) -> Dict[str, str]:
        """Return profile names skipped during loading and their diagnostics."""
        return dict(self._invalid_profile_errors)

    def list_profiles(self) -> List[LLMProfile]:
        """
        List all available profiles.

        Returns:
            List of LLMProfile instances
        """
        return list(self._profiles.values())

    def get_profile_names(self) -> List[str]:
        """
        Get list of profile names.

        Returns:
            List of profile name strings
        """
        return list(self._profiles.keys())

    def add_profile(
        self, profile: LLMProfile, save_to_config: bool = False
    ) -> bool:
        """Add a profile, optionally persisting it as one atomic operation."""
        if profile.name in self._profiles:
            logger.warning(f"Profile already exists: {profile.name}")
            return False

        previous_error = self._invalid_profile_errors.pop(profile.name, None)
        self._profiles[profile.name] = profile
        if save_to_config and not self.save_profile_values_to_config(
            profile, new=previous_error is None
        ):
            self._profiles.pop(profile.name, None)
            if previous_error:
                self._invalid_profile_errors[profile.name] = previous_error
            logger.error("Failed to persist profile: %s", profile.name)
            return False

        logger.info(f"Added profile: {profile.name}")
        return True

    def duplicate_profile(
        self,
        source_name: str,
        new_name: str,
        overrides: Optional[Dict[str, Any]] = None,
        save_to_config: bool = True,
    ) -> LLMProfile:
        """Create an independent copy of a registered profile.

        ACP runtime fields (command, cwd, workspace, environment and install
        guidance) are copied with the profile instead of being reconstructed
        from UI-visible fields.
        """
        source_name = source_name.strip() if isinstance(source_name, str) else ""
        new_name = new_name.strip() if isinstance(new_name, str) else ""
        if not source_name:
            raise ValueError("A source profile name is required")
        if not new_name:
            raise ValueError("A new profile name is required")
        if new_name in self._profiles:
            raise ValueError(f"Profile {new_name!r} already exists")

        source = self._profiles.get(source_name)
        if source is None:
            invalid_reason = self._invalid_profile_errors.get(source_name)
            if invalid_reason:
                raise ValueError(
                    f"Cannot copy invalid profile {source_name!r}: {invalid_reason}"
                )
            raise ValueError(f"Profile {source_name!r} was not found")
        if source.is_provisioned:
            raise ValueError(
                f"Profile {source_name!r} is externally provisioned and cannot be copied"
            )
        if source.auth_type == "oauth":
            raise ValueError(
                f"Profile {source_name!r} uses OAuth credentials; sign in to a new "
                "profile instead of copying an access token"
            )

        profile = copy.deepcopy(source)
        profile.name = new_name
        if profile.api_key_from_env:
            target_key_env = profile._get_env_key("API_KEY")
            target_key = profile._get_env_value("API_KEY") or profile._get_global_env_value(
                "API_KEY"
            )
            if not target_key:
                raise ValueError(
                    f"Profile {source_name!r} uses an environment-backed API key, "
                    "which is not copied for security. Set "
                    f"{target_key_env} or KOLLAB_API_KEY before copying."
                )
            profile.api_key = ""
        for field_name, value in (overrides or {}).items():
            if field_name == "name" or field_name not in profile.__dataclass_fields__:
                raise ValueError(f"Profile field {field_name!r} cannot be overridden")
            setattr(profile, field_name, value)

        # Copy is a persistence boundary, not just an in-memory clone. Reject
        # malformed stored/overridden effort here instead of letting
        # get_effort() silently drop it when the next request is made.
        effort = profile.effort
        if effort is None:
            profile.effort = ""
        elif not isinstance(effort, str):
            raise ValueError(
                f"Profile {source_name!r} has invalid reasoning effort; choose one of: "
                f"{', '.join(EFFORT_LEVELS)} (or empty for model default)"
            )
        else:
            normalized_effort = effort.strip().lower()
            if normalized_effort and normalized_effort not in EFFORT_LEVELS:
                raise ValueError(
                    f"Profile {source_name!r} has unsupported reasoning effort "
                    f"{normalized_effort!r}; choose one of: {', '.join(EFFORT_LEVELS)} "
                    "(or empty for model default)"
                )
            profile.effort = normalized_effort
            effort_provider = profile.get_effort_provider()
            reason = effort_unsupported_reason(effort_provider, normalized_effort)
            if reason:
                raise ValueError(f"Profile {source_name!r}: {reason}")
            refusal = model_effort_refusal(
                effort_provider, profile.model, normalized_effort
            )
            if refusal:
                raise ValueError(f"Profile {source_name!r}: {refusal}")

        if profile.provider == "acp" and not profile.command:
            raise ValueError(
                f"ACP profile {source_name!r} has no command to copy; restore its "
                "ACP command before duplicating it"
            )
        if profile.provider != "acp" and not profile.model:
            raise ValueError(
                f"Profile {source_name!r} has no model to copy; configure a model first"
            )
        if not self.add_profile(profile, save_to_config=save_to_config):
            if new_name in self._profiles:
                raise ValueError(f"Profile {new_name!r} already exists")
            raise RuntimeError(f"Could not save copied profile {new_name!r} to config")
        return profile

    def create_profile(
        self,
        name: str,
        base_url: str = "",
        model: str = "",
        api_key: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        provider: str = "custom",
        supports_tools: bool = True,
        description: str = "",
        timeout: int = 0,
        streaming: bool = True,
        save_to_config: bool = False,
        api_key_env: str = "",
    ) -> Optional[LLMProfile]:
        """
        Create and add a new profile.

        Args:
            name: Profile name
            base_url: API endpoint URL
            model: Model name
            api_key: API key (optional)
            temperature: Temperature setting (default 0.7)
            max_tokens: Max tokens limit (optional)
            provider: Provider type (default "custom")
            supports_tools: Enable tool calling (default True)
            description: Profile description
            timeout: Request timeout in seconds (0 = provider default)
            streaming: Enable streaming responses (default True)
            save_to_config: Whether to save to config file
            api_key_env: Name of the environment variable holding the API key

        Returns:
            Created LLMProfile if successful, None if name already exists
        """
        if not name.isprintable():
            logger.error("Cannot create a profile whose name contains control characters")
            return None
        if name in self._profiles:
            logger.warning(f"Profile already exists: {name}")
            return None

        profile = LLMProfile(
            name=name,
            provider=provider,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            description=description,
            api_key=api_key or "",
            api_key_env=api_key_env,
            base_url=base_url,
            supports_tools=supports_tools,
            timeout=timeout,
            streaming=streaming,
        )

        self._profiles[name] = profile
        logger.info(f"Created profile: {name}")

        if save_to_config:
            if not self.save_profile_values_to_config(
                profile, new=name not in self._invalid_profile_errors
            ):
                self._profiles.pop(name, None)
                logger.error("Failed to persist profile: %s", name)
                return None

        return profile

    def remove_profile(self, name: str) -> bool:
        """
        Remove a profile.

        Cannot remove built-in profiles or the current active profile.

        Args:
            name: Profile name to remove

        Returns:
            True if removed, False if protected or not found
        """
        if name in self.DEFAULT_PROFILES:
            logger.error(f"Cannot remove built-in profile: {name}")
            return False

        if name == self._active_profile_name:
            logger.error(f"Cannot remove active profile: {name}")
            return False

        if name not in self._profiles:
            logger.error(f"Profile not found: {name}")
            return False

        profile = self._profiles[name]
        if profile.is_provisioned and not self._disable_provisioned_profile(name):
            return False

        del self._profiles[name]
        logger.info(f"Removed profile: {name}")
        return True

    def remove_provider_profiles(self, provider: str) -> List[str]:
        """Remove configured profiles for one provider from their source files.

        Global and folder profiles are stored in separate config files. Remove
        only definitions whose configured provider matches, then clear a
        persisted active profile when that config selected a removed profile.
        """
        provider_name = str(provider or "").strip().lower()
        if not provider_name:
            return []

        global_config_path = get_existing_global_config_path()
        paths = [global_config_path]
        paths.extend(get_local_config_path_candidates(self._local_folder))
        unique_paths: List[Path] = []
        seen_paths: set[Path] = set()
        for path in paths:
            resolved = path.resolve()
            if resolved not in seen_paths:
                seen_paths.add(resolved)
                unique_paths.append(path)

        removed: set[str] = set()
        updates: List[tuple[Path, dict, set[str]]] = []
        scanned_configs: List[tuple[Path, dict]] = []
        original_config_text: dict[Path, str] = {}
        for path in unique_paths:
            if not path.exists():
                continue
            try:
                original_text = path.read_text(encoding="utf-8")
                config_data = json.loads(original_text)
                if not isinstance(config_data, dict):
                    continue
                llm = config_data.get("kollabor", {}).get("llm", {})
                profiles = llm.get("profiles", {}) if isinstance(llm, dict) else {}
                if not isinstance(profiles, dict):
                    continue
                scanned_configs.append((path, config_data))
                original_config_text[path.resolve()] = original_text
                matching = {
                    name
                    for name, value in profiles.items()
                    if isinstance(value, dict)
                    and str(value.get("provider") or "").strip().lower() == provider_name
                    and name not in self.DEFAULT_PROFILES
                }
                if matching:
                    updates.append((path, config_data, matching))
                    removed.update(matching)
            except Exception as exc:
                logger.error("Could not read provider config %s: %s", path, exc)
                return []
        if not removed:
            return []

        retained_names: set[str] = set()
        retained_profiles: dict[str, LLMProfile] = {}
        for _, config_data in scanned_configs:
            llm = config_data.get("kollabor", {}).get("llm", {})
            profiles = llm.get("profiles", {}) if isinstance(llm, dict) else {}
            if not isinstance(profiles, dict):
                continue
            for name, value in profiles.items():
                if (
                    not isinstance(value, dict)
                    or str(value.get("provider") or "").strip().lower()
                    == provider_name
                ):
                    continue
                retained_names.add(name)
                try:
                    retained_profiles[name] = LLMProfile.from_dict(name, value)
                except Exception:
                    logger.debug("Could not reload retained profile %s", name)

        def active_profile_is_removed(llm: dict) -> bool:
            active_name = llm.get("active_profile")
            if not isinstance(active_name, str) or active_name not in removed:
                return False
            profiles = llm.get("profiles", {})
            active_profile = profiles.get(active_name) if isinstance(profiles, dict) else None
            return not (
                isinstance(active_profile, dict)
                and str(active_profile.get("provider") or "").strip().lower()
                != provider_name
            )

        updated_paths = {path.resolve() for path, _, _ in updates}
        for path, config_data in scanned_configs:
            if path.resolve() in updated_paths:
                continue
            llm = config_data.get("kollabor", {}).get("llm", {})
            if isinstance(llm, dict) and active_profile_is_removed(llm):
                updates.append((path, config_data, set()))

        if len(updates) > 1:
            logger.error(
                "Provider profile removal would update multiple configs; refusing "
                "to avoid a partial removal"
            )
            return []

        staged_updates: List[tuple[Path, Path]] = []
        try:
            for path, config_data, matching in updates:
                llm = config_data["kollabor"]["llm"]
                profiles = llm["profiles"]
                for name in matching:
                    profiles.pop(name, None)
                if active_profile_is_removed(llm):
                    llm.pop("active_profile", None)

                target_path = Path(os.path.realpath(path))
                descriptor, staged_name = tempfile.mkstemp(
                    prefix=f".{target_path.name}.",
                    suffix=".provider-removal.tmp",
                    dir=target_path.parent,
                )
                os.close(descriptor)
                os.unlink(staged_name)
                staged_path = Path(staged_name)
                write_text_atomic(
                    staged_path,
                    json.dumps(config_data, indent=2, ensure_ascii=False),
                )
                staged_updates.append((path, staged_path))
        except Exception as exc:
            for _, staged_path in staged_updates:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass
            logger.error("Could not stage provider profile removal: %s", exc)
            return []

        committed: List[Path] = []
        preflight_stages: List[Path] = []
        lock_paths = sorted(
            {
                path.with_name(f"{path.name}.lock")
                for path, _, _ in updates
            },
            key=lambda lock_path: str(lock_path.resolve()),
        )
        try:
            with ExitStack() as lock_stack:
                for lock_path in lock_paths:
                    lock_stack.enter_context(locked_file(lock_path, private=True))

                try:
                    for path, _, _ in updates:
                        target_path = Path(os.path.realpath(path))
                        original_text = original_config_text[path.resolve()]
                        if target_path.read_text(encoding="utf-8") != original_text:
                            raise RuntimeError(
                                f"Provider config changed during removal: {path}"
                            )

                        descriptor, staged_name = tempfile.mkstemp(
                            prefix=f".{target_path.name}.",
                            suffix=".provider-removal-check.tmp",
                            dir=target_path.parent,
                        )
                        staged_path = Path(staged_name)
                        preflight_stages.append(staged_path)
                        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                            stream.write(original_text)
                            stream.flush()
                            os.fsync(stream.fileno())
                        os.replace(staged_path, target_path)
                except Exception as exc:
                    logger.error("Could not preflight provider profile removal: %s", exc)
                    for staged_path in preflight_stages:
                        try:
                            staged_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                    for _, staged_path in staged_updates:
                        try:
                            staged_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                    return []

                try:
                    for path, staged_path in staged_updates:
                        os.replace(staged_path, os.path.realpath(path))
                        committed.append(path)
                except Exception as exc:
                    logger.error("Could not commit provider profile removal: %s", exc)
                    for path in reversed(committed):
                        try:
                            write_text_atomic(
                                path, original_config_text[path.resolve()]
                            )
                        except Exception as rollback_exc:
                            try:
                                path.write_text(
                                    original_config_text[path.resolve()], encoding="utf-8"
                                )
                            except Exception as fallback_exc:
                                try:
                                    with open(path, "w", encoding="utf-8") as stream:
                                        stream.write(original_config_text[path.resolve()])
                                        stream.flush()
                                        os.fsync(stream.fileno())
                                except Exception as final_restore_exc:
                                    logger.critical(
                                        "Could not restore provider config %s after a failed removal "
                                        "(atomic restore: %s; direct restore: %s; final restore: %s)",
                                        path,
                                        rollback_exc,
                                        fallback_exc,
                                        final_restore_exc,
                                    )
                    for _, staged_path in staged_updates:
                        try:
                            staged_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                    return []
        except Exception as exc:
            logger.error("Could not lock provider configs for removal: %s", exc)
            for staged_path in preflight_stages:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass
            for _, staged_path in staged_updates:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass
            return []

        for name in removed:
            if name in retained_profiles:
                self._profiles[name] = retained_profiles[name]
            elif name not in retained_names:
                self._profiles.pop(name, None)
        if self._active_profile_name in removed:
            if self._active_profile_name not in retained_names:
                self._active_profile_name = "default"
        if (
            self._pending_active_profile in removed
            and self._pending_active_profile not in retained_names
        ):
            self._pending_active_profile = None
        return sorted(removed)

    def update_profile(
        self,
        original_name: str,
        new_name: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        provider: Optional[str] = None,
        supports_tools: Optional[bool] = None,
        description: Optional[str] = None,
        effort: Optional[str] = None,
        command: Optional[List[str]] = None,
        env: Optional[Dict[str, str]] = None,
        save_to_config: bool = False,
        timeout: Optional[int] = None,
        top_p: Optional[float] = None,
        streaming: Optional[bool] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        api_key_env: Optional[str] = None,
        hidden_models: Optional[List[str]] = None,
    ) -> bool:
        """
        Update an existing profile.

        Args:
            original_name: Current name of the profile to update
            new_name: New name for the profile (optional, for renaming)
            base_url: API endpoint URL
            model: Model name
            api_key: API key (None to keep existing)
            temperature: Temperature setting
            max_tokens: Max tokens limit (None to keep existing)
            provider: Provider type (openai, anthropic, etc.)
            supports_tools: Enable tool/function calling
            description: Profile description
            effort: Reasoning effort level ("" clears it)
            command: ACP executable and argument list
            env: ACP environment values
            save_to_config: Whether to persist changes to config file
            timeout: Request timeout in seconds (0 = provider default)
            top_p: Nucleus sampling
            streaming: Enable streaming responses
            extra_headers: Additional HTTP headers
            hidden_models: Models switched off; pickers leave them out ([] shows every model)

        Returns:
            True if updated successfully, False otherwise
        """
        if new_name and not new_name.isprintable():
            logger.error("Cannot rename: a profile name cannot contain control characters")
            return False
        if original_name not in self._profiles:
            logger.error(f"Profile not found: {original_name}")
            return False
        if new_name and new_name != original_name and new_name in self._profiles:
            logger.error("Cannot rename: profile '%s' already exists", new_name)
            return False

        profile = self._profiles[original_name]
        target_provider = provider if provider is not None else profile.provider
        if command is not None and target_provider.lower() != "acp":
            raise ValueError("command is only valid for ACP profiles")
        if command is not None and (
            not command
            or any(not isinstance(item, str) or not item.strip() for item in command)
        ):
            raise ValueError("ACP command must be a non-empty list of strings")
        if env is not None and target_provider.lower() != "acp":
            raise ValueError("env is only valid for ACP profiles")
        if profile.is_provisioned and (
            (new_name is not None and new_name != original_name)
            or (provider is not None and provider != profile.provider)
            or (api_key is not None and profile.auth_type == "oauth")
        ):
            logger.error("Provisioned profile identity and authentication are fixed")
            return False
        original_profile = copy.deepcopy(profile)
        original_active_profile_name = (
            self._active_profile_name
            if new_name and new_name != original_name
            else None
        )

        # A level the resulting provider never sends is refused before anything
        # changes, so a launch flag or API write cannot store it.
        if effort:
            target = provider if provider is not None else profile.provider
            effort_provider = resolve_effort_provider(
                target,
                api_key if api_key is not None else profile.get_api_key(),
                base_url if base_url is not None else profile.get_endpoint(),
            )
            reason = effort_unsupported_reason(effort_provider, effort)
            if reason:
                raise ValueError(reason)
            refusal = model_effort_refusal(
                effort_provider,
                model if model is not None else profile.model,
                effort,
            )
            if refusal:
                raise ValueError(refusal)

        provider_changed = (
            provider is not None and provider.lower() != profile.provider.lower()
        )
        base_url_changed = False
        if base_url is not None:
            default_base_url = {
                "anthropic": "https://api.anthropic.com/v1",
                "openai": "https://api.openai.com/v1",
                "openrouter": "https://openrouter.ai/api/v1",
                "gemini": "https://generativelanguage.googleapis.com",
            }.get(target_provider.lower(), "")
            current_base_url = (
                profile.base_url or default_base_url
            ).strip().rstrip("/")
            updated_base_url = (base_url or default_base_url).strip().rstrip("/")
            base_url_changed = current_base_url != updated_base_url
        destination_changed = provider_changed or base_url_changed
        if destination_changed:
            # A credential belongs to the provider and endpoint it was entered
            # for. Keep profile-scoped env values from becoming valid again
            # after this edit is saved and the profile is loaded from disk.
            profile.api_key = ""
            profile.api_key_invalidated = True
            if profile.auth_type == "oauth":
                profile.auth_type = ""

        # Update fields if provided
        if base_url is not None:
            profile.base_url = base_url
        if model is not None:
            profile.model = model
        if api_key is not None:
            profile.api_key = api_key
            if api_key.strip():
                profile.api_key_env = ""
                profile.api_key_invalidated = False
        if api_key_env is not None:
            profile.api_key_env = api_key_env
            if api_key_env:
                profile.api_key = ""
        if temperature is not None:
            profile.temperature = temperature
        if max_tokens is not None:
            profile.max_tokens = max_tokens
        if provider is not None:
            profile.provider = provider
        if supports_tools is not None:
            profile.supports_tools = supports_tools
        if description is not None:
            profile.description = description
        if effort is not None:
            profile.effort = effort
        if timeout is not None:
            profile.timeout = timeout
        if top_p is not None:
            profile.top_p = top_p
        if streaming is not None:
            profile.streaming = streaming
        if extra_headers is not None:
            profile.extra_headers = extra_headers
        if hidden_models is not None:
            profile.hidden_models = tuple(hidden_models)
        if command is not None:
            profile.command = tuple(command)
        if env is not None:
            profile.env = dict(env)
        settings = ("temperature", "max_tokens", "supports_tools", "timeout", "top_p", "streaming")
        own = {key: getattr(profile, key) for key in settings
               if getattr(profile, key) != getattr(original_profile, key)}
        before = dict(profile.session_choice)
        if profile.model != original_profile.model:
            before.pop("effort", None)  # chosen for the model before
            named = {"model": model, "effort": effort}  # the level is this model's, also when it is the one before
            own.update({key: value for key, value in named.items() if value is not None})
        elif effort is not None and (profile.effort != original_profile.effort or "model" in before):
            # A launch names the model as well; only the level was chosen. For a model that this session chose the
            # level counts also when it reads like the one that the model before left behind.
            own["effort"] = profile.effort
        profile.session_choice = {**before, **own}
        profile.revision += 1

        # Handle rename
        if new_name and new_name != original_name:
            profile.name = new_name
            self._profiles[new_name] = profile
            del self._profiles[original_name]

            # Update active profile name if needed
            if self._active_profile_name == original_name:
                self._active_profile_name = new_name

            logger.info(f"Renamed profile: {original_name} -> {new_name}")

        # Save to config if requested
        if save_to_config:
            if profile.is_provisioned:
                saved = self._persist_provisioned_profile(
                    profile,
                    api_key_update=(
                        api_key if api_key is not None else _NO_API_KEY_UPDATE
                    ),
                )
                if not saved:
                    self._profiles[original_name] = original_profile
                    return False
                profile.session_choice = {}
            else:
                renamed_key = (
                    profile.get_api_key()
                    if new_name and new_name != original_name
                    and (profile.api_key or "").startswith(KEYRING_SENTINEL_PREFIX)
                    else None
                )
                if new_name and new_name != original_name:
                    saved = self.save_profile_values_to_config(profile, new=True)
                else:
                    saved = self.save_profile_values_to_config(profile)
                if not saved:
                    if new_name and new_name != original_name:
                        self._profiles.pop(new_name, None)
                    profile.__dict__.clear()
                    profile.__dict__.update(copy.deepcopy(original_profile.__dict__))
                    self._profiles[original_name] = profile
                    if original_active_profile_name is not None:
                        self._active_profile_name = original_active_profile_name
                    return False
                if new_name and new_name != original_name:
                    if not self._delete_profile_from_config(original_name):
                        self._profiles.pop(new_name, None)
                        self._profiles[original_name] = original_profile
                        if original_active_profile_name is not None:
                            self._active_profile_name = original_active_profile_name
                        return False
                    if renamed_key:
                        profile.api_key = renamed_key

        logger.info(f"Updated profile: {profile.name}")
        return True

    def delete_profile(self, name: str) -> bool:
        """
        Delete a profile from memory and config file.

        Cannot delete built-in profiles or the current active profile.

        Args:
            name: Profile name to delete

        Returns:
            True if deleted successfully, False otherwise
        """
        if name in self.DEFAULT_PROFILES:
            logger.error(f"Cannot delete built-in profile: {name}")
            return False

        if name == self._active_profile_name:
            logger.error(f"Cannot delete active profile: {name}")
            return False

        if name not in self._profiles:
            logger.error(f"Profile not found: {name}")
            return False

        profile = self._profiles[name]
        if profile.is_provisioned:
            if not self._disable_provisioned_profile(name):
                return False
        else:
            if not self._delete_profile_from_config(name):
                return False

        # Remove from memory
        del self._profiles[name]

        logger.info(f"Deleted profile: {name}")
        return True

    def _delete_profile_from_config(self, name: str) -> bool:
        """
        Delete a profile from the global and selected project config files.

        Args:
            name: Profile name to delete

        Returns:
            True if deleted successfully from config
        """
        try:
            global_path = next(
                (path for path in get_global_config_path_candidates() if path.exists()),
                get_global_config_path(),
            )
            local_path = next(
                (path for path in get_local_config_path_candidates(
                    getattr(self, "_local_folder", None)
                ) if path.exists()),
                None,
            )
            paths = []
            if local_path is not None and local_path.resolve() != global_path.resolve():
                paths.append((local_path, _project_secret_name(name, local_path)))
            paths.append((global_path, name))

            for config_path, secret_name in paths:
                if not config_path.exists():
                    continue
                lock_path = config_path.with_name(f"{config_path.name}.lock")
                with locked_file(lock_path, private=True):
                    config_data = json.loads(config_path.read_text(encoding="utf-8"))
                    profiles = (
                        config_data.get("kollabor", {}).get("llm", {}).get("profiles", {})
                    )
                    if name in profiles:
                        del profiles[name]
                        write_text_atomic(
                            config_path, json.dumps(config_data, indent=2, ensure_ascii=False)
                        )
                _delete_keyring_entry(secret_name)

            logger.info(f"Deleted profile from config: {name}")
            return True

        except Exception as e:
            logger.error(f"Failed to delete profile from config: {e}")
            return False

    def is_active(self, name: str) -> bool:
        """
        Check if a profile is the active one.

        Args:
            name: Profile name

        Returns:
            True if this is the active profile
        """
        return name == self._active_profile_name

    @property
    def active_loadout_name(self) -> Optional[str]:
        """The loadout the session started on or switched to (#1104), or None."""
        return getattr(self, "_active_loadout_name", None)

    @active_loadout_name.setter
    def active_loadout_name(self, name: Optional[str]) -> None:
        self._active_loadout_name = name

    @property
    def active_profile_name(self) -> str:
        """Get the name of the active profile."""
        return self._active_profile_name

    def _get_normalized_name(self, name: str) -> str:
        """Get normalized profile name for env var prefix.

        Strips whitespace and replaces all non-alphanumeric characters with
        underscores, then uppercases the result.

        Args:
            name: The profile name to normalize

        Returns:
            Normalized name suitable for env var prefix

        Examples:
            "my-profile" -> "MY_PROFILE"
            "my.profile" -> "MY_PROFILE"
            "My Profile!" -> "MY_PROFILE_"
            "  fast  " -> "FAST"
        """
        return re.sub(r"[^a-zA-Z0-9]", "_", name.strip()).upper()

    def _check_name_collision(
        self, new_name: str, exclude_name: Optional[str] = None
    ) -> Optional[str]:
        """Check if new profile name would collide with existing profiles.

        Two profile names collide if they normalize to the same env var prefix,
        which would cause them to share the same environment variables.

        Args:
            new_name: The proposed profile name
            exclude_name: Profile name to exclude from check (for renames)

        Returns:
            Name of colliding profile if collision found, None otherwise.
        """
        new_normalized = self._get_normalized_name(new_name)
        for existing_name in self._profiles:
            if existing_name == exclude_name:
                continue
            if self._get_normalized_name(existing_name) == new_normalized:
                return existing_name
        return None

    def get_profile_summary(self, name: Optional[str] = None) -> str:
        """
        Get a human-readable summary of a profile.

        Args:
            name: Profile name (default: active profile)

        Returns:
            Formatted summary string
        """
        profile = self._profiles.get(name) if name else self.get_active_profile()
        if not profile:
            return f"Profile '{name}' not found"

        hints = profile.get_env_var_hints()
        token_hint = hints.get("token")
        tool_mode = "native" if profile.get_supports_tools() else "xml"
        lines = [
            f"Profile: {profile.name}",
            f"  Endpoint: {profile.get_display_endpoint() or '(not configured)'}",
            f"  Model: {profile.get_model() or '(not configured)'}",
        ]
        if token_hint is not None:
            token_status = "[set]" if token_hint.is_set else "[not set]"
            lines.append(f"  Token: {token_hint.name} {token_status}")
        lines.extend(
            [
                f"  Temperature: {profile.get_temperature()}",
                f"  Max Tokens: {profile.get_max_tokens() or '(API default)'}",
                f"  Timeout: {profile.get_timeout()}s",
                f"  Tool Calling: {tool_mode}",
            ]
        )
        if profile.description:
            lines.append(f"  Description: {profile.description}")

        return "\n".join(lines)
