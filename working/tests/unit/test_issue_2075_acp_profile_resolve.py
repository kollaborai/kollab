"""Absolute ACP commands should not need a login-shell lookup."""

import sys
from pathlib import Path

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

    original_read_text = Path.read_text

    def reject_full_executable_read(path, *args, **kwargs):
        if path == Path(sys.executable):
            raise AssertionError("resolution must inspect only the executable shebang")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(ACPProfile, "_cache_path", cache_path)
    monkeypatch.setattr(ACPProfile, "_login_shell_path", login_shell_path)
    monkeypatch.setattr(Path, "read_text", reject_full_executable_read)

    command, _environment, cwd = profile.resolve(persist_cache=False)

    assert command == (sys.executable,)
    assert cwd == str(tmp_path)
    assert login_shell_lookups == []
