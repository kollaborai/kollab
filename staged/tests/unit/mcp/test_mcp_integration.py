"""Comprehensive tests for MCP (Model Context Protocol) integration."""

import asyncio
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[3]
for package_src in (
    PROJECT_ROOT / "packages" / "kollabor-agent" / "src",
    PROJECT_ROOT / "packages" / "kollabor-events" / "src",
    PROJECT_ROOT / "packages" / "kollabor-tui" / "src",
):
    sys.path.insert(0, str(package_src))

from kollabor_agent.mcp_integration import (
    MCPIntegration,
    MCPRequestInterruptedError,
    MCPServerConnection,
)
from kollabor_agent.native_tools_handler import NativeToolsHandler
from kollabor_events.bus import EventBus
from kollabor_events.models import EventType, Hook, HookPriority

logger = logging.getLogger(__name__)


class _FakeStdin:
    def __init__(self):
        self.writes = []
        self._closing = False

    def write(self, data):
        self.writes.append(data)

    async def drain(self):
        return None

    def is_closing(self):
        return self._closing

    def close(self):
        self._closing = True


class _FakeStdout:
    def __init__(self, messages):
        self._chunks = [
            (json.dumps(message) + "\n").encode("utf-8")
            for message in messages
        ]

    async def read(self, size):
        if self._chunks:
            await asyncio.sleep(0)
            return self._chunks.pop(0)
        await asyncio.sleep(0)
        return b""

    def close(self):
        pass


class _HangingStdout:
    async def read(self, size):
        await asyncio.sleep(10)
        return b""

    def close(self):
        pass


class _ChunkedStdout:
    def __init__(self, chunks, hold_open=False):
        self._chunks = list(chunks)
        self._hold_open = hold_open
        self._closed = asyncio.Event()

    async def read(self, size):
        await asyncio.sleep(0)
        if not self._chunks:
            if self._hold_open:
                await self._closed.wait()
            return b""
        chunk = self._chunks[0]
        result, remainder = chunk[:size], chunk[size:]
        if remainder:
            self._chunks[0] = remainder
        else:
            self._chunks.pop(0)
        return result

    def close(self):
        self._closed.set()


class _FakeStderr:
    async def read(self):
        return b""

    def close(self):
        pass


class _FakeProcess:
    def __init__(self, stdout_messages=None, stdout=None):
        self.stdin = _FakeStdin()
        self.stdout = stdout if stdout is not None else _FakeStdout(stdout_messages or [])
        self.stderr = _FakeStderr()
        self.returncode = None

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    async def wait(self):
        return self.returncode


class TestMCPServerConnection(unittest.TestCase):
    """Test MCP server connection management."""

    def test_connection_initialization(self):
        """Test connection object initialization."""
        connection = MCPServerConnection("test-server", "echo test")
        self.assertEqual(connection.server_name, "test-server")
        self.assertEqual(connection.command, "echo test")
        self.assertIsNone(connection.process)
        self.assertFalse(connection.initialized)

    def test_connection_state_tracking(self):
        """Test connection state is properly tracked."""
        connection = MCPServerConnection("test", "echo test")
        self.assertFalse(connection.initialized)

        # Simulate initialization
        connection.initialized = True
        self.assertTrue(connection.initialized)

    def test_reader_eof_marks_connection_inactive(self):
        """EOF must reopen the reconnect gate instead of leaving a zombie session."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=_FakeStdout([]))

            connection._ensure_reader_task()
            assert connection._reader_task is not None
            await connection._reader_task

            self.assertFalse(connection.initialized)
            self.assertEqual(connection._read_buffer, b"")

        asyncio.run(run_test())

    def test_request_reader_preserves_utf8_at_every_byte_boundary(self):
        """Valid 2, 3, and 4 byte characters survive every split point."""

        async def run_test():
            for text in ("é", "€", "😀"):
                encoded = text.encode("utf-8")
                for split_offset in range(1, len(encoded)):
                    with self.subTest(text=text, split_offset=split_offset):
                        message = {
                            "jsonrpc": "2.0",
                            "id": "utf8-request",
                            "result": {"text": text},
                        }
                        frame = (
                            json.dumps(message, ensure_ascii=False) + "\n"
                        ).encode("utf-8")
                        split = frame.index(encoded) + split_offset
                        connection = MCPServerConnection("test", "fake")
                        connection.initialized = True
                        connection.process = _FakeProcess(
                            stdout=_ChunkedStdout(
                                [frame[:split], frame[split:]], hold_open=True
                            )
                        )

                        response = await connection._send_request(
                            {
                                "jsonrpc": "2.0",
                                "id": "utf8-request",
                                "method": "tools/call",
                            }
                        )

                        self.assertEqual(response["result"]["text"], text)
                        self.assertTrue(connection.initialized)
                        self.assertEqual(connection._pending_requests, {})
                        await connection.close()

        asyncio.run(run_test())

    def test_request_reader_frames_partial_multi_message_chunks_by_id(self):
        """Partial JSON lines and multiple frames retain out-of-order correlation."""

        async def run_test():
            frames = (
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": "second",
                        "result": {"text": "two €"},
                    },
                    ensure_ascii=False,
                )
                + "\n"
                + json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": "first",
                        "result": {"text": "one 😀"},
                    },
                    ensure_ascii=False,
                )
                + "\n"
            ).encode("utf-8")
            connection = MCPServerConnection("test", "fake")
            connection.initialized = True
            connection.process = _FakeProcess(
                stdout=_ChunkedStdout(
                    [frames[:11], frames[11:37], frames[37:]], hold_open=True
                )
            )
            first_request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "first", "method": "first"}
                )
            )
            second_request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "second", "method": "second"}
                )
            )

            first, second = await asyncio.gather(first_request, second_request)

            self.assertEqual(first["result"]["text"], "one 😀")
            self.assertEqual(second["result"]["text"], "two €")
            self.assertTrue(connection.initialized)
            self.assertEqual(connection._pending_requests, {})
            await connection.close()

        asyncio.run(run_test())

    def test_request_reader_replaces_malformed_utf8_and_discards_partial_eof(self):
        """Malformed text stays within its frame; an incomplete EOF clears state."""

        async def run_test():
            malformed = (
                b'{"jsonrpc":"2.0","id":"bad","result":{"text":"caf\xc3("}}\n'
            )
            valid = (
                b'{"jsonrpc":"2.0","id":"good","result":{"text":"ok"}}\n'
            )
            connection = MCPServerConnection("test", "fake")
            connection.initialized = True
            connection.process = _FakeProcess(
                stdout=_ChunkedStdout([malformed + valid], hold_open=True)
            )
            bad_request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "bad", "method": "first"}
                )
            )
            good_request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "good", "method": "second"}
                )
            )
            bad, good = await asyncio.gather(bad_request, good_request)
            self.assertEqual(bad["result"]["text"], "caf�(")
            self.assertEqual(good["result"]["text"], "ok")
            self.assertTrue(connection.initialized)
            await connection.close()

            partial = _ChunkedStdout([b'{"jsonrpc":"2.0","id":"lost"'])
            connection = MCPServerConnection("test", "fake")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=partial)
            with self.assertRaisesRegex(
                MCPRequestInterruptedError,
                "outcome may be unknown because the request was written",
            ):
                await connection._send_request(
                    {"jsonrpc": "2.0", "id": "lost", "method": "lost"}
                )
            self.assertFalse(connection.initialized)
            self.assertEqual(connection._read_buffer, b"")

        asyncio.run(run_test())

    def test_request_reader_retires_connection_after_oversized_frame(self):
        """An over-limit JSON-RPC line fails pending calls with bounded errors."""

        async def run_test():
            oversized = (
                b'{"jsonrpc":"2.0","id":"too-big","result":{"text":"'
                + b"x" * 256
                + b'"}}\n'
            )
            chunks = [
                oversized[index : index + 7] for index in range(0, len(oversized), 7)
            ]
            connection = MCPServerConnection("test", "fake")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=_ChunkedStdout(chunks))

            with patch("kollabor_agent.mcp_integration.MAX_MCP_FRAME_BYTES", 128):
                response = await connection._send_request(
                    {"jsonrpc": "2.0", "id": "good", "method": "tools/call"}
                )

            self.assertIn("error", response)
            self.assertIn("exceeded the 128-byte limit", response["error"]["message"])
            self.assertFalse(connection.initialized)
            self.assertEqual(connection._read_buffer, b"")
            self.assertEqual(connection._pending_requests, {})

        asyncio.run(run_test())

    def test_request_reader_decodes_utf8_split_across_real_pipe_reads(self):
        """A child process pipe can split a valid UTF-8 code point between writes."""

        async def run_test():
            child = (
                "import os, sys, time; "
                "frame = b'{\\\"jsonrpc\\\":\\\"2.0\\\",\\\"id\\\":\\\"pipe\\\","
                "\\\"result\\\":{\\\"text\\\":\\\"caf' + bytes([195, 169]) + b'\\\"}}\\n'; "
                "cut = frame.index(bytes([195])) + 1; "
                "os.write(1, frame[:cut]); time.sleep(0.02); "
                "os.write(1, frame[cut:]); sys.stdin.buffer.readline()"
            )
            connection = MCPServerConnection("pipe-test", "unused")
            connection.initialized = True
            connection.process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                child,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            response = await connection._send_request(
                {"jsonrpc": "2.0", "id": "pipe", "method": "tools/call"}
            )

            self.assertEqual(response["result"]["text"], "café")
            self.assertTrue(connection.initialized)
            await connection.close()

        asyncio.run(run_test())

    def test_reader_discards_invalid_envelopes_and_correlates_concurrent_responses(self):
        """Bad frames are ignored, server requests are rejected, and calls survive."""

        async def run_test():
            raw_frames = [
                b"[]",
                b'"private payload"',
                b"17",
                b"null",
                b'{"private":"private payload",}',
                json.dumps(
                    {"jsonrpc": "1.0", "id": "first", "result": "bad version"}
                ).encode(),
                json.dumps(
                    {"jsonrpc": "2.0", "id": True, "result": "private payload"}
                ).encode(),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": "first",
                        "result": "private payload",
                        "error": {"code": -1, "message": "private payload"},
                    }
                ).encode(),
                json.dumps(
                    {"jsonrpc": "2.0", "method": "notifications/progress"}
                ).encode(),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": "server-request",
                        "method": "sampling/createMessage",
                        "params": {"secret": "private payload"},
                    }
                ).encode(),
                json.dumps(
                    {"jsonrpc": "2.0", "id": "second", "result": {"value": 2}}
                ).encode(),
                json.dumps(
                    {"jsonrpc": "2.0", "id": "first", "result": {"value": 1}}
                ).encode(),
            ]
            frames = b"\n".join(raw_frames) + b"\n"
            connection = MCPServerConnection("test", "fake")
            connection.initialized = True
            connection.process = _FakeProcess(
                stdout=_ChunkedStdout([frames], hold_open=True)
            )

            first_request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "first", "method": "first"}
                )
            )
            second_request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "second", "method": "second"}
                )
            )
            with self.assertLogs(
                "kollabor_agent.mcp_integration", level="DEBUG"
            ) as logs:
                first, second = await asyncio.gather(first_request, second_request)

            self.assertEqual(first["result"], {"value": 1})
            self.assertEqual(second["result"], {"value": 2})
            self.assertTrue(connection.initialized)
            self.assertEqual(connection._pending_requests, {})
            self.assertNotIn("private payload", "\n".join(logs.output))
            writes = [
                json.loads(write.decode())
                for write in connection.process.stdin.writes
            ]
            server_response = next(
                message for message in writes if message.get("id") == "server-request"
            )
            self.assertEqual(
                server_response,
                {
                    "jsonrpc": "2.0",
                    "id": "server-request",
                    "error": {"code": -32601, "message": "Method not found"},
                },
            )
            await connection.close()

        asyncio.run(run_test())

    def test_reader_rejects_malformed_server_request(self):
        """Malformed server requests with usable ids receive Invalid Request."""

        async def run_test():
            frames = b'{"jsonrpc":"2.0","id":"server","method":"x","params":7}\n'
            frames += b'{"jsonrpc":"2.0","id":true,"method":"sampling/createMessage"}\n'
            frames += b'{"jsonrpc":"2.0","id":"client","result":{"ok":true}}\n'
            connection = MCPServerConnection("test", "fake")
            connection.initialized = True
            connection.process = _FakeProcess(
                stdout=_ChunkedStdout([frames], hold_open=True)
            )

            result = await connection._send_request(
                {"jsonrpc": "2.0", "id": "client", "method": "test"}
            )

            self.assertEqual(result["result"], {"ok": True})
            writes = [json.loads(write.decode()) for write in connection.process.stdin.writes]
            self.assertIn(
                {
                    "jsonrpc": "2.0",
                    "id": "server",
                    "error": {"code": -32600, "message": "Invalid Request"},
                },
                writes,
            )
            self.assertIn(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                },
                writes,
            )
            await connection.close()

        asyncio.run(run_test())

    def test_json_rpc_notifications_do_not_satisfy_pending_request(self):
        """Notifications without ids are ignored while waiting for a response."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.process = _FakeProcess(
                [
                    {"jsonrpc": "2.0", "method": "notifications/progress"},
                    {
                        "jsonrpc": "2.0",
                        "method": "notifications/message",
                        "params": {"level": "info"},
                    },
                    {"jsonrpc": "2.0", "id": "req-1", "result": {"ok": True}},
                    {"jsonrpc": "2.0", "method": "notifications/progress"},
                ]
            )

            response = await connection._send_request(
                {"jsonrpc": "2.0", "id": "req-1", "method": "tools/list"}
            )

            self.assertEqual(
                response,
                {"jsonrpc": "2.0", "id": "req-1", "result": {"ok": True}},
            )

        asyncio.run(run_test())

    def test_reader_accepts_a_frame_at_the_byte_limit(self):
        """A valid response whose encoded frame is exactly the cap is accepted."""

        async def run_test():
            response = {"jsonrpc": "2.0", "id": "req-1", "result": {"value": ""}}
            response["result"]["value"] = "é" * 40
            frame = json.dumps(response, ensure_ascii=False).encode("utf-8")
            limit = len(frame)
            connection = MCPServerConnection("test", "echo test")
            connection.process = _FakeProcess(
                stdout=_ChunkedStdout([frame + b"\n"])
            )

            with patch("kollabor_agent.mcp_integration.MAX_MCP_FRAME_BYTES", limit):
                result = await connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-1", "method": "tools/call"}
                )

            self.assertEqual(result, response)

        asyncio.run(run_test())

    def test_reader_rejects_oversized_frame_split_across_chunks(self):
        """Oversized frames fail pending calls and retire the reader connection."""

        async def run_test():
            response = {
                "jsonrpc": "2.0",
                "id": "req-1",
                "result": {"padding": "x" * 200},
            }
            frame = json.dumps(response).encode("utf-8") + b"\n"
            chunks = [frame[index : index + 7] for index in range(0, len(frame), 7)]
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=_ChunkedStdout(chunks))

            with self.assertLogs(
                "kollabor_agent.mcp_integration", level="WARNING"
            ) as captured_logs:
                with patch("kollabor_agent.mcp_integration.MAX_MCP_FRAME_BYTES", 128):
                    results = await asyncio.gather(
                        connection._send_request(
                            {"jsonrpc": "2.0", "id": "req-1", "method": "tools/call"}
                        ),
                        connection._send_request(
                            {"jsonrpc": "2.0", "id": "req-2", "method": "tools/call"}
                        ),
                    )

            for result in results:
                self.assertIsNotNone(result)
                self.assertIn("error", result)
                self.assertIn("exceeded the 128-byte limit", result["error"]["message"])
            self.assertNotIn("x" * 200, " ".join(captured_logs.output))
            self.assertFalse(connection.initialized)
            self.assertEqual(connection._read_buffer, b"")
            self.assertEqual(connection._pending_requests, {})

        asyncio.run(run_test())

    def test_reader_handles_multiple_frames_and_malformed_bytes(self):
        """Bad UTF-8 frames are discarded without losing later correlated replies."""

        async def run_test():
            frames = (
                b'{"jsonrpc":"2.0","method":"notifications/progress"}\n'
                + b"\xff\xfe\n"
                + '{"jsonrpc":"2.0","id":"req-1","result":{"text":"é"}}\n'.encode(
                    "utf-8"
                )
            )
            chunks = [frames[index : index + 1] for index in range(len(frames))]
            connection = MCPServerConnection("test", "echo test")
            connection.process = _FakeProcess(stdout=_ChunkedStdout(chunks))

            result = await connection._send_request(
                {"jsonrpc": "2.0", "id": "req-1", "method": "tools/call"}
            )

            self.assertEqual(result["result"]["text"], "é")

        asyncio.run(run_test())

    def test_reader_discards_partial_frame_on_eof(self):
        """An unterminated response at EOF cannot leave its request pending."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            connection.process = _FakeProcess(
                stdout=_ChunkedStdout([b'{"jsonrpc":"2.0","id":"req-1"'])
            )

            with self.assertRaisesRegex(
                MCPRequestInterruptedError,
                "outcome may be unknown because the request was written",
            ):
                await connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-1", "method": "tools/call"}
                )

            self.assertFalse(connection.initialized)
            self.assertEqual(connection._read_buffer, b"")
            self.assertEqual(connection._pending_requests, {})
            self.assertEqual(connection._pending_request_written, {})

        asyncio.run(run_test())

    def test_json_rpc_responses_are_correlated_by_id(self):
        """Out-of-order responses resolve to the matching request futures."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.process = _FakeProcess(
                [
                    {"jsonrpc": "2.0", "id": "req-3", "result": {"order": 3}},
                    {"jsonrpc": "2.0", "id": "unknown", "result": {"bad": True}},
                    {"jsonrpc": "2.0", "method": "notifications/progress"},
                    {"jsonrpc": "2.0", "id": "req-2", "result": {"order": 2}},
                    {"jsonrpc": "2.0", "id": "req-1", "result": {"order": 1}},
                ]
            )

            first, second, third = await asyncio.gather(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-1", "method": "first"}
                ),
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-2", "method": "second"}
                ),
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-3", "method": "third"}
                ),
            )

            self.assertEqual(first["result"], {"order": 1})
            self.assertEqual(second["result"], {"order": 2})
            self.assertEqual(third["result"], {"order": 3})

        asyncio.run(run_test())

    def test_cancelled_request_closes_connection(self):
        """Outer MCP timeouts cancel the request and close the poisoned process."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=_HangingStdout())

            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(
                    connection._send_request(
                        {"jsonrpc": "2.0", "id": "req-1", "method": "tools/call"}
                    ),
                    timeout=0.01,
                )

            self.assertIsNone(connection.process)
            self.assertFalse(connection.initialized)
            self.assertEqual(connection._pending_requests, {})

        asyncio.run(run_test())

    def test_cancelling_one_request_explicitly_interrupts_other_pending_calls(self):
        """A peer call must not look like an ordinary missing response."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            process = _FakeProcess(stdout=_HangingStdout())
            connection.process = process

            first = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-1", "method": "tools/call"}
                )
            )
            second = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-2", "method": "tools/call"}
                )
            )
            while len(process.stdin.writes) < 2:
                await asyncio.sleep(0)

            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            with self.assertRaisesRegex(
                Exception, "interrupted.*outcome may be unknown"
            ):
                await second

            self.assertEqual(process.returncode, 0)
            self.assertFalse(connection.initialized)
            self.assertEqual(connection._pending_requests, {})

        asyncio.run(run_test())

    def test_call_tool_timeout_closes_connection_with_clear_error(self):
        """The MCP connection owns call timeout cleanup and reports it clearly."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=_HangingStdout())

            result = await connection.call_tool("slow_tool", {}, timeout=0.01)

            self.assertIn("timed out after 0.01 seconds", result["error"])
            self.assertIsNone(connection.process)
            self.assertFalse(connection.initialized)
            self.assertEqual(connection._pending_requests, {})

        asyncio.run(run_test())

    def test_initialize_uses_short_startup_timeout(self):
        """A silent server must not hold reload for the 300s tool timeout."""

        async def run_test():
            connection = MCPServerConnection(
                "silent-server",
                "echo test",
                startup_timeout=0.01,
            )
            connection.process = _FakeProcess(stdout=_HangingStdout())

            started = asyncio.get_running_loop().time()
            initialized = await connection.initialize()
            elapsed = asyncio.get_running_loop().time() - started

            self.assertFalse(initialized)
            self.assertLess(elapsed, 1.0)
            self.assertIsNone(connection.process)
            self.assertFalse(connection.initialized)

        asyncio.run(run_test())

    def test_timed_out_mcp_call_reconnects_before_next_call(self):
        """A timed-out stdio connection cannot poison the next MCP call."""

        async def run_test():
            mcp = MCPIntegration(event_bus=None)
            mcp.mcp_servers = {
                "test-server": {
                    "type": "stdio",
                    "command": "test-server",
                    "enabled": True,
                }
            }
            mcp.tool_registry["slow_tool"] = {
                "server": "test-server",
                "definition": {},
                "enabled": True,
            }

            poisoned = MCPServerConnection("test-server", "test-server")
            poisoned.initialized = True
            poisoned.process = _FakeProcess(stdout=_HangingStdout())
            mcp.server_connections["test-server"] = poisoned

            first = await mcp.call_mcp_tool("slow_tool", {}, timeout=0.01)
            self.assertIn("timed out after 0.01 seconds", first["error"])

            class HealthyConnection:
                initialized = True

                async def call_tool(self, tool_name, arguments, timeout=None):
                    return {"content": [{"type": "text", "text": "ok"}]}

            async def reconnect(server_name, command):
                mcp.server_connections[server_name] = HealthyConnection()
                return [
                    {
                        "name": "slow_tool",
                        "description": "slow",
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                            "required": [],
                        },
                    }
                ]

            mcp._connect_and_list_tools = reconnect  # type: ignore[method-assign]

            second = await mcp.call_mcp_tool("slow_tool", {}, timeout=0.01)
            self.assertEqual(second, {"content": [{"type": "text", "text": "ok"}]})

        asyncio.run(run_test())

    def test_mock_mcp_tool_execution_uses_real_call_path(self):
        """Doctor proof can rely on a real MCPIntegration call path."""

        async def run_test():
            mcp = MCPIntegration(event_bus=None)
            mcp.mcp_servers = {
                "doctor-mock": {
                    "type": "stdio",
                    "command": "doctor-mock",
                    "enabled": True,
                }
            }
            mcp.tool_registry["doctor_ping"] = {
                "server": "doctor-mock",
                "definition": {
                    "name": "doctor_ping",
                    "description": "doctor proof ping",
                },
                "enabled": True,
            }

            class MockConnection:
                initialized = True

                async def call_tool(self, tool_name, arguments, timeout=None):
                    return {
                        "content": [
                            {
                                "type": "text",
                                "text": f"{tool_name}:{arguments['message']}",
                            }
                        ]
                    }

            mcp.server_connections["doctor-mock"] = MockConnection()

            result = await mcp.call_mcp_tool(
                "doctor_ping",
                {"message": "ok"},
                timeout=0.5,
            )

            self.assertEqual(
                result,
                {"content": [{"type": "text", "text": "doctor_ping:ok"}]},
            )

        asyncio.run(run_test())


    def test_concurrent_close_is_race_safe(self):
        """Concurrent shutdown callers must not dereference a cleared process."""

        async def run_test():
            connection = MCPServerConnection("test", "echo test")
            connection.initialized = True
            connection.process = _FakeProcess(stdout=_HangingStdout())
            request = asyncio.create_task(
                connection._send_request(
                    {"jsonrpc": "2.0", "id": "req-close", "method": "tools/call"}
                )
            )
            await asyncio.sleep(0)
            await asyncio.gather(connection.close(), connection.close())
            if not request.done():
                request.cancel()
            with self.assertRaisesRegex(
                MCPRequestInterruptedError, "shared MCP connection was closed"
            ):
                await request
            self.assertIsNone(connection.process)
            self.assertEqual(connection._pending_requests, {})
            self.assertIsNone(connection._reader_task)

        asyncio.run(run_test())



class TestMCPIntegration(unittest.TestCase):
    """Test MCP integration functionality."""

    def setUp(self):
        """Set up test fixtures."""
        # Create event bus for testing
        self.event_bus = EventBus()

    @patch.object(MCPIntegration, "_load_mcp_config", return_value=None)
    def test_initialization(self, mock_load):
        """Test MCP integration initializes without configuration."""
        mcp = MCPIntegration(event_bus=self.event_bus)
        self.assertEqual(len(mcp.mcp_servers), 0)
        self.assertEqual(len(mcp.tool_registry), 0)
        self.assertEqual(len(mcp.server_connections), 0)
        self.assertIsNotNone(mcp.event_bus)

    def test_command_from_config_preserves_args(self):
        """The stdio launcher must receive args from MCP config."""
        command = MCPIntegration._command_from_config(
            {
                "command": "npx",
                "args": ["-y", "@z_ai/mcp-server@latest"],
            }
        )

        self.assertEqual(command, "npx -y @z_ai/mcp-server@latest")

    def test_discovery_passes_configured_args_to_server_launcher(self):
        """Configured MCP args must reach the discovery connection path."""
        mcp = MCPIntegration(event_bus=self.event_bus)
        mcp.mcp_servers = {
            "zai-mcp-server": {
                "type": "stdio",
                "command": "npx",
                "args": ["-y", "@z_ai/mcp-server@latest"],
                "enabled": True,
            }
        }

        connection = MagicMock()
        connection.connect = AsyncMock(return_value=False)
        with patch(
            "kollabor_agent.mcp_integration.MCPServerConnection",
            return_value=connection,
        ) as launcher:
            asyncio.run(mcp.discover_mcp_servers())

        self.assertEqual(launcher.call_args.args, (
            "zai-mcp-server", "npx -y @z_ai/mcp-server@latest"
        ))
        connection.connect.assert_awaited_once()

    def test_tool_registration(self):
        """Test tool registration from server."""
        mcp = MCPIntegration(event_bus=self.event_bus)

        # Simulate tool registration
        tool_definition = {
            "name": "test_tool",
            "description": "A test tool",
            "inputSchema": {
                "type": "object",
                "properties": {"param1": {"type": "string"}},
                "required": ["param1"],
            },
        }

        mcp.tool_registry["test_tool"] = {
            "server": "test-server",
            "definition": tool_definition,
            "enabled": True,
        }

        self.assertIn("test_tool", mcp.tool_registry)
        self.assertEqual(mcp.tool_registry["test_tool"]["server"], "test-server")

    def test_get_tool_definitions_skips_malformed_input_schema(self):
        """Malformed MCP schemas must not reach an API request."""
        mcp = MCPIntegration(event_bus=self.event_bus)
        mcp.tool_registry["bad_tool"] = {
            "server": "test-server",
            "definition": {
                "name": "bad_tool",
                "description": "Bad schema",
                "parameters": {"type": "array", "items": {}},
            },
            "enabled": True,
        }

        tools = mcp.get_tool_definitions_for_api()

        self.assertNotIn("bad_tool", {tool["name"] for tool in tools})

    @patch("kollabor_agent.mcp_integration.MCPServerConnection")
    def test_connect_and_list_tools_filters_malformed_schemas(self, mock_connection):
        """Discovery should expose only provider-safe MCP schemas."""
        connection = mock_connection.return_value
        connection.connect = AsyncMock(return_value=True)
        connection.initialize = AsyncMock(return_value=True)
        connection.list_tools = AsyncMock(
            return_value=[
                {
                    "name": "good_tool",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"value": {"type": "string"}},
                        "required": ["value"],
                    },
                },
                {
                    "name": "bad_tool",
                    "inputSchema": {"type": "object", "required": ["missing"]},
                },
            ]
        )

        mcp = MCPIntegration(event_bus=self.event_bus)
        tools = asyncio.run(mcp._connect_and_list_tools("test-server", "echo test"))

        self.assertEqual(len(tools), 1)
        self.assertEqual(mcp.tool_registry[tools[0]["name"]]["remote_name"], "good_tool")
        self.assertEqual([item["remote_name"] for item in mcp.tool_registry.values()], ["good_tool"])

    @patch("kollabor_agent.mcp_integration.MCPServerConnection")
    def test_connect_and_list_tools_passes_server_environment(self, mock_connection):
        """Configured MCP env reaches the stdio child while auth is preserved."""
        connection = mock_connection.return_value
        connection.connect = AsyncMock(return_value=True)
        connection.initialize = AsyncMock(return_value=True)
        connection.list_tools = AsyncMock(return_value=[])

        mcp = MCPIntegration(
            event_bus=self.event_bus,
            user_token="explicit-session-token",
            session_id="engine-session",
        )
        mcp.mcp_servers["mentiko"] = {
            "type": "stdio",
            "command": "/path/to/mentiko-mcp",
            "env": {
                "MENTIKO_WEB_URL": "http://localhost:3200",
                "KOLLABOR_ENGINE_URL": "http://127.0.0.1:7433",
                "MENTIKO_INBOX_KEY": "test-inbox-key",
                "MENTIKO_SESSION_TOKEN": "configured-token",
            },
        }

        asyncio.run(mcp._connect_and_list_tools("mentiko", "/path/to/mentiko-mcp"))

        extra_env = mock_connection.call_args.kwargs["extra_env"]
        self.assertEqual(extra_env["MENTIKO_WEB_URL"], "http://localhost:3200")
        self.assertEqual(
            extra_env["KOLLABOR_ENGINE_URL"], "http://127.0.0.1:7433"
        )
        self.assertEqual(extra_env["MENTIKO_INBOX_KEY"], "test-inbox-key")
        self.assertEqual(extra_env["MENTIKO_SESSION_TOKEN"], "explicit-session-token")
        self.assertEqual(extra_env["MENTIKO_SESSION_ID"], "engine-session")

    def test_get_tool_definitions_for_api(self):
        """Test getting tool definitions in API format."""
        mcp = MCPIntegration(event_bus=self.event_bus)

        # Register a test tool
        mcp.tool_registry["test_tool"] = {
            "server": "test-server",
            "definition": {
                "name": "test_tool",
                "description": "Test",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
            "enabled": True,
        }

        # Get tool definitions (includes MCP tools + built-in file operation tools)
        tools = mcp.get_tool_definitions_for_api()

        # Should have our test tool + built-in file operation tools (16 built-ins)
        self.assertGreater(len(tools), 0)

        # Find our test tool in the list
        test_tools = [t for t in tools if t["name"] == "test_tool"]
        self.assertEqual(len(test_tools), 1)
        self.assertEqual(test_tools[0]["name"], "test_tool")

    def test_event_emission_on_discovery(self):
        """Test that events are emitted during server discovery."""
        mcp = MCPIntegration(event_bus=self.event_bus)

        # Track emitted events
        discovered_events = []

        async def track_discovery(data, event):
            if event.type in (
                EventType.MCP_SERVER_DISCOVER,
                EventType.MCP_SERVER_DISCOVERED,
            ):
                discovered_events.append((event.type, data))

        # Register hook for events using POSTPROCESSING priority
        hook = Hook(
            name="test_tracker",
            plugin_name="test_plugin",
            event_type=EventType.MCP_SERVER_DISCOVER,
            callback=track_discovery,
            priority=HookPriority.POSTPROCESSING.value,
        )

        hook2 = Hook(
            name="test_tracker2",
            plugin_name="test_plugin",
            event_type=EventType.MCP_SERVER_DISCOVERED,
            callback=track_discovery,
            priority=HookPriority.POSTPROCESSING.value,
        )

        # Mock a server configuration
        mcp.mcp_servers = {
            "mock-server": {"type": "stdio", "command": "echo test", "enabled": True}
        }

        # Run discovery with hooks registered
        async def run_test():
            await self.event_bus.register_hook(hook)
            await self.event_bus.register_hook(hook2)
            await mcp.discover_mcp_servers()

        asyncio.run(run_test())

        # Verify events were emitted
        self.assertGreater(
            len(discovered_events), 0, "Discovery events should be emitted"
        )

    @patch.object(MCPIntegration, "_load_mcp_config", return_value=None)
    def test_reload_mcp_servers_clears_stale_state(self, mock_load):
        """Reload closes old connections and removes stale server config."""
        mcp = MCPIntegration(event_bus=self.event_bus)
        old_connection = MagicMock()
        old_connection.close = AsyncMock()
        mcp.server_connections["old-server"] = old_connection
        mcp.tool_registry["old_tool"] = {"server": "old-server"}
        mcp.mcp_servers["old-server"] = {
            "type": "stdio",
            "command": "old",
            "enabled": True,
        }

        async def fake_discover():
            mcp.mcp_servers["new-server"] = {
                "type": "stdio",
                "command": "new",
                "enabled": True,
            }
            return {"new-server": {"status": "connected"}}

        mcp.discover_mcp_servers = AsyncMock(side_effect=fake_discover)  # type: ignore[method-assign]

        summary = asyncio.run(mcp.reload_mcp_servers())

        old_connection.close.assert_awaited_once()
        self.assertNotIn("old-server", mcp.mcp_servers)
        self.assertNotIn("old_tool", mcp.tool_registry)
        self.assertEqual(summary["configured"], 1)
        self.assertEqual(summary["discovered"], 1)
        self.assertEqual(summary["reconnected"], 0)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["failed_servers"], ["new-server"])
        self.assertGreaterEqual(mock_load.call_count, 2)

    @patch.object(MCPIntegration, "_load_mcp_config", return_value=None)
    def test_reload_refreshes_native_tools_from_134_to_142(self, mock_load):
        """A reload must replace the native schema snapshot, not just the registry."""
        mcp = MCPIntegration(event_bus=self.event_bus)
        definitions_134 = [
            {"name": f"existing_{index}", "parameters": {}} for index in range(134)
        ]
        definitions_142 = [
            {"name": f"existing_{index}", "parameters": {}} for index in range(142)
        ]
        mcp.get_tool_definitions_for_api = MagicMock(  # type: ignore[method-assign]
            side_effect=[definitions_134, definitions_142]
        )

        class _Config:
            def get(self, key, default=None):
                return default

        class _Profile:
            name = "test"

            def get_supports_tools(self):
                return True

        class _ProfileManager:
            def get_active_profile(self):
                return _Profile()

        native_tools = NativeToolsHandler(
            mcp_integration=mcp,
            profile_manager=_ProfileManager(),
            api_service=SimpleNamespace(),
            config=_Config(),
        )
        self.event_bus.register_service(
            "llm_service", SimpleNamespace(_load_native_tools=native_tools.load_tools)
        )

        async def fake_discover():
            mcp.mcp_servers["zai-mcp-server"] = {
                "type": "stdio",
                "command": "zai-mcp-server",
                "enabled": True,
            }
            mcp.server_connections["zai-mcp-server"] = SimpleNamespace(initialized=True)
            return {"zai-mcp-server": {"status": "connected"}}

        mcp.discover_mcp_servers = AsyncMock(  # type: ignore[method-assign]
            side_effect=fake_discover
        )

        async def run_test():
            await native_tools.load_tools()
            self.assertEqual(len(native_tools.tools or []), 134)

            summary = await mcp.reload_mcp_servers()

            self.assertEqual(summary["reconnected"], 1)
            self.assertEqual(len(native_tools.tools or []), 142)
            self.assertEqual(mcp.get_tool_definitions_for_api.call_count, 2)

        asyncio.run(run_test())

    def test_cancel_active_connections_closes_inflight_servers(self):
        """ESC must close a server before it is added to server_connections."""
        mcp = MCPIntegration.__new__(MCPIntegration)
        connection = MagicMock()
        connection.close = AsyncMock()
        mcp.server_connections = {}
        mcp._active_connections = {connection}
        mcp._cancel_requested = False

        asyncio.run(mcp.cancel_active_connections())

        self.assertTrue(mcp._cancel_requested)
        connection.close.assert_awaited_once_with()

    def test_cancel_active_connections_keeps_idle_servers(self):
        """ESC while the model streams must not kill servers nobody is calling."""
        mcp = MCPIntegration.__new__(MCPIntegration)
        idle = MagicMock(initialized=True, _pending_requests={})
        calling = MagicMock(initialized=True, _pending_requests={"1": object()})
        starting = MagicMock(initialized=False, _pending_requests={})
        for connection in (idle, calling, starting):
            connection.close = AsyncMock()
        mcp.server_connections = {"idle": idle, "calling": calling}
        mcp._active_connections = {starting}
        mcp._cancel_requested = False

        asyncio.run(mcp.cancel_active_connections())

        idle.close.assert_not_awaited()
        calling.close.assert_awaited_once_with()
        starting.close.assert_awaited_once_with()

    @patch.object(MCPIntegration, "_load_mcp_config", return_value=None)
    def test_reload_does_not_count_closed_connections(self, mock_load):
        """A closed connection must not make a partial reload look healthy."""
        mcp = MCPIntegration(event_bus=self.event_bus)
        closed = MagicMock(initialized=False)
        live = MagicMock(initialized=True)
        closed.close = AsyncMock()
        live.close = AsyncMock()
        mcp.server_connections = {"closed": closed, "live": live}

        async def fake_discover():
            mcp.mcp_servers.update(
                {
                    "closed": {"type": "stdio", "command": "closed"},
                    "live": {"type": "stdio", "command": "live"},
                }
            )
            mcp.server_connections.update({"closed": closed, "live": live})
            return {"closed": {}, "live": {}}

        mcp.discover_mcp_servers = AsyncMock(side_effect=fake_discover)  # type: ignore[method-assign]

        summary = asyncio.run(mcp.reload_mcp_servers())

        self.assertEqual(summary["reconnected"], 1)
        self.assertEqual(summary["failed_servers"], ["closed"])
        mock_load.assert_called()


class TestMCPStatusView(unittest.TestCase):
    """Test MCP status view rendering."""

    def setUp(self):
        """Set up test fixtures."""
        from kollabor_tui.status.mcp_status_view import MCPStatusView

        self.event_bus = EventBus()
        self.mcp_integration = MCPIntegration(event_bus=self.event_bus)
        self.status_view = MCPStatusView(self.mcp_integration)

    def test_render_with_no_servers(self):
        """Test rendering status when no servers configured."""
        lines = self.status_view.render()
        self.assertIsInstance(lines, list)
        self.assertGreater(len(lines), 0)

    def test_render_with_connected_servers(self):
        """Test rendering status with connected servers."""
        # Mock server connection
        mock_connection = MagicMock()
        mock_connection.initialized = True

        self.mcp_integration.server_connections["test-server"] = mock_connection
        self.mcp_integration.tool_registry["test_tool"] = {
            "server": "test-server",
            "definition": {
                "name": "test_tool",
                "description": "Test tool",
                "parameters": {},
            },
            "enabled": True,
        }

        lines = self.status_view.render()
        self.assertIsInstance(lines, list)
        self.assertGreater(len(lines), 0)

    def test_render_tool_detail(self):
        """Test rendering tool detail view."""
        from kollabor_tui.status.mcp_status_view import MCPToolDetailView

        tool_info = {
            "server": "test-server",
            "definition": {
                "name": "test_tool",
                "description": "A test tool",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "param1": {"type": "string", "description": "Test parameter"}
                    },
                    "required": ["param1"],
                },
            },
            "enabled": True,
        }

        detail_view = MCPToolDetailView("test_tool", tool_info)
        lines = detail_view.render()

        self.assertIsInstance(lines, list)
        self.assertGreater(len(lines), 0)


class TestMCPEventIntegration(unittest.TestCase):
    """Test MCP integration with event system."""

    def test_event_bus_integration(self):
        """Test that MCP integration has event bus reference."""
        event_bus = EventBus()
        mcp = MCPIntegration(event_bus=event_bus)
        self.assertIsNotNone(mcp.event_bus)
        self.assertEqual(mcp.event_bus, event_bus)

    def test_mcp_events_exist(self):
        """Test that all MCP events are defined in EventType."""
        mcp_event_names = [
            "MCP_SERVER_CONNECT",
            "MCP_SERVER_CONNECTED",
            "MCP_SERVER_DISCONNECT",
            "MCP_SERVER_ERROR",
            "MCP_SERVER_DISCOVER",
            "MCP_SERVER_DISCOVERED",
            "MCP_TOOL_REGISTER",
            "MCP_TOOL_UNREGISTER",
            "MCP_TOOL_CALL_PRE",
            "MCP_TOOL_CALL_POST",
        ]

        for event_name in mcp_event_names:
            self.assertTrue(
                hasattr(EventType, event_name), f"EventType should have {event_name}"
            )

    def test_event_types_are_valid(self):
        """Test that MCP events are valid EventType enum values."""
        mcp_events = [
            EventType.MCP_SERVER_CONNECT,
            EventType.MCP_SERVER_CONNECTED,
            EventType.MCP_SERVER_DISCONNECT,
            EventType.MCP_SERVER_ERROR,
            EventType.MCP_SERVER_DISCOVER,
            EventType.MCP_SERVER_DISCOVERED,
            EventType.MCP_TOOL_REGISTER,
            EventType.MCP_TOOL_UNREGISTER,
            EventType.MCP_TOOL_CALL_PRE,
            EventType.MCP_TOOL_CALL_POST,
        ]

        for event in mcp_events:
            self.assertIsInstance(event, EventType)


class TestLocalMCPServerConnection(unittest.TestCase):
    """Test local MCP server discovery and connection bug fix."""

    def setUp(self):
        """Set up test fixtures."""
        self.event_bus = EventBus()

    def test_local_server_discovery_creates_connection(self):
        """Test that discovered local servers are connected, not just discovered.

        Bug: Local servers were discovered but never connected.
        Fix: discover_mcp_servers() now connects to local servers after discovery.
        """
        mcp = MCPIntegration(event_bus=self.event_bus)

        # Create a temporary directory with a mock MCP server manifest
        with tempfile.TemporaryDirectory() as tmpdir:
            server_dir = Path(tmpdir) / "servers" / "test-local-server"
            server_dir.mkdir(parents=True)

            # Create manifest.json
            manifest = {
                "name": "test-local-server",
                "version": "1.0.0",
                "description": "Test server",
                "command": "echo 'mock MCP server'",
            }

            with open(server_dir / "manifest.json", "w") as f:
                json.dump(manifest, f)

            # Mock the common paths to use our temp directory
            with patch.object(mcp, "_discover_local_servers") as mock_discover:
                # Simulate _discover_local_servers finding our server
                async def mock_discover_impl(discovered):
                    discovered["test-local-server"] = {
                        "name": "test-local-server",
                        "path": str(server_dir),
                        "manifest": manifest,
                        "status": "local",
                    }

                mock_discover.side_effect = mock_discover_impl

                # Mock _connect_and_list_tools to avoid actually starting a process
                with patch.object(mcp, "_connect_and_list_tools") as mock_connect:
                    test_tool = {
                        "name": "test_tool",
                        "description": "A test tool",
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                            "required": [],
                        },
                    }
                    mock_connect.return_value = [test_tool]

                    # Run discovery
                    async def run_discovery():
                        # Manually register the tool (simulating what _connect_and_list_tools does)
                        mcp.tool_registry["test_tool"] = {
                            "server": "test-local-server",
                            "definition": {
                                "name": "test_tool",
                                "description": "A test tool",
                                "parameters": test_tool["inputSchema"],
                            },
                            "enabled": True,
                        }
                        return await mcp.discover_mcp_servers()

                    discovered = asyncio.run(run_discovery())

                    # Verify that _connect_and_list_tools was called for the local server
                    local_calls = [
                        call_args
                        for call_args in mock_connect.call_args_list
                        if call_args[0][0] == "test-local-server"
                    ]
                    self.assertEqual(len(local_calls), 1)
                    call_args = local_calls[0]

                    # Should be called with server name and command from manifest
                    self.assertEqual(call_args[0][0], "test-local-server")
                    self.assertEqual(call_args[0][1], "echo 'mock MCP server'")

                    # Verify the discovered server has status "connected" not "local"
                    self.assertIn("test-local-server", discovered)
                    server_info = discovered["test-local-server"]
                    self.assertEqual(server_info["status"], "connected")
                    self.assertEqual(server_info["type"], "local")
                    self.assertEqual(server_info["tool_count"], 1)
                    self.assertIn("test_tool", server_info["tools"])

                    # Verify tool was registered in tool_registry
                    self.assertIn("test_tool", mcp.tool_registry)
                    self.assertEqual(
                        mcp.tool_registry["test_tool"]["server"], "test-local-server"
                    )

    def test_local_server_without_command_is_marked_invalid(self):
        """Test that local servers without commands are marked invalid."""
        mcp = MCPIntegration(event_bus=self.event_bus)

        # Mock discovery of a server without a command
        with patch.object(mcp, "_discover_local_servers") as mock_discover:

            async def mock_discover_impl(discovered):
                discovered["invalid-server"] = {
                    "name": "invalid-server",
                    "path": "/invalid/path",
                    "manifest": {},  # No command
                    "status": "local",
                }

            mock_discover.side_effect = mock_discover_impl

            # Run discovery
            async def run_discovery():
                return await mcp.discover_mcp_servers()

            discovered = asyncio.run(run_discovery())

            # Verify the server is marked invalid
            self.assertIn("invalid-server", discovered)
            self.assertEqual(discovered["invalid-server"]["status"], "invalid")


if __name__ == "__main__":
    unittest.main()
