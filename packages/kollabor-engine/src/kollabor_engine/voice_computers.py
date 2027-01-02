"""Which of the person's computers hears and speaks (#904), or that a server does (#3685).

The room of a talk is always on this computer, where the page is. Hearing and speaking can be on another one. Then what
the pages ask about voice goes there too, through Kollab's network: an agent here asks an agent there.
docs/specs/issue-904-voice-runs-on.md, docs/specs/issue-3685-voice-on-a-server.md
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from kollabor_voice import adpcm
from kollabor_voice.control import VOICE_STARTING

from kollabor_config.atomic_write import write_text_atomic
from kollabor_config.config_utils import get_config_directory
from kollabor_config.managed_config import read_managed_config
from plugins.hub.relay_owner import RelayOwnerError, local_relay_rpc

from .auth import get_token, read_token_from_disk
from .hub_bridge import network_daemons, off_the_network
from .network_aggregate import local_machine_id
from .routes.device_settings import ask_device
from .voice_here import CHANGES, HereVoice
from .voice_runtime_host import CANNOT_RUN, RuntimeHostError
from .voice_servers import KINDS, ServerVoice, VoiceServers
from .voice_settings import VoiceSettingsService, invalid
from .voice_setup import RoomSetup
from .voice_types import Computer

logger = logging.getLogger(__name__)

FRESH_S = 15.0  # what the other computers said counts for this long
AWAY_FRESH_S = 3.0  # and this long while the one that is wanted is not among them
TALK_FRESH_S = 300.0  # a talk does not wait for news from all of them: its link finds out when one is gone
ANSWER_S = 6.0  # a computer that needs longer to say how its voice is counts as off
WAKE_S = 60.0  # for the voice service there to start
WAKE_AGAIN_S = 1.0
KNOWN_S = 30 * 86400.0  # one that is off stays on the list for this long
# Two setups as one: the first of these that either is in.
STATES = ("unsupported", "error", "running", "paused", "needed", "ready")
NOT_SET_UP = "Voice is not set up yet."  # the page then shows the setup
# Why a computer does not say how its voice is. For every other reason it counts as off.
AWAY = {"computer_closed": "closed", "computer_old": "old"}


class FarVoice:
    """The voice of another computer. It answers what HereVoice answers."""

    here = False

    def __init__(self, id: str, name: str) -> None:
        self.id, self.name = id, name
        self.routes: list[tuple[str, str]] = []  # the socket of an agent here, and agent@device there

    async def ask(self, what: str, **data: Any) -> dict[str, Any]:
        if what == "read":
            data = {"sound": base64.b64encode(adpcm.pack(data["sound"])).decode()}
        elif what == "record":
            await self.awake()
        problem = self._away()
        for route in list(self.routes):  # each folder there is a member of the network with a trust of its own
            try:
                said = await ask_device(*route, "voice", {"ask": what, "with": data})
            except HTTPException as exc:
                problem = self._problem(what, exc)
                if exc.status_code not in (403, 503):
                    break
            else:
                self.routes.remove(route)
                self.routes.insert(0, route)
                return said
        raise problem

    async def awake(self, how: str = "wake") -> None:
        """Wait until its voice service runs, or with "load" until that has its models loaded."""
        patience = time.monotonic() + WAKE_S
        while not (await self.ask(how))["on"]:
            if time.monotonic() > patience:
                raise RuntimeHostError("voice_silent", 503, f"Voice does not start on {self.name}.", retryable=True)
            await asyncio.sleep(WAKE_AGAIN_S)

    def _away(self) -> RuntimeHostError:
        return RuntimeHostError("computer_away", 503, f"{self.name} is off. Voice runs there.", retryable=True)

    def _problem(self, what: str, exc: HTTPException) -> RuntimeHostError:
        if exc.status_code == 503:
            return self._away()
        if exc.status_code == 403:
            closed = "lets nobody change its voice from another computer." if what in CHANGES else (
                "does not let this computer use its voice."
            )
            return RuntimeHostError("computer_closed", 403, f"{self.name} {closed}")
        if what == "status":
            return RuntimeHostError("computer_old", 409, f"{self.name} needs a newer Kollab.")
        return RuntimeHostError("voice_refused", exc.status_code, str(exc.detail))

    async def link(self) -> str:
        """The local socket of a new link to the voice service there. Most of the time that runs already."""
        if path := await self._link():
            return path
        if not (await self.ask("wake"))["on"]:
            raise RuntimeHostError(VOICE_STARTING, 503, f"Voice starts on {self.name}.", retryable=True)
        if path := await self._link():
            return path
        raise self._away()  # it answered a moment ago, so this passes, or the next question says what is wrong

    async def _link(self) -> str | None:
        if not self.routes:
            return None
        socket, handle = self.routes[0]  # the one that answered last
        question = {"engine_token": get_token() or read_token_from_disk(), "handle": handle}
        try:
            said = await local_relay_rpc(socket, "relay.voice_link", question, timeout=60)
        except RelayOwnerError as exc:
            said = {"refused": str(exc)}
        if "socket_path" not in said:
            logger.info("%s gives no voice link: %s", self.name, said.get("refused"))
        return said.get("socket_path")


class VoiceComputers:
    def __init__(
        self,
        here: HereVoice,
        room: RoomSetup,
        settings: VoiceSettingsService,
        chats: Callable[[], dict[str, Any]],
    ) -> None:
        self.here, self.room, self.settings, self._chats = here, room, settings, chats
        self.servers = VoiceServers(settings)
        self._others: dict[str, FarVoice] = {}  # those that are on, by id
        self._rows: list[dict[str, Any]] = []  # and what they said about their voice
        self._looked, self._looking = float("-inf"), asyncio.Lock()
        self._warming: dict[str, asyncio.Task[None]] = {}  # those that load their models for a setup here, by id

    async def resume(self) -> None:
        await self.here.resume()
        await self.room.resume()

    async def close(self) -> None:
        warming = list(self._warming.values())
        for task in warming:
            task.cancel()
        await asyncio.gather(*warming, return_exceptions=True)
        await self.here.close()
        await self.room.close()

    # --- the other computers ---

    async def _look(self, fresh: float = FRESH_S) -> list[dict[str, Any]]:
        async with self._looking:
            if time.monotonic() - self._looked > fresh:
                known = await asyncio.to_thread(self._known)
                self._others = await self._find(known)
                rows = await asyncio.gather(*(self._row(far) for far in self._others.values()))
                self._rows = sorted(rows, key=lambda row: row["name"].lower())
                self._looked = time.monotonic()
                await asyncio.to_thread(self._remember, known)
            return self._rows

    async def _find(self, known: dict[str, Any]) -> dict[str, FarVoice]:
        """Every agent of the network says which computer it is on. A computer can be there with several folders."""
        me, found, devices = self._me(), {}, set()
        try:
            async with aclosing(network_daemons(off_the_network(self._chats().values()))) as daemons:
                async for agent_here, status in daemons:
                    for agent in status.get("agents") or ():
                        id, device = agent.get("machine_id"), agent.get("device")
                        if not id or id == me or agent.get("contact") or (id, device) in devices:
                            continue
                        devices.add((id, device))
                        name = known.get(id, {}).get("name") or device
                        found.setdefault(id, FarVoice(id, name)).routes.append(
                            (agent_here["socket_path"], agent["handle"])
                        )
        except Exception:
            logger.warning("Could not ask the network for other computers", exc_info=True)
        return found

    async def _row(self, far: FarVoice) -> dict[str, Any]:
        row = {"id": far.id, "name": far.name, "here": False}
        try:
            async with asyncio.timeout(ANSWER_S):
                said = await far.ask("status")
        except TimeoutError:
            return {**row, "state": "off"}
        except RuntimeHostError as exc:
            return {**row, "state": AWAY.get(exc.code, "off")}
        far.name = said["computer"]
        return {**row, "name": far.name, **_about(said)}

    @staticmethod
    def _me() -> str | None:
        return local_machine_id(get_config_directory())

    @staticmethod
    def _path() -> Path:
        return get_config_directory() / "voice-computers.json"

    def _known(self) -> dict[str, Any]:
        """The computers of the last weeks, so that one that is off keeps its place on the list."""
        try:
            known = json.loads(self._path().read_text())
            return {id: row for id, row in known.items() if time.time() - row["seen"] < KNOWN_S}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return {}

    def _remember(self, known: dict[str, Any]) -> None:
        now, seen = time.time(), dict(known)
        for row in self._rows:
            if "system" in row:
                about = {key: row[key] for key in ("name", "system", "apple_chip")} | {"voice": row["state"] == "ready"}
                before = known.get(row["id"], {})
                if before != about | {"seen": before.get("seen")} or now - before["seen"] > 86400:
                    seen[row["id"]] = about | {"seen": now}
        if seen != known:
            write_text_atomic(self._path(), json.dumps(seen))

    # --- which one ---

    async def now(self, fresh: float = FRESH_S) -> HereVoice | FarVoice | ServerVoice:
        """What hears and speaks. A picked computer that is off is not replaced: the person picked it."""
        choice = await asyncio.to_thread(self.settings.runs_on)
        if choice["id"] in KINDS:
            if server := await asyncio.to_thread(self.servers.saved, choice["id"]):
                return ServerVoice(choice["id"], server)
        elif choice["id"]:
            return self.here if choice["id"] == self._me() else await self._far(choice["id"], choice["name"], fresh)
        return await self._automatic(fresh)

    async def _automatic(self, fresh: float = FRESH_S) -> HereVoice | FarVoice:
        here = (await self.here.setup.status())["state"]
        if here not in ("needed", "unsupported"):  # ready, or the person set it up here
            return self.here
        rows = await self._look(fresh)
        if not any(row["state"] == "ready" for row in rows):
            rows = await self._look(AWAY_FRESH_S)
        others = {row["state"]: row["id"] for row in reversed(rows)}
        if "ready" in others:
            return self._others[others["ready"]]
        if here == "unsupported":
            for state in ("running", "paused", "needed", "error"):
                if state in others:
                    return self._others[others[state]]
            known = await asyncio.to_thread(self._known)
            had = [(row["seen"], id, row["name"]) for id, row in known.items() if row.get("voice")]
            if had:  # it is off now, and the page says so
                return FarVoice(*max(had)[1:])
        return self.here

    async def _far(self, id: str, name: str, fresh: float = FRESH_S) -> FarVoice:
        await self._look(fresh)
        if id not in self._others:
            await self._look(AWAY_FRESH_S)
        return self._others.get(id) or FarVoice(id, name)

    async def list(self) -> dict[str, Any]:
        """`now` hears and speaks, and `automatic` would if Kollab picked. Empty when that one cannot. The first two can
        also be one of `servers`, which Kollab never picks."""
        choice = await asyncio.to_thread(self.settings.runs_on)
        now, automatic = await self.now(), await self._automatic()
        others = await self._look(AWAY_FRESH_S)
        mine = await self.here.status()
        here = {"id": self._me() or "here", "name": mine["computer"], "here": True, **_about(mine)}
        on = {row["id"] for row in others} | {here["id"]}
        off = {id: row for id, row in (await asyncio.to_thread(self._known)).items() if id not in on}
        if choice["id"] not in ("", *KINDS, *on):
            off.setdefault(choice["id"], {"name": choice["name"]})
        away = [{"id": id, "here": False, "state": "off", **row} for id, row in off.items()]
        rows = [here, *others, *sorted(away, key=lambda row: row["name"].lower())]
        works = {row["id"] for row in rows if row["state"] in STATES[1:]}

        def id_of(voice: HereVoice | FarVoice | ServerVoice) -> str:
            id = here["id"] if voice.here else voice.id
            return id if id in works or id in KINDS else ""

        return {
            "choice": choice["id"],
            "now": id_of(now),
            "automatic": id_of(automatic),
            "computers": rows,
            "servers": await asyncio.to_thread(self.servers.all),
        }

    async def choose(self, id: str) -> None:
        """Another one hears and speaks from now on, for all of the person's computers. No id: Kollab picks."""
        choice = {"id": "", "name": ""}
        if id in KINDS:
            server = await asyncio.to_thread(self.servers.saved, id)
            if server is None:
                raise invalid("Type the address of the server first.")
            choice = {"id": id, "name": ServerVoice(id, server).name}
        elif id and id != "here":  # "here": no network yet, so nothing to choose from
            row = next((row for row in (await self.list())["computers"] if row["id"] == id), None)
            if row is None or row["state"] == "unsupported":
                raise invalid("Voice cannot run on that computer.")
            choice = {"id": id, "name": row["name"]}
        await self._tell_the_main_one("runs_on", choice=choice)
        await asyncio.to_thread(self.settings.save_runs_on, choice)
        if id not in ("", "here", self._me()):
            await self.here.setup.leave()

    async def add_server(self, kind: str, payload: Any) -> None:
        """Try a server. If it hears and speaks, it does so from now on, for all of the person's computers."""
        server = await self.servers.tried(kind, payload)
        kept_there = await self._tell_the_main_one("server", kind=kind, server=asdict(server))
        await asyncio.to_thread(self.servers.save, kind, server, plain=kept_there)
        await self.here.setup.leave()
        if (await self.room.status())["state"] not in ("ready", "unsupported"):
            await self.room.start()  # 0.1 GB, for the first talk

    async def forget_server(self, kind: str) -> None:
        await self._tell_the_main_one("server", kind=kind, server=None)
        await asyncio.to_thread(self.servers.forget, kind)

    async def _tell_the_main_one(self, what: str, **data: Any) -> bool:
        """One computer hands out the settings of all. Without it, its own would come back here. True: it took this."""
        main = await asyncio.to_thread(read_managed_config)
        if main is None:
            return False
        await self._look()
        names = {route[1].rpartition("@")[2]: far for far in self._others.values() for route in far.routes}
        far = names.get(main.primary_name) or FarVoice("", main.primary_name)
        try:
            await far.ask(what, **data)
            return True
        except RuntimeHostError as exc:
            if {path[:2] for path in main.keys} & {("voice", "runs_on"), ("voice", "servers")}:
                hint = "Try again when it is on." if exc.code == "computer_away" else "Change it there."
                keeps = f"{far.name} keeps the settings of all your computers, and did not take this one."
                raise RuntimeHostError("computer_away", 409, f"{keeps} {hint}") from exc
            return False

    # --- for the pages and for each talk ---

    async def for_talk(self) -> Computer | None:
        """What hears and speaks for a new talk: another computer, or a server. None: this computer does."""
        voice = await self.now(TALK_FRESH_S)
        if voice.here:
            return None
        room, there, server = (await self.room.status())["state"], "ready", None
        if room == "unsupported":
            raise RuntimeHostError("unsupported_platform", 422, CANNOT_RUN)
        if isinstance(voice, ServerVoice):
            server = await asyncio.to_thread(self.servers.ready, voice.id)
        elif not voice.routes:
            raise voice._away()
        else:
            there = next(row["state"] for row in self._rows if row["id"] == voice.id)
        if room != "ready" or there in ("needed", "running", "paused", "error"):
            raise RuntimeHostError("voice_not_set_up", 409, NOT_SET_UP)
        return Computer(id=voice.id, name=voice.name, server=server)

    async def link(self, computer: Computer) -> str:
        far = await self._far(computer.id, computer.name, TALK_FRESH_S)
        try:
            return await far.link()
        except RuntimeHostError as exc:
            if exc.code == "computer_away":
                self._looked = float("-inf")  # the next try finds another agent there, if there is one
            raise

    async def setup(self) -> dict[str, Any]:
        """How far voice is: here, or here and there together."""
        voice = await self.now()
        if voice.here:
            return {**await self.here.status(), "here": True}
        room = await self.room.status()
        try:
            there = await voice.ask("status")
        except RuntimeHostError as exc:
            problem = {"kind": AWAY.get(exc.code, "off"), "detail": exc.detail}
            return {**room, "state": "away", "problem": problem, "computer": voice.name, "voice": None, "here": False}
        both = _together(room, there)
        if both["state"] == "ready" and voice.id in self._warming:
            both["state"] = "running"
        return both

    async def start(self) -> dict[str, Any]:
        voice = await self.now()
        if voice.here:
            await self.here.start()
        else:
            if (await voice.ask("status"))["state"] != "ready":
                await voice.ask("start")
            elif voice.id not in self._warming and isinstance(voice, FarVoice):
                task = self._warming[voice.id] = asyncio.create_task(self._warm(voice), name="voice-warm")
                task.add_done_callback(lambda _: self._warming.pop(voice.id))  # also if it is ended before it began
            await self.room.start()
        return await self.setup()

    async def _warm(self, voice: FarVoice) -> None:
        """Its models load while this computer's part comes, so that the first talk does not wait for them."""
        try:
            await voice.awake("load")
        except RuntimeHostError as exc:  # the talk says it, if it is still so
            logger.info("Voice does not start on %s: %s", voice.name, exc.detail)

    async def pause(self) -> dict[str, Any]:
        voice = await self.now()
        if not voice.here:
            await self.room.pause()
        if voice.here or (await voice.ask("status"))["state"] == "running":
            await voice.ask("pause")
        return await self.setup()

    async def pick_voice(self, name: str) -> dict[str, Any]:
        await (await self.now()).ask("pick_voice", name=name)
        return await self.setup()


def _about(status: dict[str, Any]) -> dict[str, Any]:
    return {key: status[key] for key in ("system", "apple_chip", "state", "downloaded", "total")}


def _together(room: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
    """One setup of two: this computer's part, and all of voice on the other one."""
    first = min((room, there), key=lambda setup: STATES.index(setup["state"]))
    left = [setup["seconds_left"] for setup in (room, there) if setup["seconds_left"] is not None]
    parts = dict(there["parts"])
    for name, part in room["parts"].items():
        parts[name] = {key: part[key] + parts.get(name, {}).get(key, 0) for key in part}
    return {
        **there,
        "state": first["state"],
        "problem": first["problem"],
        **{key: room[key] + there[key] for key in ("downloaded", "total")},
        "seconds_left": max(left, default=None),
        "parts": parts,
        "here": False,
    }
