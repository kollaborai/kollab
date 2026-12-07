"""A stdio MCP server whose tools/list response is deliberately delayed."""

import asyncio
import sys
from pathlib import Path
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ListToolsResult, PaginatedRequestParams, Tool

marker_dir = Path(sys.argv[1])
delay_seconds = float(sys.argv[2])
(marker_dir / "server-process-started").write_text("started", encoding="utf-8")


async def list_tools(
    _context: Any, _params: PaginatedRequestParams | None
) -> ListToolsResult:
    (marker_dir / "tools-list-started").write_text("started", encoding="utf-8")
    await asyncio.sleep(delay_seconds)
    (marker_dir / "tools-list-finished").write_text("finished", encoding="utf-8")
    return ListToolsResult(
        tools=[
            Tool(
                name="slow_mcp_probe",
                description="A tool exposed after delayed discovery.",
                inputSchema={"type": "object", "properties": {}, "required": []},
            )
        ]
    )


server = Server("slow-discovery-test", version="1.0.0", on_list_tools=list_tools)


async def main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
