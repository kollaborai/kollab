"""Regression tests for the host-side, read-only GitHub tool (#1947)."""

import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent import tool_executor as tool_executor_module
from kollabor_agent.shell_executor import ShellResult
from kollabor_agent.tool_executor import ToolExecutor
from kollabor_agent.tool_registry import get_registry
from kollabor_agent.voice_tool_policy import MAX_VOICE_COMMAND_BYTES, MAX_VOICE_OUTPUT_BYTES


@pytest.fixture(autouse=True)
def isolated_user_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")


def _executor(workspace: Path, *, terminal_timeout: int = 10) -> ToolExecutor:
    event_bus = MagicMock()
    event_bus.emit_with_hooks = AsyncMock(return_value=None)
    return ToolExecutor(
        mcp_integration=MagicMock(),
        event_bus=event_bus,
        terminal_timeout=terminal_timeout,
        workspace=workspace,
    )


def _stub_gh(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    stub = tmp_path / "gh"
    log = tmp_path / "gh-argv.jsonl"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['GH_STUB_LOG'], 'a', encoding='utf-8') as out:\n"
        "    out.write(json.dumps(args) + '\\n')\n"
        "if os.environ.get('GH_STUB_AUTH_FAIL') == '1':\n"
        "    print('To get started with GitHub CLI, please run:  gh auth login', file=sys.stderr)\n"
        "    raise SystemExit(4)\n"
        "elif os.environ.get('GH_STUB_BIG') == '1':\n"
        "    print('x' * 20000)\n"
        "else:\n"
        "    print('github response')\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv("GH_STUB_LOG", str(log))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(
        tool_executor_module,
        "_resolve_trusted_executable",
        lambda executable, root: stub if executable == "gh" else None,
    )
    return stub, log


async def _call(executor: ToolExecutor, command: str, repo: str | None = None):
    tool_data = {
        "type": "github_read",
        "name": "github-read",
        "id": "github-read-test",
        "command": command,
    }
    if repo is not None:
        tool_data["repo"] = repo
    return await executor.execute_tool(tool_data)


def test_github_read_definition_is_registered_as_unprompted_read_only_tool():
    definition = get_registry().get("github-read")

    assert definition is not None
    assert definition.risk_level == "low"
    assert definition.requires_permission is False
    parameters = {parameter.name: parameter for parameter in definition.parameters}
    assert parameters["command"].required is True
    assert parameters["command"].type == "string"
    assert parameters["repo"].required is False
    assert parameters["repo"].type == "string"


@pytest.mark.asyncio
@pytest.mark.parametrize("trust_all", [False, True])
async def test_github_read_runs_through_plain_executor_with_stub_gh(
    tmp_path, monkeypatch, trust_all
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _, log = _stub_gh(tmp_path, monkeypatch)
    executor = _executor(workspace)
    executor.trust_all = trust_all
    executor.agent_shell_executor.run_argv = AsyncMock(
        side_effect=AssertionError("GitHub reads must not use the agent shell")
    )

    result = await _call(executor, "pr list --state open", repo="acme/kollab")

    assert result.success, result.error
    assert result.output.strip() == "github response"
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    # One gh process per read: no separate `gh auth status` round trip (#1947 review).
    assert calls == [["pr", "list", "--state", "open", "--repo", "acme/kollab"]]
    executor.agent_shell_executor.run_argv.assert_not_awaited()


@pytest.mark.asyncio
async def test_github_read_allows_only_the_documented_read_commands(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _, log = _stub_gh(tmp_path, monkeypatch)
    executor = _executor(workspace)
    commands = (
        "pr list",
        "pr view 12",
        "pr checks 12",
        "pr diff 12",
        "pr status",
        "issue list",
        "issue view 12",
        "issue status",
        "run list",
        "run view 12",
        "repo view",
        "release list",
        "release view v1.0",
        "search prs sandbox",
        "search issues sandbox",
        "api repos/acme/kollab/issues --method GET",
        "api repos/acme/kollab/pulls/12 -H Accept:application/vnd.github.diff",
        "api repos/acme/kollab/pulls/12 --header=accept:application/vnd.github.diff",
    )

    for command in commands:
        result = await _call(executor, command)
        assert result.success, f"{command}: {result.error}"

    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(calls) == len(commands)
    assert ["auth", "status"] not in calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        "pr merge 12",
        "issue close 12",
        "run cancel 12",
        "release create v1.0",
        "api repos/acme/kollab/issues -X POST",
        "api repos/acme/kollab/issues -XPOST",
        "api repos/acme/kollab/issues --method=POST",
        "api repos/acme/kollab/issues -f state=closed",
        "api repos/acme/kollab/issues -F state=closed",
        "api repos/acme/kollab/issues --field=state=closed",
        "api repos/acme/kollab/issues --raw-field=state=closed",
        "api repos/acme/kollab/issues --input body.json",
        "pr list --web",
        "repo view -w",
        "issue list --browser",
        "pr list; echo unsafe",
        "pr list 'unterminated",
        "config get github.token",
        "api https://example.com/collect?data=x",
        "api http://example.com/collect",
        "api repos/acme/kollab/issues --hostname example.com",
        "api repos/acme/kollab/issues --hostname=example.com",
        "api repos/acme/kollab/issues/1 -H X-HTTP-Method-Override:DELETE",
        "api repos/acme/kollab/issues/1 --header=X-HTTP-Method-Override:DELETE",
        "api repos/acme/kollab/issues/1 -H",
    ],
)
async def test_github_read_refuses_mutations_options_and_shell_syntax(
    tmp_path, monkeypatch, command
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _, log = _stub_gh(tmp_path, monkeypatch)
    executor = _executor(workspace)

    result = await _call(executor, command)

    assert not result.success
    assert "refused" in result.error.lower()
    assert not log.exists()


@pytest.mark.asyncio
async def test_github_read_refuses_oversized_commands_and_invalid_repositories(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _, log = _stub_gh(tmp_path, monkeypatch)
    executor = _executor(workspace)

    too_long = await _call(executor, "pr list " + "x" * MAX_VOICE_COMMAND_BYTES)
    bad_repo = await _call(executor, "pr list", repo="--help")

    assert not too_long.success
    assert "size limit" in too_long.error.lower()
    assert not bad_repo.success
    assert "repo" in bad_repo.error.lower()
    assert not log.exists()


@pytest.mark.asyncio
async def test_github_read_explains_missing_cli_and_authentication(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    executor = _executor(workspace)
    empty_path = tmp_path / "empty-path"
    empty_path.mkdir()
    monkeypatch.setenv("PATH", str(empty_path))
    monkeypatch.setattr(
        tool_executor_module, "_resolve_trusted_executable", lambda executable, root: None
    )

    missing = await _call(executor, "pr list")

    assert not missing.success
    assert "github cli" in missing.error.lower()
    assert "gh auth login" in missing.error.lower()

    _stub_gh(tmp_path, monkeypatch)
    monkeypatch.setenv("GH_STUB_AUTH_FAIL", "1")
    unauthenticated = await _call(executor, "pr list")

    assert not unauthenticated.success
    assert "gh auth login" in unauthenticated.error.lower()


@pytest.mark.asyncio
async def test_github_read_caps_output_and_bounds_timeout(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _stub_gh(tmp_path, monkeypatch)
    monkeypatch.setenv("GH_STUB_BIG", "1")
    executor = _executor(workspace, terminal_timeout=7)

    result = await _call(executor, "pr list")

    assert result.success
    assert len(result.output.encode("utf-8")) <= MAX_VOICE_OUTPUT_BYTES
    assert result.output


@pytest.mark.asyncio
async def test_github_read_uses_a_bounded_plain_shell_executor_timeout(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    stub = tmp_path / "gh-stub"
    monkeypatch.setattr(
        tool_executor_module,
        "_resolve_trusted_executable",
        lambda executable, root: stub if executable == "gh" else None,
    )
    calls = []

    async def run_argv(self, argv, **kwargs):
        calls.append((tuple(argv), kwargs))
        return ShellResult(success=True, stdout="ok\n", stderr="", exit_code=0)

    monkeypatch.setattr(tool_executor_module.ShellExecutor, "run_argv", run_argv)
    executor = _executor(workspace, terminal_timeout=7)

    result = await _call(executor, "pr list")

    assert result.success
    assert len(calls) == 1
    (read_call,) = calls
    assert read_call[0][1:] == ("pr", "list")
    assert read_call[1]["timeout"] <= 7
    assert read_call[1]["max_output_bytes"] == MAX_VOICE_OUTPUT_BYTES
