"""Bounds around the pinned SDK's multi-round-trip interaction driver."""

from typing import Any

from mcp import types
from mcp.client import Client


class MCPBoundedClient(Client):
    """Reject oversized batches before the SDK schedules their callbacks."""

    async def _drive_input_required(self, first: Any, retry: Any) -> Any:
        def check(result: Any) -> Any:
            if (isinstance(result, types.InputRequiredResult)
                    and result.input_requests is not None and len(result.input_requests) > 16):
                raise ValueError("MCP server requested too many interactions")
            return result

        async def checked_retry(responses: Any, state: Any) -> Any:
            return check(await retry(responses, state))

        return await super()._drive_input_required(check(first), checked_retry)
