"""Unknown slash commands use one short, consistent message (#2175)."""

from unittest.mock import AsyncMock

import pytest

from kollabor.commands.executor import SlashCommandExecutor
from kollabor.commands.registry import SlashCommandRegistry
from kollabor.commands.system_commands.handlers.system import SystemCommandHandler
from kollabor_events.models import SlashCommand


@pytest.mark.asyncio
async def test_executor_unknown_command_message():
    executor = SlashCommandExecutor(SlashCommandRegistry())
    command = SlashCommand(name="xyz", raw_input="/xyz")

    result = await executor.execute_command(command, AsyncMock())

    assert result.message == "Unknown command /xyz"


@pytest.mark.asyncio
async def test_system_command_help_unknown_message():
    handler = SystemCommandHandler(SlashCommandRegistry(), AsyncMock())

    result = await handler._show_command_help("xyz")

    assert result.message == "Unknown command /xyz"
