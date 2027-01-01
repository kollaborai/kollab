"""Hearing and speaking on a server (#3685): one of the person's own, or a company's service.

There are three ways to ask one: the two addresses of OpenAI that most speech servers have too, a small WebSocket
protocol of ours, and LiveKit Inference. docs/guides/voice-server.md has the first two for whoever runs such a server.

Only aiohttp and the standard library: the engine tries a server with this code too, and it has no numpy. Sound is
16-bit, mono, and arrives in whole samples.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import json
import re
import struct
import time
from array import array
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from urllib.parse import quote, urlsplit, urlunsplit

import aiohttp

from .livekit_token import sign

HEAR_RATE = 16_000
SPEAK_RATE = 24_000  # of sound that does not say its own, as at OpenAI
CONNECT_S = 10.0
CLOSE_S = 1.0  # a sentence that nobody listens to any more waits this long for the server's goodbye
PATIENCE_S = 30.0  # for the words of a line, for the next sound of a sentence, and for each half of a test
TEST_S = 50.0  # for both halves: a phone gives up on an answer after 60
MOST_S = 120.0  # of sound for one sentence
MOST_ANSWER = 1024 * 1024  # what is not sound is small
PIECE = 32_000  # one second for the server
WORDS_LEFT = 200  # of what a server says is wrong

LIVEKIT_CLOUD = "wss://agent-gateway.livekit.cloud/v1"  # hears and speaks for every address of LiveKit Cloud
# LiveKit does not say which words are the last ones of a line. How long to wait for more: once it has said that it is
# through with the sound, and until then. Each with words, and without any.
THROUGH_S, NOT_THROUGH_S = (0.5, 1.5), (3.0, 10.0)

Sound = AsyncIterator[tuple[int, bytes]]  # as it comes, each time with its rate

SENTENCE = "The quick brown fox jumps over the lazy dog."
SAME = 0.4  # ponytail: letters in common. A voice that cannot read English at all needs a sentence of its own language


@dataclass(frozen=True)
class SpeechServer:
    way: str  # "api", "websocket" or "livekit"
    address: str
    speak_address: str = ""  # only "websocket" has one for each
    hearing_model: str = ""
    speaking_model: str = ""
    voice: str = ""
    key: str = field(default="", repr=False)
    secret: str = field(default="", repr=False)  # only "livekit"


class ServerError(RuntimeError):
    """What is wrong, in words for the person. `lost`: only the connection was, so it is worth another try."""

    def __init__(self, message: str, *, lost: bool = False, retryable: bool = False):
        super().__init__(message)
        self.lost, self.retryable = lost, lost or retryable


# --- addresses ---


def host_of(address: str) -> str:
    return urlsplit(address).hostname or ""


def _at_home(host: str) -> bool:
    """On this computer or in a network of the person's own, where sound may go without encryption."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith((".localhost", ".local", ".lan", ".internal", ".home.arpa", ".test"))
    shared = address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10")  # Tailscale's
    return shared or (address.is_private and not address.is_link_local)


def _mine(host: str) -> str:
    """The settings go to all of the person's computers, and on each of them such an address is another one."""
    try:
        mine = ipaddress.ip_address(host).is_loopback
    except ValueError:
        mine = host == "localhost" or host.endswith(".localhost")
    return " That is this computer itself." if mine else ""


def _tidy(address: str, schemes: tuple[str, str]) -> str:
    if "://" not in address:
        name = host_of(f"//{address}")
        address = f"{schemes[_at_home(name)]}://{address}"
    try:
        parts = urlsplit(address)
        host, _port = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.scheme not in ("https", "http", "wss", "ws"):
        raise ServerError(f"An address begins with {schemes[0]}:// and the name of the server.")
    if parts.username is not None or parts.password is not None:
        raise ServerError("Take the name and the password out of the address.")
    plain = parts.scheme in ("http", "ws")
    if plain and not _at_home(host):
        raise ServerError(
            f"{host} is outside of your network, so its address begins with {schemes[0]}://. "
            f"Anybody on the way could listen otherwise."
        )
    return urlunsplit((schemes[plain], parts.netloc, parts.path.rstrip("/"), parts.query, ""))


def tidy(server: SpeechServer) -> SpeechServer:
    """The same server with whole addresses, or what is wrong with them."""
    schemes = ("https", "http") if server.way == "api" else ("wss", "ws")
    speak = server.speak_address if server.way == "websocket" else ""
    if not server.address or (server.way == "websocket" and not speak):
        raise ServerError("Type the address of the server.")
    return replace(server, address=_tidy(server.address, schemes), speak_address=speak and _tidy(speak, schemes))


def _below(address: str, path: str, query: str = "") -> str:
    parts = urlsplit(address)
    return urlunsplit(parts._replace(path=parts.path + path, query=query or parts.query))


# --- what goes wrong ---


def _reason(server: SpeechServer, said: object) -> str:
    """The server's own words about a problem, from the shapes that are common. Empty: it has none."""
    for name in ("error", "message", "detail", "msg"):
        if isinstance(said, list) and said:
            said = said[0]
        if isinstance(said, dict):
            said = said.get(name, said)
    if not isinstance(said, str):
        return ""
    for key in filter(None, (server.key, server.secret)):
        said = said.replace(key, "…")
    return " ".join("".join(it if it.isprintable() else " " for it in said).split())[:WORDS_LEFT]


def _json(text: str | bytes) -> object:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _refused(server: SpeechServer, address: str, status: int, said: object = None) -> ServerError:
    host, reason = host_of(address), _reason(server, said)
    if status == 401 or (status == 403 and not reason):
        return ServerError(f"{host} does not accept this API key.")
    if status in (404, 405) and reason.lower() in ("", "not found", "method not allowed"):
        return ServerError(f"{host} has nothing at {urlsplit(address).path or '/'}. Check the address.")
    if reason:
        return ServerError(f"{host} says: {reason}", retryable=status >= 500 or status == 429)
    return ServerError(f"{host} answers with error {status}.", retryable=status >= 500 or status == 429)


@contextlib.contextmanager
def _plainly(server: SpeechServer, address: str):
    """Say what went wrong on the way. aiohttp's own errors hold the headers, so none goes along."""
    host = host_of(address)
    try:
        yield
    except aiohttp.WSServerHandshakeError as exc:
        raise _refused(server, address, exc.status) from None
    except aiohttp.ClientConnectorCertificateError:
        raise ServerError(f"This computer does not trust the certificate of {host}.") from None
    except aiohttp.ClientSSLError:
        plain = "http" if address.startswith("http") else "ws"
        hint = f"In your own network its address may begin with {plain}://."
        raise ServerError(f"{host} does not take an encrypted connection. {hint}") from None
    except aiohttp.ServerTimeoutError:
        raise ServerError(f"{host} does not answer.{_mine(host)}", retryable=True) from None
    except TimeoutError:
        raise ServerError(f"{host} takes too long to answer.", retryable=True) from None
    except (aiohttp.ClientError, OSError):
        raise ServerError(f"{host} does not answer.{_mine(host)}", lost=True) from None
    except ValueError:
        raise ServerError(f"{host} sends something that Kollab does not understand.") from None


async def _moved(_session, _context, params: aiohttp.TraceRequestRedirectParams) -> None:
    """Neither the key nor the sound goes to an address that the person did not type."""
    params.response.close()
    raise ServerError(f"{params.url.host} sends Kollab to another address. Type the one that it has now.")


def session() -> aiohttp.ClientSession:
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(_moved)
    timeout = aiohttp.ClientTimeout(total=None, connect=CONNECT_S, sock_connect=CONNECT_S)
    return aiohttp.ClientSession(timeout=timeout, trace_configs=[trace])


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"} if key else {}


# --- the two addresses of OpenAI ---


def _wav(sound: bytes, rate: int) -> bytes:
    shape = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, rate, 2 * rate, 2, 16)
    start, end = struct.pack("<4sI4s", b"RIFF", 36 + len(sound), b"WAVE"), struct.pack("<4sI", b"data", len(sound))
    return start + shape + end + sound


async def _all_of(answer: aiohttp.ClientResponse) -> object:
    data = bytearray()
    async for part in answer.content.iter_any():
        data += part
        if len(data) > MOST_ANSWER:
            return None
    return _json(bytes(data))


async def _api_hear(http: aiohttp.ClientSession, server: SpeechServer, sound: bytes) -> tuple[str, str | None]:
    address = _below(server.address, "/audio/transcriptions")
    form = aiohttp.FormData()
    form.add_field("file", _wav(sound, HEAR_RATE), filename="line.wav", content_type="audio/wav")
    if server.hearing_model:
        form.add_field("model", server.hearing_model)
    with _plainly(server, address):
        async with http.post(address, data=form, headers=_bearer(server.key)) as answer:
            said = await _all_of(answer)
            if answer.status != 200:
                raise _refused(server, address, answer.status, said)
    return _words(address, said)


def _words(address: str, said: object, name: str = "text") -> tuple[str, str | None]:
    text = said.get(name) if isinstance(said, dict) else None
    if not isinstance(text, str):
        raise ServerError(f"{host_of(address)} does not answer with the words that it heard.")
    language = said.get("language")
    return text.strip(), language if isinstance(language, str) else None


_ONLY_WAV: set[str] = set()  # addresses that refused the other kind of sound


async def _api_speak(http: aiohttp.ClientSession, server: SpeechServer, text: str) -> Sound:
    address, first = _below(server.address, "/audio/speech"), None
    asked = {"model": server.speaking_model, "voice": server.voice, "input": text}
    body = {key: value for key, value in asked.items() if value}
    with _plainly(server, address):
        for kind in ("wav",) if address in _ONLY_WAV else ("pcm", "wav"):
            sound = body | {"response_format": kind}
            async with http.post(address, json=sound, headers=_bearer(server.key)) as answer:
                if answer.status == 200:
                    if first:
                        _ONLY_WAV.add(address)
                    async for heard in _played(address, answer):
                        yield heard
                    return
                first = first or _refused(server, address, answer.status, await _all_of(answer))
                if answer.status not in (400, 415, 422):  # any other has nothing to do with the kind of sound
                    break
        raise first


def _unplayable(address: str) -> ServerError:
    return ServerError(f"{host_of(address)} sends sound that Kollab cannot play. It needs WAV or PCM, 16-bit mono.")


async def _played(address: str, answer: aiohttp.ClientResponse) -> Sound:
    """The sound of an answer: a WAV file, or nothing but samples."""
    chunks, head = answer.content.iter_any(), b""
    while len(head) < 12 and (chunk := await anext(chunks, b"")):
        head += chunk
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        while (found := _wav_head(head)) is None and len(head) < MOST_ANSWER and (chunk := await anext(chunks, b"")):
            head += chunk
        if not found:
            raise _unplayable(address)
        start, rate, left = found
        head = head[start:]
    elif answer.content_type in ("audio/pcm", "audio/l16", "audio/raw", "application/octet-stream"):
        said = re.search(r"rate=(\d{4,5})\b", answer.headers.get("Content-Type", ""))
        rate, left = int(said[1]) if said else SPEAK_RATE, None
    else:
        raise _unplayable(address)
    while head or (head := await anext(chunks, b"")):
        if left is not None:
            head, left = head[:left], left - len(head)
        yield rate, head
        head = b""
        if left is not None and left <= 0:
            return


def _wav_head(data: bytes) -> tuple[int, int, int | None] | tuple[()] | None:
    """Where the sound begins, its rate and its length. The length is None in a stream. Empty: not 16-bit mono."""
    at, rate = 12, 0
    while len(data) >= at + 8:
        name, size = data[at : at + 4], int.from_bytes(data[at + 4 : at + 8], "little")
        at += 8
        if name == b"data":
            return (at, rate, size if 0 < size < 2**31 - 1 else None) if rate else ()
        if name == b"fmt ":
            if len(data) < at + 16:
                return None
            kind, channels, rate, _bytes, _block, bits = struct.unpack_from("<HHIIHH", data, at)
            if kind not in (1, 0xFFFE) or channels != 1 or bits != 16:
                return ()
        at += size + size % 2
    return None


# --- WebSocket ---


@contextlib.asynccontextmanager
async def _opened(http: aiohttp.ClientSession, server: SpeechServer, address: str, key: str):
    """Ways to say and to hear something there: a message is a dict, and sound is bytes."""

    async def tell(what: dict | bytes) -> None:
        with contextlib.suppress(ConnectionError):  # it closed, and may have said why
            await (ws.send_bytes(what) if isinstance(what, bytes) else ws.send_json(what))

    async def comes() -> AsyncIterator[dict | bytes]:
        async for message in ws:
            if message.type is aiohttp.WSMsgType.BINARY:
                yield message.data
            elif message.type is aiohttp.WSMsgType.TEXT and isinstance(said := _json(message.data), dict):
                if said.get("type") == "error":
                    raise ServerError(f"{host_of(address)} says: {_reason(server, said) or 'error'}", retryable=True)
                yield said
        raise ServerError(f"{host_of(address)} ended the connection.", lost=True)

    with _plainly(server, address):
        bye = aiohttp.ClientWSTimeout(ws_close=CLOSE_S)
        async with http.ws_connect(address, headers=_bearer(key), max_msg_size=16 * MOST_ANSWER, timeout=bye) as ws:
            async with contextlib.aclosing(comes()) as coming:
                yield tell, coming


async def _socket_hear(http: aiohttp.ClientSession, server: SpeechServer, sound: bytes) -> tuple[str, str | None]:
    async with _opened(http, server, server.address, server.key) as (tell, coming):
        await tell({"type": "start", "sample_rate": HEAR_RATE, "encoding": "pcm_s16le"})
        for at in range(0, len(sound), PIECE):
            await tell(sound[at : at + PIECE])
        await tell({"type": "end"})
        while True:
            said = await anext(coming)
            if isinstance(said, dict) and said.get("type") == "text":
                return _words(server.address, said)


async def _socket_speak(http: aiohttp.ClientSession, server: SpeechServer, text: str) -> Sound:
    rate = SPEAK_RATE
    async with _opened(http, server, server.speak_address, server.key) as (tell, coming):
        await tell({"type": "speak", "text": text, "voice": server.voice})
        async for said in coming:
            if isinstance(said, bytes):
                yield rate, said
            elif said.get("type") == "start" and isinstance(said.get("sample_rate"), int):
                rate = said["sample_rate"]
            elif said.get("type") == "end":
                return


# --- LiveKit Inference ---


def _livekit(server: SpeechServer, path: str, model: str) -> tuple[str, str]:
    """Where to ask, and the token for it."""
    cloud = host_of(server.address).endswith(".livekit.cloud")
    address = _below(LIVEKIT_CLOUD if cloud else server.address, path, f"model={quote(model, safe='')}")
    now = int(time.time())
    claims = {"sub": "agent", "inference": {"perform": True}, "nbf": now, "exp": now + 600}
    return address, sign(server.key, server.secret, claims)


async def _livekit_hear(http: aiohttp.ClientSession, server: SpeechServer, sound: bytes) -> tuple[str, str | None]:
    model = server.hearing_model or "auto"
    rate = 24_000 if model.startswith("openai/") else HEAR_RATE  # its gateway takes no other rate for these
    sound = resampled(sound, HEAR_RATE, rate)
    settings = {"sample_rate": str(rate), "encoding": "pcm_s16le", "extra": {}}
    create = {"type": "session.create", "settings": settings} | ({} if model == "auto" else {"model": model})
    words, language, through = [], None, False
    address, token = _livekit(server, "/stt", model)
    async with _opened(http, server, address, token) as (tell, coming):
        await tell(create)
        step = rate // 10 * 2
        for at in range(0, len(sound), step):
            await tell({"type": "input_audio", "audio": base64.b64encode(sound[at : at + step]).decode()})
        await tell({"type": "session.finalize"})
        while True:
            try:
                async with asyncio.timeout((THROUGH_S if through else NOT_THROUGH_S)[not words]):
                    said = await anext(coming)
            except TimeoutError:
                break
            kind = said.get("type") if isinstance(said, dict) else None
            if kind == "final_transcript":
                text, language = _words(address, said, "transcript")
                words.append(text)
            elif kind == "session.finalized":
                through = True
            elif kind == "session.closed":
                break
        await tell({"type": "session.close"})
    return " ".join(filter(None, words)), language


async def _livekit_speak(http: aiohttp.ClientSession, server: SpeechServer, text: str) -> Sound:
    picked = {key: value for key, value in (("model", server.speaking_model), ("voice", server.voice)) if value}
    settings = {"sample_rate": str(SPEAK_RATE), "encoding": "pcm_s16le", "extra": {}}
    create = {"type": "session.create", **settings, **picked}
    line = {"type": "input_transcript", "transcript": f"{text} ", "generation_config": picked, "extra": {}}
    address, token = _livekit(server, "/tts", server.speaking_model)
    async with _opened(http, server, address, token) as (tell, coming):
        for message in (create, line, {"type": "session.flush"}):
            await tell(message)
        async for said in coming:
            kind = said.get("type") if isinstance(said, dict) else None
            if kind == "output_audio" and isinstance(said.get("audio"), str):
                yield SPEAK_RATE, base64.b64decode(said["audio"])
            elif kind == "done":
                return


# --- one line, one sentence, and a test of both ---

_WAYS = {
    "api": (_api_hear, _api_speak),
    "websocket": (_socket_hear, _socket_speak),
    "livekit": (_livekit_hear, _livekit_speak),
}
WAYS = tuple(_WAYS)


async def hear(http: aiohttp.ClientSession, server: SpeechServer, sound: bytes) -> tuple[str, str | None]:
    """The words of one line, and their language if the server says it. `sound` is at HEAR_RATE."""
    with _plainly(server, server.address):
        async with asyncio.timeout(PATIENCE_S):
            return await _WAYS[server.way][0](http, server, sound)


async def speak(http: aiohttp.ClientSession, server: SpeechServer, text: str) -> Sound:
    """The sound of one sentence as it comes, each time with its rate."""
    address, seconds, half = server.speak_address or server.address, 0.0, b""
    async with contextlib.aclosing(_WAYS[server.way][1](http, server, text)) as sounds:
        while seconds < MOST_S:
            with _plainly(server, address):
                async with asyncio.timeout(PATIENCE_S):
                    heard = await anext(sounds, None)
            if heard is None:
                break
            rate, sound = heard
            if not 8_000 <= rate <= 96_000:
                raise _unplayable(address)
            sound = half + sound
            whole = len(sound) - len(sound) % 2
            sound, half = sound[:whole], sound[whole:]
            if sound:
                seconds += len(sound) / (2 * rate)
                yield rate, sound
    if not seconds:
        raise ServerError(f"{host_of(address)} sends no sound.")


def resampled(sound: bytes, source: int, target: int) -> bytes:
    """ponytail: plain steps between two samples, fine for a line. A room has numpy for what people hear."""
    if source == target:
        return sound
    samples = array("h", sound)
    step, last = source / target, len(samples) - 1
    points = (index * step for index in range(int(len(samples) / step)))
    return array("h", (
        round(samples[int(at)] + (samples[min(int(at) + 1, last)] - samples[int(at)]) * (at % 1)) for at in points
    )).tobytes()


async def try_out(server: SpeechServer) -> None:
    """Have a sentence spoken there, send it back there, and compare."""
    sounds = []
    with _plainly(server, server.address):
        async with asyncio.timeout(TEST_S), session() as http:
            with _plainly(server, server.speak_address or server.address):
                async with asyncio.timeout(PATIENCE_S):
                    async for rate, sound in speak(http, server, SENTENCE):
                        sounds.append(sound)
            text, _language = await hear(http, server, resampled(b"".join(sounds), rate, HEAR_RATE))
    said, heard = (re.sub(r"\W", "", it.lower()) for it in (SENTENCE, text))
    if SequenceMatcher(None, said, heard, autojunk=False).ratio() < SAME:
        raise ServerError(f"It speaks, but it heard “{text[:80]}”." if text else "It speaks, but it heard nothing.")
