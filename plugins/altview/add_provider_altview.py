"""Three step Add Provider wizard: Provider, Name, Connect."""

from __future__ import annotations

import os
import re
from typing import Any

from kollabor.panels.setup import (
    PROVIDERS,
    ActivationUnconfirmed,
    ProviderChoice,
    create_and_activate_profile,
    redact_error,
)
from kollabor_tui.altview.base import AltView, AltViewMetadata
from kollabor_tui.design_system import C, T, solid, solid_fg
from kollabor_tui.key_parser import KeyPress

HARNESS = ProviderChoice(
    key="harness",
    label="ACP Harness",
    provider="acp",
    blurb="Run an agent app over ACP.",
    needs_key=False,
)


class AddProviderAltView(AltView):
    """Connection wizard with type-specific fields and masked credentials."""

    def __init__(self, existing_profile: Any = None) -> None:
        super().__init__(
            AltViewMetadata(
                plugin_type="add-provider",
                description="Add a provider connection",
                version="1.0.0",
                author="Kollabor",
                category="system",
                icon="[PROV]",
                aliases=[],
                supports_named_sessions=False,
                supports_background=False,
            )
        )
        self._profile_manager: Any = None
        self._llm_service: Any = None
        self._event_bus: Any = None
        self._renderer: Any = None
        self._existing_profile = existing_profile
        self._providers = [p for p in PROVIDERS if not p.advanced] + [HARNESS]
        self._stage = "provider"
        self._provider_index = 0
        self._provider: ProviderChoice | None = None
        self._name = ""
        self._api_key_env_enabled = False
        self._fields: list[tuple[str, str, bool]] = []
        self._values: dict[str, str] = {}
        self._field_index = 0
        self._error = ""
        self._note = ""
        self.result_cancelled = False
        self.result_launch_oauth = False
        self.result_saved = False
        self.result_profile_name = ""
        self.result_summary = ""
        self.result_advanced = False

    def set_context(self, profile_manager=None, llm_service=None, event_bus=None):
        self._profile_manager = profile_manager
        self._llm_service = llm_service
        self._event_bus = event_bus

    async def on_enter(self, renderer: Any) -> None:
        self._renderer = renderer
        if self._existing_profile is not None:
            provider_name = self._existing_profile.get_provider()
            self._provider = next(
                (p for p in self._providers if p.provider == provider_name),
                ProviderChoice(
                    key=provider_name,
                    label=provider_name,
                    provider=provider_name,
                    needs_key=False,
                ),
            )
            self._name = self._existing_profile.name
            self._configure_fields()
            self._values["model"] = self._existing_profile.get_model() or ""
            self._api_key_env_enabled = bool(getattr(self._existing_profile, "api_key_env", ""))
            self._values["base_url"] = self._existing_profile.get_endpoint() or ""
            if provider_name == "acp":
                command = tuple(self._existing_profile.command or ())
                self._values["command"] = command[0] if command else ""
                self._values["arguments"] = " ".join(command[1:])
                self._values["environment"] = ", ".join(
                    f"{key}={value}"
                    for key, value in getattr(self._existing_profile, "env", {}).items()
                )
            self._stage = "connect"

    async def render_frame(self, delta_time: float) -> bool:
        if (
            not self._renderer
            or self.result_cancelled
            or self.result_saved
            or self.result_launch_oauth
        ):
            return False
        width, height = self._renderer.get_terminal_size()
        theme = T()
        self._renderer.clear_screen()
        self._renderer.write_at(
            0, 0, solid_fg(str(C["half_bottom"]) * width, theme.primary[0]), ""
        )
        self._renderer.write_at(
            0,
            1,
            solid(
                "  Add Provider".ljust(width), theme.primary[0], theme.text_dark, width
            ),
            "",
        )
        steps = (
            "  › 1.Provider     2.Name     3.Connect"
            if self._stage == "provider"
            else (
                "  ✓ 1.Provider     › 2.Name     3.Connect"
                if self._stage == "name"
                else "  ✓ 1.Provider     ✓ 2.Name     › 3.Connect"
            )
        )
        self._renderer.write_at(
            2,
            3,
            solid(steps.ljust(width - 2), theme.dark[0], theme.text, width - 2),
            "",
        )
        if self._stage == "provider":
            for idx, choice in enumerate(self._providers):
                label = f"{'›' if idx == self._provider_index else ' '} {choice.label.strip()}"
                self._renderer.write_at(
                    2,
                    5 + idx,
                    solid(
                        label.ljust(width - 4),
                        (
                            theme.primary[0]
                            if idx == self._provider_index
                            else theme.dark[0]
                        ),
                        theme.text_dark if idx == self._provider_index else theme.text,
                        width - 4,
                    ),
                    "",
                )
        elif self._stage == "name":
            self._write(
                5,
                f"Provider: {self._provider.label.strip() if self._provider else ''}",
                width,
                theme,
            )
            self._write(7, f"Name: {self._name or '(type a name)'}_", width, theme)
        else:
            self._write(
                5,
                f"Provider: {self._provider.label.strip() if self._provider else ''}  ·  Name: {self._name}",
                width,
                theme,
            )
            for idx, (key, label, secret) in enumerate(self._fields):
                if key == "api_key" and self._api_key_env_enabled:
                    continue
                value = self._values.get(key, "")
                shown = (
                    "•" * len(value)
                    if secret or key == "environment"
                    else (value or "(type a value)")
                )
                cursor = "› " if idx == self._field_index else "  "
                if key == "api_key_env":
                    var_name = self._env_key_name()
                    shown = "[✓]" if self._api_key_env_enabled else "[ ]"
                    label = f"Read the key from {var_name} instead"
                line = (
                    f"{cursor}{label}: {shown}{'_' if idx == self._field_index else ''}"
                )
                self._renderer.write_at(
                    2,
                    7 + idx * 2,
                    solid(
                        line.ljust(width - 4),
                        theme.primary[0] if idx == self._field_index else theme.dark[0],
                        theme.text_dark if idx == self._field_index else theme.text,
                        width - 4,
                    ),
                    "",
                )
            if self._note:
                self._write(7 + len(self._fields) * 2, self._note, width, theme)
        if self._error:
            self._write(height - 4, self._error, width, theme, theme.error[0])
        hint = (
            "  ↑↓ choose  Enter next  Esc back"
            if self._stage != "connect"
            else "  type value  Tab/Enter next field  Ctrl+S save  Esc back"
        )
        self._renderer.write_at(
            0,
            height - 2,
            solid(hint.ljust(width), theme.dark[1], theme.text_dim, width),
            "",
        )
        return True

    def _write(self, y: int, text: str, width: int, theme: Any, fg=None) -> None:
        self._renderer.write_at(
            2,
            y,
            solid(
                text[: width - 4].ljust(width - 4),
                theme.dark[0],
                fg or theme.text,
                width - 4,
            ),
            "",
        )

    async def handle_input(self, key_press: KeyPress) -> bool:
        name, char = key_press.name or "", key_press.char or ""
        if name in {"Escape", "Esc"} or char == "\x1b":
            if self._stage == "connect":
                self._stage = "name"
            elif self._stage == "name":
                self._stage = "provider"
            else:
                self.result_cancelled = True
                return True
            return False
        if self._stage == "provider":
            if name in {"ArrowUp", "Up"}:
                self._provider_index = max(0, self._provider_index - 1)
            elif name in {"ArrowDown", "Down"}:
                self._provider_index = min(
                    len(self._providers) - 1, self._provider_index + 1
                )
            elif name == "Enter" or char in {"\r", "\n"}:
                self._provider = self._providers[self._provider_index]
                self._name = self._provider.key
                self._stage = "name"
            return False
        if self._stage == "name":
            if name in {"Backspace", "Delete"}:
                self._name = self._name[:-1]
            elif name == "Enter" or char in {"\r", "\n"}:
                if not self._name.strip() or not self._name.isprintable():
                    self._error = "Enter a printable provider name."
                elif self._provider and self._provider.oauth:
                    self.result_launch_oauth = True
                    return True
                else:
                    self._configure_fields()
                    self._stage = "connect"
                    self._error = ""
            elif char and len(char) == 1 and char.isprintable():
                self._name += char
                self._error = ""
            return False
        return await self._connect_input(name, char)

    def _configure_fields(self) -> None:
        assert self._provider is not None
        provider = self._provider
        if provider.provider == "acp":
            self._fields = [
                ("command", "ACP command", False),
                ("arguments", "Arguments", False),
                (
                    "environment",
                    "Environment variables (KEY=VALUE, comma separated)",
                    False,
                ),
            ]
        else:
            self._fields = []
            if provider.needs_key:
                self._fields.append(("api_key_env", "Read key from environment", False))
                self._fields.append(("api_key", "API key", True))
            if (
                provider.base_url_required
                or provider.key == "local"
                or provider.provider == "custom"
            ):
                self._fields.append(("base_url", "Base URL", False))
            self._fields.append(("model", "Model", False))
            if provider.oauth:
                self._fields.append(("sign_in", "Sign-in", False))
        self._values = {
            "base_url": provider.default_base_url,
            "model": provider.default_model,
        }
        self._api_key_env_enabled = bool(getattr(self._existing_profile, "api_key_env", ""))
        if self._existing_profile is not None:
            self._values["base_url"] = self._existing_profile.get_endpoint() or ""
            self._values["model"] = self._existing_profile.get_model() or ""
        self._field_index = 0

    async def _connect_input(self, name: str, char: str) -> bool:
        if not self._fields:
            return False
        key = self._fields[self._field_index][0]
        if key == "api_key" and self._api_key_env_enabled:
            if self._field_index + 1 < len(self._fields):
                self._field_index += 1
            else:
                await self._save()
            return False
        if key == "api_key_env" and (name == "Space" or char == " "):
            self._api_key_env_enabled = not self._api_key_env_enabled
            if self._api_key_env_enabled:
                self._values["api_key"] = ""
            self._error = ""
            return False
        value = self._values.get(key, "")
        if char == "\x13" or name in {"Ctrl+S", "C-s"}:
            await self._save()
            return False
        if name in {"Tab", "Enter"} or char in {"\t", "\r", "\n"}:
            next_index = self._field_index + 1
            if key == "api_key_env" and self._api_key_env_enabled:
                next_index += 1
            if next_index < len(self._fields):
                self._field_index = next_index
            else:
                await self._save()
            return False
        if name in {"Backspace", "Delete"}:
            self._values[key] = value[:-1]
        elif char and len(char) == 1 and char.isprintable():
            self._values[key] = value + char
        self._error = ""
        return False

    async def _save(self) -> None:
        assert self._provider is not None
        values = self._values
        command = []
        env = {}
        if self._provider.provider == "acp":
            executable = values.get("command", "").strip()
            if not executable:
                self._error = "Enter an ACP command."
                return
            command = [executable, *values.get("arguments", "").split()]
            for item in values.get("environment", "").split(","):
                if "=" in item:
                    k, v = item.strip().split("=", 1)
                    if k.strip():
                        env[k.strip()] = v.strip()
            model = ""
        else:
            model = values.get("model", "").strip()
            if not model:
                self._error = "Enter a model name."
                return
            if self._api_key_env_enabled and not os.environ.get(self._env_key_name(), "").strip():
                self._error = (
                    f"{self._env_key_name()} is not set on this computer. Set it and restart Kollab, "
                    "or paste the key instead."
                )
                return
            if self._provider.base_url_required and not values.get("base_url", "").strip():
                self._error = "Enter a server address."
                return
            if (
                self._provider.needs_key
                and (
                    self._existing_profile is None
                    or getattr(self._existing_profile, "api_key_env", "")
                )
                and not self._api_key_env_enabled
                and not values.get("api_key", "").strip()
            ):
                self._error = "Enter an API key."
                return
        try:
            if self._existing_profile is not None:
                profile = self._existing_profile
                if self._provider.provider == "acp":
                    profile.command = tuple(command)
                    profile.env = env
                    saved = self._profile_manager.save_profile_values_to_config(profile)
                else:
                    saved = self._profile_manager.update_profile(
                        profile.name,
                        base_url=values.get("base_url", ""),
                        model=model,
                        api_key=values.get("api_key") or None,
                        api_key_env=(self._env_key_name() if self._api_key_env_enabled else ""),
                        save_to_config=True,
                    )
                if not saved:
                    raise RuntimeError("provider update was rejected")
                self.result_saved = True
                self.result_profile_name = profile.name
                self.result_summary = f"Provider '{profile.name}' is updated."
                return
            state = (
                self._event_bus.get_service("state_service")
                if self._event_bus
                else None
            )
            name = await create_and_activate_profile(
                self._profile_manager,
                self._provider,
                name=self._name,
                base_url=values.get("base_url", ""),
                model=model,
                api_key=values.get("api_key", ""),
                api_key_env=(self._env_key_name() if self._api_key_env_enabled else ""),
                command=tuple(command),
                env=env,
                state_service=state,
                llm_service=self._llm_service,
            )
            self.result_saved = True
            self.result_profile_name = name
            self.result_summary = f"Provider '{name}' is connected and ready."
        except ActivationUnconfirmed as exc:
            # Saved, so this screen is done: saving again would add a second one.
            self.result_saved = True
            self.result_profile_name = exc.name
            self.result_summary = str(exc)
        except Exception as exc:
            self._error = redact_error(
                " ".join(str(exc).split())[:160], values.get("api_key", "")
            )

    def _env_key_name(self) -> str:
        saved = getattr(self._existing_profile, "api_key_env", "")
        if saved:
            return saved
        normalized = re.sub(r"[^a-zA-Z0-9]", "_", self._name.strip()).upper()
        return f"KOLLAB_{normalized}_API_KEY"
