"""A server that hears the person and speaks, in place of one of their computers (#3685).

There can be two: one of the person's own, and a company's service. Both belong to the settings of all of their
computers. A key is in the keyring or in the vault, as those of Providers, and no page gets one back.
docs/specs/issue-3685-voice-on-a-server.md
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from kollabor_voice.speech_server import ServerError, SpeechServer, host_of, tidy, try_out
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from kollabor_ai.profile_manager import KEYRING_SENTINEL_PREFIX, _delete_keyring_entry, _keyring_get, _keyring_set

from .voice_runtime_host import RuntimeHostError
from .voice_settings import VoiceSettingsService, invalid, parse_model

KINDS = ("server", "online")
KEYS = ("key", "secret")
ONLY_HERE = "Voice runs on a server now. This works when one of your computers hears you and speaks."

_Line = Annotated[str, Field(max_length=2048, pattern=r"^[^\x00-\x1f\x7f]*$")]


class SavedServer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    way: Literal["api", "websocket", "livekit"]
    address: _Line
    speak_address: _Line = ""
    hearing_model: _Line = ""
    speaking_model: _Line = ""
    voice: _Line = ""
    key: str | None = Field(default="", repr=False)
    secret: str | None = Field(default="", repr=False)


class WantedServer(SavedServer):
    """What the page sends. A key that is null did not change."""

    model_config = ConfigDict(extra="forbid")
    key: _Line | None = Field(default=None, repr=False)
    secret: _Line | None = Field(default=None, repr=False)


class ServerVoice:
    """The voice of a server. It answers what HereVoice answers, as far as a server has any of it."""

    here = False

    def __init__(self, kind: str, server: SpeechServer) -> None:
        self.id, self.server, self.name = kind, server, host_of(server.address)

    async def ask(self, what: str, **_data: Any) -> dict[str, Any]:
        if what == "status":
            nothing_to_bring = {"downloaded": 0, "total": 0, "seconds_left": None, "parts": {}}
            who = {"computer": self.name, "voice": None, "system": "", "apple_chip": False}
            return {"state": "ready", "problem": None, **nothing_to_bring, **who}
        if what == "settings":
            return {"computer": self.name, "system": "", "server": about(self.id, self.server)}
        raise invalid(ONLY_HERE)


def about(kind: str, server: SpeechServer) -> dict[str, Any]:
    """A server for the pages, without its keys."""
    host = host_of(server.address)
    fields = {name: value for name, value in asdict(server).items() if name not in KEYS}
    company = kind == "online" or host.endswith(".livekit.cloud")
    return {**fields, "host": host, "company": company, **{f"has_{name}": bool(getattr(server, name)) for name in KEYS}}


class VoiceServers:
    def __init__(self, settings: VoiceSettingsService) -> None:
        self.settings = settings

    def saved(self, kind: str) -> SpeechServer | None:
        """With its keys as they are in the settings. Those are often only references."""
        try:
            saved = SavedServer.model_validate(self.settings.read(f"voice.servers.{kind}"))
        except ValidationError:  # none, or one that a newer Kollab wrote in another way
            return None
        return SpeechServer(**saved.model_dump(exclude_none=True))

    def all(self) -> dict[str, Any]:
        """For the pages. Null: nothing is saved."""
        saved = {kind: self.saved(kind) for kind in KINDS}
        return {kind: server and about(kind, server) for kind, server in saved.items()}

    def ready(self, kind: str) -> SpeechServer:
        """With its keys, for a talk."""
        server = self.saved(kind)
        if server is None:
            raise invalid("Type the address of the server first.")
        try:
            return replace(server, **{name: self._open(server, getattr(server, name)) for name in KEYS})
        except ServerError as exc:
            raise RuntimeHostError("voice_server", 409, str(exc)) from exc

    @staticmethod
    def _open(server: SpeechServer, saved: str) -> str:
        """The computer that hands out the settings sends a key itself, and no reference."""
        if not saved.startswith(KEYRING_SENTINEL_PREFIX):
            return saved
        if key := _keyring_get(saved.removeprefix(KEYRING_SENTINEL_PREFIX)):
            return key
        raise ServerError(f"Kollab cannot read its API key for {host_of(server.address)}. Type it again.")

    async def tried(self, kind: str, payload: Any) -> SpeechServer:
        """The server that the person typed, once it has spoken a sentence and heard it."""
        wanted = parse_model(WantedServer, payload)
        try:
            server = tidy(SpeechServer(**wanted.model_dump(exclude_none=True)))
            server = replace(server, **await asyncio.to_thread(self._unchanged, kind, server, wanted))
            await try_out(server)
        except ServerError as exc:
            raise RuntimeHostError("voice_server", 422, str(exc), retryable=exc.retryable) from exc
        return server

    def _unchanged(self, kind: str, server: SpeechServer, wanted: WantedServer) -> dict[str, str]:
        """The saved keys, for those that were not typed again. They go nowhere but where they were typed for."""
        before = self.saved(kind)
        kept = {name: getattr(before, name) for name in KEYS if getattr(wanted, name) is None and before}
        if any(kept.values()) and not _places(server) <= _places(before):
            raise ServerError(f"Type the API key for {host_of(server.address)}.")
        return {name: self._open(server, saved) for name, saved in kept.items()}

    def save(self, kind: str, server: SpeechServer, *, plain: bool = False) -> None:
        """It hears and speaks from now on. `plain`: another computer keeps the keys, and hands them out like this."""
        record, before = asdict(server), self.saved(kind)
        for name in KEYS:
            if record[name] and not plain:
                if not _keyring_set(_slot(kind, name), record[name]):
                    raise RuntimeHostError("runtime_unavailable", 503, "Kollab could not store the API key.")
                record[name] = KEYRING_SENTINEL_PREFIX + _slot(kind, name)
        pick = {"id": kind, "name": host_of(server.address)}
        self.settings.write({f"voice.servers.{kind}": record, "voice.runs_on": pick})
        self._drop(kind, before, record)

    def forget(self, kind: str) -> None:
        before, automatic = self.saved(kind), {"voice.runs_on": {"id": "", "name": ""}}
        used = self.settings.runs_on()["id"] == kind
        self.settings.write({f"voice.servers.{kind}": None, **(automatic if used else {})})
        self._drop(kind, before, {})

    @staticmethod
    def _drop(kind: str, before: SpeechServer | None, now: dict[str, str]) -> None:
        """No key that is not used any more stays behind."""
        for name in KEYS:
            old = KEYRING_SENTINEL_PREFIX + _slot(kind, name)
            if before and getattr(before, name) == old != now.get(name):
                _delete_keyring_entry(_slot(kind, name))


def received(kind: Any, fields: Any) -> SpeechServer | None:
    """A server that another of the person's computers has tried and sends here with its keys. None: it has none."""
    if kind not in KINDS:
        raise invalid("Kollab knows no such voice server.")
    if fields is None:
        return None
    try:
        return tidy(SpeechServer(**parse_model(WantedServer, fields).model_dump(exclude_none=True)))
    except ServerError as exc:
        raise invalid(str(exc)) from exc


def _slot(kind: str, name: str) -> str:
    """Where a key is in the keyring. No name of a profile begins like this, and their keys are there too."""
    return f"\x1fvoice:{kind}:{name}"


def _places(server: SpeechServer) -> set[str]:
    return {urlsplit(address).netloc for address in (server.address, server.speak_address) if address}
