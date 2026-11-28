"""Terminal commands that only name find as text run; find handed to another program is refused."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.shell_executor import ShellResult
from kollabor_agent.tool_executor import ToolExecutor


def _executor(workspace: Path) -> ToolExecutor:
    executor = ToolExecutor(
        mcp_integration=MagicMock(),
        event_bus=MagicMock(emit_with_hooks=AsyncMock(return_value={})),
        terminal_timeout=10,
        workspace=workspace,
    )
    executor.shell_executor.run = AsyncMock(
        return_value=ShellResult(success=True, stdout="", stderr="", exit_code=0)
    )
    return executor


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        "echo find",
        "printf '%s\\n' find | cat",
        "printf 'find\\n' | grep -c find",
        "ls | grep find",
        "cat find.txt",
        "FIND=find grep -c find notes.txt",
    ],
)
async def test_commands_that_only_name_find_as_text_run(command):
    with TemporaryDirectory() as temporary:
        executor = _executor(Path(temporary))

        result = await executor._execute_terminal_command(
            {"type": "terminal", "id": "text-find", "command": command}
        )

        assert result.success, result.error
        executor.shell_executor.run.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        "printf 'find {outside} -maxdepth 1 -print\\n' | sh",
        "printf find | xargs sh -c 'echo x'",
        "echo find; eval 'find {outside} -maxdepth 1 -print'",
        "find . -maxdepth 1 -name notes.txt | xargs find {outside} -maxdepth 1",
    ],
)
async def test_find_text_handed_to_another_program_is_refused(command):
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        workspace, outside = root / "workspace", root / "outside"
        workspace.mkdir()
        outside.mkdir()
        executor = _executor(workspace)

        result = await executor._execute_terminal_command(
            {
                "type": "terminal",
                "id": "text-find-handed",
                "command": command.format(outside=outside),
            }
        )

        assert not result.success
        executor.shell_executor.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_find_pipeline_inside_workspace_still_runs():
    with TemporaryDirectory() as temporary:
        executor = _executor(Path(temporary))

        result = await executor._execute_terminal_command(
            {
                "type": "terminal",
                "id": "find-pipeline",
                "command": "find . -maxdepth 1 -name notes.txt | xargs cat",
            }
        )

        assert result.success, result.error
        executor.shell_executor.run.assert_awaited_once()
