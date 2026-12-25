"""Offline MCP resource and prompt transport interoperability."""

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import (
    GetPromptResult,
    ListPromptsResult,
    ListResourcesResult,
    ListResourceTemplatesResult,
    Prompt,
    PromptMessage,
    ReadResourceResult,
    Resource,
    ResourceTemplate,
    TextContent,
    TextResourceContents,
)

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_http_resources_templates_and_prompts_round_trip():
    async def list_resources(_ctx, params):
        second = params is not None and params.cursor is not None
        return ListResourcesResult(
            resources=[
                Resource(name="second" if second else "first", uri="file:///second" if second else "file:///first")
            ],
            nextCursor=None if second else "page-2",
        )

    async def list_templates(_ctx, _params):
        return ListResourceTemplatesResult(
            resourceTemplates=[ResourceTemplate(name="item", uriTemplate="file:///{item}")]
        )

    async def read_resource(_ctx, params):
        return ReadResourceResult(
            contents=[TextResourceContents(uri=params.uri, text="resource content", mimeType="text/plain")]
        )

    async def list_prompts(_ctx, _params):
        return ListPromptsResult(prompts=[Prompt(name="explain")])

    async def get_prompt(_ctx, params):
        return GetPromptResult(
            messages=[PromptMessage(role="user", content=TextContent(type="text", text=params.arguments["topic"]))]
        )

    server = Server(
        "fixture",
        version="1",
        on_list_resources=list_resources,
        on_list_resource_templates=list_templates,
        on_read_resource=read_resource,
        on_list_prompts=list_prompts,
        on_get_prompt=get_prompt,
    )
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)
    async with manager.run():
        connection = MCPHttpConnection(
            "fixture", "http://localhost/mcp", http_transport=httpx2.ASGITransport(app=manager.handle_request)
        )
        try:
            assert await connection.connect()
            assert [item["name"] for item in await connection.list_resources()] == ["first", "second"]
            assert (await connection.list_resource_templates())[0]["uriTemplate"] == "file:///{item}"
            assert (await connection.read_resource("file:///first"))["contents"][0]["text"] == "resource content"
            assert (await connection.list_prompts())[0]["name"] == "explain"
            assert (await connection.get_prompt("explain", {"topic": "example"}))["messages"][0]["content"][
                "text"
            ] == "example"
        finally:
            await connection.close()


@pytest.mark.asyncio
async def test_resource_pagination_loop_is_rejected():
    async def list_resources(_ctx, _params):
        return ListResourcesResult(resources=[], nextCursor="repeat")

    server = Server("fixture", version="1", on_list_resources=list_resources)
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)
    async with manager.run():
        connection = MCPHttpConnection(
            "fixture", "http://localhost/mcp", http_transport=httpx2.ASGITransport(app=manager.handle_request)
        )
        try:
            assert await connection.connect()
            with pytest.raises(ValueError, match="pagination"):
                await connection.list_resources()
        finally:
            await connection.close()
