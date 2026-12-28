"""Named LLM presets layered on top of provider profiles.

A profile (see ``profile_manager.py``) conflates three things: the
provider connection (api_key/base_url/auth), the model choice, and
sampling params. A **loadout** is a thin layer on top -- a named preset
of provider profile + model + params (temperature, effort, max_tokens).
Loadouts never touch the profile schema; activating one just tells an
existing profile which model/params to use.

Two flavors:

    * implicit -- every model in the bundled registry
      (``model_registry.list_models_for_provider``) is automatically a
      usable loadout, named after the model, IF the user has a configured
      provider profile for that model's provider. A provider whose live
      catalog is cached lists that catalog instead (#558). Nothing to
      create, nothing saved to config -- synthesized on the fly from
      ``provider_profiles()`` x the registry and catalog.
    * explicit -- saved under ``kollabor.llm.loadouts.<name>`` in config,
      for when a user wants overrides (a custom temperature/effort/
      max_tokens, or a name that doesn't match any model). An explicit
      loadout shadows an implicit one of the same name.

``resolve()`` is the forgiving entry point (exact -> case-insensitive ->
unique substring, with suggestions on failure) meant for CLI/command
input; ``get()`` is the strict exact-name lookup for programmatic use.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, Dict, List, Optional, Tuple

from kollabor_ai.model_registry import list_models_for_provider

logger = logging.getLogger(__name__)

# custom/local endpoints (Ollama, LM Studio, vLLM, llama.cpp, self-hosted
# gateways) can be keyless, so an endpoint alone counts as "configured"
# for those providers -- everyone else needs a real credential.
_LOCAL_ENDPOINT_PROVIDERS = {"custom", "local"}

# Transport-vs-catalog aliasing: the ChatGPT OAuth transport stores provider
# "openai_responses", but the registry tags those models "openai". Without the
# alias, an OAuth-only setup synthesizes zero implicit loadouts.
_REGISTRY_PROVIDER_ALIASES = {"openai_responses": "openai"}

_NOTE_EFFORTS = re.compile(r"effort: ([a-z/]+)")


def _catalog_efforts(entry: Dict[str, Any]) -> Optional[List[str]]:
    """The levels a catalog entry names (older caches keep them only in its note):
    ``[]`` when it lists none, None when it does not say."""
    efforts = entry.get("efforts")
    if isinstance(efforts, list):
        return [str(e) for e in efforts]
    match = _NOTE_EFFORTS.search(str(entry.get("note") or ""))
    return match.group(1).split("/") if match else None


@dataclass
class Loadout:
    """A named preset: provider profile + model + params.

    Implicit loadouts are synthesized on every ``list_loadouts()``/
    ``resolve()`` call from the model registry -- they are never written
    to config. ``temperature``/``max_tokens`` of ``None`` and ``effort``
    of ``""`` mean "use the provider profile's own value"; only explicit
    loadouts persist overrides for those fields.
    """

    name: str
    provider_profile: str  # name of the existing profile carrying the connection
    model: str
    temperature: Optional[float] = None  # None = provider profile's default
    effort: str = ""
    max_tokens: Optional[int] = None
    description: str = ""
    implicit: bool = False  # synthesized from model registry, not saved in config
    compaction_threshold_k: Optional[int] = None  # explicit trigger, thousands of tokens; None = unset (#1104)


class InvalidACPLoadoutError(ValueError):
    """An ACP loadout contains settings the harness cannot apply."""


def validate_acp_loadout(loadout: Loadout) -> None:
    unsupported = [name for name in ("temperature", "max_tokens")
                   if getattr(loadout, name) is not None]
    if unsupported:
        raise InvalidACPLoadoutError(
            f"ACP Profile {loadout.name!r} cannot set {', '.join(unsupported)}"
        )


def acp_loadout_model(loadout: Loadout, profile: Any) -> str:
    """An implicit harness entry names an executable, not a model."""
    command = tuple(getattr(profile, "command", ()) or ())
    if (loadout.implicit and loadout.name == profile.name
            and command and loadout.model == command[0]):
        return ""
    return loadout.model



def loadout_sendable_effort(profile_manager: Any, loadout: Loadout) -> str:
    """A loadout's effort as its provider profile would send it.

    ``none``/``minimal`` stored on a loadout whose profile is now Anthropic are
    dropped (logged), so the model and other fields still apply.
    """
    if not loadout.effort:
        return ""
    from .profile_manager import sendable_effort

    profile = profile_manager.get_profile(loadout.provider_profile)
    get_provider = getattr(profile, "get_effort_provider", None) or getattr(
        profile, "get_provider", None
    )
    provider = get_provider() if callable(get_provider) else getattr(profile, "provider", "")
    kept = sendable_effort(provider, loadout.effort)
    if not kept:
        logger.warning(
            "Loadout '%s': effort '%s' is not sent by provider '%s'; ignoring it",
            loadout.name,
            loadout.effort,
            provider,
        )
    return kept


class LoadoutManager:
    """Resolves, persists, and activates loadouts on top of a ProfileManager."""

    CONFIG_KEY = "kollabor.llm.loadouts"

    def get_default(self) -> Optional[str]:
        """Return the Default job's Profile name, if it resolves."""
        if self.config is None:
            return None
        from kollabor_ai.jobs import get_jobs

        name = get_jobs(self.config)["default"].use
        if not name:
            return None
        if (
            self.resolve(name)[0] is None
            and self.profile_manager.get_profile(name) is None
        ):
            logger.warning(
                "Configured Default Profile %r does not match a saved loadout "
                "or available profile; ignoring it",
                name,
            )
            return None
        return name

    def set_default(self, name: str, level: str = "global") -> bool:
        """Set the Default job's Profile at global/project config level."""
        if not name or not name.strip() or self.resolve(name)[0] is None:
            logger.error("Cannot set unknown Default Profile: %s", name)
            return False
        if self.config is None:
            logger.error("No config available to save the Default job")
            return False
        if level not in {"global", "project"}:
            raise ValueError("level must be 'global' or 'project'")
        try:
            from kollabor_ai.jobs import set_job

            set_job(self.config, "default", use=name.strip(), level=level)
            return True
        except (RuntimeError, ValueError):
            return False

    def __init__(self, profile_manager: Any, config: Optional[Any] = None) -> None:
        """
        Args:
            profile_manager: ProfileManager instance loadouts are applied to.
            config: Config handle exposing ``get(key, default)`` and
                ``save_key(key, value, save_target=None)`` (e.g. a
                ``ConfigService``). Defaults to ``profile_manager.config``
                when not given.
        """
        self.profile_manager = profile_manager
        self.config: Optional[Any] = (
            config if config is not None else getattr(profile_manager, "config", None)
        )

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------

    def provider_profiles(self) -> List[Any]:
        """Profiles that represent a usable, configured provider connection.

        A profile counts if it has a provider AND (an API key OR oauth
        auth OR -- for custom/local endpoints, which may be keyless -- a
        configured endpoint). This excludes placeholder/unconfigured
        profiles (e.g. the built-in "default" profile with no credentials).
        """
        result: List[Any] = []
        for profile in self.profile_manager.list_profiles():
            provider = (profile.get_provider() or "").lower()
            if not provider:
                continue
            has_key = bool(profile.get_api_key())
            is_oauth = getattr(profile, "auth_type", "") == "oauth"
            is_local_with_endpoint = provider in _LOCAL_ENDPOINT_PROVIDERS and bool(
                profile.get_endpoint()
            )
            if has_key or is_oauth or is_local_with_endpoint or provider == "acp":
                result.append(profile)
        return result

    def _raw_explicit_dict(self) -> Dict[str, Any]:
        """Raw ``kollabor.llm.loadouts`` config dict, name -> stored fields."""
        if self.config is None:
            return {}
        raw = self.config.get(self.CONFIG_KEY, {}) or {}
        return dict(raw) if isinstance(raw, dict) else {}

    def _explicit_loadouts(self) -> Dict[str, Loadout]:
        """Explicit loadouts parsed from config, keyed by name."""
        result: Dict[str, Loadout] = {}
        for name, data in self._raw_explicit_dict().items():
            if not isinstance(data, dict):
                continue
            provider_profile = data.get("provider_profile", "")
            model = data.get("model", "")
            if not provider_profile or not model:
                logger.warning(
                    f"Loadout '{name}': missing provider_profile or model, skipping"
                )
                continue
            result[name] = Loadout(
                name=name,
                provider_profile=provider_profile,
                model=model,
                temperature=data.get("temperature"),
                effort=data.get("effort", ""),
                max_tokens=data.get("max_tokens"),
                description=data.get("description", ""),
                implicit=False,
                compaction_threshold_k=data.get("compaction_threshold_k"),
            )
        return result

    def list_loadouts(self) -> List[Loadout]:
        """Explicit loadouts (sorted by name), then implicit ones.

        Implicit loadouts are synthesized from ``provider_profiles()``, in
        profile order. A provider's models are its cached live catalog when it
        has entries, or its bundled registry models as a cold-cache fallback.
        The profile's configured model is included either way (#2343).
        An implicit loadout is dropped when its name collides with an explicit
        loadout or with an implicit already emitted for an earlier provider
        profile -- first provider profile wins.

        The catalog is read from cache only, so this stays synchronous and
        never blocks. A provider whose catalog has not been fetched yet
        contributes its registry models (possibly none) and its configured
        model, if any -- call
        ``refresh_catalogs()`` to warm it. This is what lets proxy providers
        with no bundled registry entries (OpenRouter) appear at all.
        """
        explicit = self._explicit_loadouts()
        result: List[Loadout] = sorted(explicit.values(), key=lambda lo: lo.name)
        seen = set(explicit.keys())

        for profile in self.provider_profiles():
            provider = (profile.get_provider() or "").lower()
            if provider == "acp":
                command = tuple(getattr(profile, "command", ()) or ())
                result.append(
                    Loadout(
                        name=profile.name,
                        provider_profile=profile.name,
                        model=command[0] if command else profile.name,
                        description=(
                            getattr(profile, "install_guidance", "")
                            or getattr(profile, "description", "")
                        ),
                        implicit=True,
                    )
                )
                seen.add(profile.name)
                continue
            for model_name in self.models_for_profile(profile):
                if model_name in seen:
                    continue
                seen.add(model_name)
                result.append(
                    Loadout(
                        name=model_name,
                        provider_profile=profile.name,
                        model=model_name,
                        implicit=True,
                    )
                )
        return result

    def models_for_profile(self, profile: Any) -> List[str]:
        """The models a native provider profile exposes: its catalog or
        registry fallback, plus its configured model."""
        provider = (profile.get_provider() or "").lower()
        registry_provider = _REGISTRY_PROVIDER_ALIASES.get(provider, provider)
        # A live catalog with entries is the provider's list (#558): a
        # registry model it omits is not offered, since picking it fails
        # at the provider. The registry seeds only a cold or failed fetch,
        # or a provider with no listing API. Registry "custom"/"local"
        # entries are generic placeholders that match no real endpoint
        # (#447), so those endpoints use their live catalog instead of registry
        # placeholders. The profile's configured model is still included below
        # when that catalog is cold or unavailable.
        catalog = self._cached_catalog(profile)
        if catalog or provider in _LOCAL_ENDPOINT_PROVIDERS:
            model_names = []
        else:
            model_names = [
                name for name, _info in list_models_for_provider(registry_provider)
            ]
        model_names.extend(
            str(entry.get("id") or "") for entry in catalog if entry.get("id")
        )
        get_model = getattr(profile, "get_model", None)
        own_model = (get_model() if callable(get_model) else "") or ""
        if own_model:
            model_names.append(own_model)
        # A model switched off in Providers stays out of every picker; the
        # profile's own model always shows (#2343).
        hidden = set(getattr(profile, "hidden_models", ()) or ())
        return [name for name in model_names if name not in hidden or name == own_model]

    def list_choices(
        self, acp_options: Optional[Dict[str, Dict[str, List[str]]]] = None
    ) -> List[Dict[str, str]]:
        """Every provider profile x model x effort a session can start on, for
        the web UI's searchable model picker.

        Each configured profile's models, each at its own default (a blank
        effort: picking it clears an earlier level) and at every level a request
        on it carries, by the request's own rule (``accepted_efforts``: the
        registry's, none on Claude for a model it does not list). A model the
        registry says nothing about takes what its own profile's live catalog
        lists (Codex publishes them per model; an empty list is none), else
        none: no level is guessed. One endpoint's catalog says nothing about
        another's. An ACP harness offers the models its sessions last reported
        (``acp_options[profile name]``), each at the levels it reported for that
        model. An unobserved model has no advertised effort choices; another
        model's capabilities do not prove what it supports. It keeps its own
        default, so it gets a blank row only when it reports no levels. Saved
        loadouts are not rows: one saves to its provider profile, which every
        session on it shares, and a pick changes one session.
        """
        from kollabor_ai.profile_manager import EFFORT_LEVELS, accepted_efforts

        profiles = self.provider_profiles()
        # A model's levels barely change: an old catalog still names them.
        catalogs: Dict[str, Dict[str, List[str]]] = {}
        for profile in profiles:
            catalogs[profile.name] = {}
            for entry in self._cached_catalog(profile, max_age=float("inf")):
                said = _catalog_efforts(entry)
                if entry.get("id") and said is not None:
                    catalogs[profile.name][str(entry["id"])] = said
        rows: List[Dict[str, str]] = []
        for profile in profiles:
            provider = (profile.get_provider() or "").lower()
            unavailable_getter = getattr(
                self.profile_manager, "get_unavailable_models", None
            )
            unavailable = (
                set(unavailable_getter(profile.name) or [])
                if callable(unavailable_getter)
                else set()
            )
            if provider == "acp":
                reported = (acp_options or {}).get(profile.name) or {}
                seen = reported.get("efforts_by_model") or {}
                models = [str(m) for m in reported.get("models") or []] or [""]
                levels = {m: [str(e) for e in seen.get(m, [])] for m in models}
            else:
                own = [profile.get_model()] if profile.get_model() else []
                models = list(dict.fromkeys(own + self.models_for_profile(profile)))
                found = catalogs[profile.name]
                levels = {}
                for m in models:
                    accepted = accepted_efforts(provider, m)
                    said = (found.get(m) or []) if accepted is None else accepted
                    levels[m] = [e for e in said if e in EFFORT_LEVELS]
            for model in models:
                if model in unavailable:
                    continue
                efforts = levels[model]
                if provider != "acp" or not efforts:
                    efforts = [""] + efforts
                for effort in efforts:
                    rows.append({"profile": profile.name, "provider": provider, "model": model, "effort": effort})
        return rows

    @staticmethod
    def _cached_catalog(profile: Any, max_age: float = float("inf")) -> List[Dict[str, Any]]:
        """This profile's cached live catalog. Empty when cold or unavailable.

        Read with no TTL: an entry older than the cache's refresh interval is
        still the last list the provider served. Launch paths (``kollab
        --llm``, the startup default, ``/llm <name>``) never refresh it, and
        treating it as cold would bring the registry back and offer a model
        the account lacks (#558). The pickers refresh on open.
        """
        try:
            from kollabor_ai.model_catalog import cached_provider_models

            return list(cached_provider_models(profile, max_age=max_age))
        except Exception as exc:  # noqa: BLE001 -- catalog must never break listing
            logger.debug("cached catalog unavailable for %s: %s", profile, exc)
            return []

    async def refresh_catalogs(self) -> Dict[str, int]:
        """Fetch every configured provider's live catalog into the cache.

        Runs the fetches concurrently -- wall-clock is the slowest provider,
        not their sum. Returns ``{profile_name: model_count}``; a provider that
        fails or has no listing API reports 0 and is not an error. Callers
        re-read ``list_loadouts()`` afterwards to pick the results up.
        """
        try:
            from kollabor_ai.model_catalog import get_provider_models
        except Exception as exc:  # noqa: BLE001
            logger.warning("model catalog unavailable: %s", exc)
            return {}

        profiles = self.provider_profiles()
        if not profiles:
            return {}

        results = await asyncio.gather(
            *(get_provider_models(profile) for profile in profiles),
            return_exceptions=True,
        )

        counts: Dict[str, int] = {}
        for profile, models in zip(profiles, results):
            if isinstance(models, BaseException):
                logger.warning("catalog fetch failed for %s: %s", profile.name, models)
                counts[profile.name] = 0
            else:
                counts[profile.name] = len(models)
        logger.info("loadout catalogs refreshed: %s", counts)
        return counts

    def get(self, name: str) -> Optional[Loadout]:
        """Exact-name lookup (explicit or implicit)."""
        explicit = self._explicit_loadouts().get(name)
        if explicit is not None:
            return explicit  # without asking every provider for its models, one of them can be broken
        for loadout in self.list_loadouts():
            if loadout.name == name:
                return loadout
        return None

    def resolve(self, query: str) -> Tuple[Optional[Loadout], List[str]]:
        """Forgiving name resolution for CLI/command input.

        Resolution order: exact explicit -> exact implicit -> case-
        insensitive exact -> unique case-insensitive substring match.

        Returns:
            ``(loadout, [])`` on a match. ``(None, suggestions)`` on no
            unique match, where suggestions is up to 8 loadout names
            containing the query case-insensitively, or the closest names
            by edit distance when none contain it.
        """
        if not query:
            return None, []

        loadouts = self.list_loadouts()

        for loadout in loadouts:
            if not loadout.implicit and loadout.name == query:
                return loadout, []
        for loadout in loadouts:
            if loadout.implicit and loadout.name == query:
                return loadout, []

        query_lower = query.lower()
        for loadout in loadouts:
            if loadout.name.lower() == query_lower:
                return loadout, []

        contains = [lo for lo in loadouts if query_lower in lo.name.lower()]
        if len(contains) == 1:
            return contains[0], []

        if contains:
            return None, [lo.name for lo in contains][:8]

        names = [lo.name for lo in loadouts]
        return None, get_close_matches(query, names, n=8, cutoff=0.4)

    # ------------------------------------------------------------------
    # Writing (explicit loadouts only)
    # ------------------------------------------------------------------

    @staticmethod
    def _build_loadout_dict(
        provider_profile: str,
        model: str,
        temperature: Optional[float],
        effort: str,
        max_tokens: Optional[int],
        description: str,
        compaction_threshold_k: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Non-default fields only -- provider_profile + model are always kept."""
        data: Dict[str, Any] = {"provider_profile": provider_profile, "model": model}
        if temperature is not None:
            data["temperature"] = temperature
        if effort:
            data["effort"] = effort
        if max_tokens is not None:
            data["max_tokens"] = max_tokens
        if description:
            data["description"] = description
        if compaction_threshold_k is not None and compaction_threshold_k > 0:
            data["compaction_threshold_k"] = compaction_threshold_k
        return data

    def active_compaction_threshold_k(self) -> int:
        """The session's loadout explicit compaction threshold in thousands of tokens, 0 when unset.

        The session's loadout is the one recorded on the profile manager when
        the session started on it or switched to it. It counts only while its
        provider profile is the active one. Reads only stored config, so a
        usage-update check never resolves the model catalog (#1104).
        """
        profiles = self.profile_manager
        name = getattr(profiles, "active_loadout_name", None)
        if not isinstance(name, str) or not name:
            return 0
        loadout = self._explicit_loadouts().get(name)
        if loadout is None or loadout.provider_profile != profiles.active_profile_name:
            return 0
        return int(loadout.compaction_threshold_k or 0)

    def create(
        self,
        name: str,
        provider_profile: str,
        model: str,
        temperature: Optional[float] = None,
        effort: str = "",
        max_tokens: Optional[int] = None,
        description: str = "",
        compaction_threshold_k: Optional[int] = None,
    ) -> bool:
        """Create a new explicit loadout.

        Fails on an empty name, a name that already has an explicit
        loadout, or a ``provider_profile`` that doesn't exist.
        """
        if not name or not name.strip():
            logger.error("Loadout name cannot be empty")
            return False

        raw = self._raw_explicit_dict()
        if name in raw:
            logger.error(f"Loadout already exists: {name}")
            return False

        if self.profile_manager.get_profile(provider_profile) is None:
            logger.error(f"Unknown provider profile: {provider_profile}")
            return False

        if self.config is None:
            logger.error("No config available to persist loadout")
            return False

        # Mutate the whole "loadouts" dict and write it back as one key
        # (rather than a dotted "loadouts.<name>" path) so loadout names
        # that contain dots -- e.g. shadowing the implicit "gpt-5.6" --
        # are stored as a literal key instead of being split into nested
        # dicts by dot-path traversal.
        raw[name] = self._build_loadout_dict(
            provider_profile, model, temperature, effort, max_tokens, description,
            compaction_threshold_k,
        )
        return bool(self.config.save_key(self.CONFIG_KEY, raw))

    def update(self, name: str, **fields: Any) -> bool:
        """Update an existing explicit loadout. Refuses implicit/unknown names."""
        existing = self._explicit_loadouts().get(name)
        if existing is None:
            logger.error(f"Loadout not found (or not explicit): {name}")
            return False

        if self.config is None:
            logger.error("No config available to persist loadout")
            return False

        updated = self._updated_loadout_dict(existing, fields)
        if updated is None:
            return False

        raw = self._raw_explicit_dict()
        raw[name] = updated
        return bool(self.config.save_key(self.CONFIG_KEY, raw))

    def _updated_loadout_dict(
        self, existing: Loadout, fields: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Build an updated explicit record, rejecting unknown fields."""
        allowed = {
            "provider_profile",
            "model",
            "temperature",
            "effort",
            "max_tokens",
            "description",
            "compaction_threshold_k",
        }
        unknown = set(fields) - allowed
        if unknown:
            logger.error(f"Unknown loadout field(s): {', '.join(sorted(unknown))}")
            return None

        provider_profile = fields.get("provider_profile", existing.provider_profile)
        if "provider_profile" in fields and (
            self.profile_manager.get_profile(provider_profile) is None
        ):
            logger.error(f"Unknown provider profile: {provider_profile}")
            return None

        return self._build_loadout_dict(
            provider_profile,
            fields.get("model", existing.model),
            fields.get("temperature", existing.temperature),
            fields.get("effort", existing.effort),
            fields.get("max_tokens", existing.max_tokens),
            fields.get("description", existing.description),
            fields.get("compaction_threshold_k", existing.compaction_threshold_k),
        )

    def delete(self, name: str) -> bool:
        """Delete an explicit loadout. Refuses implicit/unknown names."""
        raw = self._raw_explicit_dict()
        if name not in raw:
            logger.error(f"Loadout not found (or not explicit): {name}")
            return False

        if self.config is None:
            logger.error("No config available to persist loadout")
            return False

        del raw[name]
        from kollabor_ai.jobs import JOBS, get_jobs

        changes: Dict[str, Any] = {self.CONFIG_KEY: raw}
        jobs = get_jobs(self.config)
        for job in JOBS:
            for field in ("use", "fallback"):
                if getattr(jobs[job], field) == name:
                    changes[f"kollabor.llm.jobs.{job}.{field}"] = ""

        save_keys = getattr(self.config, "save_keys", None)
        if callable(save_keys):
            return bool(save_keys(changes))
        if len(changes) > 1:
            logger.error("Cannot atomically clear jobs while deleting Profile %s", name)
            return False
        return bool(self.config.save_key(self.CONFIG_KEY, raw))

    def rename(self, old: str, new: str) -> bool:
        """Move an explicit loadout to a new name and repoint every job that named it, in one save.

        Fails on an empty new name, a missing old name, or a new name that already has an
        explicit loadout. Renaming to the same name succeeds without saving anything.
        """
        new = (new or "").strip()
        if not new:
            logger.error("Loadout name cannot be empty")
            return False

        raw = self._raw_explicit_dict()
        if old not in raw:
            logger.error(f"Loadout not found (or not explicit): {old}")
            return False
        if new == old:
            return True
        if new in raw:
            logger.error(f"Loadout already exists: {new}")
            return False

        if self.config is None:
            logger.error("No config available to persist loadout")
            return False

        raw[new] = raw.pop(old)
        from kollabor_ai.jobs import JOBS, get_jobs

        changes: Dict[str, Any] = {self.CONFIG_KEY: raw}
        jobs = get_jobs(self.config)
        for job in JOBS:
            for field in ("use", "fallback"):
                if getattr(jobs[job], field) == old:
                    changes[f"kollabor.llm.jobs.{job}.{field}"] = new

        save_keys = getattr(self.config, "save_keys", None)
        if callable(save_keys):
            return bool(save_keys(changes))
        if len(changes) > 1:
            logger.error("Cannot atomically repoint jobs while renaming Profile %s", old)
            return False
        return bool(self.config.save_key(self.CONFIG_KEY, raw))

    def rename_and_update(self, old: str, new: str, **fields: Any) -> bool:
        """Rename and edit an explicit loadout, repointing jobs in one save."""
        existing = self._explicit_loadouts().get(old)
        if existing is None:
            logger.error(f"Loadout not found (or not explicit): {old}")
            return False

        new = (new or "").strip()
        if not new:
            logger.error("Loadout name cannot be empty")
            return False

        raw = self._raw_explicit_dict()
        if new != old and new in raw:
            logger.error(f"Loadout already exists: {new}")
            return False

        if self.config is None:
            logger.error("No config available to persist loadout")
            return False

        updated = self._updated_loadout_dict(existing, fields)
        if updated is None:
            return False

        if new != old:
            raw.pop(old)
        raw[new] = updated

        changes: Dict[str, Any] = {self.CONFIG_KEY: raw}
        if new != old:
            from kollabor_ai.jobs import JOBS, get_jobs

            jobs = get_jobs(self.config)
            for job in JOBS:
                for field in ("use", "fallback"):
                    if getattr(jobs[job], field) == old:
                        changes[f"kollabor.llm.jobs.{job}.{field}"] = new

        save_keys = getattr(self.config, "save_keys", None)
        if callable(save_keys):
            return bool(save_keys(changes))
        if len(changes) > 1:
            logger.error(
                "Cannot atomically repoint jobs while renaming Profile %s", old
            )
            return False
        return bool(self.config.save_key(self.CONFIG_KEY, raw))

    # ------------------------------------------------------------------
    # Activation
    # ------------------------------------------------------------------

    async def _announce_model_switch(
        self,
        event_bus: Optional[Any],
        loadout: Loadout,
        previous_model: Optional[str],
    ) -> None:
        """Best-effort lifecycle notice after activating a loadout."""
        if not event_bus or not hasattr(event_bus, "get_service"):
            return
        try:
            hub = event_bus.get_service("hub_plugin")
            announce = getattr(hub, "announce_model_switch", None)
            if not callable(announce):
                return

            profile = self.profile_manager.get_profile(loadout.provider_profile)
            get_provider = getattr(profile, "get_provider", None)
            get_model = getattr(profile, "get_model", None)
            provider = (get_provider() if callable(get_provider) else "") or "unknown"
            model = loadout.model if provider == "acp" else (
                get_model() if callable(get_model) else getattr(profile, "model", "")
            ) or loadout.model
            await announce(
                profile_name=loadout.provider_profile,
                provider=provider,
                model=model,
                previous_model=previous_model,
            )
        except Exception:
            logger.debug("hub model-switch announcement failed", exc_info=True)

    def _sendable_effort(self, loadout: Loadout) -> str:
        """The loadout's effort, or "" when its provider never sends that level."""
        return loadout_sendable_effort(self.profile_manager, loadout)

    async def activate(
        self, loadout_or_name: Any, event_bus: Optional[Any] = None
    ) -> Optional[Loadout]:
        """Apply a loadout to its provider profile and activate it.

        Applies the loadout's set fields (model always; temperature/
        effort/max_tokens only when the loadout overrides them) to its
        provider profile via
        ``profile_manager.update_profile(..., save_to_config=True)``, then
        activates that provider profile -- through ``state_service`` when
        one is wired on ``event_bus`` (attach/daemon mode), otherwise
        directly plus the ``llm_service`` reinitialize/reload-tools
        fallback (mirrors
        ``handlers/model.py:ModelCommandHandler._set_active_profile_model``).

        Args:
            loadout_or_name: A loadout name to resolve, or an already-
                resolved ``Loadout`` instance.
            event_bus: Optional event bus used to look up "state_service"
                and "llm_service" for activation.

        Returns:
            The resolved Loadout, or None if resolution or the profile
            update failed. A concurrent ACP transition raises ValueError so
            callers can ask the user to retry.
        """
        loadout = (self.resolve(loadout_or_name)[0]
                   if isinstance(loadout_or_name, str) else loadout_or_name)
        if loadout is None:
            return None
        orchestrator = (event_bus.get_service("acp_orchestrator")
                        if event_bus and hasattr(event_bus, "get_service") else None)
        transition = getattr(orchestrator, "transition", None)
        if callable(transition):
            if getattr(orchestrator, "conversation_transitioning", False) is True:
                raise ValueError("ACP conversation change is in progress; retry when ready")
            if (getattr(orchestrator, "transitioning", False) is True
                    and getattr(orchestrator, "transition_owned_by_current_task", False) is not True):
                raise ValueError("ACP startup or profile change is in progress; retry when ready")
            current = self.profile_manager.get_active_profile()
            selected = self.profile_manager.get_profile(loadout.provider_profile)

            def is_acp(profile: Any) -> bool:
                provider = (profile.get_provider() if hasattr(profile, "get_provider")
                            else getattr(profile, "provider", ""))
                return str(provider).lower() == "acp"

            if is_acp(current) or is_acp(selected):
                with transition():
                    return await self._activate_owned(loadout, event_bus)
        return await self._activate_owned(loadout, event_bus)

    async def _activate_owned(
        self, loadout_or_name: Any, event_bus: Optional[Any] = None
    ) -> Optional[Loadout]:
        if isinstance(loadout_or_name, str):
            loadout, _suggestions = self.resolve(loadout_or_name)
        else:
            loadout = loadout_or_name

        if loadout is None:
            return None

        get_active_profile = getattr(self.profile_manager, "get_active_profile", None)
        current_profile = get_active_profile() if callable(get_active_profile) else None
        selected_profile = self.profile_manager.get_profile(loadout.provider_profile)
        selected_provider = (
            selected_profile.get_provider()
            if hasattr(selected_profile, "get_provider")
            else getattr(selected_profile, "provider", "")
        )
        orchestrator = None
        if event_bus and hasattr(event_bus, "get_service"):
            orchestrator = event_bus.get_service("acp_orchestrator")
        current_provider = (
            current_profile.get_provider()
            if hasattr(current_profile, "get_provider")
            else getattr(current_profile, "provider", "")
        )
        if str(selected_provider).lower() == "acp":
            try:
                validate_acp_loadout(loadout)
            except InvalidACPLoadoutError as exc:
                logger.error("%s", exc)
                return None
            if orchestrator is None:
                state_service = (
                    event_bus.get_service("state_service")
                    if event_bus and hasattr(event_bus, "get_service") else None
                )
                # An attached terminal delegates the named loadout to the
                # daemon's own panel, where the real ACP runner is owned.
                if getattr(state_service, "_rpc", None) is not None:
                    try:
                        outcome = await state_service.panel_action("llm", "activate", {"name": loadout.name})
                        return loadout if outcome.get("ok") is True else None
                    except Exception as exc:
                        logger.error("Remote ACP loadout activation failed (%s)", type(exc).__name__)
                return None

            model_value = acp_loadout_model(loadout, selected_profile)
            harness_entry = bool(loadout.implicit and not model_value)
            previous = current_profile if str(current_provider).lower() == "acp" else None
            prior_binding = (
                getattr(getattr(orchestrator, "runner", None), "binding", None)
                if previous is not None
                else None
            )
            prior_conversation = (
                getattr(orchestrator, "binding_conversation_id", None)
                if previous is not None
                else None
            )
            previous_loadout = getattr(orchestrator, "_loadout_override", None)
            previous_sessions = {
                name: dict(picks) for name, picks in getattr(orchestrator, "_session_options", {}).items()
            }
            try:
                if harness_entry:
                    orchestrator._loadout_override = None
                    await orchestrator.start(selected_profile)
                else:
                    await orchestrator.start(selected_profile, loadout=(model_value, loadout.effort))
                options = orchestrator.advertised_config_options()
                model = next((o for o in options if str(o.get("category") or "").lower() == "model"
                              or o.get("id") == "model"), None)
                effort = next((o for o in options if str(o.get("category") or "").lower() in {"thought_level", "effort"}
                               or o.get("id") == "effort"), None)
                if model_value and (not model or model.get("currentValue") != model_value):
                    raise ValueError("ACP harness did not apply the Profile model")
                if loadout.effort and (not effort or effort.get("currentValue") != loadout.effort):
                    raise ValueError("ACP harness did not apply the Profile effort")
                if not self.profile_manager.set_active_profile(loadout.provider_profile):
                    raise ValueError("ACP profile is no longer available")
                # Save only after the harness confirmed the complete loadout,
                # so a rejected effort cannot leave a half-saved model.
                picks = {}
                if model_value:
                    picks["model"] = model_value
                if loadout.effort:
                    picks["effort"] = loadout.effort
                if picks:
                    orchestrator._save_confirmed_options(picks)
            except BaseException as exc:
                logger.error("ACP loadout %r failed (%s)", loadout.name, type(exc).__name__)
                try:
                    await orchestrator.close()
                    orchestrator._loadout_override = previous_loadout
                    orchestrator._session_options = previous_sessions
                    if current_profile is not None:
                        self.profile_manager.set_active_profile(current_profile.name)
                    if previous is not None:
                        if prior_binding is not None and prior_conversation:
                            orchestrator.save_binding_for(prior_conversation, prior_binding)
                        await orchestrator.start(
                            previous,
                            resume_conversation=prior_conversation if prior_binding is not None else None,
                        )
                except Exception as restore_exc:
                    logger.error("Could not restore previous ACP session (%s)", type(restore_exc).__name__)
                    notice = getattr(orchestrator, "_show_notice", None)
                    if callable(notice):
                        notice("the previous harness could not be restarted and none is running "
                               f"({type(restore_exc).__name__})")
                if not isinstance(exc, Exception):
                    raise
                return None
            self.profile_manager.active_loadout_name = loadout.name
            await self._announce_model_switch(event_bus, loadout, None)
            return loadout

        closed_harness = None
        if str(current_provider).lower() == "acp" and orchestrator is not None:
            try:
                if getattr(orchestrator, "active", False):
                    await orchestrator.close()
            except Exception as exc:
                logger.error(
                    "Failed to close ACP runner before native activation (%s)",
                    type(exc).__name__,
                )
                return None
            closed_harness = orchestrator

        previous_model: Optional[str] = None
        get_profile = getattr(self.profile_manager, "get_profile", None)
        if callable(get_profile):
            previous_profile = get_profile(loadout.provider_profile)
            get_model = getattr(previous_profile, "get_model", None)
            previous_model = (
                get_model()
                if callable(get_model)
                else getattr(previous_profile, "model", None)
            )

        update_kwargs: Dict[str, Any] = {
            "model": loadout.model,
            "save_to_config": True,
        }
        if loadout.temperature is not None:
            update_kwargs["temperature"] = loadout.temperature
        loadout_effort = self._sendable_effort(loadout)
        if loadout_effort:
            update_kwargs["effort"] = loadout_effort
        if loadout.max_tokens is not None:
            update_kwargs["max_tokens"] = loadout.max_tokens

        if not self.profile_manager.update_profile(
            loadout.provider_profile, **update_kwargs
        ):
            logger.error(
                f"Loadout '{loadout.name}': failed to update provider "
                f"profile '{loadout.provider_profile}'"
            )
            return None

        state_service = None
        if event_bus and hasattr(event_bus, "get_service"):
            state_service = event_bus.get_service("state_service")

        synced = False
        if state_service and hasattr(state_service, "set_active_profile"):
            try:
                await state_service.set_active_profile(
                    loadout.provider_profile, reload_profile=True
                )
                synced = True
            except Exception as exc:  # noqa: BLE001 -- fall back to direct activation
                logger.warning(
                    "State-service loadout activation failed (%s)",
                    type(exc).__name__,
                )

        if not synced:
            self.profile_manager.set_active_profile(loadout.provider_profile)
            llm_service = None
            if event_bus and hasattr(event_bus, "get_service"):
                llm_service = event_bus.get_service("llm_service")
            if llm_service and hasattr(llm_service, "api_service"):
                profile = self.profile_manager.get_active_profile()
                await llm_service.api_service.reinitialize_provider(profile)
                await llm_service._load_native_tools()
            if closed_harness is not None:
                # Peer messages the closed harness still held are in the
                # conversation; one native turn answers them. The state service
                # path hands them over itself.
                try:
                    await closed_harness.hand_over_to_native()
                except Exception as exc:
                    logger.warning(
                        "Could not hand buffered ACP messages to profile %r (%s)",
                        loadout.provider_profile,
                        type(exc).__name__,
                    )

        self.profile_manager.active_loadout_name = loadout.name
        await self._announce_model_switch(event_bus, loadout, previous_model)
        return loadout
