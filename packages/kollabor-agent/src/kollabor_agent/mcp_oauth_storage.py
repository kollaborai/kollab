"""Protected storage for remote MCP OAuth credentials."""

import asyncio
import hashlib
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator, Callable

from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from kollabor_ai.oauth.token_storage import OAuthTokenStorage
from kollabor_ai.profile_manager import _keyring_get, _keyring_set, _vault_op
from kollabor_config.config_utils import get_config_directory

from .mcp_connection_lease import MCPConnectionRegistry


def delete_credential_checked(key: str) -> bool:
    """Delete an MCP entry only after checking both supported secret stores."""
    if not isinstance(key, str) or not re.fullmatch(
        r"mcp-oauth-[0-9a-f]{64}-(?:client|tokens|active|manifest|issuer-[0-9a-f]{64}-[0-9a-f]{32}-(?:client|tokens|registration))",
        key,
    ):
        return False
    try:
        import keyring

        from kollabor_ai.providers.security import APIKeyManager, keyring_enabled

        # A disabled or inaccessible keyring may still contain an older copy.
        if not keyring_enabled():
            return False
        service = APIKeyManager.service_name()
        existing = keyring.get_password(service, key)
        _value, closed = _vault_op(key)
        if closed:
            return False
        removed, closed = _vault_op(key, delete=True)
        if removed is None or closed:
            return False
        if existing is not None:
            keyring.delete_password(service, key)
        remaining, closed = _vault_op(key)
        return not closed and remaining is None and keyring.get_password(service, key) is None
    except Exception:
        return False


class MCPTokenStorage:
    """Store credentials in Kollab's existing keyring or encrypted vault.

    The caller must hold ``lease`` around each authorization/refresh transaction
    that uses the same server identity, including the network token exchange.
    Individual reads and writes cannot make refresh-token rotation atomic.
    """

    @staticmethod
    def _identity(server_name: str, server_url: str) -> str:
        digest = hashlib.sha256(f"{server_name}\0{server_url}".encode()).hexdigest()
        return f"mcp-oauth-{digest}"

    @classmethod
    def has_prior_attempt(cls, server_name: str, server_url: str) -> bool:
        # The lock file contains no credentials and is created only when a user
        # has explicitly started authorization for this server identity.
        return MCPConnectionRegistry(
            get_config_directory() / "oauth", server_name, server_url,
        ).credentials_may_exist()

    def __init__(self, server_name: str, server_url: str, *, client_metadata_url: str | None = None,
                 registration_key: str | None = None):
        self._prefix = self._identity(server_name, server_url)
        self._lock_store = OAuthTokenStorage()
        self._registry = MCPConnectionRegistry(self._lock_store._oauth_dir, server_name, server_url)
        self._issuer_resolver: Callable[[str], str] | None = None
        self._client_metadata_url = client_metadata_url
        self._registration_key = registration_key

    @property
    def client_metadata_url(self) -> str | None:
        return self._client_metadata_url

    @property
    def registration_key(self) -> str | None:
        return self._registration_key

    def set_issuer_resolver(self, resolver: Callable[[str], str]) -> None:
        """Resolve the SDK's normalized issuer to the validated original spelling."""
        self._issuer_resolver = resolver

    @asynccontextmanager
    async def lease(self) -> AsyncIterator[None]:
        async with self._lock_store._exclusive_lock(self._prefix):
            yield

    async def _get(self, key: str) -> str | None:
        return await asyncio.to_thread(_keyring_get, key)

    async def _set(self, key: str, value: str) -> None:
        await asyncio.to_thread(self._registry.mark_credentials_dirty)
        saved = await asyncio.to_thread(_keyring_set, key, value)
        if not saved:
            raise RuntimeError("MCP credential storage is unavailable")

    def _issuer_prefix(self, issuer: str, generation: str) -> str:
        digest = hashlib.sha256(issuer.encode("utf-8")).hexdigest()
        return f"{self._prefix}-issuer-{digest}-{generation}"

    async def _credential_prefixes(self) -> list[str]:
        raw = await self._get(f"{self._prefix}-manifest")
        if raw is None:
            return []
        try:
            entries = json.loads(raw)
            pattern = re.compile(re.escape(self._prefix) + r"-issuer-[0-9a-f]{64}-[0-9a-f]{32}")
            if (
                not isinstance(entries, list)
                or len(entries) > 256
                or any(not isinstance(value, str) or not pattern.fullmatch(value) for value in entries)
                or len(set(entries)) != len(entries)
            ):
                raise ValueError
            return entries
        except ValueError, TypeError:
            raise RuntimeError("MCP credential storage is unavailable") from None

    async def _reserve_prefix(self, prefix: str) -> None:
        entries = await self._credential_prefixes()
        if prefix in entries:
            raise RuntimeError("MCP credential storage is unavailable")
        if len(entries) >= 256:
            raise RuntimeError("MCP credential storage is full")
        # Reserve before writing secrets, so an interrupted write remains
        # discoverable for a later explicit credential removal operation.
        await self._set(f"{self._prefix}-manifest", json.dumps([*entries, prefix]))

    async def save_registration(self, client: OAuthClientInformationFull) -> str:
        """Reserve and store a registration while the caller holds the lease."""
        if (not isinstance(client, OAuthClientInformationFull) or not isinstance(client.issuer, str)
                or not client.issuer or len(client.issuer) > 8192 or not client.client_id):
            raise ValueError("MCP client registration is invalid")
        prefix = self._issuer_prefix(client.issuer, secrets.token_hex(16))
        await self._reserve_prefix(prefix)
        await self._set(f"{prefix}-registration", client.model_dump_json())
        return prefix

    async def get_registration(self, prefix: str) -> OAuthClientInformationFull:
        """Read only a registration inventoried for this exact server identity."""
        try:
            if not isinstance(prefix, str) or prefix not in await self._credential_prefixes():
                raise ValueError
            raw = await self._get(f"{prefix}-registration")
            if raw is None:
                raise ValueError
            client = OAuthClientInformationFull.model_validate_json(raw)
            if (not isinstance(client.issuer, str) or not client.issuer or len(client.issuer) > 8192
                    or self._issuer_prefix(client.issuer, prefix[-32:]) != prefix):
                raise ValueError
            return client
        except (ValueError, TypeError):
            raise RuntimeError("MCP client registration is unavailable") from None

    async def credential_keys(self) -> tuple[str, ...]:
        """List owned vault entries for an eventual explicit forget operation."""
        entries = await self._credential_prefixes()
        raw_active = await self._get(f"{self._prefix}-active")
        if raw_active is not None:
            try:
                data = json.loads(raw_active)
                issuer, generation = data["issuer"], data["generation"]
                if (
                    not isinstance(issuer, str)
                    or not issuer
                    or len(issuer) > 8192
                    or not isinstance(generation, str)
                    or not re.fullmatch(r"[0-9a-f]{32}", generation)
                ):
                    raise ValueError
                active = self._issuer_prefix(issuer, generation)
                if active not in entries:
                    entries.append(active)
            except ValueError, TypeError, KeyError:
                raise RuntimeError("MCP credential storage is unavailable") from None
        return (
            f"{self._prefix}-client",
            f"{self._prefix}-tokens",
            f"{self._prefix}-active",
            f"{self._prefix}-manifest",
            *(f"{entry}-{field}" for entry in entries for field in ("client", "tokens", "registration")),
        )

    async def forget(self, delete_checked: Callable[[str], bool], *, lease_timeout: float | None = None) -> None:
        """Remove inventoried entries using a verified, idempotent store operation.

        The caller must first stop all sessions and authorizations for this
        identity and ensure the callback checks every applicable secret store.
        The lease prevents concurrent credential writes while removal runs.
        """
        lease = self.lease()
        if lease_timeout is None:
            await lease.__aenter__()
        else:
            await asyncio.wait_for(lease.__aenter__(), timeout=lease_timeout)
        try:
            keys = await self.credential_keys()
            active, manifest = f"{self._prefix}-active", f"{self._prefix}-manifest"
            ordered = [key for key in keys if key not in (active, manifest)] + [active, manifest]
            for key in ordered:
                task = asyncio.create_task(asyncio.to_thread(delete_checked, key))
                try:
                    deleted = await asyncio.shield(task)
                except asyncio.CancelledError:
                    while not task.done():
                        try:
                            await asyncio.shield(task)
                        except asyncio.CancelledError:
                            continue
                        except Exception:
                            break
                    try:
                        task.result()
                    except Exception:
                        pass
                    raise
                if deleted is not True:
                    raise RuntimeError("MCP credentials could not be removed")
        finally:
            await lease.__aexit__(None, None, None)

    async def _current_prefix(self) -> str | None:
        active = await self._get(f"{self._prefix}-active")
        if active is not None:
            try:
                data = json.loads(active)
                issuer, generation = data["issuer"], data["generation"]
                client_issuer = data.get("client_issuer", issuer)
                stored_metadata_url = data.get("client_metadata_url")
                stored_registration_key = data.get("registration_key")
                if (
                    not isinstance(issuer, str)
                    or not issuer
                    or len(issuer) > 8192
                    or not isinstance(client_issuer, str)
                    or not client_issuer
                    or len(client_issuer) > 8192
                    or (stored_metadata_url is not None and not isinstance(stored_metadata_url, str))
                    or (stored_registration_key is not None and not isinstance(stored_registration_key, str))
                    or not isinstance(generation, str)
                    or len(generation) != 32
                    or any(char not in "0123456789abcdef" for char in generation)
                ):
                    raise ValueError
                if (stored_metadata_url != self._client_metadata_url
                        or stored_registration_key != self._registration_key):
                    return None
                prefix = self._issuer_prefix(issuer, generation)
                raw_client = await self._get(f"{prefix}-client")
                if (
                    raw_client is None
                    or OAuthClientInformationFull.model_validate_json(raw_client).issuer != client_issuer
                ):
                    raise ValueError
                return prefix
            except ValueError, TypeError, KeyError, json.JSONDecodeError:
                raise RuntimeError("MCP credential storage is unavailable") from None

        # Copy, never remove, old credentials. Unbound legacy records cannot be
        # attributed to an issuer and must wait for an explicit new sign-in.
        old_client = await self._get(f"{self._prefix}-client")
        if old_client is None:
            return None
        if self._client_metadata_url is not None or self._registration_key is not None:
            return None
        try:
            client = OAuthClientInformationFull.model_validate_json(old_client)
        except ValueError:
            raise RuntimeError("MCP credential storage is unavailable") from None
        if not isinstance(client.issuer, str) or not client.issuer or len(client.issuer) > 8192:
            return None
        generation = secrets.token_hex(16)
        prefix = self._issuer_prefix(client.issuer, generation)
        await self._reserve_prefix(prefix)
        await self._set(f"{prefix}-client", old_client)
        old_tokens = await self._get(f"{self._prefix}-tokens")
        if old_tokens is not None:
            await self._set(f"{prefix}-tokens", old_tokens)
        await self._set(f"{self._prefix}-active", json.dumps({"issuer": client.issuer, "generation": generation}))
        return prefix

    async def get_tokens(self) -> OAuthToken | None:
        prefix = await self._current_prefix()
        raw = await self._get(f"{prefix}-tokens") if prefix else None
        if raw is None:
            return None
        value = json.loads(raw)
        return OAuthToken.model_validate(value["tokens"])

    async def get_expiry(self) -> float | None:
        prefix = await self._current_prefix()
        raw = await self._get(f"{prefix}-tokens") if prefix else None
        if raw is None:
            return None
        expiry = json.loads(raw).get("expires_at")
        return float(expiry) if expiry is not None else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        expiry = time.time() + tokens.expires_in if tokens.expires_in is not None else None
        prefix = await self._current_prefix()
        if prefix is None:
            raise RuntimeError("MCP credential storage is unavailable: issuer is not bound")
        await self._set(
            f"{prefix}-tokens",
            json.dumps(
                {
                    "tokens": tokens.model_dump(mode="json"),
                    "expires_at": expiry,
                }
            ),
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        prefix = await self._current_prefix()
        raw = await self._get(f"{prefix}-client") if prefix else None
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def bound_issuer(self) -> str | None:
        """Return the issuer spelling recorded with the active credentials."""
        if await self._current_prefix() is None:
            return None
        raw = await self._get(f"{self._prefix}-active")
        if raw is None:
            raise RuntimeError("MCP credential storage is unavailable")
        try:
            issuer = json.loads(raw)["issuer"]
            if not isinstance(issuer, str) or not issuer or len(issuer) > 8192:
                raise ValueError
            return issuer
        except (ValueError, TypeError, KeyError):
            raise RuntimeError("MCP credential storage is unavailable") from None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        client_issuer = client_info.issuer
        if not isinstance(client_issuer, str) or not client_issuer or len(client_issuer) > 8192:
            raise RuntimeError("MCP credential storage is unavailable: issuer is not bound")
        issuer = self._issuer_resolver(client_issuer) if self._issuer_resolver else client_issuer
        if not isinstance(issuer, str) or not issuer or len(issuer) > 8192:
            raise RuntimeError("MCP credential storage is unavailable: issuer is not bound")
        generation = secrets.token_hex(16)
        prefix = self._issuer_prefix(issuer, generation)
        await self._reserve_prefix(prefix)
        await self._set(f"{prefix}-client", client_info.model_dump_json())
        await self._set(
            f"{self._prefix}-active",
            json.dumps({
                "issuer": issuer, "client_issuer": client_issuer, "generation": generation,
                "client_metadata_url": self._client_metadata_url,
                "registration_key": self._registration_key,
            }),
        )
