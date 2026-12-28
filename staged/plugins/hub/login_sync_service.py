"""One ChatGPT login shared by the devices a person picked (spec section 9).

A refresh token works once: every refresh returns a new pair and kills the old
one. So the devices that share a login keep one copy each, exactly one of them
refreshes, and the rest take its result over the secure conversation path.

Who may receive a login is a list a person started (``share``) and that travels
inside each sealed record, from holder to holder. It is never learned from an
answer: any device can say "I hold that account".

Nothing here logs, shows or raises a token.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from kollabor_ai.oauth.openai_oauth import OAuthTokens

from . import login_sync as rules
from .config_sync import ConfigSyncError, open_sealed, seal
from .login_sync import GONE, HOLDS, NEW, SENT, LoginVersion

logger = logging.getLogger(__name__)

PROVIDER = "openai"
METHOD = "login_sync"
POLL_SECONDS = 10.0
ASK_TIMEOUT = 10.0
RETRY_START, RETRY_MAX = 10, 300
WAIT_SECONDS = 60  # for a newer record, a smaller key's refresh, the first retry
ASK_AGAIN_SECONDS = 600
ASLEEP_SECONDS = 120  # a gap between ticks this long means the machine slept
REFRESH_GRACE = 35  # a refresh in flight finishes before the service closes
MAX_RECORD_BYTES = 8192
MAX_TOLD = 16
EXPIRED_MARK = "expired:"

OTHER_NETWORK = "The ChatGPT login on this computer is shared by another network."
OTHER_ACCOUNT = (
    "This computer is logged in to a different ChatGPT account. "
    "It keeps its own login and does not share the network's."
)
SIGNED_OUT = (
    "ChatGPT login was signed out. Sign in again on any device "
    "(/login, or Settings > Providers); the others pick it up."
)


def expired_line(network: str) -> str:
    return (
        f"ChatGPT login expired and no device on {network or 'the network'} answered. "
        "Sign in here (/login, or Settings > Providers), or bring another device online."
    )


def share_line(status: str, device: str) -> tuple[bool, str]:
    """What `share` came to: whether the device is on the list, and the line to show."""
    shared = f"chatgpt login shared with {device}"
    lines = {
        "shared": shared,
        "queued": f"{shared}; it arrives when {device} is online",
        "silent": f"{shared}, but {device} does not answer yet. If it stays silent, update Kollab there",
    }
    if status in lines:
        return True, lines[status]
    reasons = {
        "off": "ChatGPT login sharing is turned off on this computer",
        "no_network": "a ChatGPT login can be shared only on the network this computer is connected to first",
        "no_login": "this computer has no ChatGPT login to share. Sign in first (/login, or Settings > Providers)",
        "other_network": "the ChatGPT login on this computer is shared by another network",
        "not_member": f"{device} is not a member of this network",
        "full": f"a ChatGPT login is shared with {rules.MAX_DEVICES} devices at most. Revoke one you no longer use",
        "own_account": f"{device} is logged in to a different ChatGPT account and keeps it",
        "own_login": f"{device} has a newer ChatGPT login of its own and keeps it. Share that one from {device}",
        "not_shared": f"{device} already shares this ChatGPT login with other devices. Share it from one of them",
        "not_primary": f"{device} is not on the open trust level, so it takes a ChatGPT login only from the device "
        "that accepted it",
        "peer_off": f"{device} is logged out of ChatGPT or has login sharing turned off",
        "peer_other_network": f"the ChatGPT login on {device} is shared by another network",
    }
    return False, reasons.get(status, f"{device} could not take the ChatGPT login")


class LoginSync:
    """Shares, takes and refreshes the login of one network connection."""

    def __init__(
        self,
        *,
        client,
        transport,
        online: Callable[[], dict[str, str]],
        storage,
        enabled: Callable[[], bool],
        device_name: Callable[[str], str],
        notice: Callable[[str], None],
        network_name: Callable[[], str] = lambda: "",
        after_apply: Callable[[], Awaitable[None]] | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self._client, self._transport, self._online = client, transport, online
        self._storage, self._enabled = storage, enabled
        self._device_name, self._notice, self._network_name = device_name, notice, network_name
        self._after_apply, self._clock = after_apply, clock
        self._task: asyncio.Task | None = None
        self._refresh_task: asyncio.Task | None = None
        self._jobs: set[asyncio.Task] = set()
        self._wake = asyncio.Event()
        self._closed = False
        # peer -> (relay session, version, list digest) it last agreed on
        self._synced: dict[str, tuple[str, tuple[int, str], str]] = {}
        self._failures: dict[str, int] = {}
        self._retry_at: dict[str, float] = {}
        self._answers_none: set[str] = set()
        # Shared with, and not heard from yet: a person was told it is coming.
        # ponytail: forgotten on a restart; keep it in the list if that matters.
        self._promised: set[str] = set()
        # What the refresh rules remember about the version they watch.
        self._version: tuple[int, str] | None = None
        self._last_tick = 0.0
        self._link_held = False  # connected at every tick since before W began
        self._maker_seen = False  # the refresher was reachable inside W
        self._ask_maker_at = self._next_ask = self._hold_until = self._ask_dead_at = 0.0
        self._newer_seen: tuple[int, str] | None = None
        self._refreshing = False
        self._refused = ""
        self._outages = 0

    # ---- lifecycle ----

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="kollab-login-sync")

    async def close(self) -> None:
        self._closed = True
        tasks = [task for task in (self._task, *self._jobs) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._task = None
        self._jobs.clear()
        if self._refresh_task is not None and not self._refresh_task.done():
            # OpenAI may already have spent the old token: losing the answer
            # would sign every device out.
            await asyncio.wait({self._refresh_task}, timeout=REFRESH_GRACE)

    async def _loop(self) -> None:
        while not self._closed:
            self._wake.clear()
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("login sync: tick failed (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(self._wake.wait(), POLL_SECONDS)
            except TimeoutError:
                pass

    # ---- the list ----

    @property
    def _key(self) -> str:
        return self._client.public_key

    @property
    def _group(self) -> dict[str, Any]:
        """``identity``, ``devices`` (key -> state), ``mine`` (the ones a person
        picked here), ``proven`` and ``version`` (the last one that travelled)."""
        return self._client.state.login_group

    def _save(self, group: dict[str, Any] | None = None, told: list[str] | None = None) -> None:
        state = self._client.state
        self._client.remember_login(
            state.login_group if group is None else group,
            state.login_told if told is None else told,
        )

    def _tell(self, mark: str, text: str) -> None:
        """Say a line once, also across restarts."""
        told = self._client.state.login_told
        if mark not in told:
            self._notice(text)
            self._save(told=[*told, mark][-MAX_TOLD:])

    def _devices(self) -> dict[str, str]:
        """The listed devices that are on this network now, with their state."""
        members = set(self._client.members()) - set(self._client.state.revoked) - {self._key}
        return {key: state for key, state in self._group.get("devices", {}).items() if key in members}

    def _mark(self, device: str, state: str) -> None:
        devices = self._group.get("devices", {})
        if device in devices and devices[device] != state:
            devices[device] = state
            self._save()

    def _listed(self) -> list[str]:
        return [self._key, *self._devices()]

    def _may_send(self, device: str, tokens: OAuthTokens) -> bool:
        """Whether ``device`` may get this login.

        A login that came from the list may go back to it. One a person made
        here may only reach a device they picked here, or a list that proved it
        holds the account: OpenAI served or refreshed a token that came from it.
        Without that, a device could put itself on the list with a made-up
        record and wait for the real login.
        """
        return bool(tokens.network_from or self._group.get("proven") or device in self._group.get("mine", ()))

    async def _read(self) -> tuple[OAuthTokens, LoginVersion] | None:
        """The login this connection speaks for: on, readable, and not another's."""
        if not self._enabled() or self._storage.is_off(PROVIDER):
            return None
        tokens = await self._storage.read_login(PROVIDER)
        if tokens is None:
            return None
        if tokens.shared_by not in (None, self._key):
            if self._group:
                self._tell("other_network", OTHER_NETWORK)
            return None
        info = rules.inspect_token(tokens.access_token, now=self._clock())
        return (tokens, info) if info is not None else None

    def _active(self, tokens: OAuthTokens, info: LoginVersion) -> bool:
        """Whether this login is the shared one, following a `/login` that changed it."""
        group = self._group
        if not group:
            return False
        if group["identity"] != info.identity:
            if tokens.network_from:
                return False
            # Another account on a primary moves the devices that follow it.
            follow = set(self._client.state.config_recipients)
            moved = {key: NEW for key in group.get("mine", ()) if key in follow and key in self._devices()}
            if not moved:
                self._tell(f"other_account:{info.digest[:16]}", OTHER_ACCOUNT)
                return False
            self._save(self._new_group(info, moved, mine=list(moved)))
            return True
        revoked = [key for key in self._client.state.revoked if group["devices"].get(key) in (SENT, HOLDS, GONE)]
        if revoked or (tokens.network_from and tokens.served and not group.get("proven")):
            for key in revoked:
                self._drop(key)
            group["proven"] = bool(group.get("proven") or (tokens.network_from and tokens.served))
            self._save()
        return any(self._may_send(device, tokens) for device in self._devices())

    @staticmethod
    def _new_group(info: LoginVersion, devices: dict[str, str], *, mine: list[str], proven: bool = False) -> dict:
        return {
            "identity": info.identity,
            "devices": dict(devices),
            "mine": mine,
            "proven": proven,
            "version": info.digest,
        }

    def _drop(self, device: str) -> None:
        self._group["devices"].pop(device, None)
        if device in self._group["mine"]:
            self._group["mine"].remove(device)
        self._promised.discard(device)
        for table in (self._synced, self._failures, self._retry_at):
            table.pop(device, None)

    # ---- what a person does ----

    async def share_refusal(self, device: str = "") -> str:
        """Why this computer cannot share a login now, or "" when it can."""
        if not self._enabled():
            return "off"
        tokens = await self._storage.read_login(PROVIDER)
        if tokens is None or self._storage.is_off(PROVIDER):
            return "no_login"
        if tokens.shared_by not in (None, self._key):
            return "other_network"
        info = rules.inspect_token(tokens.access_token, now=self._clock())
        if info is None:
            return "no_login"
        devices = self._group.get("devices", {}) if self._group.get("identity") == info.identity else {}
        return "full" if device not in devices and len(devices) >= rules.MAX_DEVICES else ""

    async def share(self, device: str, *, joining: bool = False) -> str:
        """Put a device on the list and send it the login.

        "shared" once the device has it, "queued" while it is still joining or
        offline, "silent" when it is online and does not answer, else why not:
        "off", "no_login", "other_network", "not_member", "full", or the
        device's own answer. ``share_line`` has the words for each.
        """
        refusal = await self.share_refusal(device)
        if refusal:
            return refusal
        if not joining and device not in self._client.members():
            return "not_member"
        current = await self._read()
        if current is None:
            return "no_login"
        tokens, info = current
        group = self._group
        if not group or group["identity"] != info.identity:
            group = self._new_group(info, {}, mine=[])
        if await self._storage.claim_shared_by(PROVIDER, self._key) not in ("mine", "claimed"):
            return "other_network"
        if group["devices"].get(device) != HOLDS:
            group["devices"][device] = NEW
        if device not in group["mine"]:
            group["mine"].append(device)
        self._save(group)
        self._synced.clear()  # everyone hears the longer list
        self._retry_at.pop(device, None)
        self._wake.set()
        session = self._online().get(device)
        if joining or session is None:
            self._promised.add(device)
            return "queued"
        self._promised.discard(device)
        status = await self._compare(device, session, tokens, info)
        if status is None:
            self._promised.add(device)
            return "silent"
        return self._outcome(status)

    @staticmethod
    def _outcome(status: str) -> str:
        """A device's answer to a record, as ``share`` reports it."""
        if status in ("ok", "same", "older", "synced"):
            return "shared"
        return f"peer_{status}" if status in ("off", "other_network") else status

    def forget(self, device: str) -> str:
        """Stop sending to a revoked device; HOLDS or SENT when it has, or may have, a copy."""
        state = self._group.get("devices", {}).get(device, "")
        if self._group:
            self._drop(device)
            self._save()
        return state if state in (HOLDS, SENT) else ""

    async def clear(self) -> dict[str, str]:
        """Stop sharing with everyone (`/connect rotate`); name -> HOLDS or SENT for each copy left."""
        held = {self._device_name(key): state for key, state in self._devices().items() if state in (HOLDS, SENT)}
        self._synced.clear()
        self._promised.clear()
        if self._group:
            self._save({})
            await self._storage.release_shared_by(PROVIDER, self._key)
        return held

    async def leave(self) -> str:
        """Drop this copy unless no other device can hold it: two devices with one
        refresh token sign each other out. HOLDS or SENT when dropped, else ""."""
        tokens = await self._storage.read_login(PROVIDER)
        info = rules.inspect_token(tokens.access_token, now=self._clock()) if tokens else None
        shared = info is not None and self._group.get("identity") == info.identity
        if shared:
            # A device may have logged out since it last answered.
            online = self._online()
            await asyncio.gather(*(self._ask(peer, info) for peer in self._devices() if peer in online))
        states = set(self._devices().values()) if shared else set()
        elsewhere = next((state for state in (HOLDS, SENT) if state in states), "")
        dropped = elsewhere and await self._storage.drop_shared_login(PROVIDER, self._key)
        await self.clear()
        return elsewhere if dropped else ""

    async def status(self) -> dict[str, Any]:
        """``login`` is shared, local, none or other_network; names, never keys.

        ``without`` names the devices here that a person could still share with.
        """
        tokens = await self._storage.read_login(PROVIDER)
        if tokens is None:
            return {"login": "none", "refreshed_by": "", "without": []}
        if tokens.shared_by not in (None, self._key):
            return {"login": "other_network", "refreshed_by": "", "without": []}
        info = rules.inspect_token(tokens.access_token, now=self._clock())
        if not self._enabled() or info is None:
            return {"login": "local", "refreshed_by": "", "without": []}
        devices = self._devices() if self._group.get("identity") == info.identity else {}
        without = sorted(self._device_name(key) for key in self._client.members() if key not in devices)
        if not devices:
            return {"login": "local", "refreshed_by": "", "without": without}
        return {
            "login": "shared",
            "refreshed_by": self._device_name(tokens.made_by or self._key),
            "without": without,
        }

    # ---- messages ----

    async def _request(self, peer: str, payload: dict[str, Any]) -> dict | None:
        try:
            reply = await self._transport.request(peer, METHOD, payload, timeout=ASK_TIMEOUT)
        except Exception:
            return None
        return reply if isinstance(reply, dict) and "error" not in reply else None

    async def _ask(self, peer: str, info: LoginVersion, *, refreshing: bool = False) -> dict | None:
        """The version question. None: no answer. ``version`` is absent for `none`."""
        reply = await self._request(
            peer,
            {
                "op": "question",
                "identity": info.identity,
                "version": list(info.version),
                "refreshing": refreshing,
            },
        )
        if reply is None:
            return None
        version = rules.parse_version(reply.get("version"))
        if reply.get("identity") != info.identity or version is None:
            self._answers_none.add(peer)
            if self._group.get("devices", {}).get(peer) == HOLDS:
                self._mark(peer, GONE)
            return {}
        self._answers_none.discard(peer)
        self._mark(peer, HOLDS)
        return {
            "version": version,
            "refreshing": reply.get("refreshing") is True,
            "devices": reply.get("devices"),
        }

    async def _send(self, peer: str, tokens: OAuthTokens, info: LoginVersion) -> str | None:
        if not self._may_send(peer, tokens):
            return "held_back"
        devices = self._devices()
        blob = json.dumps(
            {
                "tokens": {
                    "access_token": tokens.access_token,
                    "refresh_token": tokens.refresh_token,
                    "expires_at": tokens.expires_at,
                    "account_id": tokens.account_id,
                },
                "maker": tokens.made_by or self._key,
                "devices": [[key, state == HOLDS] for key, state in devices.items()],
            },
            separators=(",", ":"),
        ).encode()
        sealed = seal(
            "login",
            {},
            blob,
            issuer_key=self._client._store.key,
            recipient_public_key=bytes.fromhex(peer),
            revision=0,
            now=int(self._clock()),
        )
        if len(sealed) >= MAX_RECORD_BYTES:
            logger.warning("login sync: the login record is too large to send")
            return "too_large"
        first = devices.get(peer) in (NEW, SENT)
        if first:
            self._mark(peer, SENT)
        reply = await self._request(peer, {"op": "record", "bundle": base64.b64encode(sealed).decode()})
        status = reply.get("status") if reply else None
        if not isinstance(status, str):
            return None
        if status in ("ok", "same", "older"):
            self._answers_none.discard(peer)
            self._group["version"] = info.digest
            self._mark(peer, HOLDS)
        else:
            self._mark(peer, NEW if first else GONE)
        if peer in self._promised:
            self._promised.discard(peer)
            taken, line = share_line(self._outcome(status), self._device_name(peer))
            if not taken:
                self._notice(line)
        return status

    async def _compare(self, peer: str, session: str, tokens: OAuthTokens, info: LoginVersion) -> str | None:
        """Bring one device and this one to the same version and the same list."""
        listed = rules.list_digest(self._listed())
        agreed = (session, info.version, listed)
        if self._synced.get(peer) == agreed or self._clock() < self._retry_at.get(peer, 0):
            return "synced"
        status: str | None
        if self._devices().get(peer) in (NEW, SENT):
            status = await self._send(peer, tokens, info)
        else:
            answer = await self._ask(peer, info)
            if answer is None:
                status = None
            elif not answer:
                status = "none"
            elif answer["version"] > info.version:
                # The question told it we are behind; it sends its record.
                self._retry_at[peer] = self._clock() + RETRY_START
                return "newer"
            elif answer["version"] == info.version and answer["devices"] == listed:
                status = "same"
            else:
                status = await self._send(peer, tokens, info)
        if status is None:
            failures = self._failures[peer] = self._failures.get(peer, 0) + 1
            self._retry_at[peer] = self._clock() + min(RETRY_MAX, RETRY_START * 2 ** min(failures - 1, 5))
            return None
        self._failures.pop(peer, None)
        self._retry_at.pop(peer, None)
        self._synced[peer] = agreed
        return status

    async def receive(self, peer: str, payload: Any) -> dict[str, Any]:
        """Answer a member's version question or take its record."""
        if not isinstance(payload, dict):
            return {"error": "invalid"}
        if self._closed or not self._enabled() or self._storage.is_off(PROVIDER):
            return {"status": "off"}
        if peer not in self._client.members() or peer in self._client.state.revoked:
            return {"status": "off"}
        if payload.get("op") == "question":
            return await self._answer(peer, payload)
        if payload.get("op") == "record":
            return await self._take(peer, payload)
        return {"error": "invalid"}

    async def _answer(self, peer: str, payload: dict[str, Any]) -> dict[str, Any]:
        theirs = rules.parse_version(payload.get("version"))
        if theirs is None or type(payload.get("refreshing")) is not bool:
            return {"error": "invalid"}
        current = await self._read()
        if current is None:
            return {"status": "off"}
        _, info = current
        if (
            self._group.get("identity") != info.identity
            or payload.get("identity") != info.identity
            or peer not in self._devices()
        ):
            return {"status": "off"}
        self._answers_none.discard(peer)
        self._mark(peer, HOLDS)
        if payload["refreshing"] and peer < self._key:
            self._hold_until = self._clock() + WAIT_SECONDS
        if theirs < info.version:
            self._synced.pop(peer, None)
            self._retry_at.pop(peer, None)
            self._wake.set()
        return {
            "identity": info.identity,
            "version": list(info.version),
            "refreshing": self._refreshing,
            "devices": rules.list_digest(self._listed()),
        }

    def _open(self, peer: str, payload: dict[str, Any]) -> tuple[OAuthTokens, LoginVersion, dict[str, str]] | None:
        """A record's login and device list, or None for anything malformed."""
        encoded = payload.get("bundle")
        if not isinstance(encoded, str) or len(encoded) > MAX_RECORD_BYTES * 4 // 3 + 4:
            return None
        try:
            _, blob, _ = open_sealed(
                base64.b64decode(encoded, validate=True),
                recipient_key=self._client._store.key,
                issuer_public_key=bytes.fromhex(peer),
                kind="login",
                now=int(self._clock()),
            )
            value = json.loads(blob)
            tokens, maker, devices = value["tokens"], value["maker"], value["devices"]
            incoming = OAuthTokens(
                access_token=tokens["access_token"],
                refresh_token=tokens["refresh_token"],
                expires_at=float(tokens["expires_at"]),
                account_id=tokens["account_id"],
                shared_by=self._key,
                made_by=maker,
                network_from=peer,
            )
            listed = {key: HOLDS if held is True else NEW for key, held in devices}
        except (ConfigSyncError, ValueError, TypeError, KeyError):
            return None
        info = rules.inspect_token(incoming.access_token, now=self._clock())
        if (
            info is None
            or not rules.is_key(maker)
            or not all(rules.is_key(key) for key in listed)
            or len(listed) > rules.MAX_DEVICES
            or not isinstance(incoming.refresh_token, str)
            or not incoming.refresh_token
            or not isinstance(incoming.account_id, str | None)
        ):
            return None
        return incoming, info, listed

    def _takes_first_from(self, peer: str) -> bool:
        """Whether a device without a login takes one from ``peer``. On the open
        trust level a member can already open this device's agents; on the
        others only the device that accepted this one decides what runs here."""
        state = self._client.state
        is_open = state.trust == "open" and state.peer_trust.get(peer, "open") == "open"
        return is_open or peer == state.inviter or peer in self._devices()

    async def _take(self, peer: str, payload: dict[str, Any]) -> dict[str, Any]:
        opened = self._open(peer, payload)
        if opened is None:
            return {"error": "invalid"}
        incoming, info, listed = opened
        verdict, moved, own, proven = "ok", True, "", False

        def accept(current: OAuthTokens | None) -> bool:
            """Runs under the file lock, against the login as it is there."""
            nonlocal verdict, moved, own, proven
            if current is None:
                if not self._takes_first_from(peer):
                    verdict = "not_primary"
                return verdict == "ok"
            if current.shared_by not in (None, self._key):
                verdict = "other_network"
                return False
            old = rules.inspect_token(current.access_token, now=self._clock())
            if old is None:
                verdict = "own_account"
                return False
            sharing = self._devices() if self._group.get("identity") == old.identity else {}
            verdict = rules.judge(
                old,
                info,
                from_primary=peer == self._client.state.inviter,
                from_network=bool(current.network_from),
                shares_with_sender=peer in sharing,
                shares_with_anyone=bool(sharing),
            )
            moved, own = old.identity != info.identity, old.digest
            # Used since the last tick: the login that replaces it carries no mark of that.
            proven = bool(current.network_from and current.served and not moved)
            return verdict == "ok"

        result = await self._storage.replace_login(PROVIDER, incoming, keep_previous=True, accept=accept)
        if result in ("off", "ignored"):
            return {"status": result}
        if verdict == "other_network":
            self._tell("other_network", OTHER_NETWORK)
        elif verdict == "own_account":
            self._tell(f"other_account:{own[:16]}", OTHER_ACCOUNT)
        elif verdict == "same" and peer not in self._devices():
            # The same access token: the sender holds this very login.
            if await self._storage.claim_shared_by(PROVIDER, self._key) in ("mine", "claimed"):
                self._join(peer, listed, info, proven=True)
        elif verdict == "ok" or (verdict in ("same", "older") and peer in self._devices()):
            self._join(peer, listed, info, proven=proven)
        if verdict == "ok":
            self._newer_seen = None
            self._next_ask = 0.0
            if moved:
                self._notice(f"The ChatGPT login arrived from {self._device_name(peer)}.")
                self._run(self._after_apply)
        self._wake.set()
        return {"status": verdict}

    def _join(self, peer: str, listed: dict[str, str], info: LoginVersion, *, proven: bool = False) -> None:
        """Merge a holder's list into this one."""
        group = self._group
        if not group or group["identity"] != info.identity or not self._devices():
            mine = group.get("mine", []) if group and group["identity"] == info.identity else []
            group = self._new_group(info, {}, mine=list(mine))
        group["devices"][peer] = HOLDS
        for key, state in listed.items():
            if key != self._key and key not in group["devices"] and len(group["devices"]) < rules.MAX_DEVICES:
                group["devices"][key] = state
        group["proven"] = bool(group.get("proven") or proven)
        group["version"] = info.digest
        self._save(group)

    def _run(self, job: Callable[[], Awaitable[None]] | None) -> None:
        if job is None:
            return
        task = asyncio.create_task(job(), name="kollab-login-apply")
        self._jobs.add(task)
        task.add_done_callback(self._job_done)

    def _job_done(self, task: asyncio.Task) -> None:
        self._jobs.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("login sync: applying the login failed (%s)", type(task.exception()).__name__)

    # ---- every ten seconds ----

    def _connected(self, online: dict[str, str]) -> bool:
        return bool(online) or self._client.status().get("state") == "online"

    async def tick(self) -> None:
        now = self._clock()
        slept = now - self._last_tick > ASLEEP_SECONDS
        self._last_tick = now
        if not self._enabled():
            await self._keep_own_login()
            return
        current = await self._read()
        if current is None:
            return
        tokens, info = current
        if not self._active(tokens, info):
            if tokens.shared_by == self._key:
                await self._storage.release_shared_by(PROVIDER, self._key)
            return
        if tokens.shared_by is None and (
            await self._storage.claim_shared_by(PROVIDER, self._key) not in ("mine", "claimed")
        ):
            return
        if info.version != self._version:
            self._version, self._newer_seen, self._outages = info.version, None, 0
            self._link_held = self._maker_seen = False
            self._ask_maker_at = self._next_ask = self._ask_dead_at = 0.0
        online = self._online()
        if slept or not self._connected(online):
            self._link_held = False
        if not self._connected(online):
            if info.time_left(now) <= 0:
                self._tell(EXPIRED_MARK + info.digest[:16], expired_line(self._network_name()))
            return
        if info.time_left(now) > info.window:
            self._link_held, self._maker_seen = True, False
        devices = self._devices()
        peers = {key: session for key, session in online.items() if key in devices}
        dead = info.digest == self._refused or self._storage.is_ignored(PROVIDER, tokens.access_token)
        if dead:
            if now < self._ask_dead_at:
                return
            self._ask_dead_at = now + WAIT_SECONDS
            self._synced.clear()
        answers = await asyncio.gather(
            *(self._compare(peer, session, tokens, info) for peer, session in peers.items())
        )
        holders = {key for key, state in self._devices().items() if state == HOLDS and self._may_send(key, tokens)}
        if dead:
            self._say_signed_out(info, answers, all_online=holders <= set(peers))
        elif info.time_left(now) <= info.window:
            await self._refresh(tokens, info, sorted(holders & set(peers)))

    def _say_signed_out(self, info: LoginVersion, answers: list[str | None], *, all_online: bool) -> None:
        """OpenAI refused this login. Say so once no holder can have a newer one."""
        if "newer" in answers:
            return
        if (all_online and None not in answers) or info.digest != self._refused:
            self._tell(f"signed_out:{info.digest[:16]}", SIGNED_OUT)

    async def _keep_own_login(self) -> None:
        """Sharing is off here: a login made here since then refreshes as usual again.

        A copy that already travelled stays marked: refreshing it would spend
        the token the other devices still use.
        """
        tokens = await self._storage.read_login(PROVIDER)
        if tokens is None or tokens.shared_by != self._key or tokens.network_from:
            return
        info = rules.inspect_token(tokens.access_token, now=self._clock())
        if info is None or info.digest != self._group.get("version"):
            await self._storage.release_shared_by(PROVIDER, self._key)

    # ---- the one refresh ----

    async def _may_refresh(self, tokens: OAuthTokens, info: LoginVersion, peers: list[str]) -> bool:
        """Whether this device is the one that refreshes now (spec "Who refreshes")."""
        now = self._clock()
        maker = tokens.made_by or self._key
        if maker == self._key:
            return True
        if maker in peers:
            if now >= self._ask_maker_at:
                self._ask_maker_at = now + ASK_AGAIN_SECONDS
                await self._ask(maker, info)
            if maker not in self._answers_none:
                self._maker_seen = True  # it had its chance and may have used it
        holders = [key for key in peers if key != maker]
        return (
            info.time_left(now) <= info.window / 2
            and self._link_held
            and not self._maker_seen
            and min([self._key, *holders]) == self._key
        )

    async def _refresh(self, tokens: OAuthTokens, info: LoginVersion, peers: list[str]) -> None:
        mine = await self._may_refresh(tokens, info, peers)
        now = self._clock()
        if not mine or now < max(self._next_ask, self._hold_until):
            if not peers and info.time_left(now) <= 0:
                self._tell(EXPIRED_MARK + info.digest[:16], expired_line(self._network_name()))
            return
        self._refreshing = True
        try:
            if await self._ask_everyone(info, peers):
                await self._spend(tokens, info)
        finally:
            self._refreshing = False

    async def _ask_everyone(self, info: LoginVersion, peers: list[str]) -> bool:
        """Ask every reachable holder first; True when nothing stands in the way."""
        answers = await asyncio.gather(*(self._ask(peer, info, refreshing=True) for peer in peers))
        now = self._clock()
        if now < self._hold_until:
            return False  # a smaller key asked while we did
        if None in answers:
            self._next_ask = now + ASK_AGAIN_SECONDS  # on the roster, but silent
            return False
        if any(answer.get("refreshing") and peer < self._key for peer, answer in zip(peers, answers)):
            self._hold_until = now + WAIT_SECONDS
            return False
        newest = max((answer["version"] for answer in answers if answer), default=info.version)
        if newest > info.version and newest != self._newer_seen:
            self._newer_seen, self._next_ask = newest, now + WAIT_SECONDS
            return False
        if not self._link_held and not any(answers):
            # We were away: someone may have spent this token already.
            self._next_ask = now + ASK_AGAIN_SECONDS
            if info.time_left(now) <= 0:
                self._tell(EXPIRED_MARK + info.digest[:16], expired_line(self._network_name()))
            return False
        return True

    async def _spend(self, tokens: OAuthTokens, info: LoginVersion) -> None:
        def unchanged(current: OAuthTokens) -> bool:
            return current.shared_by == self._key and current.access_token == tokens.access_token

        self._refresh_task = asyncio.create_task(
            self._storage.refresh_now(PROVIDER, made_by=self._key, expect=unchanged)
        )
        result = await asyncio.shield(self._refresh_task)
        now = self._clock()
        if result.status == "no_answer":
            self._outages += 1
            self._next_ask = now + (WAIT_SECONDS if self._outages == 1 else ASK_AGAIN_SECONDS)
        elif result.status == "refused":
            self._refused = info.digest
            self._ask_dead_at = 0.0
            self._wake.set()  # the next tick asks every holder for a newer record
        elif result.status == "ok":
            if tokens.network_from:
                self._group["proven"] = True  # OpenAI honoured a token from the list
                self._save()
            current = await self._read()
            if current is not None:
                online = self._online()
                await asyncio.gather(
                    *(self._compare(peer, online[peer], *current) for peer in self._devices() if peer in online)
                )
