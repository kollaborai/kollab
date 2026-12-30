"""An explicit CLI search path is isolated from the user's login shell."""


from kollabor.llm import adapter_cli, executable_resolution


def test_explicit_empty_search_path_does_not_use_login_shell(monkeypatch, tmp_path):
    adapter = tmp_path / "node_modules" / ".bin" / "claude-agent-acp"
    adapter.parent.mkdir(parents=True)
    adapter.write_text("#!/bin/sh\nexit 0\n")
    adapter.chmod(0o755)
    package = tmp_path / "node_modules" / "@anthropic-ai" / "claude-agent-sdk"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"claudeCodeVersion":"2.1.293"}')
    login_cli = tmp_path / "login-bin" / "claude"
    login_cli.parent.mkdir()
    login_cli.write_text('#!/bin/sh\necho "2.1.336"\n')
    login_cli.chmod(0o755)
    monkeypatch.setattr(executable_resolution, "capture_complete", lambda: True)
    monkeypatch.setattr(executable_resolution, "which", lambda _name: str(login_cli))

    result = adapter_cli.installed_cli_env(
        str(adapter), search_path=str(tmp_path / "empty-bin"), home=tmp_path, fixed_dirs=()
    )

    assert result == {}
