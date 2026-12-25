"""Native tool calling handler for Kollab LLM service.

Handles MCP server discovery, native tool loading, and execution
of native API tool calls. Extracted from LLMService as part of
the llm_service.py decomposition (Phase B).
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional

from .tool_call_contract import native_mcp_images, normalize_native_tool_call

logger = logging.getLogger(__name__)


class NativeToolsHandler:
    """Manages native tool calling and MCP discovery.

    Responsibilities:
    - Background MCP server discovery
    - Loading built-in and MCP definitions for native API function calling
    - Executing native tool calls from API responses
    - Handling malformed tool names (LLM confusion edge case)
    """

    def __init__(self, mcp_integration, profile_manager, api_service, config):
        """Initialize the native tools handler.

        Args:
            mcp_integration: MCPIntegration for server discovery and tool registry
            profile_manager: ProfileManager for checking profile tool support
            api_service: APICommunicationService for getting last tool calls
            config: ConfigService for reading tool configuration
        """
        self.mcp_integration = mcp_integration
        self.profile_manager = profile_manager
        self.api_service = api_service
        self.config = config

        # Native tool state
        self.tools: Optional[List[Dict[str, Any]]] = None
        self.tool_calling_enabled = config.get("kollabor.llm.native_tool_calling", True)

        # Synchronization for MCP discovery (prevent race condition on first API call)
        self.discovery_complete = asyncio.Event()

    def _mcp_enabled(self) -> bool:
        """Whether the MCP subsystem is globally enabled."""
        return bool(self.config.get("plugins.mcp.enabled", True))

    async def background_discovery(self) -> None:
        """Discover MCP servers in background (non-blocking).

        Runs MCP server discovery asynchronously so the UI can start
        immediately. Updates tools when discovery completes.
        Sets discovery_complete event when finished (success or failure).
        """
        try:
            # Make built-ins available even when discovery exceeds the request timeout.
            try:
                await self.load_tools()
            except Exception as e:
                self.tools = None
                logger.warning("Background native tool loading failed: %s", e)
            try:
                if not self._mcp_enabled():
                    logger.info("MCP disabled in global config; skipping discovery")
                else:
                    discovered_servers = (
                        await self.mcp_integration.discover_mcp_servers()
                    )
                    logger.info(
                        "Background MCP discovery: found %s servers",
                        len(discovered_servers),
                    )
            except Exception as e:
                # MCP is optional. A discovery failure must not hide the
                # built-in schemas the active profile and tool scope permit.
                logger.warning("Background MCP discovery failed: %s", e)

            try:
                await self.load_tools()
            except Exception as e:
                logger.warning("Background native tool refresh failed: %s", e)
        finally:
            # Cancellation must also release API calls waiting for discovery.
            self.discovery_complete.set()

    async def load_tools(self) -> None:
        """Load native tool schemas for API function calling.

        Populates self.tools with built-in tool definitions and, when enabled,
        definitions from MCP integration. This enables native tool calling
        where the LLM returns structured tool_calls instead of XML tags.

        Respects both:
        - Global config: core.llm.native_tool_calling (default: True)
        - Profile setting: profile.native_tool_calling (default: True)

        Both must be True for native tools to be loaded. When disabled,
        the LLM uses XML tags (<terminal>, <tool>, etc.) instead.
        """
        # Check global config setting
        if not self.tool_calling_enabled:
            logger.info("Native tool calling disabled in global config")
            self.tools = None
            return

        # Check profile-specific setting
        profile = self.profile_manager.get_active_profile()
        profile_supports_tools = profile.get_supports_tools()
        if not profile_supports_tools:
            logger.info(
                f"Native tool calling disabled for profile '{profile.name}' (using XML mode)"
            )
            self.tools = None
            return

        try:
            tools = self.mcp_integration.get_tool_definitions_for_api()
            # An empty role can still receive an invitation. None means native
            # calling is unavailable, including profiles that only accept XML.
            self.tools = tools
            if tools:
                logger.info(f"Loaded {len(tools)} tools for native API calling")
            else:
                logger.debug("No native tools available for native calling")
        except Exception as e:
            logger.warning(f"Failed to load native tools: {e}")
            self.tools = None

    async def execute_tool_calls(
        self,
        tool_executor,
        *,
        execution_context: dict[str, Any] | None = None,
    ) -> List[Any]:
        """Execute tool calls from native API response.

        Processes tool calls returned by the API's native function calling
        and executes them through the tool executor.

        Handles edge case where LLM outputs malformed tool names containing XML.

        Args:
            tool_executor: ToolExecutor instance for executing tool calls

        Returns:
            List of ToolExecutionResult objects
        """
        results: List[Any] = []
        tool_calls = self.api_service.get_last_tool_calls()

        if not tool_calls:
            return results

        logger.info(f"Executing {len(tool_calls)} native tool calls")

        for tc in tool_calls:
            tool_data = normalize_native_tool_call(
                tc,
                mcp_tool_names=set(self.mcp_integration.tool_registry.keys()),
                plugin_handler_names=set(tool_executor.plugin_handlers.keys()),
            )
            token = native_mcp_images.set(True)
            try:
                if execution_context is None:
                    result = await tool_executor.execute_tool(tool_data)
                else:
                    result = await tool_executor.execute_tool(
                        tool_data,
                        execution_context=execution_context,
                    )
            finally:
                native_mcp_images.reset(token)
            results.append(result)

            logger.debug(
                "Native tool %s: %s",
                tool_data.get("name", ""),
                "success" if result.success else "failed",
            )

        return results
