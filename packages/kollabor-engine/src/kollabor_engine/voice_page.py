"""Settings > Voice (#3638): what the page shows, and what it may change.

No agent is asked. So the page is there with no chat open, and for a chat whose agent runs on another computer it is
still about the computer that hears and speaks: this one, or another one of the person's (#904). How the agent talks is
kept here either way. docs/specs/issue-3638-voice-settings-page.md
A server in its place has none of the settings of a voice (#3685).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Coroutine
from typing import Any

from .voice_computers import VoiceComputers
from .voice_control import VoiceControl
from .voice_here import PREFERENCES
from .voice_runtime_host import RuntimeHostError
from .voice_servers import ONLY_HERE, ServerVoice
from .voice_settings import invalid

TALK = ("instructions", "personality", "reasoning")


class VoicePage:
    def __init__(self, control: VoiceControl, computers: VoiceComputers) -> None:
        self.control, self.computers, self.settings = control, computers, control.settings

    async def state(self) -> dict[str, Any]:
        """`away`: why the computer that voice runs on does not answer. Then only its name and TALK are known."""
        voice = await self.computers.now()
        try:
            there = {**await voice.ask("settings"), "here": voice.here, "away": None}
        except RuntimeHostError as exc:
            if voice.here:
                raise
            there = {"computer": voice.name, "here": False, "away": exc.detail}
        return {**there, **await asyncio.to_thread(self._talk)}

    def _talk(self) -> dict[str, Any]:
        """`picked`: the person picked the computer, and not Kollab."""
        prompt = self.settings.get_prompt(None)
        return {
            "picked": bool(self.settings.runs_on()["id"]),
            "instructions": prompt["text"],
            "personality": prompt["personality"],
            "reasoning": self.settings.reasoning(),
            "answers": self.settings.answers(),
        }

    async def save(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Change some settings."""
        if unknown := set(changes) - {*PREFERENCES, *TALK}:
            raise invalid(f"Kollab has no voice setting {', '.join(sorted(unknown))}.")
        if speech := {key: changes[key] for key in PREFERENCES if key in changes}:
            await self._ask("save", changes=speech)
        await asyncio.to_thread(self._save_talk, {key: changes[key] for key in TALK if key in changes})
        return await self.state()

    def _save_talk(self, talk: dict[str, Any]) -> None:
        if {"instructions", "personality"} & talk.keys():
            now = self.settings.get_prompt(None)
            wanted = {"text": talk.get("instructions", now["text"])}
            wanted["personality"] = talk.get("personality", now["personality"])
            self.settings.update_prompt(None, wanted)
        if "reasoning" in talk:
            self.settings.update_reasoning(talk["reasoning"])

    async def _ask(self, what: str, **data: Any) -> dict[str, Any]:
        """The computer that hears and speaks."""
        return await (await self.computers.now()).ask(what, **data)

    async def bring(self, name: str, use: bool) -> dict[str, Any]:
        """Bring a model. `use`: voice switches over to it, now or when it is here."""
        await self._ask("bring", name=name, use=use)
        return await self.state()

    async def own_voice(self, name: str, content: bytes) -> dict[str, Any]:
        """Speak with the voice in this file, in place of the seven."""
        voice = await self.computers.now()
        if isinstance(voice, ServerVoice):
            raise invalid(ONLY_HERE)
        if not voice.here:  # megabytes: the network between two computers is made for less
            raise invalid(f"Voice runs on {voice.name}. Open Kollab there to add a voice of your own.")
        await voice.own_voice(name, content)
        return await self.state()

    async def forget_own_voice(self) -> dict[str, Any]:
        await self._ask("forget_own_voice")
        return await self.state()

    # --- Only My Voice ---

    async def record(self) -> dict[str, Any]:
        await self.control.stop_all()  # an agent would hear the reading
        return await self._ask("record")

    async def read(self, sound: bytes) -> dict[str, Any]:
        return await self._ask("read", sound=sound)

    async def cancel(self) -> None:
        with contextlib.suppress(RuntimeHostError):  # it is gone, and so is the reading
            await self._ask("cancel")

    async def forget(self) -> dict[str, Any]:
        await self._ask("forget")
        return await self.state()

    # --- which computer ---

    async def runs_on(self, id: str) -> dict[str, Any]:
        """Another computer hears and speaks from now on. A talk that is on belongs to the one before."""
        return await self._over(self.computers.choose(id))

    async def _over(self, change: Coroutine[Any, Any, None]) -> dict[str, Any]:
        await change
        await self.control.stop_all()
        return await self.computers.list()

    async def add_server(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """A server hears and speaks from now on, if it can (#3685)."""
        return await self._over(self.computers.add_server(kind, payload))

    async def forget_server(self, kind: str) -> dict[str, Any]:
        return await self._over(self.computers.forget_server(kind))
