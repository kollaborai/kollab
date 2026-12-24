"""Regression tests for network attach stream cleanup."""

import asyncio

from tests.unit.test_network_attach import AGENT_ID, SERVER, Pair


def test_pair_closes_agent_writer_and_awaits_agent_server_shutdown(monkeypatch):
    async def run():
        pair = Pair()
        agent_writers = []
        agent_servers = []
        handler_finished = asyncio.Event()
        original_start_server = asyncio.start_unix_server

        class ServerProbe:
            def __init__(self, server):
                self.server = server
                self.wait_closed_called = False

            def close(self):
                self.server.close()

            async def wait_closed(self):
                self.wait_closed_called = True
                await self.server.wait_closed()

        async def start_server(handler, *args, **kwargs):
            if kwargs.get("path") != pair.agent_path:
                return await original_start_server(handler, *args, **kwargs)

            async def tracked_handler(reader, writer):
                agent_writers.append(writer)
                try:
                    await handler(reader, writer)
                finally:
                    handler_finished.set()

            server = await original_start_server(tracked_handler, *args, **kwargs)
            probe = ServerProbe(server)
            agent_servers.append(probe)
            return probe

        monkeypatch.setattr(asyncio, "start_unix_server", start_server)
        await pair.start_agent()
        agent_server = agent_servers[0]
        caller_writer = None
        agent_writer_closed = False
        listener_waited = False
        clean_shutdown = False
        try:
            path = await pair.mac.open(SERVER, AGENT_ID, "lapis")
            reader, caller_writer = await asyncio.open_unix_connection(path)
            assert await reader.readline() == b"hello\n"
            caller_writer.close()
            await caller_writer.wait_closed()
            await asyncio.wait_for(handler_finished.wait(), timeout=2.0)

            agent_writer_closed = agent_writers[0].is_closing()
            await pair.stop()
            listener_waited = agent_server.wait_closed_called
            clean_shutdown = agent_writer_closed and listener_waited
        finally:
            await pair.mac.close()
            await pair.server.close()
            if caller_writer is not None:
                caller_writer.close()
                await caller_writer.wait_closed()
            for writer in agent_writers:
                writer.close()
                await writer.wait_closed()
            agent_server.close()
            await agent_server.wait_closed()

        assert clean_shutdown, (
            "pair shutdown must close the accepted agent writer and await the agent server "
            f"(writer_closed={agent_writer_closed}, "
            f"listener_waited={listener_waited})"
        )

    asyncio.run(run())
