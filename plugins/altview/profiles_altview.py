"""Profiles picker with Default, Voice and Utility job marks."""

from __future__ import annotations

import logging
from typing import Any

from kollabor.panels.profiles import cycle_job
from kollabor_ai.loadout_manager import LoadoutManager
from kollabor_tui.altview.base import AltView, AltViewMetadata
from kollabor_tui.design_system import C, T, solid, solid_fg
from kollabor_tui.key_parser import KeyPress

logger = logging.getLogger(__name__)
_JOBS = (
    ("1", "default", "Default"),
    ("2", "voice", "Voice"),
    ("3", "utility", "Utility"),
)

# ponytail: drop this note when #2340 gives the Utility job its first real chore.
_UTILITY_NOTE = "  Utility job: Not built yet. Nothing uses it today."


class ProfilesAltView(AltView):
    """Select model Profiles and cycle their job cells."""

    def __init__(self) -> None:
        super().__init__(
            AltViewMetadata(
                plugin_type="profiles",
                description="Choose a Profile and its job assignments",
                version="1.0.0",
                author="Kollabor",
                category="system",
                icon="[PROF]",
                aliases=[],
                supports_named_sessions=False,
                supports_background=False,
            )
        )
        self._manager: Any = None
        self._profile_manager: Any = None
        self._event_bus: Any = None
        self._config: Any = None
        self._items: list[Any] = []
        self._selected = 0
        self._note = ""
        self.result_cancelled = False
        self.result_activated = False
        self.result_loadout: Any = None
        self.result_open_form = False
        self.result_form_mode = "create"
        self.result_form_base: Any = None
        self.result_form_name_style = "plain"

    def set_context(
        self, manager=None, profile_manager=None, event_bus=None, config=None
    ):
        self._manager = manager
        self._profile_manager = profile_manager
        self._event_bus = event_bus
        self._config = config or getattr(profile_manager, "config", None)

    async def on_enter(self, renderer: Any) -> None:
        self._renderer = renderer
        self._refresh()

    def _refresh(self) -> None:
        if self._manager is not None:
            self._items = list(self._manager.list_loadouts())
        elif self._profile_manager is not None:
            self._manager = LoadoutManager(self._profile_manager, config=self._config)
            self._items = list(self._manager.list_loadouts())
        self._selected = min(self._selected, max(0, len(self._items) - 1))

    async def render_frame(self, delta_time: float) -> bool:
        if not self._renderer or self.result_cancelled or self.result_open_form:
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
            solid("  Profiles".ljust(width), theme.primary[0], theme.text_dark, width),
            "",
        )
        note = self._note or "Choose a row, then cycle its job cell."
        self._renderer.write_at(
            0,
            2,
            solid(f"  {note}".ljust(width), theme.dark[0], theme.text_dim, width),
            "",
        )
        jobs = self._job_values()
        for index, item in enumerate(self._items[: max(0, height - 7)]):
            selected = index == self._selected
            marks = []
            for _, job, label in _JOBS:
                value = (
                    "Use"
                    if jobs[job][0] == item.name
                    else "Fallback" if jobs[job][1] == item.name else "—"
                )
                marks.append(f"{label}: {value}")
            detail = f"{item.model} · {item.provider_profile} · {item.effort or 'Default effort'}"
            row = f"  {'›' if selected else ' '} {item.name}  {detail}  {' | '.join(marks)}"
            self._renderer.write_at(
                0,
                index + 4,
                solid(
                    row[:width].ljust(width),
                    theme.primary[0] if selected else theme.dark[0],
                    theme.text_dark if selected else theme.text,
                    width,
                ),
                "",
            )
        if not self._items:
            self._renderer.write_at(
                2,
                4,
                solid(
                    "No Profiles yet. Press N to create one.".ljust(width - 2),
                    theme.dark[0],
                    theme.text_dim,
                    width - 2,
                ),
                "",
            )
        self._renderer.write_at(
            0,
            height - 3,
            solid(
                _UTILITY_NOTE[:width].ljust(width), theme.dark[0], theme.text_dim, width
            ),
            "",
        )
        footer = "  ↑↓ select  Enter activate  1 Default  2 Voice  3 Utility  N new  E edit  D remove  Esc close"
        self._renderer.write_at(
            0,
            height - 2,
            solid(footer[:width].ljust(width), theme.dark[1], theme.text_dim, width),
            "",
        )
        return True

    def _job_values(self) -> dict[str, tuple[str, str]]:
        from kollabor_ai.jobs import get_jobs

        jobs = get_jobs(self._config)
        return {name: (jobs[name].use, jobs[name].fallback) for name in jobs}

    def _current(self):
        return self._items[self._selected] if self._items else None

    async def handle_input(self, key_press: KeyPress) -> bool:
        name, char = key_press.name or "", key_press.char or ""
        if name in {"Escape", "Esc"} or char == "\x1b":
            self.result_cancelled = True
            return True
        if name in {"ArrowUp", "Up"}:
            self._selected = max(0, self._selected - 1)
        elif name in {"ArrowDown", "Down"}:
            self._selected = min(max(0, len(self._items) - 1), self._selected + 1)
        elif name == "Enter" or char in {"\r", "\n"}:
            item = self._current()
            if item is not None:
                self.result_loadout = await self._manager.activate(
                    item, self._event_bus
                )
                self.result_activated = bool(self.result_loadout)
                return True
        elif char in {"1", "2", "3"} and self._current() is not None:
            _, job, label = next(entry for entry in _JOBS if entry[0] == char)
            try:
                state = cycle_job(
                    self._config, job, self._current().name, self._profile_manager
                )
                self._note = f"{label}: {state or 'off'} for {self._current().name}"
            except ValueError as exc:
                self._note = str(exc)
        elif char.lower() == "n":
            self.result_open_form = True
            self.result_form_mode = "create"
            self.result_form_base = self._current()
            if self.result_form_base is None:
                from plugins.altview.loadout_altview import build_active_profile_base

                self.result_form_base = build_active_profile_base(self._profile_manager)
        elif char.lower() == "e" and self._current() is not None:
            self.result_open_form = True
            self.result_form_base = self._current()
            self.result_form_mode = "edit" if not self._current().implicit else "create"
            self.result_form_name_style = (
                "custom" if self._current().implicit else "plain"
            )
        elif char.lower() == "d" and self._current() is not None:
            item = self._current()
            if item.implicit:
                self._note = "Remove the provider connection from /providers to remove this Profile."
            elif self._manager.delete(item.name):
                self._note = f"Removed {item.name}."
                self._refresh()
            else:
                self._note = f"Could not remove {item.name}."
        else:
            self._note = ""
        return False
