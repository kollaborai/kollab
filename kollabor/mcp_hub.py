"""Harness-facing MCP tools, authenticated against the owning Hub daemon."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any, Callable

import anyio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    TextContent,
    Tool,
)

from kollabor_config import local_ipc

MCP_PROTOCOL_VERSION = "2024-11-05"


def _status() -> dict[str, Any]:
    return {"status": "ok", "generation": os.environ.get("KOLLAB_ACP_GENERATION", "0")}


def _token() -> str | None:
    """The binding token, read from the owner-only file the parent named; None once it is gone."""
    path = os.environ.get("KOLLAB_ACP_HUB_TOKEN_FILE")
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            return stream.read().strip() or None
    except OSError:
        return None


async def _require_binding(binding: Callable[[], bool | Any]) -> Any:
    result = binding()
    if hasattr(result, "__await__"):
        result = await result
    if not result:
        raise PermissionError("stale or unavailable ACP hub binding")
    return result


async def _binding_from_socket() -> dict[str, Any] | None:
    socket_path = os.environ.get("KOLLAB_ACP_HUB_SOCKET")
    token = _token()
    generation = os.environ.get("KOLLAB_ACP_GENERATION")
    if not socket_path or not token or generation is None:
        return None
    writer = None
    try:
        reader, writer = await local_ipc.connect(socket_path)
        request = {"action": "acp_hub_status", "token": token, "generation": generation}
        writer.write((json.dumps(request) + "\n").encode())
        await writer.drain()
        response = json.loads((await asyncio.wait_for(reader.readline(), 2)).decode())
        if response.get("type") != "acp_hub_status" or "error" in response:
            return None
        return response
    except (OSError, asyncio.TimeoutError, ValueError):
        return None
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, RuntimeError):
                pass


async def _call_socket(name: str, arguments: dict[str, Any]) -> Any:
    socket_path = os.environ.get("KOLLAB_ACP_HUB_SOCKET", "")
    reader, writer = await local_ipc.connect(socket_path)
    try:
        request = {
            "action": "acp_hub_call", "name": name, "arguments": arguments,
            "token": _token(),
            "generation": os.environ.get("KOLLAB_ACP_GENERATION"),
        }
        writer.write((json.dumps(request) + "\n").encode())
        await writer.drain()
        timeout = min(600, max(1, float(arguments.get("timeout", 300)))) + 10 if name == "hub_ask" else 30
        response = json.loads(await asyncio.wait_for(reader.readline(), timeout))
        if response.get("type") != "acp_hub_call" or response.get("error"):
            raise RuntimeError(response.get("error") or "invalid Hub tool response")
        return response.get("result")
    finally:
        writer.close()
        await writer.wait_closed()


def _tools() -> list[Tool]:
    def tool(name: str, description: str, properties: dict[str, Any], required: list[str] = []) -> Tool:
        return Tool(name=name, description=description, input_schema={
            "type": "object", "properties": properties,
            "required": required, "additionalProperties": False,
        })
    text = {"type": "string"}
    address = {"type": "string", "description": "Agent name or name@device."}
    thread = {"type": "string", "description": "A thread received or started by this agent."}
    return [
        tool("room_reply", "Post a message into the current shared chat room. Only during an active room invitation.",
             {"invitation": text, "message": text}, ["invitation", "message"]),
        tool("speak", "Say something out loud to the user. Only while voice mode is on: then they hear "
             "only what you say with this tool. One or two short sentences, the way people talk.",
             {"text": text, "quiet": {
                 "type": "boolean", "description": "True when you will say nothing more until you are done."}},
             ["text"]),
        tool("hub_status", "Online agents on this device and its network.", {}),
        tool("hub_agents", "Names of agents this agent can message.", {}),
        tool("hub_msg", "Send a message; the final answer to an incoming request is returned automatically.",
             {"to": address, "message": text, "thread": thread}, ["to", "message"]),
        tool("hub_ask", "Ask an agent and wait for its final turn, or a question back. Circular asks return busy.",
             {"to": address, "question": text, "thread": thread,
              "timeout": {"type": "number", "minimum": 1, "maximum": 600, "default": 300}}, ["to", "question"]),
        tool("hub_spawn", "Start an agent with a named Provider or Profile and an initial task. "
             "identity picks a specific roster identity.",
             {"name": text, "task": text, "llm": text, "identity": text}, ["name", "task", "llm"]),
        tool("task_checkpoint", "Save progress on a Hub task you were given; resets its reminder.",
             {"task_id": text, "note": text}, ["task_id", "note"]),
        tool("task_complete", "Finish a Hub task you were given; its result goes to the reviewer.",
             {"task_id": text, "result": text}, ["task_id", "result"]),
    ]


def build_hub_server(
    *,
    status: Callable[[], dict[str, Any]] = _status,
    binding: Callable[[], dict[str, Any] | None | Any] = _binding_from_socket,
    call: Callable[..., Any] = _call_socket,
) -> Server:
    async def list_tools(_context: Any, _params: Any) -> ListToolsResult:
        return ListToolsResult(tools=_tools())

    async def call_tool(_context: Any, params: CallToolRequestParams) -> CallToolResult:
        name = params.name
        arguments = params.arguments or {}
        try:
            parent = await _require_binding(binding)
        except PermissionError as exc:
            return CallToolResult(
                content=[TextContent(type="text", text=str(exc))],
                is_error=True,
            )
        if name not in {tool.name for tool in _tools()}:
            raise ValueError(f"unknown tool: {name}")
        try:
            if name == "hub_status":
                payload = parent.get("roster", parent) if isinstance(parent, dict) else status()
            else:
                payload = await call(name, arguments)
        except Exception as exc:
            return CallToolResult(
                content=[TextContent(type="text", text=str(exc))],
                is_error=True,
            )
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(payload, separators=(",", ":")))]
        )

    return Server(
        "kollab-hub",
        version="1",
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def serve_hub_status(
    *,
    status: Callable[[], dict[str, Any]] = _status,
    binding: Callable[[], dict[str, Any] | None | Any] = _binding_from_socket,
) -> None:
    """Run the standard MCP stdio transport; stdout is protocol-only."""
    server = build_hub_server(status=status, binding=binding)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def kollab_hub_argv() -> list[str]:
    from .binary import kollab_argv

    return [*kollab_argv(), "mcp", "hub"]


def main(*, protocol: Any = None) -> None:
    if not _token():
        print("KOLLAB_ACP_HUB_TOKEN_FILE must name a readable binding file", file=sys.stderr)
        raise SystemExit(2)
    from .acp_stdio import isolated_stdout
    protocol = protocol or isolated_stdout()
    anyio.run(lambda: serve_hub_status_isolated(protocol))


async def serve_hub_status_isolated(protocol: Any) -> None:
    server = build_hub_server()
    async with stdio_server(stdout=anyio.wrap_file(protocol)) as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    main()
