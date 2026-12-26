"""One-shot, loopback-only browser callback for local MCP authorization."""

import asyncio
import ipaddress
import secrets
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qs, urlsplit


class MCPLoopbackCallback:
    """Accept one state-bound OAuth callback on an ephemeral loopback port."""

    def __init__(
        self,
        callback: Callable[[str | None, str, str | None, str | None], Awaitable[None]],
    ):
        self._callback = callback
        self._server: asyncio.Server | None = None
        self._state: str | None = None
        self._issuer_validator: Callable[[str | None], None] | None = None
        self._used = False
        self.port = 0

    async def start(self) -> str:
        self._server = await asyncio.start_server(
            self._handle, "127.0.0.1", 0, limit=16384
        )
        self.port = self._server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{self.port}/callback"

    def expect_state(self, state: str) -> None:
        if not state or self._state is not None:
            raise ValueError("Invalid OAuth callback state")
        self._state = state

    def expect_issuer(self, validator: Callable[[str | None], None]) -> None:
        if not callable(validator) or self._issuer_validator is not None:
            raise ValueError("Invalid OAuth issuer validator")
        self._issuer_validator = validator

    async def close(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        ok = False
        code = state = None
        issuer = None
        denial = None
        try:
            async with asyncio.timeout(10):
                peer = writer.get_extra_info("peername")
                if not peer or not ipaddress.ip_address(peer[0]).is_loopback:
                    raise ValueError
                line = await reader.readline()
                parts = line.decode("ascii").strip().split(" ")
                if (
                    len(parts) != 3
                    or parts[0] != "GET"
                    or parts[2] not in {"HTTP/1.0", "HTTP/1.1"}
                ):
                    raise ValueError
                target = urlsplit(parts[1])
                if (
                    target.scheme
                    or target.netloc
                    or target.path != "/callback"
                    or target.fragment
                ):
                    raise ValueError
                total = len(line)
                hosts = []
                while True:
                    header = await reader.readline()
                    total += len(header)
                    if not header or total > 16384:
                        raise ValueError
                    if header in (b"\r\n", b"\n"):
                        break
                    name, sep, value = header.partition(b":")
                    if not sep:
                        raise ValueError
                    if name.strip().lower() == b"host":
                        hosts.append(value.strip().decode("ascii"))
                if hosts != [f"127.0.0.1:{self.port}"]:
                    raise ValueError
                values = parse_qs(
                    target.query, keep_blank_values=True, max_num_fields=12
                )
                if (
                    len(values.get("state", [])) != 1
                    or len(values.get("iss", [])) > 1
                    or len(values.get("code", [])) > 1
                    or len(values.get("error", [])) > 1
                    or bool(values.get("code")) == bool(values.get("error"))
                ):
                    raise ValueError
                code = values.get("code", [None])[0]
                denial = values.get("error", [None])[0]
                state = values["state"][0]
                issuer = values.get("iss", [None])[0]
                if (
                    (code is not None and (not code or len(code) > 8192))
                    or (denial is not None and (not denial or len(denial) > 256))
                    or not state
                    or not state.isascii()
                    or len(state) > 8192
                ):
                    raise ValueError
                if (
                    self._used
                    or self._state is None
                    or not secrets.compare_digest(state, self._state)
                ):
                    raise ValueError
                if self._issuer_validator is not None:
                    try:
                        self._issuer_validator(issuer)
                    except Exception:
                        raise ValueError from None
                self._used = True
                ok = True
        except ValueError, UnicodeError, TimeoutError, asyncio.LimitOverrunError:
            pass
        body = (
            b"Authorization was not completed. Return to Kollab."
            if ok and denial
            else (
                b"Authorization received. Return to Kollab."
                if ok
                else b"Invalid or expired authorization response."
            )
        )
        status = b"200 OK" if ok else b"400 Bad Request"
        writer.write(
            b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain; charset=utf-8\r\n"
            b"Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\n\r\n"
            + body
        )
        try:
            await writer.drain()
        except ConnectionError, OSError:
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError, OSError:
                pass
        if ok:
            await self.close()
            try:
                await self._callback(code, state, issuer, denial)
            except Exception:
                # Do not expose callback parameters in asynchronous task logs.
                pass
