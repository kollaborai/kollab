"""Settings > Voice (#3638): what the page shows, and what it may change.

No agent is asked. So the page is there with no chat open, and for a chat whose agent runs on another computer it is
still about the computer that hears and speaks: this one, or another one of the person's (#904). How the agent talks is
kept here either way. docs/specs/issue-3638-voice-settings-page.md
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
from typing import Any

from .voice_computers import VoiceComputers
from .voice_control import VoiceControl
from .voice_here import PREFERENCES
from .voice_runtime_host import RuntimeHostError
from .voice_settings import invalid

TALK = ("instructions", "personality", "reasoning")
LOAD_S = 60.0  # for the speech model to load
LOAD_AGAIN_S = 1.0
PART_BYTES = 64_000  # two seconds of sound, the most the voice service takes at once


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

    # --- a text field ---

    async def dictate(self, sound: bytes) -> dict[str, str]:
        """The words in what somebody said into a text field. Nothing keeps the sound.

        No sound yet: somebody starts to talk. The speech model loads meanwhile, and a voice that cannot hear
        says so now. The voice service hears of it too, so that it ends by itself when nothing more comes.
        """
        if len(sound) % 2:
            raise invalid("This is not sound that Kollab can hear.")
        voice, patience = await self.computers.now(), time.monotonic() + LOAD_S
        try:
            while not (await voice.ask("load"))["on"]:
                if time.monotonic() > patience:
                    raise RuntimeHostError("voice_silent", 503, "Voice does not start. Try again.", retryable=True)
                await asyncio.sleep(LOAD_AGAIN_S)
        except RuntimeHostError:
            raise
        except (OSError, RuntimeError, MemoryError) as exc:  # its models did not load
            raise RuntimeHostError("voice_silent", 503, str(exc) or "Voice does not start.", retryable=True) from exc
        id, said = secrets.token_hex(8), {"text": ""}
        for at in range(0, max(1, len(sound)), PART_BYTES):
            part = sound[at : at + PART_BYTES]
            said = await voice.ask("dictate", sound=part, id=id, last=at + PART_BYTES >= len(sound))
        return {"text": said["text"]}

    # --- which computer ---

    async def runs_on(self, id: str) -> dict[str, Any]:
        """Another computer hears and speaks from now on. A talk that is on belongs to the one before."""
        await self.computers.choose(id)
        await self.control.stop_all()
        return await self.computers.list()
