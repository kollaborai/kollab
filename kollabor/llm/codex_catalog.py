"""Bounded Codex app-server catalog for contexts matching the ACP adapter."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import signal
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from kollabor.version import __version__

from .acp_bridge import _adapter_package_identity

_MAX_LINE = 256 * 1024
_MAX_MODELS = 64
_MAX_PAGES = 16
_TIMEOUT = 15.0
_STAMP_KEY = secrets.token_bytes(32)
_MAX_CONFIG_BYTES = 64 * 1024
_SAFE_CONFIG_KEYS = frozenset({
    "hide_agent_reasoning", "show_raw_agent_reasoning", "suppress_unstable_features_warning",
})


class UnsupportedCatalog(Exception):
    """The native protocol could not be used safely; ACP remains authoritative."""


class AuthenticationRequired(Exception):
    """The app-server reports that its account is signed out."""


class CatalogRefused(Exception):
    """The app-server declined an operation without proving it is unsupported."""


class _RpcError(Exception):
    def __init__(self, code: object):
        self.code = code


def _codex_home(env: dict[str, str]) -> Path | None:
    home = env.get("HOME", "")
    path = env.get("CODEX_HOME") or (str(Path(home) / ".codex") if home else "")
    return Path(path) if path and os.path.isabs(path) else None


def home_marker(env: dict[str, str]) -> str | None:
    """Hash Codex config and authentication-file metadata without reading credentials."""
    home = _codex_home(env)
    if home is None:
        return None
    digest = hmac.new(_STAMP_KEY, digestmod=hashlib.sha256)
    for path in (home / "config.toml", home / "requirements.toml", home / "managed_config.toml", home / "auth.json"):
        try:
            info = path.stat()
            digest.update(repr((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)).encode())
            if path.name == "config.toml":
                if info.st_size > _MAX_CONFIG_BYTES:
                    digest.update(b"oversized")
                else:
                    with path.open("rb") as source:
                        digest.update(source.read(_MAX_CONFIG_BYTES + 1))
        except OSError as exc:
            digest.update(f"missing:{type(exc).__name__}".encode())
    return digest.hexdigest()


def profile_marker(env: dict[str, str]) -> str | None:
    """Cover the home and explicit adapter settings without retaining their values."""
    home = home_marker(env)
    if home is None:
        return None
    keys = ("HOME", "CODEX_HOME", "CODEX_PATH", "CODEX_CONFIG", "MODEL_PROVIDER", "DEFAULT_AUTH_REQUEST")
    digest = hmac.new(_STAMP_KEY, home.encode(), hashlib.sha256)
    digest.update(json.dumps({key: env.get(key, "") for key in keys}, sort_keys=True).encode())
    cli = env.get("CODEX_PATH", "")
    if cli and os.path.isabs(cli):
        for follow in (False, True):
            try:
                info = Path(cli).stat(follow_symlinks=follow)
                digest.update(repr((info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)).encode())
            except OSError as exc:
                digest.update(f"missing:{type(exc).__name__}".encode())
    return digest.hexdigest()


def context_marker(command: tuple[str, ...], env: dict[str, str]) -> str | None:
    """Hash configuration and executable identities; never read authentication content."""
    if not command or _adapter_package_identity(command[0]) != ("@agentclientprotocol/codex-acp", "2.5.0"):
        return None
    home = home_marker(env)
    if home is None:
        return None
    digest = hmac.new(_STAMP_KEY, home.encode(), hashlib.sha256)
    for path in (Path(command[0]), Path(env.get("CODEX_PATH") or "/nonexistent")):
        for follow in (False, True):
            try:
                info = path.stat(follow_symlinks=follow)
                identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                digest.update(repr(identity).encode())
            except OSError as exc:
                digest.update(f"missing:{type(exc).__name__}".encode())
    return digest.hexdigest()


def eligible(command: tuple[str, ...], env: dict[str, str]) -> str | None:
    """Recognize only the tested adapter and an explicit equivalent CLI context."""
    if os.name == "nt":  # The POSIX process-group cleanup below is not a Windows job object.
        return None
    if len(command) != 1 or _adapter_package_identity(command[0]) != (
        "@agentclientprotocol/codex-acp", "2.5.0"
    ):
        return None
    if any(env.get(key) for key in ("CODEX_CONFIG", "MODEL_PROVIDER", "DEFAULT_AUTH_REQUEST")):
        return None
    cli = env.get("CODEX_PATH", "")
    if not os.path.isabs(cli) or not os.path.isfile(cli) or not os.access(cli, os.X_OK):
        return None
    home = _codex_home(env)
    if home is None:
        return None
    for name in ("requirements.toml", "managed_config.toml"):
        try:
            (home / name).stat()
        except FileNotFoundError:
            pass
        except OSError:
            return None
        else:
            return None
    config = home / "config.toml"
    try:
        with config.open("rb") as source:
            data = source.read(_MAX_CONFIG_BYTES + 1)
    except FileNotFoundError:
        data = b""
    except OSError:
        return None
    try:
        if len(data) > _MAX_CONFIG_BYTES:
            return None
        parsed = tomllib.loads(data.decode("utf-8"))
        if not set(parsed).issubset(_SAFE_CONFIG_KEYS) or any(
            not isinstance(value, bool) for value in parsed.values()
        ):
            return None
    except (UnicodeError, tomllib.TOMLDecodeError):
        return None
    return cli


def eligible_context(command: tuple[str, ...], env: dict[str, str]) -> tuple[str | None, str | None]:
    """Check identity on both sides of eligibility to reject a changing config."""
    before = context_marker(command, env)
    cli = eligible(command, env)
    after = context_marker(command, env)
    return (cli, before) if cli and before is not None and before == after else (None, None)


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(process.wait(), timeout=2)
    except TimeoutError:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()


async def read(cli: str, env: dict[str, str]) -> tuple[list[str], dict[str, list[str]], list[str]]:
    """Read visible models with one owned process and no session or turn."""
    with tempfile.TemporaryDirectory(prefix="kollab-codex-catalog-") as scratch:
        async with asyncio.timeout(_TIMEOUT):
            spawn = asyncio.create_task(asyncio.create_subprocess_exec(
                cli, "app-server", cwd=scratch, env=env, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True, limit=_MAX_LINE,
            ))
            try:
                process = await asyncio.shield(spawn)
            except asyncio.CancelledError:
                try:
                    process = await asyncio.shield(spawn)
                except (OSError, ValueError):
                    pass
                else:
                    await asyncio.shield(_stop(process))
                raise
            try:
                assert process.stdin is not None and process.stdout is not None

                async def send(message: dict[str, Any]) -> None:
                    process.stdin.write((json.dumps(message, separators=(",", ":")) + "\n").encode())
                    await process.stdin.drain()

                async def request(request_id: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
                    await send({"id": request_id, "method": method, "params": params})
                    for _ in range(128):
                        line = await process.stdout.readline()
                        if not line or len(line) > _MAX_LINE:
                            raise UnsupportedCatalog()
                        try:
                            message = json.loads(line)
                        except (ValueError, UnicodeDecodeError) as exc:
                            raise UnsupportedCatalog() from exc
                        if not isinstance(message, dict):
                            raise UnsupportedCatalog()
                        if message.get("id") != request_id:
                            continue
                        if "error" in message:
                            error = message["error"]
                            raise _RpcError(error.get("code") if isinstance(error, dict) else None)
                        if not isinstance(message.get("result"), dict):
                            raise UnsupportedCatalog()
                        return message["result"]
                    raise UnsupportedCatalog()

                try:
                    await request(1, "initialize", {
                        "clientInfo": {"name": "kollab", "version": __version__, "title": "Codex ACP"},
                        "capabilities": {"experimentalApi": True, "requestAttestation": False},
                    })
                    await send({"method": "initialized", "params": {}})
                    requirements = await request(2, "configRequirements/read", {})
                    if "requirements" not in requirements or requirements["requirements"] is not None:
                        raise UnsupportedCatalog()
                    effective = await request(3, "config/read", {"includeLayers": True})
                    config, layers = effective.get("config"), effective.get("layers")
                    if not isinstance(config, dict) or not isinstance(layers, list):
                        raise UnsupportedCatalog()
                    for layer in layers:
                        if not isinstance(layer, dict) or not isinstance(layer.get("name"), dict):
                            raise UnsupportedCatalog()
                        source = layer["name"].get("type")
                        if source not in {"user", "packagedDefaults", "sessionFlags"}:
                            raise UnsupportedCatalog()
                        if source == "user":
                            name = layer["name"]
                            file = name.get("file")
                            home = _codex_home(env)
                            if (name.get("profile") or home is None or not isinstance(file, str)
                                    or not os.path.isabs(file)
                                    or os.path.normpath(file) != os.path.normpath(str(home / "config.toml"))):
                                raise UnsupportedCatalog()
                    if config.get("model_provider") not in (None, "", "openai") or config.get("model_providers"):
                        raise UnsupportedCatalog()
                    configured_model = config.get("model")
                    if configured_model is not None and not isinstance(configured_model, str):
                        raise UnsupportedCatalog()
                    account = await request(4, "account/read", {"refreshToken": False})
                except _RpcError as exc:
                    if exc.code in (-32601, -32602):
                        raise UnsupportedCatalog() from exc
                    raise CatalogRefused() from exc
                if account.get("account") is None:
                    if account.get("requiresOpenaiAuth") is True:
                        raise AuthenticationRequired()
                    raise UnsupportedCatalog()
                if (not isinstance(account["account"], dict)
                        or account["account"].get("type") not in ("chatgpt", "apiKey")):
                    raise UnsupportedCatalog()
                models: list[str] = []
                levels: dict[str, list[str]] = {}
                unknown: list[str] = []
                cursors: set[str] = set()
                cursor: str | None = None
                for page in range(_MAX_PAGES):
                    try:
                        result = await request(5 + page, "model/list", {"cursor": cursor, "limit": None})
                    except _RpcError as exc:
                        if exc.code in (-32601, -32602):
                            raise UnsupportedCatalog() from exc
                        raise CatalogRefused() from exc
                    rows = result.get("data")
                    if not isinstance(rows, list):
                        raise UnsupportedCatalog()
                    for row in rows:
                        if not isinstance(row, dict):
                            raise UnsupportedCatalog()
                        if row.get("hidden") is True:
                            continue
                        name = row.get("id")
                        if not isinstance(name, str) or not name or len(name) > 256:
                            raise UnsupportedCatalog()
                        options = row.get("supportedReasoningEfforts")
                        values: list[str] | None = None
                        if options is not None:
                            if not isinstance(options, list):
                                raise UnsupportedCatalog()
                            values = [item.get("reasoningEffort") for item in options if isinstance(item, dict)]
                            if (len(values) != len(options) or any(
                                not isinstance(value, str) or not value or len(value) > 256 for value in values
                            ) or len(values) != len(set(values))):
                                raise UnsupportedCatalog()
                        if name in models:
                            if ((values is None and name in unknown)
                                    or (values is not None and levels.get(name) == values)):
                                continue
                            raise UnsupportedCatalog()  # conflicting pages cannot establish one catalog
                        if len(models) >= _MAX_MODELS:
                            raise UnsupportedCatalog()
                        if values is None:
                            unknown.append(name)
                        else:
                            levels[name] = values
                        models.append(name)
                    cursor = result.get("nextCursor")
                    if cursor is None:
                        break
                    if not isinstance(cursor, str) or not cursor or cursor in cursors or len(cursor) > 1024:
                        raise UnsupportedCatalog()
                    cursors.add(cursor)
                else:
                    raise UnsupportedCatalog()
                if configured_model and configured_model not in models:
                    raise UnsupportedCatalog()
                try:
                    refreshed = await request(5 + _MAX_PAGES, "account/read", {"refreshToken": False})
                    refreshed_requirements = await request(6 + _MAX_PAGES, "configRequirements/read", {})
                    refreshed_effective = await request(7 + _MAX_PAGES, "config/read", {"includeLayers": True})
                except _RpcError as exc:
                    raise CatalogRefused() from exc
                if (refreshed.get("account") != account.get("account")
                        or refreshed_requirements != requirements or refreshed_effective != effective):
                    raise CatalogRefused()
                return models, levels, unknown
            finally:
                close_task = asyncio.create_task(_stop(process))
                try:
                    await asyncio.shield(close_task)
                except asyncio.CancelledError:
                    await asyncio.shield(close_task)
                    raise
