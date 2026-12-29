"""Regression coverage for shell-free read-only command sequences."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.shell_executor import ShellResult
from kollabor_agent.tool_executor import ToolExecutor


@pytest.fixture
def executor(tmp_path):
    instance = ToolExecutor(mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10, mcp_timeout=20)
    instance.workspace = tmp_path
    instance.shell_executor.run_argv = AsyncMock()
    return instance


def result(success=True, stdout="", stderr="", exit_code=0):
    return ShellResult(success=success, stdout=stdout, stderr=stderr, exit_code=exit_code)


@pytest.mark.asyncio
async def test_sequence_runs_all_validated_commands_in_order(executor):
    executor.shell_executor.run_argv.side_effect = [result(stdout="one\n"), result(stdout="two\n")]
    outcome = await executor._execute_read_only_terminal_command({"command": "pwd && git status --short"})
    assert outcome.success and outcome.output == "one\ntwo\n"
    calls = executor.shell_executor.run_argv.await_args_list
    assert [Path(c.args[0][0]).name for c in calls] == ["pwd", "git"]
    assert calls[1].args[0][1:4] == ("-c", "core.fsmonitor=false", "status")
    assert calls[1].kwargs["max_output_bytes"] == 8192 - len("one\n")


@pytest.mark.asyncio
@pytest.mark.parametrize("command", [
    "pwd && touch marker", "pwd && git worktree list", "pwd &&", "&& pwd", "pwd && && pwd",
    "pwd || pwd", "pwd; pwd", "pwd | pwd", "pwd > marker", "pwd & pwd", "pwd && $(pwd)",
    "pwd && 'unterminated", " && ".join(["pwd"] * 17),
])
async def test_invalid_sequence_never_runs_any_member(executor, command):
    outcome = await executor._execute_read_only_terminal_command({"command": command})
    assert not outcome.success
    executor.shell_executor.run_argv.assert_not_awaited()


@pytest.mark.asyncio
async def test_failure_stops_sequence_and_preserves_prior_output(executor):
    executor.shell_executor.run_argv.side_effect = [
        result(stdout="first\n"), result(False, stderr="failure\n", exit_code=1)
    ]
    outcome = await executor._execute_read_only_terminal_command({"command": "pwd && git status && pwd"})
    assert not outcome.success
    assert outcome.output == "first\nfailure\n"
    assert outcome.metadata["exit_code"] == 1
    assert executor.shell_executor.run_argv.await_count == 2


@pytest.mark.asyncio
async def test_quoted_arguments_and_total_output_limit(executor):
    executor.shell_executor.run_argv.side_effect = [result(stdout="x" * 8192), result()]
    outcome = await executor._execute_read_only_terminal_command({"command": "grep 'two words' . && pwd"})
    assert not outcome.success
    assert "limit" in outcome.error
    assert executor.shell_executor.run_argv.await_count == 1
    assert executor.shell_executor.run_argv.await_args.args[0][1:] == ("two words", ".")


@pytest.mark.asyncio
async def test_quoted_sequence_operator_is_preserved_as_argument(executor):
    executor.shell_executor.run_argv.return_value = result(stdout="match\n")
    outcome = await executor._execute_read_only_terminal_command(
        {"command": "grep 'alpha&&beta' sample.txt"}
    )
    assert outcome.success and outcome.output == "match\n"
    assert executor.shell_executor.run_argv.await_args.args[0][1:] == (
        "alpha&&beta",
        "sample.txt",
    )
