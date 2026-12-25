"""Protected storage for remote MCP OAuth credentials."""

import asyncio
import hashlib
import json
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from kollabor_ai.oauth.token_storage import OAuthTokenStorage
from kollabor_ai.profile_manager import _keyring_get, _keyring_set
from kollabor_config.config_utils import get_config_directory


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
        return (get_config_directory() / "oauth" / f"{cls._identity(server_name, server_url)}.lock").exists()

    def __init__(self, server_name: str, server_url: str):
        self._prefix = self._identity(server_name, server_url)
        self._lock_store = OAuthTokenStorage()

    @asynccontextmanager
    async def lease(self) -> AsyncIterator[None]:
        async with self._lock_store._exclusive_lock(self._prefix):
            yield

    async def _get(self, field: str) -> str | None:
        return await asyncio.to_thread(_keyring_get, f"{self._prefix}-{field}")

    async def _set(self, field: str, value: str) -> None:
        saved = await asyncio.to_thread(_keyring_set, f"{self._prefix}-{field}", value)
        if not saved:
            raise RuntimeError("MCP credential storage is unavailable")

    async def get_tokens(self) -> OAuthToken | None:
        raw = await self._get("tokens")
        if raw is None:
            return None
        value = json.loads(raw)
        return OAuthToken.model_validate(value["tokens"])

    async def get_expiry(self) -> float | None:
        raw = await self._get("tokens")
        if raw is None:
            return None
        expiry = json.loads(raw).get("expires_at")
        return float(expiry) if expiry is not None else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        expiry = (
            time.time() + tokens.expires_in if tokens.expires_in is not None else None
        )
        await self._set(
            "tokens",
            json.dumps(
                {
                    "tokens": tokens.model_dump(mode="json"),
                    "expires_at": expiry,
                }
            ),
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = await self._get("client")
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        await self._set("client", client_info.model_dump_json())
