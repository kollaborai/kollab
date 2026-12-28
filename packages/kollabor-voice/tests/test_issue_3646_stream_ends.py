"""The service preserves its final frame while the room is still writing."""

import asyncio
import contextlib
import socket
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from kollabor_voice import kva
from kollabor_voice.audio_ipc import AudioIPC


class EofProtocol(asyncio.StreamReaderProtocol):
    def __init__(self, reader, eof):
        super().__init__(reader)
        self.eof = eof

    def eof_received(self):
        self.eof.set()
        return super().eof_received()


class Segmenter:
    active = False

    def feed(self, audio, started):
        return []

    def flush(self):
        return None


async def exercise_ending(ending):
    service = SimpleNamespace(
        owner={"epoch": 1},
        stt=SimpleNamespace(status=lambda: {"engine": "parakeet", "state": "ready"}),
        segmenter_factory=Segmenter,
    )
    ipc = AudioIPC(service)
    if ending == "internal_error":

        def fail():
            raise RuntimeError("test failure")

        service.segmenter_factory = fail
    request = {"owner_id": "owner", "voice_session_id": "room", "generation": 1, "direction": "stt_input"}
    capability = ipc.mint(request, 1)["capability"]
    server_sock, client_sock = socket.socketpair()
    reader, writer = await asyncio.open_connection(sock=server_sock)
    task = asyncio.create_task(ipc.handle(reader, writer))
    client_reader = asyncio.StreamReader()
    eof = asyncio.Event()
    protocol = EofProtocol(client_reader, eof)
    transport, _ = await asyncio.get_running_loop().create_connection(lambda: protocol, sock=client_sock)
    client_writer = asyncio.StreamWriter(transport, protocol, client_reader, asyncio.get_running_loop())
    try:
        client_writer.write(kva.control(kva.OPEN, 0, **request, service_lease_epoch=1, one_time_capability=capability))
        await client_writer.drain()
        if ending != "internal_error":
            opened = await kva.read_frame(client_reader)
            assert kva.parse_control(opened[3])["event"] == "open"
            if ending == "stale_generation":
                ipc.stop(request)
                client_writer.write(kva.encode(kva.PCM, 1, bytes(6400)))
            else:
                client_writer.write(kva.control(kva.END, 0))
            await client_writer.drain()
        await asyncio.wait_for(eof.wait(), 2)
        for sequence in range(2, 52):
            client_writer.write(kva.encode(kva.PCM, sequence, bytes(6400)))
            await client_writer.drain()
        result = await kva.read_frame(client_reader)
        body = kva.parse_control(result[3])
        if ending == "closed":
            assert result[0] == kva.RESULT and body["event"] == "closed"
        else:
            assert result[0] == kva.ERROR and body["code"] == ending
    finally:
        client_writer.close()
        with contextlib.suppress(Exception):
            await client_writer.wait_closed()
        await asyncio.wait_for(task, 2)


@pytest.mark.parametrize("ending", ["stale_generation", "closed", "internal_error"])
def test_room_can_read_final_frame_after_further_audio(ending):
    audio = SimpleNamespace(SpeechSegmenter=Segmenter)
    with (
        patch.dict("sys.modules", {"kollabor_voice.audio": audio}),
        patch.object(kva, "pcm_from_bytes", side_effect=lambda payload: memoryview(payload).cast("f")),
    ):
        asyncio.run(exercise_ending(ending))


def test_stream_drain_is_bounded_and_service_shutdown_cancels_it(tmp_path):
    async def scenario(cancel):
        ipc = AudioIPC(SimpleNamespace(root=tmp_path))
        server_sock, client_sock = socket.socketpair()
        reader, writer = await asyncio.open_connection(sock=server_sock)
        task = asyncio.create_task(ipc.handle(reader, writer))
        client_reader, client_writer = await asyncio.open_connection(sock=client_sock)
        try:
            client_writer.write(kva.control(kva.END, 0))
            await client_writer.drain()
            result = await kva.read_frame(client_reader)
            assert kva.parse_control(result[3])["code"] == "invalid_audio"
            assert await client_reader.read() == b""
            if cancel:
                await asyncio.wait_for(ipc.close(), 0.5)
                assert task.cancelled()
            else:
                await asyncio.wait_for(task, 2)
            assert not ipc.streams
        finally:
            client_writer.close()
            await client_writer.wait_closed()

    asyncio.run(scenario(False))
    asyncio.run(scenario(True))
