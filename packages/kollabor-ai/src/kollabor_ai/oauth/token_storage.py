"""OAuth token storage with file-based backend.

Stores/loads OAuth tokens (access_token, refresh_token, expires_at)
 as JSON files in ~/.kollab/oauth/ with 600 permissions.
Falls back gracefully - no keyring dependency required.

Auto-refreshes expired tokens transparently. Every write holds an
exclusive lock on <provider>.lock in the same directory (kollabor_config's
file_lock, so POSIX and Windows alike) and replaces the file atomically, so
hub agents on one machine can never spend the same single-use refresh token
and readers never see a partially written file.
"""

import asyncio
import functools
import hashlib
import json
import logging
import os
import secrets
import stat
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from kollabor_config.config_utils import (
    get_config_directory,
    get_config_directory_candidates,
)
from kollabor_config.file_lock import try_lock

from .openai_oauth import OAuthError, OAuthRefusedError, OAuthTokens, OpenAIOAuthClient, token_times

logger = logging.getLogger(__name__)

# Refresh buffer: refresh 5 minutes before actual expiry
DEFAULT_EXPIRY_BUFFER = 300

# Accountless markers are process-local and never written to disk.
_LOGIN_MARK_KEY = secrets.token_bytes(32)


def _get_oauth_dir() -> Path:
    """Get the OAuth token storage directory."""
    base = get_config_directory() / "oauth"
    base.mkdir(parents=True, exist_ok=True)
    # Restrict directory permissions (owner only)
    try:
        os.chmod(base, stat.S_IRWXU)
    except OSError:
        pass
    return base


def login_mark(tokens: dict) -> str:
    """Who a login is, to keep what it fetched apart from another login's: its
    account id, or for one that names none a digest of its refresh token, never
    the token itself. "" for no login (#553)."""
    if tokens.get("account_id"):
        return str(tokens["account_id"])
    secret = str(tokens.get("refresh_token") or tokens.get("access_token") or "")
    if not secret:
        return ""
    marker = hashlib.pbkdf2_hmac("sha256", secret.encode(), _LOGIN_MARK_KEY, 100_000)
    return "token:" + marker.hex()[:16]


@functools.lru_cache(maxsize=8)
def _rejected_mark(access_token: str) -> str:
    """What the list of rejected logins keeps instead of the token. The salt is
    fixed because every program on this computer reads the list."""
    return hashlib.pbkdf2_hmac("sha256", access_token.encode(), b"kollab rejected login", 100_000).hex()


def stored_login_mark(provider: str, profile_name: str | None = None) -> str | None:
    """login_mark of the login stored for a provider, or for one profile's own
    login; "" when there is none, or None when stored data cannot be read.
    Reads only: never refreshes, never raises."""
    try:
        if profile_name is not None:
            from kollabor_config.provisioned_state import ProvisionedStateFile

            data = ProvisionedStateFile().get_profile_oauth_tokens(profile_name)
        else:
            paths = [d / "oauth" / f"{provider}.json" for d in get_config_directory_candidates()]
            path = next((p for p in paths if p.exists()), None)
            if path is None:
                return ""
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
        return login_mark(data if isinstance(data, dict) else {})
    except Exception:
        return None


def _refusal_path(
    provider: str, profile_name: str | None, oauth_dir: Path | None = None
) -> Path:
    scope = "global" if profile_name is None else hashlib.sha256(profile_name.encode()).hexdigest()
    directory = oauth_dir if oauth_dir is not None else get_config_directory() / "oauth"
    return directory / f"{provider}.{scope}.refused"


def _refusal_mark(tokens: dict) -> str:
    return _rejected_mark(json.dumps([tokens.get("access_token"), tokens.get("refresh_token")]))


def stored_login_status(provider: str, profile_name: str | None = None) -> bool | None:
    """Read sign-in status without refreshing or exposing token values."""
    mark = stored_login_mark(provider, profile_name)
    if mark is None:
        return None
    if not mark:
        return False
    try:
        try:
            refused = _refusal_path(provider, profile_name).read_text(encoding="utf-8")
        except FileNotFoundError:
            return True
        if profile_name is None:
            paths = [d / "oauth" / f"{provider}.json" for d in get_config_directory_candidates()]
            path = next((p for p in paths if p.exists()), None)
            data = json.loads(path.read_text(encoding="utf-8")) if path else None
        else:
            from kollabor_config.provisioned_state import ProvisionedStateFile

            data = ProvisionedStateFile().get_profile_oauth_tokens(profile_name)
        if not isinstance(data, dict):
            return False
        return refused != _refusal_mark(data)
    except Exception:
        return None


class RefreshResult(NamedTuple):
    status: str  # "ok", "refused", "no_answer", "gone" (no login) or "newer" (it moved)
    tokens: OAuthTokens | None


class OAuthTokenStorage:
    """Persistent file-based storage for OAuth tokens.

    Stores tokens as JSON files in ~/.kollab/oauth/
    with restricted file permissions (0600).

    Storage layout:
      ~/.kollab/oauth/openai.json
      ~/.kollab/oauth/anthropic.json  (future)
    """

    def __init__(self, expiry_buffer: int = DEFAULT_EXPIRY_BUFFER):
        self._expiry_buffer = expiry_buffer
        self._oauth_dir = _get_oauth_dir()

    def _token_path(self, provider: str) -> Path:
        """Get the file path for a provider's tokens."""
        return self._oauth_dir / f"{provider}.json"

    def _token_path_candidates(self, provider: str) -> list[Path]:
        """Get token paths in read precedence order."""
        return [
            directory / "oauth" / f"{provider}.json"
            for directory in get_config_directory_candidates()
        ]

    def _lock_path(self, provider: str) -> Path:
        """Get the cross-process lock file for a provider's tokens."""
        return self._oauth_dir / f"{provider}.lock"

    @asynccontextmanager
    async def _exclusive_lock(self, provider: str):
        """Hold the provider's cross-process lock without blocking the loop.

        Polls a non-blocking try_lock() so a task cancelled while it waits (an
        interrupted turn) holds nothing. A blocking lock() in a worker thread
        would take the lock after the cancel and never release it.
        """
        self._oauth_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(
            self._lock_path(provider),
            os.O_CREAT | os.O_RDWR,
            stat.S_IRUSR | stat.S_IWUSR,
        )
        try:
            while not try_lock(fd):
                await asyncio.sleep(0.05)
            yield
        finally:
            os.close(fd)  # closing the only descriptor releases the lock

    @staticmethod
    def _atomic_write(path: Path, data: str) -> None:
        """Replace path's contents atomically, keeping the file at mode 0600."""
        fd, tmp_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _read_tokens_file(self, path: Path, provider: str) -> Optional[OAuthTokens]:
        """Read and parse a token file, returning None if missing or corrupt."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return OAuthTokens.from_dict(data)
        except (json.JSONDecodeError, KeyError, TypeError, OSError, ValueError) as e:
            logger.warning(f"Corrupt OAuth token data for {provider}: {e}")
            return None

    async def read_login(self, provider: str) -> OAuthTokens | None:
        """The machine's login as the file has it; never refreshes."""
        path = next((p for p in self._token_path_candidates(provider) if p.exists()), None)
        return self._read_tokens_file(path, provider) if path else None

    def login_mtime(self, provider: str) -> int | None:
        """When the login file last changed; None when there is no login."""
        for path in self._token_path_candidates(provider):
            try:
                return path.stat().st_mtime_ns
            except FileNotFoundError:
                continue
        return None

    def is_off(self, provider: str) -> bool:
        """Whether a person logged out here, so no network record refills it."""
        return (self._oauth_dir / f"{provider}.off").exists()

    async def logout(self, provider: str) -> bool:
        """Remove the login and keep network records out until the next /login."""
        async with self._exclusive_lock(provider):
            existed = False
            for path in self._token_path_candidates(provider):
                if path.exists():
                    path.unlink()
                    existed = True
            self._atomic_write(self._oauth_dir / f"{provider}.off", "")
            (self._oauth_dir / f"{provider}.prev.json").unlink(missing_ok=True)
            return existed

    async def claim_shared_by(self, provider: str, device_key: str) -> str:
        """Mark who shares the file: "claimed", "mine", "other" or "none" (no login)."""
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if current is None:
                return "none"
            if current.shared_by:
                return "mine" if current.shared_by == device_key else "other"
            current.shared_by = device_key
            self._atomic_write(self._token_path(provider), json.dumps(current.to_dict(), indent=2))
            return "claimed"

    async def release_shared_by(self, provider: str, device_key: str) -> bool:
        """Clear this device's mark, so the login refreshes on demand again."""
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if current is None or current.shared_by != device_key:
                return False
            current.shared_by = None
            self._atomic_write(self._token_path(provider), json.dumps(current.to_dict(), indent=2))
            return True

    async def drop_shared_login(self, provider: str, device_key: str) -> bool:
        """Delete the login only when device_key shares it; no logout marker."""
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if current is None or current.shared_by != device_key:
                return False
            for path in self._token_path_candidates(provider):
                path.unlink(missing_ok=True)
            (self._oauth_dir / f"{provider}.prev.json").unlink(missing_ok=True)
            return True

    async def replace_login(
        self, provider: str, tokens: OAuthTokens, *, keep_previous: bool,
        accept: Callable[[OAuthTokens | None], bool],
    ) -> str:
        """Write an arriving record if ``accept(current)`` says so under the lock.

        "ok", "stale" (accept refused), "off" (logged out here) or "ignored"
        (OpenAI rejected this token here before).
        """
        async with self._exclusive_lock(provider):
            if self.is_off(provider):
                return "off"
            if self.is_ignored(provider, tokens.access_token):
                return "ignored"
            current = await self.read_login(provider)
            if not accept(current):
                return "stale"
            prev = self._oauth_dir / f"{provider}.prev.json"
            if current and keep_previous and not prev.exists():
                # An unserved login never displaces the last one that worked.
                self._atomic_write(prev, json.dumps(current.to_dict()))
            if current and not tokens.shared_by:
                tokens.shared_by = current.shared_by
            self._atomic_write(self._token_path(provider), json.dumps(tokens.to_dict(), indent=2))
            return "ok"

    async def refresh_now(
        self, provider: str, *, made_by: str, expect: Callable[[OAuthTokens], bool],
    ) -> RefreshResult:
        """Spend the file's refresh token once, unless ``expect(current)`` says it moved."""
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if current is None:
                return RefreshResult("gone", None)
            if not expect(current):
                return RefreshResult("newer", current)
            try:
                fresh = await OpenAIOAuthClient().refresh_access_token(
                    current.refresh_token, previous_account_id=current.account_id
                )
            except OAuthRefusedError:
                self._atomic_write(
                    _refusal_path(provider, None, self._oauth_dir),
                    _refusal_mark(current.to_dict()),
                )
                return RefreshResult("refused", None)
            except Exception:
                return RefreshResult("no_answer", None)
            fresh.shared_by = fresh.shared_by or current.shared_by
            fresh.made_by = made_by
            fresh.network_from = current.network_from
            self._atomic_write(self._token_path(provider), json.dumps(fresh.to_dict(), indent=2))
            _refusal_path(provider, None, self._oauth_dir).unlink(missing_ok=True)
            return RefreshResult("ok", fresh)

    def _ignored(self, provider: str) -> list[str]:
        try:
            ignored = json.loads((self._oauth_dir / f"{provider}.ignored").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return ignored if isinstance(ignored, list) else []

    def is_ignored(self, provider: str, access_token: str) -> bool:
        """Whether OpenAI rejected this access token here."""
        ignored = self._ignored(provider)
        return bool(ignored) and _rejected_mark(access_token) in ignored

    async def login_served(self, provider: str, access_token: str) -> None:
        """OpenAI answered a request with this token: stop keeping the one before it."""
        prev = self._oauth_dir / f"{provider}.prev.json"
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if current is None or current.access_token != access_token:
                return
            prev.unlink(missing_ok=True)
            if current.network_from and not current.served:
                current.served = True
                self._atomic_write(self._token_path(provider), json.dumps(current.to_dict(), indent=2))

    async def login_rejected(self, provider: str, access_token: str) -> OAuthTokens | None:
        """OpenAI rejected a shared login: never take it again, and go back to the
        login it replaced when there is one."""
        prev = self._oauth_dir / f"{provider}.prev.json"
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if not current or current.access_token != access_token or not current.shared_by:
                return None
            mark = _rejected_mark(access_token)
            ignored = [item for item in self._ignored(provider) if item != mark] + [mark]
            self._atomic_write(self._oauth_dir / f"{provider}.ignored", json.dumps(ignored[-64:]))
            previous = self._read_tokens_file(prev, provider) if prev.exists() else None
            if previous is None:
                return None
            previous.shared_by = current.shared_by
            self._atomic_write(self._token_path(provider), json.dumps(previous.to_dict(), indent=2))
            prev.unlink(missing_ok=True)
            return previous

    async def store_tokens(
        self,
        provider: str,
        tokens: OAuthTokens,
        *,
        profile_name: str | None = None,
    ) -> None:
        """Store OAuth tokens for a provider.

        Args:
            provider: Provider name (e.g. "openai").
            tokens: Token set to store.
        """
        if profile_name is not None:
            if provider != "openai":
                raise OAuthError("profile-scoped OAuth is only supported for OpenAI")
            from kollabor_config.provisioned_state import ProvisionedStateFile

            async with self._exclusive_lock(provider):
                if not ProvisionedStateFile().update_profile_oauth_tokens(
                    profile_name, tokens.to_dict()
                ):
                    raise OAuthError("provisioned OAuth profile is unavailable")
                _refusal_path(provider, profile_name, self._oauth_dir).unlink(
                    missing_ok=True
                )
            logger.info("Stored OAuth tokens for profile-scoped OpenAI profile")
            return

        path = self._token_path(provider)
        async with self._exclusive_lock(provider):
            current = await self.read_login(provider)
            if current and not tokens.shared_by:
                tokens.shared_by = current.shared_by
            tokens.made_by = None
            tokens.network_from = None
            tokens.served = False
            self._atomic_write(path, json.dumps(tokens.to_dict(), indent=2))
            _refusal_path(provider, None, self._oauth_dir).unlink(missing_ok=True)
            for stale in ("off", "prev.json"):
                (self._oauth_dir / f"{provider}.{stale}").unlink(missing_ok=True)
        logger.info(f"Stored OAuth tokens for {provider}")

    async def load_tokens(
        self,
        provider: str,
        auto_refresh: bool = True,
        *,
        profile_name: str | None = None,
    ) -> Optional[OAuthTokens]:
        """Load OAuth tokens for a provider, refreshing if needed.

        Args:
            provider: Provider name (e.g. "openai").
            auto_refresh: If True, auto-refresh expired tokens.

        Returns:
            OAuthTokens if found and valid, None otherwise.
        """
        if profile_name is not None:
            if provider != "openai":
                return None
            try:
                from kollabor_config.provisioned_state import ProvisionedStateFile

                data = ProvisionedStateFile().get_profile_oauth_tokens(profile_name)
                tokens = OAuthTokens.from_dict(data) if data is not None else None
            except (OSError, ValueError, KeyError, TypeError) as e:
                logger.warning("Invalid profile-scoped OAuth tokens: %s", e)
                return None
            if tokens is None:
                return None
            if auto_refresh and self._needs_refresh(tokens):
                if not tokens.refresh_token:
                    return None
                refreshed = await self._try_refresh(
                    provider, tokens, profile_name=profile_name
                )
                if refreshed is None:
                    logger.warning("OAuth token refresh failed for profile-scoped OpenAI profile")
                return refreshed
            return tokens

        path = next(
            (candidate for candidate in self._token_path_candidates(provider) if candidate.exists()),
            self._token_path(provider),
        )
        if not path.exists():
            return None

        tokens = self._read_tokens_file(path, provider)
        if tokens is None:
            return None

        if auto_refresh and tokens.shared_by:
            times = token_times(tokens.access_token)
            return tokens if times and times[1] > time.time() else None

        # Check if token needs refresh
        if auto_refresh and self._needs_refresh(tokens):
            if not tokens.refresh_token:
                logger.warning(f"OAuth token for {provider} expired, no refresh_token")
                return None

            refreshed = await self._try_refresh(provider, tokens)
            if refreshed:
                return refreshed

            # Refresh failed, return None (needs re-login)
            logger.warning(f"OAuth token refresh failed for {provider}")
            return None

        return tokens

    async def clear_tokens(
        self, provider: str, *, profile_name: str | None = None
    ) -> bool:
        """Clear stored OAuth tokens for a provider.

        Args:
            provider: Provider name (e.g. "openai").

        Returns:
            True if tokens existed and were cleared.
        """
        if profile_name is not None:
            if provider != "openai":
                return False
            from kollabor_config.provisioned_state import ProvisionedStateFile

            return ProvisionedStateFile().update_profile_oauth_tokens(
                profile_name, None, disabled=True
            )

        cleared = False
        async with self._exclusive_lock(provider):
            for path in self._token_path_candidates(provider):
                if path.exists():
                    path.unlink()
                    cleared = True
        if cleared:
            logger.info(f"Cleared OAuth tokens for {provider}")
        return cleared

    async def has_tokens(self, provider: str, *, profile_name: str | None = None) -> bool:
        """Check if tokens exist for a provider (without loading/refreshing).

        Args:
            provider: Provider name.

        Returns:
            True if tokens are stored.
        """
        if profile_name is not None:
            if provider != "openai":
                return False
            try:
                from kollabor_config.provisioned_state import ProvisionedStateFile

                return (
                    ProvisionedStateFile().get_profile_oauth_tokens(profile_name)
                    is not None
                )
            except (OSError, ValueError):
                return False
        return self._token_path(provider).exists()

    def _needs_refresh(self, tokens: OAuthTokens) -> bool:
        """Check if tokens are expired or near expiry."""
        return time.time() >= (tokens.expires_at - self._expiry_buffer)

    async def _try_refresh(
        self,
        provider: str,
        tokens: OAuthTokens,
        *,
        profile_name: str | None = None,
    ) -> Optional[OAuthTokens]:
        """Attempt to refresh expired tokens.

        For the global path this holds the provider's cross-process lock from
        the re-read of the token file through the refresh endpoint call and
        the write, so two processes on one machine can never spend the same
        single-use refresh token. If another process already wrote tokens
        that differ from ``tokens`` and are not near expiry, those are
        returned without calling the refresh endpoint.

        Profile-scoped tokens go through ProvisionedStateFile, which has its
        own lock, so they refresh as before.

        Args:
            provider: Provider name for storage.
            tokens: Current tokens with refresh_token.

        Returns:
            New tokens if refresh succeeded, None otherwise.
        """
        try:
            if profile_name is not None:
                client = OpenAIOAuthClient()
                try:
                    new_tokens = await client.refresh_access_token(
                        tokens.refresh_token,
                        previous_account_id=tokens.account_id,
                    )
                except OAuthRefusedError:
                    from kollabor_config.provisioned_state import ProvisionedStateFile

                    async with self._exclusive_lock(provider):
                        current = ProvisionedStateFile().get_profile_oauth_tokens(profile_name)
                        if current and _refusal_mark(current) == _refusal_mark(tokens.to_dict()):
                            self._atomic_write(
                                _refusal_path(provider, profile_name, self._oauth_dir),
                                _refusal_mark(current),
                            )
                    raise
                await self.store_tokens(
                    provider, new_tokens, profile_name=profile_name
                )
                logger.info(f"Auto-refreshed OAuth token for {provider}")
                return new_tokens

            async with self._exclusive_lock(provider):
                path = next(
                    (
                        candidate
                        for candidate in self._token_path_candidates(provider)
                        if candidate.exists()
                    ),
                    self._token_path(provider),
                )
                if not path.exists():
                    # Logged out while this process waited: don't write it back.
                    return None
                current = self._read_tokens_file(path, provider) or tokens
                if current.shared_by:
                    times = token_times(current.access_token)
                    return current if times and times[1] > time.time() else None
                if current.to_dict() != tokens.to_dict() and not self._needs_refresh(
                    current
                ):
                    logger.info(
                        f"Using newer OAuth tokens for {provider} "
                        "written by another process"
                    )
                    return current
                # Refresh with the file's token: another process may have
                # rotated the one this process read.
                client = OpenAIOAuthClient()
                try:
                    new_tokens = await client.refresh_access_token(
                        current.refresh_token,
                        previous_account_id=current.account_id,
                    )
                except OAuthRefusedError:
                    self._atomic_write(
                        _refusal_path(provider, None, self._oauth_dir),
                        _refusal_mark(current.to_dict()),
                    )
                    raise
                new_tokens.shared_by = new_tokens.shared_by or current.shared_by
                new_tokens.network_from = current.network_from
                self._atomic_write(path, json.dumps(new_tokens.to_dict(), indent=2))
                _refusal_path(provider, None, self._oauth_dir).unlink(missing_ok=True)
                logger.info(f"Auto-refreshed OAuth token for {provider}")
                return new_tokens
        except OAuthError as exc:
            # Provider response bodies and exception strings may echo tokens.
            logger.error(
                "Token refresh failed for %s (profile %s, %s)",
                provider,
                profile_name or "global",
                type(exc).__name__,
            )
            return None
        except Exception as exc:
            logger.error(
                "Unexpected token refresh failure for %s (profile %s, %s)",
                provider,
                profile_name or "global",
                type(exc).__name__,
            )
            return None
