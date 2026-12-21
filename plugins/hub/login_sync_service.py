"""Secure, coordinated sharing of the machine's ChatGPT login."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from typing import Any

from . import login_sync as rules
from .config_sync import ConfigSyncError, open_sealed, seal

logger = logging.getLogger(__name__)
PROVIDER = "openai"
METHOD = "login_sync"


def _version_answer(reply, identity):
    if not isinstance(reply, dict) or reply.get("identity") != identity:
        return None
    value = reply.get("version")
    if (not isinstance(value, list) or len(value) != 2 or type(value[0]) is not int
            or not isinstance(value[1], str) or len(value[1]) != 64
            or any(c not in "0123456789abcdef" for c in value[1])):
        return None
    return tuple(value)


class LoginSync:
    def __init__(
        self,
        *,
        client,
        transport,
        online,
        storage,
        enabled,
        device_name,
        notice,
        clock=time.time,
        sleep=asyncio.sleep,
        after_apply=None,
    ):
        self._client, self._transport, self._online = client, transport, online
        self._storage, self._enabled, self._device_name = storage, enabled, device_name
        self._notice, self._clock, self._sleep, self._after_apply = notice, clock, sleep, after_apply
        self._task = None
        self._closed = False
        self._holders = set()
        self._seen = {}
        self._next_ask = 0.0
        self._newer_until = 0.0
        self._newer_announcement = None
        self._hold_until = 0.0
        self._retry_refresh = 0.0
        self._outages = 0
        self._failed = {}
        self._last = None
        self._link_down = True
        self._maker_absent_since = None
        self._maker_none = False
        self._cached = None
        self._other_noticed = False
        self._refreshing = False
        self._deliveries = set()

    def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="kollab-login-sync")

    async def close(self):
        self._closed = True
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        for task in self._deliveries:
            task.cancel()
        if self._deliveries:
            await asyncio.gather(*self._deliveries, return_exceptions=True)
        self._deliveries.clear()

    async def _loop(self):
        while not self._closed:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("login sync failed (%s)", type(error).__name__)
            await self._sleep(10)

    @property
    def _key(self):
        return self._client.public_key

    def _state(self):
        return self._client.state

    def _save(self):
        save = getattr(self._client._store, "save", None)
        if save:
            save()

    def _shares(self):
        return self._state().login_recipients

    async def _read(self, *, claim=True):
        if not self._enabled() or self._storage.is_off(PROVIDER):
            return None
        tokens = await self._storage.read_login(PROVIDER)
        if tokens is None:
            return None
        owner = getattr(tokens, "shared_by", None)
        if owner and owner != self._key:
            if not getattr(self._state(), "login_told_other_network", False):
                self._notice("The ChatGPT login on this computer is shared by another network.")
                self._state().login_told_other_network = True
                self._save()
            return None
        if claim and await self._storage.claim_shared_by(PROVIDER, self._key) not in ("mine", "claimed"):
            return None
        return tokens

    async def share(self, device_key: str) -> None:
        if device_key not in self._client.members():
            raise ValueError("device is not a network member")
        if device_key not in self._shares():
            self._shares().append(device_key)
            self._save()
        tokens = await self._read()
        if tokens:
            if await self._send_record(device_key, tokens):
                info = rules.inspect_token(tokens.access_token, now=self._clock())
                if info:
                    self._holders.add(device_key)
                    self._state().login_holders[device_key] = info.identity
                    self._save()

    def forget_share(self, device_key: str) -> None:
        if device_key in self._shares():
            self._shares().remove(device_key)
            self._save()
        self._holders.discard(device_key)

    async def leave(self) -> bool:
        # The removal must be conditional under the same lock as other writers.
        tokens = await self._storage.read_login(PROVIDER)
        info = rules.inspect_token(tokens.access_token, now=self._clock()) if tokens else None
        known = getattr(self._state(), "login_holders", {})
        holders = {key for key, identity in known.items() if info and identity == info.identity}
        if not (holders | self._holders):
            await self._storage.release_shared_by(PROVIDER, self._key)
            return False
        return await self._storage.drop_shared_login(PROVIDER, self._key)

    def status(self) -> dict:
        tokens = self._cached
        if not tokens:
            return {"login": "none", "refreshed_by": "", "from": ""}
        owner = getattr(tokens, "shared_by", None)
        kind = "other_network" if owner and owner != self._key else ("shared" if owner else "local")
        maker = getattr(tokens, "made_by", None) or self._key
        source = getattr(tokens, "network_from", None) or ""
        return {
            "login": kind,
            "refreshed_by": self._device_name(maker),
            "from": self._device_name(source) if source else "",
        }

    async def _request(self, peer, payload, timeout=10):
        try:
            return await self._transport.request(peer, METHOD, payload, timeout=timeout)
        except Exception:
            return None

    async def _send_record(self, peer, tokens):
        if not self._enabled() or self._storage.is_off(PROVIDER) or self._closed:
            return False
        info = rules.inspect_token(tokens.access_token, now=self._clock())
        if not info:
            return False
        if peer not in self._online():
            _, failures = self._failed.get(peer, (0, 0))
            self._failed[peer] = (self._clock() + min(300, 10 * 2 ** min(failures, 5)), failures + 1)
            return False
        try:
            blob = json.dumps(
                {"tokens": tokens.to_dict(), "maker": getattr(tokens, "made_by", None) or self._key},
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
            if len(sealed) >= 8192:
                return False
            reply = await self._request(peer, {"op": "record", "bundle": base64.b64encode(sealed).decode()})
            success = isinstance(reply, dict) and reply.get("ok") is True
            if success or (isinstance(reply, dict) and reply.get("status") in ("stale", "ignored")):
                self._failed.pop(peer, None)
            else:
                _, failures = self._failed.get(peer, (0, 0))
                failures += 1
                delay = min(300, 10 * 2 ** min(failures - 1, 5))
                self._failed[peer] = (self._clock() + delay, failures)
            return success
        except ValueError, TypeError, ConfigSyncError:
            return False

    async def receive(self, peer: str, payload: Any) -> dict:
        if not self._enabled() or self._storage.is_off(PROVIDER):
            return {"none": True}
        if peer not in self._client.members() or not isinstance(payload, dict):
            return {"none": True}
        if payload.get("op") == "question":
            if type(payload.get("refreshing")) is not bool:
                return {"error": "invalid"}
            tokens = await self._read()
            if not tokens:
                return {"none": True}
            info = rules.inspect_token(tokens.access_token, now=self._clock())
            if not info:
                return {"none": True}
            if payload.get("refreshing") is True and peer < self._key:
                self._hold_until = self._clock() + 60
            version = payload.get("version")
            if (peer in self._holders or peer in self._shares()
                    or self._state().login_holders.get(peer) == info.identity) and (
                    payload.get("identity") == info.identity and isinstance(version, list)
                    and len(version) == 2 and type(version[0]) is int and isinstance(version[1], str)
                    and tuple(version) < info.version):
                task = asyncio.create_task(self._send_record(peer, tokens))
                self._deliveries.add(task)
                task.add_done_callback(self._deliveries.discard)
            return {"identity": info.identity, "version": list(info.version), "refreshing": self._refreshing}
        if payload.get("op") != "record":
            return {"error": "invalid"}
        try:
            encoded = payload["bundle"]
            if not isinstance(encoded, str) or len(encoded) > 11000:
                return {"error": "invalid"}
            sealed = base64.b64decode(encoded, validate=True)
            if len(sealed) >= 8192:
                return {"error": "invalid"}
            _, blob, _ = open_sealed(
                sealed,
                recipient_key=self._client._store.key,
                issuer_public_key=bytes.fromhex(peer),
                kind="login",
                now=int(self._clock()),
            )
            value = json.loads(blob)
            from kollabor_ai.oauth.openai_oauth import OAuthTokens

            incoming = OAuthTokens.from_dict(value["tokens"])
            incoming.made_by = value["maker"]
            incoming.network_from = peer
            incoming.shared_by = self._key
            info = rules.inspect_token(incoming.access_token, now=self._clock())
            if not info or not isinstance(incoming.made_by, str) or len(incoming.made_by) != 64:
                return {"error": "invalid"}
            tokens = await self._read()
            if tokens is None and await self._storage.read_login(PROVIDER) is not None:
                return {"none": True}
            primary = self._state().inviter

            def accept(current):
                if current and getattr(current, "shared_by", None) not in (None, self._key):
                    return False
                old = rules.inspect_token(current.access_token, now=self._clock()) if current else None
                if current and old is None:
                    return False
                return rules.accepts(
                    old,
                    info,
                    sender=peer,
                    primary=primary,
                    from_network=bool(getattr(current, "network_from", "")),
                )

            result = await self._storage.replace_login(PROVIDER, incoming, keep_previous=True, accept=accept)
            if result == "stale" and tokens:
                old = rules.inspect_token(tokens.access_token, now=self._clock())
                if (old and old.identity != info.identity and not getattr(tokens, "network_from", None)
                        and not getattr(self._state(), "login_told_other_identity", False)):
                    self._notice("This computer is logged in to a different ChatGPT account. "
                                 "It keeps its own login and does not share the network's.")
                    self._state().login_told_other_identity = True
                    self._save()
            if result == "ok":
                self._state().login_from = peer
                self._save()
                self._holders.add(peer)
                self._state().login_holders[peer] = info.identity
                self._save()
                self._newer_until = 0
                self._newer_announcement = None
                if self._after_apply:
                    await self._after_apply()
            return {"ok": result == "ok", "status": result}
        except Exception:
            return {"error": "invalid"}

    async def tick(self):
        now = self._clock()
        tokens = await self._read()
        self._cached = await self._storage.read_login(PROVIDER) if self._enabled() else None
        if not tokens:
            return
        info = rules.inspect_token(tokens.access_token, now=now)
        if not info:
            return
        online = self._online()
        status = getattr(self._client, "status", None)
        connected = bool(online) or (callable(status) and status().get("state") == "online")
        if not connected:
            if info.time_left(now) <= info.window:
                self._link_down = True
            return
        maker = getattr(tokens, "made_by", None) or self._key
        sessions = {k: v for k, v in online.items() if k in self._client.members()}
        known = getattr(self._state(), "login_holders", {})
        self._holders = {k for k, identity in known.items() if identity == info.identity}
        if self._last is not None and self._last != info.version:
            for peer in self._holders:
                await self._send_record(peer, tokens)
        for peer, session in sessions.items():
            if self._seen.get(peer) == session and self._last == info.version:
                continue
            reply = await self._request(peer, {"op": "question", "refreshing": False,
                                               "identity": info.identity, "version": list(info.version)})
            if peer == maker and isinstance(reply, dict):
                self._maker_none = reply.get("none") is True
            version = _version_answer(reply, info.identity)
            if version is not None:
                self._holders.add(peer)
                if known.get(peer) != info.identity:
                    known[peer] = info.identity
                    self._save()
                if version < info.version:
                    await self._send_record(peer, tokens)
            if peer in self._shares():
                await self._send_record(peer, tokens)
            self._seen[peer] = session
        for peer, (retry_at, _failures) in list(self._failed.items()):
            if peer in sessions and (peer in self._holders or peer in self._shares()) and now >= retry_at:
                await self._send_record(peer, tokens)
        self._last = info.version
        if maker != self._key:
            if maker in sessions and not self._maker_none:
                self._maker_absent_since = None
            elif self._maker_absent_since is None:
                self._maker_absent_since = now
        if info.time_left(now) > info.window:
            self._link_down = False
            return
        if now < max(self._next_ask, self._newer_until, self._hold_until, self._retry_refresh):
            return
        if maker != self._key:
            if maker in sessions and not self._maker_none:
                self._maker_absent_since = None
                return
            if (
                info.time_left(now) >= info.window / 2
                or self._maker_absent_since > info.exp - info.window
                or min({self._key} | ((self._holders & sessions.keys()) - {maker})) != self._key
            ):
                return
        peers = sorted(self._holders & sessions.keys())
        self._refreshing = True
        try:
            replies = await asyncio.gather(
                *(self._request(p, {"op": "question", "refreshing": True,
                                   "identity": info.identity, "version": list(info.version)}) for p in peers)
            )
        finally:
            self._refreshing = False
        if self._clock() < self._hold_until:
            return
        if any(not isinstance(reply, dict) or (reply.get("none") is not True
               and _version_answer(reply, info.identity) is None) for reply in replies):
            self._next_ask = now + 600
            return
        for peer, reply in zip(peers, replies):
            if isinstance(reply, dict) and reply.get("refreshing") is True and peer < self._key:
                self._hold_until = now + 60
                return
            version = _version_answer(reply, info.identity)
            if version is not None and version > info.version:
                announcement = (peer, version)
                if announcement != self._newer_announcement:
                    self._newer_announcement = announcement
                    self._newer_until = now + 60
                    return
        if self._link_down and not replies:
            self._next_ask = now + 600
            return
        if replies:
            self._link_down = False
        expected = info.version
        self._refreshing = True
        try:
            result = await self._storage.refresh_now(
                PROVIDER,
                made_by=self._key,
                expect=lambda current: (
                    getattr(current, "shared_by", None) == self._key
                    and (v := rules.inspect_token(current.access_token, now=now)) is not None
                    and v.identity == info.identity
                    and v.version == expected
                ),
            )
        finally:
            self._refreshing = False
        if result.status == "no_answer":
            self._outages += 1
            self._retry_refresh = now + (60 if self._outages == 1 else 600)
        elif result.status == "refused":
            self._next_ask = now + 600
            newer = False
            for peer in self._holders & sessions.keys():
                reply = await self._request(peer, {"op": "question", "refreshing": False,
                                                   "identity": info.identity, "version": list(info.version)})
                version = _version_answer(reply, info.identity)
                if version is not None and version > info.version:
                    newer = True
            if newer:
                self._newer_until = now + 60
            else:
                self._notice("ChatGPT login was signed out. Run /login on any device; "
                             "the others pick it up.")
        elif result.status == "ok" and result.tokens:
            self._outages = 0
            self._last = None
            for peer in self._holders | set(self._shares()):
                await self._send_record(peer, result.tokens)
        else:
            self._outages = 0
            self._last = None
