"""Absolute ACP commands should not need a login-shell lookup."""

import sys

from kollabor.llm.acp_bridge import ACPProfile


def test_absolute_executable_skips_login_shell_resolution(monkeypatch, tmp_path):
    profile = ACPProfile.from_dict(
        "absolute-command",
        {"command": (sys.executable,), "cwd": str(tmp_path)},
    )
    login_shell_lookups = []

    def cache_path(_profile, *, create_parent=True):
        del create_parent
        return tmp_path / "resolved.json"

    def login_shell_path(_profile):
        login_shell_lookups.append(True)
        return ""

    monkeypatch.setattr(ACPProfile, "_cache_path", cache_path)
    monkeypatch.setattr(ACPProfile, "_login_shell_path", login_shell_path)

    command, _environment, cwd = profile.resolve(persist_cache=False)

    assert command == (sys.executable,)
    assert cwd == str(tmp_path)
    assert login_shell_lookups == []
