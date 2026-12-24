"""Only file_find promises workspace confinement; general terminals run shell text."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.shell_executor import ShellResult
from kollabor_agent.tool_executor import ToolExecutor

# These cases used to grow a partial shell parser. Keep them at the capability
# boundary instead: terminal runners receive shell programs unchanged, while
# file_find accepts basename data and never delegates to any terminal runner.
SHELL_PROGRAMS = [
    pytest.param("find {outside} -name protected-marker.txt -print", id="direct"),
    pytest.param("cd {outside} && find . -name protected-marker.txt -print", id="cd"),
    pytest.param("SEARCH=1 find {outside} -name protected-marker.txt -print", id="assignment"),
    pytest.param("find . -name missing & find {outside} -name protected-marker.txt", id="background"),
    pytest.param("find . -name missing |& find {outside} -name protected-marker.txt", id="combined-pipe"),
    pytest.param("if true; then find {outside} -name protected-marker.txt; fi", id="control-flow"),
    pytest.param('OUTSIDE="{outside}"; find "$OUTSIDE" -name protected-marker.txt', id="variable"),
    pytest.param("echo $(find {outside} -name protected-marker.txt -print)", id="substitution"),
    pytest.param("env find {outside} -name protected-marker.txt", id="env"),
    pytest.param("command find {outside} -name protected-marker.txt", id="command"),
    pytest.param("eval 'find {outside} -name protected-marker.txt'", id="eval"),
    pytest.param("sh -c 'find {outside} -name protected-marker.txt'", id="interpreter"),
    pytest.param("fi\\\nnd {outside} -name protected-marker.txt", id="continuation"),
    pytest.param("find -L . -name protected-marker.txt", id="follow-links"),
    pytest.param("find . -exec find {outside} -name protected-marker.txt \\;", id="exec"),
    pytest.param("printf '%s\\n' 'find {outside}' | sh", id="generated-program"),
    pytest.param("echo find", id="literal-text"),
]


@pytest.fixture
def search_executor(tmp_path):
    workspace, outside = tmp_path / "workspace", tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (workspace / "workspace-marker.txt").touch()
    (outside / "protected-marker.txt").touch()
    executor = ToolExecutor(
        mcp_integration=MagicMock(),
        event_bus=MagicMock(emit_with_hooks=AsyncMock(return_value={})),
        workspace=workspace,
    )
    executor.shell_executor.run = AsyncMock(
        return_value=ShellResult(success=True, stdout="runner output", stderr="", exit_code=0)
    )
    return executor, workspace, outside


@pytest.mark.asyncio
@pytest.mark.parametrize("program", SHELL_PROGRAMS)
@pytest.mark.parametrize("runner", ["shell", "foreground", "background", "fallback"])
async def test_general_terminal_preserves_shell_programs(search_executor, program, runner):
    executor, workspace, outside = search_executor
    command = program.format(outside=outside)
    plugin_result = {"success": True, "output": "runner output", "message": "runner output"}
    if runner != "shell":
        executor.tmux_plugin = MagicMock(
            execute_foreground=AsyncMock(return_value=plugin_result),
            execute_background=AsyncMock(return_value=plugin_result),
        )
        if runner == "fallback":
            executor.tmux_plugin.execute_foreground.side_effect = RuntimeError("runner unavailable")

    result = await executor.execute_tool({
        "type": "terminal", "id": "shell-program", "command": command,
        "cwd": str(workspace), "background": runner == "background",
    })

    assert result.success, result.error
    assert result.output == "runner output"
    if runner in {"shell", "fallback"}:
        executor.shell_executor.run.assert_awaited_once_with(command, timeout=90, cwd=workspace)
    else:
        method = (
            executor.tmux_plugin.execute_background
            if runner == "background" else executor.tmux_plugin.execute_foreground
        )
        assert method.await_args.kwargs["command"] == command
        assert method.await_args.kwargs["cwd"] == str(workspace)
        executor.shell_executor.run.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("program", SHELL_PROGRAMS)
async def test_file_find_does_not_accept_shell_programs_as_authority(search_executor, program):
    executor, workspace, outside = search_executor
    (workspace / "outside-link").symlink_to(outside, target_is_directory=True)
    command = program.format(outside=outside)

    result = await executor.execute_tool({
        "type": "file_find", "id": "bounded-search", "pattern": "*-marker.txt",
        "command": command, "cwd": str(outside), "path": str(outside),
        "follow_symlinks": True,
    })

    assert result.success, result.error
    assert json.loads(result.output) == {"matches": ["workspace-marker.txt"], "truncated": False}
    executor.shell_executor.run.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("program", SHELL_PROGRAMS)
async def test_file_find_treats_shell_program_as_pattern_data(search_executor, program):
    executor, _, outside = search_executor
    pattern = program.format(outside=outside)

    result = await executor.execute_tool({
        "type": "file_find", "id": "pattern-data", "pattern": pattern,
    })

    if "/" in pattern or "\\" in pattern:
        assert not result.success
        assert "basename pattern" in result.error
    else:
        assert result.success, result.error
        assert json.loads(result.output) == {"matches": [], "truncated": False}
    executor.shell_executor.run.assert_not_awaited()
