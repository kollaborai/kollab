"""The computer's one voice setup, for every page that shows it (#2976), and each model that comes later (#3638).
And the small one of a computer that lets another one hear and speak (#904).

It belongs to the engine, not to a chat: it goes on when a chat closes, a page reloads, or the engine starts again.
The disk says what is here (bootstrap.Setup), and `asked` in the voice folder says what the person wants.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import socket
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from kollabor_voice.assets import DISK_FULL, DROPPED
from kollabor_voice.bootstrap import Setup, room_parts
from kollabor_voice.client import VoiceClient, waiting_for_setup
from kollabor_voice.control import manifest, prepare_root, service_root, stop_setup
from kollabor_voice.parts import model_parts, setup_parts
from kollabor_voice.speech_adapter import map_readiness
from kollabor_voice.speech_settings import apple_silicon, load_speech_preferences, save_speech_preferences
from kollabor_voice.tools import can_have_rooms

from .voice_runtime_host import CANNOT_RUN, RuntimeHostError

logger = logging.getLogger(__name__)

RETRY_S = 30.0  # after the internet dropped, the setup tries again by itself
SPEED_WINDOW_S = 60.0  # the time left follows the speed of the last minute
SPEED_LEAST_S = 4.0
SERVICE_SILENT = 30  # seconds without an answer from the voice service while it loads its models


def computer_name() -> str:
    return socket.gethostname().split(".")[0]


def offline() -> bool:
    """Whether the internet is away right now: ask the place that the packages come from."""
    request = urllib.request.Request("https://pypi.org/simple/pip/", method="HEAD")
    try:
        urllib.request.urlopen(request, timeout=10).close()
    except urllib.error.HTTPError:
        return False
    except OSError:
        return True
    return False


class VoiceSetup:
    asked = "asked"  # the file in the voice folder with what the person wants

    def __init__(self, ensure_runtime: Callable[[Callable[[str], None]], Awaitable[None]], root: Path | None = None):
        self._ensure_runtime = ensure_runtime
        self.root = root or service_root()
        self._asked = self.root / self.asked
        self._client = VoiceClient(self.root)
        self._task: asyncio.Task | None = None
        self._again = asyncio.Event()
        self._problem: dict[str, Any] | None = None
        self._speed: deque[tuple[float, int]] = deque()

    def _ask(self, wish: str | None) -> None:
        """What the person wants: "yes", "paused", or nothing once voice is here."""
        if wish is None:
            self._asked.unlink(missing_ok=True)
            return
        prepare_root(self.root)
        self._asked.write_text(wish)

    def _wish(self) -> str | None:
        try:
            return self._asked.read_text()
        except OSError:
            return None

    # --- what the page asks for ---

    def _can(self) -> bool:
        """Whether this computer can run what the setup brings."""
        return apple_silicon()

    def _parts(self, preferences: dict) -> dict:
        return setup_parts(preferences)

    def _disk(self, by_size: bool = False) -> tuple[dict, dict, int]:
        """The voice settings, what is here of each part, and the disk space that the rest needs."""
        preferences = load_speech_preferences(self.root)
        setup = Setup(self.root, self._parts(preferences), by_size)
        return preferences, setup.step(set()), setup.space

    async def status(self) -> dict[str, Any]:
        # The page asks every second. A setup, and voice when it starts, compare the content of the models (#3932).
        preferences, everything, _ = await asyncio.to_thread(self._disk, True)
        here, total = everything["downloaded"], everything["total"]
        state = self._state(here < total)
        return {
            "state": state,
            "problem": self._problem if state == "error" else None,
            "downloaded": here,
            "total": total,
            "seconds_left": self._seconds_left(here, total) if state == "running" else None,
            "parts": {
                name: {"downloaded": part["downloaded"], "total": part["total"]}
                for name, part in everything["parts"].items()
            },
            "computer": computer_name(),
            "voice": preferences["vibevoice_voice"] if preferences["tts_engine"] == "vibevoice" else None,
        }

    def _state(self, missing: bool) -> str:
        if not self._can():
            return "unsupported"
        if self._problem:
            return "error"
        if self._task and not self._task.done():
            return "running"
        if not missing:
            return "ready"
        if self._wish() == "paused":
            return "paused"
        return "running" if self._elsewhere() else "needed"

    def _elsewhere(self) -> bool:
        """A chat in the terminal may wait for the same setup."""
        step = self._client.setup_status()
        return "pid" in step and step.get("state") != "error"

    def _seconds_left(self, here: int, total: int) -> int | None:
        now, speed = time.monotonic(), self._speed
        speed.append((now, here))
        while speed[0][0] < now - SPEED_WINDOW_S:
            speed.popleft()
        since, before = speed[0]
        if now - since < SPEED_LEAST_S or here <= before:
            return None
        return round((total - here) * (now - since) / (here - before))

    async def start(self, wish: str = "yes") -> dict[str, Any]:
        """Bring what is missing, or go on where it stopped."""
        if not self._can():
            raise RuntimeHostError("voice_unsupported", 409, CANNOT_RUN)
        await asyncio.to_thread(self._ask, wish)
        self._problem = None
        self._again.set()
        if self._task is None or self._task.done():
            self._speed.clear()
            self._task = asyncio.create_task(self._run(), name="voice-setup")
        return await self.status()

    async def pause(self) -> dict[str, Any]:
        """Stop, and keep what is here."""
        await asyncio.to_thread(self._ask, "paused")
        await self.close()
        await asyncio.to_thread(stop_setup, self.root)
        self._problem = None
        return await self.status()

    async def leave(self) -> None:
        """Voice runs somewhere else from now on. Another program that waits for this setup still gets it (#3685)."""
        await asyncio.to_thread(self._ask, None)
        await self.close()
        self._problem = None

    async def pick_voice(self, name: str) -> dict[str, Any]:
        if name not in manifest()["tts"]["vibevoice"]["voices"]:
            raise RuntimeHostError("invalid_request", 400, "Kollab has no voice with that name.")
        try:
            await asyncio.to_thread(save_speech_preferences, {"vibevoice_voice": name}, self.root)
        except ValueError as exc:
            raise RuntimeHostError("invalid_request", 400, str(exc)) from exc
        return await self.status()

    # --- the engine's own part ---

    async def resume(self) -> None:
        """The engine starts: go on with a setup that it was busy with when it ended."""
        wish = await asyncio.to_thread(self._wish)
        if self._can() and wish and wish != "paused":
            await self.start(wish)

    async def close(self) -> None:
        """End the task. The setup's own process ends a few seconds later, when nobody waits for it any more."""
        task, self._task = self._task, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            self._again.clear()
            try:
                await self._bring()
                await asyncio.to_thread(self._ask, None)
                return
            except Exception as exc:
                if await asyncio.to_thread(self._wish) == "paused":
                    return  # another program did, perhaps for another computer (#904)
                logger.warning("Voice setup stopped", exc_info=exc)
                self._problem = await self._why(exc)
            if self._problem["kind"] != "internet":
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._again.wait(), RETRY_S)
            self._problem = None

    async def _bring(self) -> None:
        needed, free = await asyncio.to_thread(self._space)
        if free < needed:
            raise RuntimeError(DISK_FULL)
        await self.get_ready()

    async def get_ready(self) -> None:
        async with waiting_for_setup(self.root):
            await self._ensure_runtime(lambda _detail: None)
            await self._models_loaded()

    async def _models_loaded(self) -> None:
        """Until the voice service can hear and speak, so that the first talk starts at once."""
        silent, tried = 0, False
        while True:
            try:
                readiness = map_readiness(await self._client.call("status"))
                silent = 0
                if readiness.state == "ready":
                    return
                if readiness.state in ("error", "resource_shortage"):
                    if tried:
                        raise (RuntimeError if readiness.state == "error" else MemoryError)(readiness.detail)
                    tried = True  # an error from before this setup, perhaps
                    await self._client.call("retry")
            except OSError:  # busy with its models, or gone. A time-out is an OSError.
                silent += 1
                if silent > SERVICE_SILENT:
                    raise RuntimeError("The voice service stopped while it started.") from None
            await asyncio.sleep(1)

    def _space(self) -> tuple[int, int]:
        return self._disk()[2], shutil.disk_usage(self.root).free

    async def _why(self, exc: Exception) -> dict[str, Any]:
        """What the page can say about it, and the button that helps."""
        detail = str(exc).removeprefix("Voice setup failed: ")
        if isinstance(exc, MemoryError):
            return {"kind": "memory", "detail": detail}
        needed, free = await asyncio.to_thread(self._space)
        if free < needed:
            return {"kind": "space", "detail": detail, "needed": needed, "free": free}
        dropped = DROPPED in detail or await asyncio.to_thread(offline)
        return {"kind": "internet" if dropped else "other", "detail": detail}


class ModelSetup(VoiceSetup):
    """One more model, for Settings > Voice (#3638). Voice goes on as it is until the model is here."""

    USED_AS = {"parakeet": "stt_engine", "whisper": "stt_engine", "vibevoice": "tts_engine", "kokoro": "tts_engine"}
    NAMES = (*USED_AS, "match")

    def __init__(self, model: str, root: Path | None = None):
        self.asked = f"asked-{model}"
        super().__init__(lambda _: None, root)
        self.model, self.used_as = model, self.USED_AS.get(model)

    def _parts(self, preferences: dict) -> dict:
        return {self.model: model_parts(preferences)[self.model]}

    def _elsewhere(self) -> bool:
        return False

    async def status(self) -> dict[str, Any]:
        """`use`: voice switches over to it as soon as it is here."""
        whole = await super().status()
        return {key: whole[key] for key in ("state", "problem", "downloaded", "total")} | {"use": self._wish() == "use"}

    async def start(self, wish: str = "yes") -> dict[str, Any]:
        """Bring it. With the wish "use", voice switches over to it: now, or when it is here."""
        if (await self.status())["state"] != "ready":
            return await super().start(wish)
        await asyncio.to_thread(self._ask, None)
        if wish == "use":
            await asyncio.to_thread(self._use)
        return await self.status()

    async def leave_unused(self) -> None:
        """Another model was picked for the same job: this one may still come, and voice stays with the other."""
        if await asyncio.to_thread(self._wish) == "use":
            await asyncio.to_thread(self._ask, "yes")

    def _use(self) -> None:
        if self.used_as:
            save_speech_preferences({self.used_as: self.model}, self.root)

    async def get_ready(self) -> None:
        starts = asyncio.ensure_future(asyncio.to_thread(self._client.bring, self.model))
        try:
            process = await asyncio.shield(starts)
            said, _ = await asyncio.to_thread(process.communicate)
        finally:
            process = await starts  # told to stop while it starts: it must not go on without the engine
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)  # its installer is in the same group
        if process.returncode:
            raise RuntimeError(_reason(said))
        if await asyncio.to_thread(self._wish) == "use":
            await asyncio.to_thread(self._use)


class RoomSetup(ModelSetup):
    """What a talk needs here while another computer hears and speaks (#904): no model."""

    def __init__(self, bring_server: Callable[[Callable[[str], None]], Awaitable[None]], root: Path | None = None):
        super().__init__("room", root)
        self._bring_server = bring_server

    def _can(self) -> bool:
        return can_have_rooms()

    def _parts(self, preferences: dict) -> dict:
        return room_parts(self.root)

    async def status(self) -> dict[str, Any]:
        return await VoiceSetup.status(self)

    async def get_ready(self) -> None:
        await self._bring_server(lambda _detail: None)
        await super().get_ready()


def _reason(said: bytes) -> str:
    """What failed, from the last line of bootstrap.bring."""
    try:
        return json.loads(said.splitlines()[-1])["error"]
    except IndexError, KeyError, TypeError, ValueError:
        return "The download stopped."
