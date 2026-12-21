"""Provider connection picker shown by ``/providers``."""

from __future__ import annotations

import logging
from typing import Any

from kollabor.panels.providers import provider_profiles, remove_provider
from kollabor_ai.profile_manager import redact_profile_endpoint
from kollabor_tui.altview.base import AltView, AltViewMetadata
from kollabor_tui.design_system import C, T, solid, solid_fg
from kollabor_tui.key_parser import KeyPress

logger = logging.getLogger(__name__)


class ProvidersAltView(AltView):
    """List connections and show selected connection details."""

    def __init__(self) -> None:
        super().__init__(
            AltViewMetadata(
                plugin_type="providers",
                description="Browse provider connections",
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
        self._event_bus: Any = None
        self._items: list[Any] = []
        self._selected = 0
        self._note = ""
        self._remove_armed = False
        self.result_add = False
        self.result_edit_profile = None

    def set_context(self, profile_manager: Any = None, event_bus: Any = None) -> None:
        self._profile_manager = profile_manager
        self._event_bus = event_bus

    async def on_enter(self, renderer: Any) -> None:
        self._renderer = renderer
        self._refresh()

    def _refresh(self) -> None:
        self._items = provider_profiles(self._profile_manager)
        self._selected = min(self._selected, max(0, len(self._items) - 1))

    async def render_frame(self, delta_time: float) -> bool:
        if not self._renderer:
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
            solid("  Providers".ljust(width), theme.primary[0], theme.text_dark, width),
            "",
        )
        self._renderer.write_at(
            0,
            2,
            solid(
                ("  " + self._note).ljust(width), theme.dark[0], theme.text_dim, width
            ),
            "",
        )
        left = max(24, width // 3)
        for index, profile in enumerate(self._items[: max(1, height - 7)]):
            selected = index == self._selected
            label = f"  {'›' if selected else ' '} {profile.name}"
            self._renderer.write_at(
                0,
                index + 4,
                solid(
                    label.ljust(left),
                    theme.primary[0] if selected else theme.dark[0],
                    theme.text_dark if selected else theme.text,
                    left,
                ),
                "",
            )
        detail_top = 4
        profile = self._current()
        if profile is not None:
            provider = profile.get_provider() or "unknown"
            self._line(
                left + 2, detail_top, width, f"{profile.name} · {provider}", theme
            )
            detail_top += 1
            if provider.lower() == "acp":
                self._line(left + 2, detail_top, width, "Kind: Harness", theme)
                detail_top += 1
                self._line(
                    left + 2,
                    detail_top,
                    width,
                    f"ACP command: {' '.join(profile.command) or '(not set)'}",
                    theme,
                )
                detail_top += 1
                self._line(
                    left + 2,
                    detail_top,
                    width,
                    f"Arguments: {' '.join(profile.command[1:]) or 'None'}",
                    theme,
                )
                detail_top += 1
                self._line(
                    left + 2,
                    detail_top,
                    width,
                    f"Environment: {', '.join(profile.env) or 'None'}",
                    theme,
                )
            else:
                self._line(
                    left + 2, detail_top, width, "Kind: Direct connection", theme
                )
                detail_top += 1
                endpoint = (
                    redact_profile_endpoint(profile.get_endpoint())[0]
                    or "Provider default"
                )
                self._line(left + 2, detail_top, width, f"Base URL: {endpoint}", theme)
                detail_top += 1
                self._line(
                    left + 2, detail_top, width, f"API format: {provider}", theme
                )
                detail_top += 1
                try:
                    from kollabor_ai.loadout_manager import LoadoutManager

                    models = LoadoutManager(self._profile_manager).models_for_profile(
                        profile
                    )
                except Exception:
                    models = []
                self._line(
                    left + 2,
                    detail_top,
                    width,
                    f"Models: {', '.join(models) or profile.get_model() or 'Not discovered yet'}",
                    theme,
                )
        elif not self._items:
            self._line(
                left + 2,
                detail_top,
                width,
                "No Providers Yet. Press A to add one.",
                theme,
            )
        footer = "  ↑↓ select  Enter details  A add  E edit  D remove  Esc close"
        self._renderer.write_at(
            0,
            height - 2,
            solid(footer.ljust(width), theme.dark[1], theme.text_dim, width),
            "",
        )
        return True

    def _line(self, x: int, y: int, width: int, text: str, theme: Any) -> None:
        room = max(0, width - x)
        self._renderer.write_at(
            x, y, solid(text[:room].ljust(room), theme.dark[0], theme.text, room), ""
        )

    def _current(self) -> Any:
        if not self._items:
            return None
        return self._items[self._selected]

    async def handle_input(self, key_press: KeyPress) -> bool:
        name, char = key_press.name or "", key_press.char or ""
        if self._remove_armed:
            profile = self._current()
            if char.lower() == "y" and profile is not None:
                active = self._profile_manager.get_active_profile()
                if active is not None and active.name == profile.name:
                    get_service = getattr(self._event_bus, "get_service", None)
                    llm = get_service("llm_service") if callable(get_service) else None
                    switch_profile = getattr(llm, "switch_profile", None)
                    alternatives = [
                        candidate
                        for candidate in self._profile_manager.list_profiles()
                        if candidate.name != profile.name
                        and str(getattr(candidate, "provider", "")).lower() != "acp"
                    ]
                    fallback = alternatives[0].name if alternatives else None
                    if (
                        not fallback
                        or not callable(switch_profile)
                        or not await switch_profile(fallback, persist=False)
                    ):
                        self._note = f"Could not switch away from {profile.name}; provider was kept."
                        self._remove_armed = False
                        return False
                affected = remove_provider(
                    self._profile_manager.config,
                    self._profile_manager,
                    profile.name,
                    confirm=True,
                )
                if self._profile_manager.get_profile(profile.name) is None:
                    self._note = (
                        f"Removed {profile.name} and Profiles: "
                        f"{', '.join(affected) or 'none'}."
                    )
                else:
                    self._note = (
                        f"Could not remove {profile.name}; provider and Profiles "
                        "were kept."
                    )
                self._refresh()
            else:
                self._note = "Removal cancelled."
            self._remove_armed = False
            return False
        if name in {"Escape", "Esc"} or char == "\x1b":
            return True
        if name in {"ArrowUp", "Up"}:
            self._selected = max(0, self._selected - 1)
        elif name in {"ArrowDown", "Down"}:
            self._selected = min(max(0, len(self._items) - 1), self._selected + 1)
        elif char.lower() == "a":
            self.result_add = True
            return True
        elif char.lower() == "e":
            self.result_edit_profile = self._current()
            return True
        elif char.lower() == "d" and self._current() is not None:
            names = remove_provider(
                self._profile_manager.config,
                self._profile_manager,
                self._current().name,
                confirm=False,
            )
            self._note = (
                f"Remove {self._current().name} and Profiles "
                f"{', '.join(names) or '(none)'}? Press Y to confirm."
            )
            self._remove_armed = True
        return False
