"""The voice of this computer: its setup, its models and voices, and Only My Voice (#3638).

The engine here asks for it, and so may the engine of another of the person's computers, through Kollab's network
(#904). answer() is for that one. It runs in the agent that holds the network here, so no web UI has to be open.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import platform
import shutil
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from kollabor_voice import adpcm, voice_file
from kollabor_voice.assets import ensure_models
from kollabor_voice.client import VoiceClient
from kollabor_voice.control import manifest
from kollabor_voice.parts import vibevoice_files
from kollabor_voice.speech_settings import (
    KOKORO_VOICES,
    apple_silicon,
    load_speech_preferences,
    save_speech_preferences,
    speech_errors,
)

from .voice_livekit import LiveKitRuntime
from .voice_runtime_host import RuntimeHostError
from .voice_servers import VoiceServers, received
from .voice_settings import VoiceSettingsService, invalid
from .voice_setup import ModelSetup, VoiceSetup, computer_name

# What the page changes one at a time. A model comes in through bring(), and a voice of one's own through own_voice().
PREFERENCES = (
    "vibevoice_voice",
    "vibevoice_steps",
    "vibevoice_cfg",
    "kokoro_voice",
    "kokoro_speed",
    "speaker_gate",
    "speaker_threshold",
    "context_lines",
)
NO_VOICE = "Kollab could not get this voice. Check the internet connection, then try again."
WAKE_S = 5.0  # another computer asks again when the voice service takes longer to start

# What another computer may ask, each with what it sends along. A change also needs this computer's consent to those.
READS: dict[str, tuple[str, ...]] = {"status": (), "settings": (), "wake": (), "load": ()}
FOR_ALL = {"runs_on": ("choice",), "server": ("kind", "server")}  # this computer hands out the settings of all
CHANGES: dict[str, tuple[str, ...]] = {
    "start": (),
    "pause": (),
    "pick_voice": ("name",),
    "save": ("changes",),
    "bring": ("name", "use"),
    "forget_own_voice": (),
    "record": (),
    "read": ("sound",),
    "cancel": (),
    "forget": (),
    **FOR_ALL,
}


class HereVoice:
    here = True

    def __init__(self, ensure_runtime: Callable[..., Awaitable[None]], root: Path | None = None) -> None:
        self._ensure_runtime = ensure_runtime
        self.setup = VoiceSetup(ensure_runtime, root)
        self.root = self.setup.root
        self.models = {name: ModelSetup(name, self.root) for name in ModelSetup.NAMES}
        self._client = VoiceClient(self.root)
        self._reading_since = 0.0
        self._waking: dict[str, asyncio.Task[None]] = {}

    async def ask(self, what: str, **data: Any) -> dict[str, Any]:
        """One of READS or CHANGES. FarVoice has the same for the voice of another computer."""
        return await getattr(self, what)(**data)

    async def resume(self) -> None:
        """Kollab starts: go on with what it was busy with when it ended."""
        for setup in (self.setup, *self.models.values()):
            await setup.resume()

    async def close(self) -> None:
        for setup in (self.setup, *self.models.values()):
            await setup.close()

    # --- the setup ---

    async def status(self) -> dict[str, Any]:
        """How far the setup is, and what kind of computer this is."""
        return {**await self.setup.status(), "system": platform.system(), "apple_chip": apple_silicon()}

    async def start(self) -> dict[str, Any]:
        return await self.setup.start()

    async def pause(self) -> dict[str, Any]:
        return await self.setup.pause()

    async def pick_voice(self, name: str) -> dict[str, Any]:
        return await self.setup.pick_voice(name)

    async def wake(self) -> dict[str, bool]:
        """Start the voice service for a talk whose room is elsewhere. Downloads nothing."""
        return await self._on("wake", lambda: self._ensure_runtime(lambda _detail: None))

    async def load(self) -> dict[str, bool]:
        """The same, but it counts as on when its models are loaded. For a talk that is still to come."""
        return await self._on("load", self.setup.get_ready)

    async def _on(self, what: str, start: Callable[[], Awaitable[None]]) -> dict[str, bool]:
        if (await self.setup.status())["state"] != "ready":
            raise RuntimeHostError("voice_missing", 409, f"Voice is not set up on {computer_name()} yet.")
        task = self._waking.get(what)
        if task is None or task.done():
            task = self._waking[what] = asyncio.create_task(start(), name=f"voice-{what}")
        await asyncio.wait({task}, timeout=WAKE_S)
        if task.done():
            task.result()  # raises what went wrong
        return {"on": task.done()}

    # --- settings ---

    async def settings(self) -> dict[str, Any]:
        models = await asyncio.gather(*(model.status() for model in self.models.values()))
        return {**await asyncio.to_thread(self._saved), "models": dict(zip(self.models, models))}

    def _saved(self) -> dict[str, Any]:
        preferences = load_speech_preferences(self.root)
        own = preferences["vibevoice_prompt"]
        return {
            "computer": computer_name(),
            "system": platform.system(),
            "preferences": {key: preferences[key] for key in ("stt_engine", "tts_engine", *PREFERENCES)},
            "voices": {"vibevoice": list(manifest()["tts"]["vibevoice"]["voices"]), "kokoro": list(KOKORO_VOICES)},
            "own_voice": Path(own).stem if own else None,
            "voiceprint": (self.root / "voiceprint.json").exists(),
        }

    async def save(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Change some of PREFERENCES."""
        if unknown := set(changes) - {*PREFERENCES}:
            raise invalid(f"Kollab has no voice setting {', '.join(sorted(unknown))}.")
        before = await asyncio.to_thread(load_speech_preferences, self.root)
        if errors := speech_errors({**before, **changes}):
            raise invalid(next(iter(errors.values())))
        if "vibevoice_voice" in changes:
            changes = {**changes, "vibevoice_prompt": ""}  # one of the seven is picked again
            await self._get_voice({**before, **changes})
        await self._save_speech(changes)
        return await self.settings()

    async def _save_speech(self, changes: dict[str, Any]) -> None:
        """The voice service sees the changed file by itself."""
        try:
            await asyncio.to_thread(save_speech_preferences, changes, self.root)
        except ValueError as exc:  # "vibevoice_prompt: Choose an existing …"
            raise invalid(str(exc).split(": ", 1)[-1]) from exc

    async def _get_voice(self, preferences: dict[str, Any]) -> None:
        """Voice stays with the old one until the picked one is here."""
        bundle = {"vibevoice-prompts": vibevoice_files(preferences)["vibevoice-prompts"]}
        try:
            await asyncio.to_thread(ensure_models, self.root, lambda **_: None, bundle)
        except (OSError, RuntimeError) as exc:
            raise RuntimeHostError("voice_missing", 503, NO_VOICE, retryable=True) from exc

    # --- models ---

    async def bring(self, name: str, use: bool) -> dict[str, Any]:
        """Bring a model. `use`: voice switches over to it, now or when it is here."""
        model = self.models.get(name)
        if model is None:
            raise RuntimeHostError("not_found", 404, "Kollab has no voice model with that name.")
        if use:
            for other in self.models.values():
                if other is not model and other.used_as == model.used_as:
                    await other.leave_unused()
        await model.start("use" if use else "yes")
        return await self.settings()

    # --- a voice of one's own ---

    async def own_voice(self, name: str, content: bytes) -> dict[str, Any]:
        """Speak with the voice in this file, in place of the seven."""
        path = await asyncio.to_thread(self._keep_voice, name, content)
        await self._save_speech({"vibevoice_prompt": str(path)})
        await asyncio.to_thread(self._drop_voices, path)
        return await self.settings()

    def _keep_voice(self, name: str, content: bytes) -> Path:
        # Another file with the same name gets another path, or the voice service would not see that it changed.
        folder = os.path.realpath(self.root / "own-voice" / hashlib.sha256(content).hexdigest()[:16])
        path = os.path.realpath(os.path.join(folder, os.path.basename(name)))
        if not path.startswith(folder + os.sep) or not path.endswith(".pt"):
            raise invalid(voice_file.NOT_A_VOICE)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        Path(path).write_bytes(content)
        try:
            voice_file.check(Path(path))
        except ValueError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise invalid(str(exc)) from exc
        return Path(path)

    def _drop_voices(self, used: Path | None = None) -> None:
        for folder in (self.root / "own-voice").glob("*"):
            if used is None or folder.name != used.parent.name:
                shutil.rmtree(folder, ignore_errors=True)

    async def forget_own_voice(self) -> dict[str, Any]:
        await self._save_speech({"vibevoice_prompt": ""})
        await asyncio.to_thread(self._drop_voices)
        return await self.settings()

    # --- Only My Voice ---

    async def record(self) -> dict[str, Any]:
        """Start over with the voiceprint. The page sends the sound of its own microphone with read()."""
        await self._ensure_runtime(lambda _detail: None)
        self._reading_since = time.time()
        return await self._speaker("speaker_read", start=True)

    async def read(self, sound: bytes) -> dict[str, Any]:
        """The next moment of the reading: 16-bit sound, mono, 16000 a second."""
        return await self._speaker("speaker_read", sound=base64.b64encode(sound).decode())

    async def cancel(self) -> None:
        with contextlib.suppress(OSError, RuntimeError, ValueError):  # no service: nothing records
            await self._client.call("speaker_cancel")

    async def forget(self) -> dict[str, Any]:
        await self._client.forget_voiceprint()
        return await self.settings()

    async def _speaker(self, op: str, **request: Any) -> dict[str, Any]:
        """How far the reading is: "preparing", "reading", "done", "stopped" (voice was used elsewhere) or "error"."""
        try:
            speaker = await self._client.call(op, **request)
        except ValueError as exc:
            raise invalid(str(exc)) from exc
        except (OSError, RuntimeError) as exc:  # VoiceError is a RuntimeError
            raise RuntimeHostError("voice_silent", 503, str(exc) or "Voice does not answer.", retryable=True) from exc
        reading, state = speaker["enrollment"], "stopped"
        if speaker["state"] == "error":
            state = "error"
        elif reading:
            state = "reading" if speaker["state"] == "ready" else "preparing"
        elif (speaker["saved_at"] or 0) >= self._reading_since:
            state = "done"
        seconds = {key: reading[key] for key in ("seconds", "target")} if reading else {}
        return {"state": state, "detail": speaker["detail"], **seconds}


def _save_for_all(choice: Any = None, kind: Any = None, server: Any = None) -> None:
    """The pick, or a server. Without its fields, that server is forgotten."""
    settings = VoiceSettingsService()
    if choice is not None:
        return settings.save_runs_on(choice)
    servers, wanted = VoiceServers(settings), received(kind, server)
    return servers.save(kind, wanted) if wanted else servers.forget(kind)


_here: HereVoice | None = None


async def answer(question: dict[str, Any], *, writable: bool) -> dict[str, Any]:
    """What the engine of another computer of this network asks: {"ask": one of the above, "with": {…}}."""
    global _here
    what, data = question.get("ask"), question.get("with")
    needs = {**READS, **CHANGES}.get(what) if isinstance(what, str) else None
    if needs is None or not isinstance(data, dict) or set(data) != set(needs):
        raise HTTPException(400, "This computer does not know this question about voice.")
    if what in CHANGES and not writable:
        raise HTTPException(403, "This computer lets nobody change its voice from another one.")
    try:
        if what in FOR_ALL:
            await asyncio.to_thread(_save_for_all, **data)
            return {}
        if _here is None:
            _here = HereVoice(LiveKitRuntime.ensure_service)
            await _here.resume()
        if what == "read":
            data = {"sound": adpcm.unpack(base64.b64decode(data["sound"], validate=True))}
        return await _here.ask(what, **data) or {}
    except RuntimeHostError as exc:  # its words are for the person; those of a 5xx would not get through
        raise HTTPException(exc.status_code if exc.status_code < 500 else 409, exc.detail) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "This computer does not know this question about voice.") from exc
