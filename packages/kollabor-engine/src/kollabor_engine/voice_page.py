"""Settings > Voice for the computer that this engine runs on (#3638): what the page shows, and what it may change.

No agent is asked. So the page is there with no chat open, and for a chat whose agent runs on another computer it is
still about the computer that hears and speaks. docs/specs/issue-3638-voice-settings-page.md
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
from pathlib import Path
from typing import Any

from kollabor_voice import voice_file
from kollabor_voice.assets import ensure_models
from kollabor_voice.client import VoiceClient
from kollabor_voice.control import manifest
from kollabor_voice.parts import vibevoice_files
from kollabor_voice.speech_settings import (
    KOKORO_VOICES,
    load_speech_preferences,
    save_speech_preferences,
    speech_errors,
)

from .voice_control import VoiceControl
from .voice_runtime_host import RuntimeHostError
from .voice_settings import invalid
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
TALK = ("instructions", "personality", "reasoning")
NO_VOICE = "Kollab could not get this voice. Check the internet connection, then try again."


class VoicePage:
    def __init__(self, control: VoiceControl, setup: VoiceSetup) -> None:
        self.control, self.setup, self.settings = control, setup, control.settings
        self.root = setup.root
        self.models = {name: ModelSetup(name, self.root) for name in ModelSetup.NAMES}
        self._client = VoiceClient(self.root)
        self._reading_since = 0.0

    async def state(self) -> dict[str, Any]:
        models = await asyncio.gather(*(model.status() for model in self.models.values()))
        return {**await asyncio.to_thread(self._saved), "models": dict(zip(self.models, models))}

    def _saved(self) -> dict[str, Any]:
        preferences, prompt = load_speech_preferences(self.root), self.settings.get_prompt(None)
        own = preferences["vibevoice_prompt"]
        return {
            "computer": computer_name(),
            "system": platform.system(),
            "preferences": {key: preferences[key] for key in ("stt_engine", "tts_engine", *PREFERENCES)},
            "voices": {"vibevoice": list(manifest()["tts"]["vibevoice"]["voices"]), "kokoro": list(KOKORO_VOICES)},
            "own_voice": Path(own).stem if own else None,
            "instructions": prompt["text"],
            "personality": prompt["personality"],
            "reasoning": self.settings.reasoning(),
            "voiceprint": (self.root / "voiceprint.json").exists(),
            "answers": self.settings.answers(),
        }

    async def save(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Change some settings."""
        if unknown := set(changes) - {*PREFERENCES, *TALK}:
            raise invalid(f"Kollab has no voice setting {', '.join(sorted(unknown))}.")
        speech = {key: changes[key] for key in PREFERENCES if key in changes}
        talk = {key: changes[key] for key in TALK if key in changes}
        before = await asyncio.to_thread(load_speech_preferences, self.root)
        if errors := speech_errors({**before, **speech}):
            raise invalid(next(iter(errors.values())))
        if "vibevoice_voice" in speech:
            speech["vibevoice_prompt"] = ""  # one of the seven is picked again
            await self._get_voice({**before, **speech})
        await asyncio.to_thread(self._save_talk, talk)
        if speech:
            await self._save_speech(speech)
        return await self.state()

    def _save_talk(self, talk: dict[str, Any]) -> None:
        if {"instructions", "personality"} & talk.keys():
            now = self.settings.get_prompt(None)
            wanted = {"text": talk.get("instructions", now["text"])}
            wanted["personality"] = talk.get("personality", now["personality"])
            self.settings.update_prompt(None, wanted)
        if "reasoning" in talk:
            self.settings.update_reasoning(talk["reasoning"])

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
        return await self.state()

    async def resume(self) -> None:
        """The engine starts: go on with the models that it was busy with when it ended."""
        for model in self.models.values():
            await model.resume()

    async def close(self) -> None:
        for model in self.models.values():
            await model.close()

    # --- a voice of one's own ---

    async def own_voice(self, name: str, content: bytes) -> dict[str, Any]:
        """Speak with the voice in this file, in place of the seven."""
        path = await asyncio.to_thread(self._keep_voice, name, content)
        await self._save_speech({"vibevoice_prompt": str(path)})
        await asyncio.to_thread(self._drop_voices, path)
        return await self.state()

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
        return await self.state()

    # --- Only My Voice ---

    async def record(self) -> dict[str, Any]:
        """Start over with the voiceprint. The page sends the sound of its own microphone with read()."""
        await self.control.stop_all()  # an agent would hear the reading
        await self.control.runtime.ensure_runtime(lambda _detail: None)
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
        return await self.state()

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
