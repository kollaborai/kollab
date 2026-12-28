"""Model command handler.

Handles /model command - quick model selector.
"""

import asyncio
import logging
from contextlib import nullcontext
from typing import Any, Dict

from kollabor_ai.profile_manager import redact_profile_endpoint
from kollabor_events.models import (
    CommandCategory,
    CommandDefinition,
    CommandMode,
    CommandResult,
    SlashCommand,
    SubcommandInfo,
    UIConfig,
)

from ..base import BaseCommandHandler

logger = logging.getLogger(__name__)
_ACP_OPTION_TIMEOUT = 10.0


class ModelCommandHandler(BaseCommandHandler):
    """Handles /model command - quick model selector."""

    MODAL_ACTIONS = {"select_model"}
    OPENROUTER_DEFAULT_MODEL = "deepseek/deepseek-v3.2"

    def __init__(
        self,
        command_registry,
        event_bus,
        profile_manager=None,
        llm_service=None,
    ):
        """Initialize model command handler.

        Args:
            command_registry: Command registry for registration.
            event_bus: Event bus for service lookup.
            profile_manager: Profile manager instance.
            llm_service: Optional LLM service instance.
        """
        super().__init__(command_registry, event_bus)
        self.profile_manager = profile_manager
        self._llm_service_override = llm_service

    @property
    def llm_service(self):
        """Get LLM service via override or service registry."""
        if self._llm_service_override is not None:
            return self._llm_service_override
        if not self.event_bus:
            # Without an event bus there is no registry to ask. Returning None
            # keeps callers on their "no live service" path instead of raising
            # after they have already persisted a profile edit.
            return None
        return self.event_bus.get_service("llm_service")

    def _acp_service(self):
        """Return the active ACP orchestrator, when the profile is ACP."""
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return None
        return self.event_bus.get_service("acp_orchestrator")

    def _remote_state(self):
        """The daemon state proxy when this terminal is attached."""
        if not self.event_bus or not hasattr(self.event_bus, "get_service"):
            return None
        state = self.event_bus.get_service("state_service")
        if getattr(state, "_rpc", None) is not None:
            return state
        return None

    async def _remote_effort(self, state: Any, level: str) -> CommandResult:
        """Read or set effort on the attached daemon through its Model panel."""
        try:
            panel = await state.get_panel("model", {})
            control = next(
                (item for item in panel.get("controls", [])
                 if isinstance(item, dict) and item.get("path") == "level"),
                None,
            )
            if control is None or not control.get("editable"):
                return CommandResult(
                    success=False,
                    message=(control or {}).get("help")
                    or "The attached session does not advertise a reasoning-effort option.",
                    display_type="error",
                )
            values = [value for value in control.get("options") or [] if isinstance(value, str)]
            if not level:
                return CommandResult(
                    success=True,
                    message=(
                        f"Reasoning effort: {control.get('value') or '(default)'}\n"
                        f"  Available: {', '.join(values)}\n"
                        "  Set with: /model effort <level>"
                    ),
                    display_type="info",
                )
            requested = next((value for value in values if value.lower() == level.strip().lower()), None)
            if requested is None:
                return CommandResult(
                    success=False,
                    message=f"Unknown effort level: {level}\n  Available: {', '.join(values)}",
                    display_type="error",
                )
            result = await state.panel_action("model", "effort", {"level": requested})
            success = result.get("ok") is True
            return CommandResult(
                success=success,
                message=str(result.get("message") or ("Effort updated." if success else "Could not update effort.")),
                display_type="success" if success else "error",
            )
        except Exception as exc:
            self.logger.warning("Attached model effort command failed (%s)", type(exc).__name__)
            return CommandResult(
                success=False,
                message="Could not reach the attached session's reasoning-effort settings.",
                display_type="error",
            )

    async def _remote_acp_model(self, state: Any, args: list[str]) -> CommandResult | None:
        """Use the daemon's harness model choices in an attached terminal."""
        try:
            profile = await state.get_active_profile()
            provider = str(getattr(profile, "provider", "") or "").lower()
            if not provider:
                return CommandResult(
                    success=False,
                    message="The attached session's active profile is unavailable.",
                    display_type="error",
                )
            if provider != "acp":
                return None
            if not args or args[0] in ("list", "ls", "search", "find"):
                panel = await state.get_panel("model", {})
                query = " ".join(args[1:]).strip().lower() if args else ""
                if query in ("all", "*"):
                    query = ""
                rows = [row for row in panel.get("rows", []) if isinstance(row, dict)]
                models = [
                    str(row["id"]) + (" (current)" if row.get("current") else "")
                    for row in rows if row.get("id") and query in str(row["id"]).lower()
                ]
                return CommandResult(
                    success=bool(models),
                    message=("ACP models: " + ", ".join(models) + "\nSet with: /model set <model>")
                    if models else "No advertised ACP models match.",
                    display_type="info" if models else "error",
                )
            if args[0] == "set" and len(args) < 2:
                return CommandResult(success=False, message="Usage: /model set <model>", display_type="error")
            model = args[1] if args[0] == "set" else args[0]
            result = await state.panel_action("model", "select", {"model": model})
            success = result.get("ok") is True
            return CommandResult(
                success=success,
                message=str(result.get("message") or ("Model updated." if success else "Could not update model.")),
                display_type="success" if success else "error",
            )
        except Exception as exc:
            self.logger.warning("Attached ACP model command failed (%s)", type(exc).__name__)
            return CommandResult(
                success=False,
                message="Could not reach the attached session's model settings.",
                display_type="error",
            )

    def _acp_options(self) -> list[dict[str, Any]]:
        service = self._acp_service()
        getter = getattr(service, "advertised_config_options", None)
        return getter() if callable(getter) else []

    @staticmethod
    def _acp_option(options: list[dict[str, Any]], category: str) -> dict[str, Any] | None:
        from kollabor_ai.acp_options import find_option

        return find_option(options, category)

    @staticmethod
    def _acp_option_values(option: dict[str, Any]) -> list[str]:
        from kollabor_ai.acp_options import option_values

        return option_values(option)

    async def _set_acp_option(self, category: str, value: str | bool, *, persist: bool = True) -> CommandResult:
        from kollabor.llm.acp_change_lock import change_lock

        service = self._acp_service()
        if service is None:
            return CommandResult(success=False, message="ACP session is not active.", display_type="error")
        try:
            async with change_lock(service):
                transition = getattr(service, "transition", None)
                with transition() if callable(transition) else nullcontext():
                    return await self._set_acp_option_locked(service, category, value, persist)
        except Exception as exc:
            logger.warning("ACP option transition failed (%s)", type(exc).__name__)
            return CommandResult(
                success=False, message="ACP session is changing; retry when ready.", display_type="error"
            )

    async def _set_acp_option_locked(self, service, category, value, persist):
        options = self._acp_options()
        option = self._acp_option(options, category)
        if option is None:
            return CommandResult(
                success=False,
                message=f"Active ACP harness does not advertise a {category} option.",
                display_type="error",
            )
        label = "model" if category == "model" else "reasoning effort"
        if option.get("type") == "select" and str(value) not in self._acp_option_values(option):
            return CommandResult(success=False, message=f"ACP {label} value is not advertised.", display_type="error")
        try:
            async with asyncio.timeout(_ACP_OPTION_TIMEOUT):
                if persist:
                    updated = await service.set_config_option(str(option["id"]), value)
                else:
                    updated = await service.set_config_option(str(option["id"]), value, persist=False)
        except asyncio.CancelledError:
            quarantine = getattr(service, "quarantine_config_options", None)
            if callable(quarantine):
                quarantine()
            raise
        except Exception as exc:
            # The request may have reached the harness even when its reply is lost.
            logger.warning("ACP %s option outcome unknown (%s)", label, type(exc).__name__)
            quarantine = getattr(service, "quarantine_config_options", None)
            if callable(quarantine):
                quarantine()
            return CommandResult(
                success=False,
                message="ACP configuration is unknown after an update error; restart the harness session.",
                data={"outcome_unknown": True},
                display_type="error",
            )
        actual = next((o.get("currentValue") for o in updated if o.get("id") == option["id"]), None)
        if actual != value:
            return CommandResult(
                success=False,
                message=f"ACP harness did not apply the requested {label}.",
                display_type="error",
            )
        return CommandResult(success=True, message=f"ACP {label} set to {value}.", display_type="success")

    async def _announce_hub_model_switch(
        self, profile: Any, previous_model: str | None = None
    ) -> None:
        """Best-effort lifecycle notice after a successful model change."""
        if not self.event_bus or profile is None:
            return
        try:
            hub = self.event_bus.get_service("hub_plugin")
            announce = getattr(hub, "announce_model_switch", None)
            if not callable(announce):
                return
            await announce(
                profile_name=profile.name,
                provider=profile.get_provider(),
                model=profile.get_model(),
                previous_model=previous_model,
            )
        except Exception:
            logger.debug("hub model-switch announcement failed", exc_info=True)

    def register_commands(self) -> None:
        """Register /model command."""
        model_command = CommandDefinition(
            name="model",
            description="Quick model selector",
            handler=self.handle_model,
            plugin_name="system",
            category=CommandCategory.SYSTEM,
            mode=CommandMode.STATUS_TAKEOVER,
            aliases=["mod", "m"],
            icon="[MODEL]",
            subcommands=[
                SubcommandInfo(
                    "list", "[query]", "Show model selection modal", terminal_only=True
                ),
                SubcommandInfo(
                    "search", "<query>", "Search provider model catalog", terminal_only=True
                ),
                SubcommandInfo(
                    "set", "<name>", "Switch to profile with specified model"
                ),
                SubcommandInfo(
                    "copy", "<source-profile> <new-name>",
                    "Copy a profile, including ACP command settings",
                ),
                SubcommandInfo(
                    "effort", "[level]", "Show or set reasoning effort (low..max)"
                ),
            ],
            ui_config=UIConfig(
                type="modal",
                navigation=["? ?", "Enter", "Esc"],
                height=12,
                title="Model Selector",
                footer="↑↓ navigate • Enter select • Esc exit",
            ),
        )
        self.command_registry.register_command(model_command)

    async def handle_model(self, command: SlashCommand) -> CommandResult:
        """Handle /model command - quick model selector.

        Shows a modal with all unique models across profiles.
        Selecting a model switches to the first profile that uses it.

        Args:
            command: Parsed slash command.

        Returns:
            Command execution result.
        """
        try:
            args = command.args or []
            remote = self._remote_state()
            if not args or args[0] not in ("copy", "duplicate"):
                if remote is not None and args and args[0] in ("effort", "reasoning"):
                    return await self._remote_effort(remote, args[1] if len(args) > 1 else "")
                if remote is not None:
                    result = await self._remote_acp_model(remote, args)
                    if result is not None:
                        return result
                elif self.event_bus and self.event_bus.get_service("attach_runtime_state"):
                    return CommandResult(
                        success=False,
                        message="The attached session's state service is unavailable.",
                        display_type="error",
                    )
            profile_manager = self.profile_manager
            if not profile_manager:
                return CommandResult(
                    success=False,
                    message="Profile manager not available",
                    display_type="error",
                )

            if not args:
                # Open the fullscreen model picker for the active provider
                return await self._show_model_picker()
            elif args[0] in ("copy", "duplicate"):
                if len(args) != 3:
                    return CommandResult(
                        success=False,
                        message="Usage: /model copy <source-profile> <new-name>",
                        display_type="error",
                    )
                try:
                    copied = profile_manager.duplicate_profile(args[1], args[2])
                except (ValueError, RuntimeError) as exc:
                    return CommandResult(
                        success=False,
                        message=f"Could not copy profile: {exc}",
                        display_type="error",
                    )
                return CommandResult(
                    success=True,
                    message=(
                        f"Copied profile {args[1]!r} to {copied.name!r}; "
                        f"provider={copied.get_provider()}, model={copied.get_model() or '(ACP)'}"
                    ),
                    display_type="success",
                )
            elif args[0] in ("list", "ls"):
                if len(args) >= 2 and args[1].lower() in ("all", "*"):
                    active_profile = profile_manager.get_active_profile()
                    if active_profile and active_profile.get_provider() == "openrouter":
                        return self._openrouter_catalog_hint_result()
                query = " ".join(args[1:]).strip() or None
                return await self._show_models_modal(query)
            elif args[0] in ("search", "find"):
                if len(args) < 2 or not " ".join(args[1:]).strip():
                    return self._openrouter_catalog_hint_result()
                query = " ".join(args[1:]).strip()
                return await self._show_models_modal(query)
            elif args[0] in ("effort", "reasoning"):
                # Show or set reasoning effort: /model effort [level]
                return await self._handle_effort(args[1] if len(args) > 1 else "")
            elif args[0] == "set" and len(args) >= 2:
                # Switch to model: /model set <name>
                model_name = args[1]
                return await self._switch_to_model(model_name)
            else:
                # Direct switch: /model <name>
                model_name = args[0]
                return await self._switch_to_model(model_name)

        except Exception as e:
            self.logger.error("Model command failed (%s)", type(e).__name__)
            return CommandResult(
                success=False,
                message=(
                    "Could not complete the model command. Check the selected "
                    "profile and application logs."
                ),
                display_type="error",
            )

    async def _get_models_modal_definition(
        self, filter_query: str | None = None
    ) -> Dict[str, Any]:
        """Get modal definition for model selection.

        Returns:
            Modal definition dictionary with models from all profiles.
        """
        profile_manager = self.profile_manager
        if not profile_manager:
            return {}

        active_profile = profile_manager.get_active_profile()
        active_model = active_profile.get_model() if active_profile else None
        active_provider = active_profile.get_provider() if active_profile else ""

        if active_provider == "openrouter":
            if filter_query:
                commands = await self._get_openrouter_model_commands(
                    active_model, filter_query
                )
                title = f"OpenRouter Models matching '{filter_query}'"
            else:
                commands = self._get_openrouter_recommended_model_commands(
                    active_model, profile_manager.list_profiles()
                )
                title = "Recommended OpenRouter Models"
            if commands:
                return {
                    "title": "OpenRouter Models",
                    "footer": (
                        "↑↓ navigate • Enter select • "
                        "/model search <query> for full catalog • Esc close"
                    ),
                    "sections": [
                        {
                            "title": (f"{title} (active: {active_model or 'none'})"),
                            "commands": commands,
                        }
                    ],
                    "actions": [
                        {"key": "Enter", "label": "Select", "action": "select"},
                        {"key": "Escape", "label": "Close", "action": "cancel"},
                    ],
                }

        # Build model -> profile mapping (use first profile with that model)
        model_commands = []
        seen_models = set()

        profiles = profile_manager.list_profiles()
        for profile in profiles:
            model = profile.get_model() or "unknown"
            if filter_query and filter_query.lower() not in model.lower():
                continue
            if model in seen_models:
                continue
            seen_models.add(model)

            is_active = model == active_model
            provider = profile.get_provider() or ""

            # Short provider display
            provider_display = ""
            if provider:
                provider_lower = provider.lower()
                if "anthropic" in provider_lower:
                    provider_display = "anthropic"
                elif "openai" in provider_lower:
                    provider_display = "openai"
                elif "glm" in provider_lower or "zhipu" in provider_lower:
                    provider_display = "glm"
                else:
                    provider_display = provider[:15]

            model_commands.append(
                {
                    "name": f"{'[*] ' if is_active else '    '}{model}",
                    "description": f"via {profile.name}"
                    + (f" ({provider_display})" if provider_display else ""),
                    "model_name": model,
                    "profile_name": profile.name,
                    "action": "select_model",
                }
            )

        return {
            "title": "Model Selector",
            "footer": "↑↓ navigate • Enter select • Esc close",
            "sections": [
                {
                    "title": f"Available Models (active: {active_model or 'none'})",
                    "commands": model_commands,
                }
            ],
            "actions": [
                {"key": "Enter", "label": "Select", "action": "select"},
                {"key": "Escape", "label": "Close", "action": "cancel"},
            ],
        }

    def _get_openrouter_recommended_model_commands(
        self, active_model: str | None, profiles: list[Any]
    ) -> list[Dict[str, Any]]:
        """Return a small OpenRouter shortlist without fetching the full catalog."""
        commands: list[Dict[str, Any]] = []
        seen: set[str] = set()

        def add_model(
            model_id: str | None,
            description: str,
            supports_tools: bool | None = None,
        ) -> None:
            if not model_id or model_id in seen:
                return
            seen.add(model_id)
            commands.append(
                {
                    "name": f"{'[*] ' if model_id == active_model else '    '}{model_id}",
                    "description": description,
                    "model_name": model_id,
                    "provider_catalog": "openrouter",
                    "supports_tools": supports_tools,
                    "action": "select_model",
                }
            )

        for profile in profiles:
            if profile.get_provider() != "openrouter":
                continue
            model = profile.get_model()
            if model == active_model:
                supports_tools = (
                    profile.get_supports_tools()
                    if hasattr(profile, "get_supports_tools")
                    else None
                )
                tools_note = (
                    "tools"
                    if supports_tools
                    else "no tools" if supports_tools is not None else "profile"
                )
                add_model(
                    model,
                    f"current • via {profile.name} • {tools_note}",
                    supports_tools,
                )

        add_model(
            self.OPENROUTER_DEFAULT_MODEL,
            "default • balanced coding/chat • tools",
            True,
        )

        for profile in profiles:
            if profile.get_provider() != "openrouter":
                continue
            model = profile.get_model()
            supports_tools = (
                profile.get_supports_tools()
                if hasattr(profile, "get_supports_tools")
                else None
            )
            add_model(model, f"saved profile • via {profile.name}", supports_tools)

        return commands

    async def _get_openrouter_model_commands(
        self, active_model: str | None, filter_query: str | None = None
    ) -> list[Dict[str, Any]]:
        """Fetch OpenRouter's live model catalog for the active profile."""
        if not filter_query:
            return []
        try:
            from kollabor_ai.providers.openrouter_model_info import OpenRouterModelInfo

            model_info = OpenRouterModelInfo()
            models = await model_info.list_models()
        except Exception as e:
            self.logger.warning(
                "Unable to fetch OpenRouter models (%s)", type(e).__name__
            )
            return []

        commands: list[Dict[str, Any]] = []
        needle = filter_query.lower() if filter_query else ""
        for model in models:
            model_id = str(model.get("id") or "")
            if not model_id:
                continue
            model_name = str(model.get("name") or "")
            if (
                needle
                and needle not in model_id.lower()
                and needle not in model_name.lower()
            ):
                continue
            context_length = model.get("context_length")
            supported_parameters = model.get("supported_parameters") or []
            supports_tools = (
                "tools" in supported_parameters or "tool_choice" in supported_parameters
            )
            token_note = (
                f"{context_length:,} ctx"
                if isinstance(context_length, int)
                else "OpenRouter"
            )
            tool_note = "tools" if supports_tools else "no tools"
            commands.append(
                {
                    "name": f"{'[*] ' if model_id == active_model else '    '}{model_id}",
                    "description": f"{token_note} • {tool_note}",
                    "model_name": model_id,
                    "provider_catalog": "openrouter",
                    "supports_tools": supports_tools,
                    "action": "select_model",
                }
            )
        return commands

    def _openrouter_catalog_hint_result(self) -> CommandResult:
        """Return a non-spammy hint for OpenRouter's large catalog."""
        return CommandResult(
            success=False,
            message=(
                "OpenRouter has a very large model catalog.\n"
                "Use `/model` for the recommended shortlist, or search directly:\n"
                "  /model search deepseek\n"
                "  /model search qwen\n"
                "  /model search claude"
            ),
            display_type="info",
        )

    async def _show_models_modal(
        self, filter_query: str | None = None
    ) -> CommandResult:
        """Show the model selection modal.

        Returns:
            Command result with modal definition.
        """
        modal_def = await self._get_models_modal_definition(filter_query)

        # Check if any models exist
        model_commands = modal_def.get("sections", [{}])[0].get("commands", [])
        if not model_commands:
            return CommandResult(
                success=False,
                message=(
                    f"No models available matching: {filter_query}"
                    if filter_query
                    else "No models available"
                ),
                display_type="error",
            )

        return CommandResult(
            success=True,
            message="Select a model",
            ui_config=UIConfig(
                type="modal",
                title=modal_def["title"],
                height=int(modal_def.get("height", 20)),
                modal_config=modal_def,
            ),
            display_type="modal",
        )

    @staticmethod
    def _provider_label(provider: str) -> str:
        """Human-readable provider name for the picker title."""
        return {
            "openai_responses": "OpenAI (ChatGPT)",
            "openai": "OpenAI",
            "anthropic": "Anthropic",
            "openrouter": "OpenRouter",
            "gemini": "Gemini",
            "azure": "Azure OpenAI",
            "custom": "Custom",
        }.get((provider or "").lower(), provider or "provider")

    @staticmethod
    def _registry_note(info: Dict[str, Any]) -> str:
        """Short right-aligned descriptor for a registry model row."""
        parts = []
        window = info.get("context_window")
        if isinstance(window, int) and window > 0:
            parts.append(
                f"{window / 1_000_000:.2f}M ctx".replace(".00M", "M")
                if window >= 1_000_000
                else f"{window // 1000}K ctx"
            )
        price_in, price_out = info.get("pricing_in"), info.get("pricing_out")
        if isinstance(price_in, (int, float)) and isinstance(price_out, (int, float)):
            parts.append(f"${price_in:g}/${price_out:g}")
        return " • ".join(parts)

    def _build_known_models(self, provider: str, current_model: str) -> list:
        """Models we already know for a provider, before the live catalog lands.

        Order sets picker priority: current model, then same-provider saved
        profiles, then the bundled registry. The registry seed is what gives
        providers without a listing API (plain OpenAI keys, Gemini, custom
        OpenAI-compatible endpoints) a populated list instead of one row.
        """
        known: list = []
        if current_model:
            known.append({"id": current_model, "note": "current"})
        pm = self.profile_manager
        if pm:
            for p in pm.list_profiles():
                if (p.get_provider() or "") == provider and p.get_model():
                    known.append({"id": p.get_model(), "note": f"via {p.name}"})

        try:
            from kollabor_ai.model_registry import list_models_for_provider

            # Registry "custom"/"local" entries are generic placeholders that
            # match no real endpoint (#447): only the live catalog lists them.
            seeds = (
                []
                if provider in ("custom", "local")
                else list_models_for_provider(provider)
            )
            for name, info in seeds:
                known.append({"id": name, "note": self._registry_note(info)})
        except Exception as e:  # noqa: BLE001 - registry must never block the picker
            logger.warning(
                "model registry seed failed for provider=%s: %s", provider, e
            )

        return known

    def _get_altview_stack_manager(self):
        """Fetch (or lazily create) the AltView stack manager, or None."""
        stack_mgr = self.event_bus.get_service("altview_stack_manager")
        if stack_mgr:
            return stack_mgr
        try:
            from kollabor_tui.altview.stack_manager import AltViewStackManager

            renderer = self.event_bus.get_service("renderer")
            stack_mgr = AltViewStackManager(self.event_bus, renderer)
            self.event_bus.register_service("altview_stack_manager", stack_mgr)
            return stack_mgr
        except Exception as e:
            self.logger.error("Failed to create AltView stack manager: %s", e)
            return None

    async def _show_model_picker(self) -> CommandResult:
        """Open the fullscreen model picker for the active provider.

        Shows the current model, same-provider saved-profile models, and the
        provider's live catalog (fetched async). Selecting or typing a model
        switches the active profile to it.
        """
        profile_manager = self.profile_manager
        if not profile_manager:
            return CommandResult(
                success=False,
                message="Profile manager not available",
                display_type="error",
            )

        active = profile_manager.get_active_profile()
        provider = (active.get_provider() if active else "") or ""
        current = (active.get_model() if active else "") or ""

        if provider == "acp":
            options = self._acp_options()
            model = self._acp_option(options, "model")
            if model is None:
                return CommandResult(
                    success=False,
                    message="Active ACP harness does not advertise a model option.",
                    display_type="error",
                )
            values = self._acp_option_values(model)
            return CommandResult(
                success=True,
                message=(
                    "ACP models: " + ", ".join(values)
                    + "\nSet with: /model set <model>"
                ),
                display_type="info",
            )

        known = self._build_known_models(provider, current)

        stack_mgr = self._get_altview_stack_manager()
        if not stack_mgr:
            # Fall back to the legacy modal if the AltView stack is unavailable
            return await self._show_models_modal()

        from plugins.altview.model_picker_altview import ModelPickerAltView

        picker = ModelPickerAltView()
        picker.set_context(active, known, current, self._provider_label(provider))

        # push() blocks until the user selects or cancels. reuse=False: the
        # picker is one-shot -- run this fresh instance (we read its
        # selected_model below), not a cached view from a prior /model.
        await stack_mgr.push(picker, "model-picker", reuse=False)

        selected = picker.selected_model
        if not selected:
            return CommandResult(
                success=True,
                message="model selection cancelled",
                display_type="info",
            )
        if selected == current:
            return CommandResult(
                success=True,
                message=f"already using model: {selected}",
                display_type="info",
            )

        # Apply the chosen model to the active profile (persisted + reinit)
        return await self._set_active_profile_model(selected)

    async def _model_effort_levels(self, profile) -> list:
        """Effort levels the active model accepts, best-effort.

        The codex backend publishes them per model; any other model gets the
        registry's levels for it, else what every effort API takes.
        """
        from kollabor.panels.llm import effort_provider
        from kollabor_ai.profile_manager import EFFORT_LEVELS

        provider = (effort_provider(profile) or "").lower()
        if provider == "openai_responses":
            try:
                from kollabor_ai.oauth import OAuthTokenStorage
                from kollabor_ai.oauth.openai_oauth import query_codex_model_details

                tokens = await OAuthTokenStorage().load_tokens(
                    "openai", auto_refresh=True
                )
                if tokens:
                    details = await query_codex_model_details(
                        tokens.access_token, tokens.account_id
                    )
                    model = profile.get_model()
                    for entry in details:
                        if entry.get("slug") != model:
                            continue
                        levels = [
                            str(level.get("effort"))
                            for level in entry.get("supported_reasoning_levels") or []
                            if isinstance(level, dict) and level.get("effort")
                        ]
                        if levels:
                            return levels
            except Exception as e:  # noqa: BLE001 - fall back to the registry
                self.logger.debug("codex effort levels unavailable: %s", e)

        from kollabor_ai.profile_manager import accepted_efforts, effort_unsupported_reason

        levels = accepted_efforts(provider, profile.get_model())
        return [level for level in (levels if levels is not None else EFFORT_LEVELS)
                if not effort_unsupported_reason(provider, level)]

    async def _handle_effort(self, level: str) -> CommandResult:
        """Show or set the active profile's reasoning effort.

        Effort is opt-in: with no level stored, requests carry no effort field
        and the model uses its own default.
        """
        profile_manager = self.profile_manager
        profile = profile_manager.get_active_profile() if profile_manager else None
        if not profile:
            return CommandResult(
                success=False,
                message="Active profile not available",
                display_type="error",
            )

        from kollabor.panels.llm import effort_provider
        from kollabor_ai.providers.tuning import EFFORT_SUPPORTED_PROVIDERS

        provider = (effort_provider(profile) or "").lower()
        if provider == "acp":
            category = "thought_level"
            option = self._acp_option(self._acp_options(), category)
            if option is None:
                category = "effort"
                option = self._acp_option(self._acp_options(), category)
            if option is None:
                return CommandResult(
                    success=False,
                    message="Active ACP harness does not advertise a reasoning-effort option.",
                    display_type="error",
                )
            values = self._acp_option_values(option)
            if not level:
                return CommandResult(
                    success=True,
                    message=(
                        f"ACP reasoning effort: {option.get('currentValue', '(default)')}\n"
                        f"  Available: {', '.join(values)}\n"
                        "  Set with: /model effort <level>"
                    ),
                    display_type="info",
                )
            requested = level.strip()
            if requested.lower() in {value.lower() for value in values}:
                requested = next(value for value in values if value.lower() == requested.lower())
            else:
                return CommandResult(
                    success=False,
                    message=f"Unknown ACP effort level: {level}\n  Available: {', '.join(values)}",
                    display_type="error",
                )
            return await self._set_acp_option(category, requested)

        if provider not in EFFORT_SUPPORTED_PROVIDERS:
            # Reporting success here would be a lie: the field is dropped when
            # the payload is built (Gemini has no effort parameter at all).
            return CommandResult(
                success=False,
                message=(
                    f"{self._provider_label(provider)} has no reasoning-effort "
                    f"parameter — nothing to set.\n"
                    f"  Supported: {', '.join(sorted(EFFORT_SUPPORTED_PROVIDERS))}"
                ),
                display_type="error",
            )

        levels = await self._model_effort_levels(profile)
        available = ", ".join(levels) or "no effort levels for this model"
        current = profile.get_effort() or "(model default)"

        if not level:
            return CommandResult(
                success=True,
                message=(
                    f"Reasoning effort: {current}\n"
                    f"  Model: {profile.get_model()}\n"
                    f"  Available: {available}\n"
                    f"  Set with: /model effort <level>  (or 'default' to clear)"
                ),
                display_type="info",
            )

        requested = level.strip().lower()
        # none is a level wherever the provider takes it; elsewhere it still clears
        if requested in ("default", "clear", "off") or (
            requested == "none" and requested not in levels
        ):
            requested = ""
        elif requested not in levels:
            return CommandResult(
                success=False,
                message=(
                    f"Unknown effort level: {level}\n"
                    f"  Available: {available}"
                ),
                display_type="error",
            )

        if not profile_manager.update_profile(
            profile.name, effort=requested, save_to_config=True
        ):
            return CommandResult(
                success=False,
                message=f"Unable to update effort on profile: {profile.name}",
                display_type="error",
            )

        await self._reload_active_profile(profile.name)

        return CommandResult(
            success=True,
            message=(
                f"Reasoning effort: {requested or '(model default)'}\n"
                f"  Profile: {profile.name}\n"
                f"  Model: {profile.get_model()}"
            ),
            display_type="success",
        )

    async def _reload_active_profile(self, profile_name: str) -> None:
        """Re-activate a profile so an edited field reaches the live provider.

        In attach mode the daemon owns the provider, so activation has to go
        through state_service with an explicit registry reload; otherwise the
        local llm_service reinitializes directly.
        """
        state_service = None
        if self.event_bus and hasattr(self.event_bus, "get_service"):
            state_service = self.event_bus.get_service("state_service")
        if state_service and hasattr(state_service, "set_active_profile"):
            try:
                await state_service.set_active_profile(
                    profile_name, reload_profile=True
                )
                return
            except Exception as exc:
                self.logger.warning(
                    "State-service profile activation failed (%s)",
                    type(exc).__name__,
                )

        llm_service = self.llm_service
        if llm_service and hasattr(llm_service, "api_service"):
            profile = self.profile_manager.get_active_profile()
            await llm_service.api_service.reinitialize_provider(profile)

    async def _switch_to_model(self, model_name: str) -> CommandResult:
        """Switch to profile with specified model.

        Args:
            model_name: Model name to switch to.

        Returns:
            Command result.
        """
        profile_manager = self.profile_manager
        if not profile_manager:
            return CommandResult(
                success=False,
                message="Profile manager not available",
                display_type="error",
            )

        get_active = getattr(profile_manager, "get_active_profile", None)
        active_profile = get_active() if callable(get_active) else None
        if active_profile and active_profile.get_provider() == "acp":
            return await self._set_acp_option("model", model_name)

        # Find first profile with this model
        profiles = profile_manager.list_profiles()
        target_profile = None

        for profile in profiles:
            if profile.get_model() == model_name:
                target_profile = profile.name
                break

        if not target_profile:
            # Try partial match
            model_lower = model_name.lower()
            for profile in profiles:
                if model_lower in (profile.get_model() or "").lower():
                    target_profile = profile.name
                    break

        if target_profile:
            return await self._switch_profile(target_profile)

        active_profile = profile_manager.get_active_profile()
        if active_profile and active_profile.get_provider() == "openrouter":
            supports_tools = await self._lookup_openrouter_tool_support(model_name)
            return await self._set_active_profile_model(model_name, supports_tools)
        else:
            available = "\n  ".join(p.get_model() for p in profiles if p.get_model())
            return CommandResult(
                success=False,
                message=f"Model not found: {model_name}\nAvailable:\n  {available}",
                display_type="error",
            )

    async def _lookup_openrouter_tool_support(self, model_name: str) -> bool | None:
        """Return OpenRouter tool support for a model when catalog data exists."""
        try:
            commands = await self._get_openrouter_model_commands(
                active_model=None, filter_query=model_name
            )
        except Exception:
            return None
        for command in commands:
            if command.get("model_name") == model_name:
                supports = command.get("supports_tools")
                return bool(supports) if supports is not None else None
        return None

    async def _set_active_profile_model(
        self, model_name: str, supports_tools: bool | None = None
    ) -> CommandResult:
        """Update the active profile to a provider-catalog model."""
        profile_manager = self.profile_manager
        llm_service = self.llm_service
        if not profile_manager:
            return CommandResult(
                success=False,
                message="Profile manager not available",
                display_type="error",
            )

        profile = profile_manager.get_active_profile()
        if not profile:
            return CommandResult(
                success=False,
                message="Active profile not available",
                display_type="error",
            )
        previous_model = profile.get_model()

        if not profile_manager.update_profile(
            profile.name,
            model=model_name,
            supports_tools=supports_tools,
            save_to_config=True,
        ):
            return CommandResult(
                success=False,
                message=f"Unable to update active profile model: {model_name}",
                display_type="error",
            )

        profile = profile_manager.get_active_profile()

        # In attach mode the daemon owns the request provider. The model edit
        # above happens in the client profile manager, so route activation
        # through state_service with an explicit registry reload; otherwise
        # the daemon keeps the old model until restart.
        state_service = None
        if self.event_bus and hasattr(self.event_bus, "get_service"):
            state_service = self.event_bus.get_service("state_service")
        synced = False
        if state_service and hasattr(state_service, "set_active_profile"):
            try:
                await state_service.set_active_profile(
                    profile.name, reload_profile=True
                )
                synced = True
            except Exception as exc:
                self.logger.warning(
                    "State-service model activation failed (%s)",
                    type(exc).__name__,
                )

        if not synced and llm_service and hasattr(llm_service, "api_service"):
            await llm_service.api_service.reinitialize_provider(profile)
            await llm_service._load_native_tools()

        await self._announce_hub_model_switch(profile, previous_model)

        return CommandResult(
            success=True,
            message=(
                f"Updated active profile model\n"
                f"  Profile: {profile.name}\n"
                f"  Provider: {profile.get_provider()}\n"
                f"  Model: {profile.get_model()}"
            ),
            display_type="success",
        )

    async def _switch_profile(self, profile_name: str) -> CommandResult:
        """Switch to a different profile.

        Args:
            profile_name: Name of profile to switch to.

        Returns:
            Command result.
        """
        profile_manager = self.profile_manager
        llm_service = self.llm_service

        if not profile_manager:
            return CommandResult(
                success=False,
                message="Profile manager not available",
                display_type="error",
            )

        profile = profile_manager.get_profile(profile_name)
        if profile is None:
            available_list = "\n  ".join(profile_manager.get_profile_names())
            return CommandResult(
                success=False,
                message=f"Profile not found: {profile_name}\nAvailable:\n  {available_list}",
                display_type="error",
            )

        previous_profile = profile_manager.get_active_profile()
        previous_model = (
            previous_profile.get_model() if previous_profile is not None else None
        )
        service_handled_switch = False
        if llm_service and callable(getattr(llm_service, "switch_profile", None)):
            try:
                switched = await llm_service.switch_profile(profile_name)
            except Exception as exc:
                self.logger.warning(
                    "Profile switch failed for %r (%s)",
                    profile_name,
                    type(exc).__name__,
                )
                return CommandResult(
                    success=False,
                    message=(
                        f"Could not switch to profile {profile_name!r}. "
                        "Check the profile configuration and application logs."
                    ),
                    display_type="error",
                )
            if not switched:
                return CommandResult(
                    success=False,
                    message=f"Could not switch to profile {profile_name!r}; see the log for details.",
                    display_type="error",
                )
            profile = profile_manager.get_active_profile()
            service_handled_switch = True
        elif str(profile.get_provider() or "").lower() == "acp":
            acp_service = self._acp_service()
            if acp_service is None:
                return CommandResult(
                    success=False,
                    message=(
                        f"Cannot switch to ACP profile {profile_name!r}: "
                        "the ACP harness is not running."
                    ),
                    display_type="error",
                )
            try:
                started = await acp_service.start(profile)
                if started is False:
                    return CommandResult(
                        success=False,
                        message=f"Could not start ACP profile {profile_name!r}",
                        display_type="error",
                    )
                if not profile_manager.set_active_profile(profile_name):
                    await acp_service.close()
                    raise RuntimeError("profile is no longer registered")
            except Exception as exc:
                self.logger.warning(
                    "ACP profile start failed for %r (%s)",
                    profile_name,
                    type(exc).__name__,
                )
                return CommandResult(
                    success=False,
                    message=(
                        f"Could not start ACP profile {profile_name!r}. "
                        "Check its adapter command and application logs."
                    ),
                    display_type="error",
                )
        else:
            if llm_service and hasattr(llm_service, "api_service"):
                reinitialized = await llm_service.api_service.reinitialize_provider(
                    profile
                )
                if reinitialized is False:
                    return CommandResult(
                        success=False,
                        message=f"Provider for profile {profile_name!r} could not be initialized.",
                        display_type="error",
                    )
                if hasattr(llm_service, "_load_native_tools"):
                    await llm_service._load_native_tools()
            if not profile_manager.set_active_profile(profile_name):
                return CommandResult(
                    success=False,
                    message=f"Profile not found: {profile_name}",
                    display_type="error",
                )

        if profile is None:
            profile = profile_manager.get_active_profile()
        if profile is None:
            return CommandResult(
                success=False,
                message=f"Profile {profile_name!r} is no longer active",
                display_type="error",
            )
        if not service_handled_switch:
            await self._announce_hub_model_switch(profile, previous_model)
        tools_mode = "enabled" if profile.get_supports_tools() else "disabled"
        provider = profile.get_provider() or "unknown provider"
        if provider.lower() == "acp":
            command = getattr(profile, "command", ()) or ()
            target = (
                f"ACP adapter: {str(command[0]).replace(chr(92), '/').rsplit('/', 1)[-1]}"
                if command
                else "ACP command missing"
            )
        else:
            endpoint_getter = getattr(profile, "get_display_endpoint", None)
            endpoint = (
                endpoint_getter()
                if callable(endpoint_getter)
                else redact_profile_endpoint(profile.get_endpoint())[0]
            )
            target = endpoint or f"{provider} default endpoint"
        return CommandResult(
            success=True,
            message=(
                f"Switched to profile: {profile_name}\n"
                f"  Provider: {provider}\n"
                f"  Model: {profile.get_model()}\n"
                f"  Target: {target}\n"
                f"  Tools: {tools_mode}"
            ),
            display_type="success",
        )

    async def handle_modal_action(self, action: str, data: Dict) -> Dict:
        """Handle model modal actions. MUTATE data in-place."""
        if action == "select_model":
            profile_name = data.get("command", {}).get("profile_name")
            model_name = data.get("command", {}).get("model_name")
            provider_catalog = data.get("command", {}).get("provider_catalog")
            supports_tools = data.get("command", {}).get("supports_tools")
            if provider_catalog == "openrouter" and model_name and self.profile_manager:
                profile = self.profile_manager.get_active_profile()
                previous_model = profile.get_model() if profile else None
                if profile and self.profile_manager.update_profile(
                    profile.name,
                    model=model_name,
                    supports_tools=supports_tools,
                    save_to_config=True,
                ):
                    llm_service = self.llm_service
                    if llm_service and hasattr(llm_service, "api_service"):
                        llm_service.create_background_task(
                            lambda: llm_service.api_service.reinitialize_provider(
                                profile
                            ),
                            name="reinitialize_provider",
                        )
                        llm_service.create_background_task(
                            lambda: llm_service._load_native_tools(),
                            name="reload_native_tools",
                        )
                    await self._announce_hub_model_switch(profile, previous_model)
                    data["display_messages"] = [
                        (
                            "system",
                            (
                                f"[ok] Updated active model: {model_name}\n"
                                f"  Profile: {profile.name}\n"
                                f"  Provider: {profile.get_provider()}"
                            ),
                            {},
                        ),
                    ]
                return data
            if profile_name and self.profile_manager:
                result = await self._switch_profile(profile_name)
                data["display_messages"] = [
                    (
                        "system" if result.success else "error",
                        f"[ok] {result.message}" if result.success else f"[err] {result.message}",
                        {"display_type": result.display_type},
                    ),
                ]
        return data
