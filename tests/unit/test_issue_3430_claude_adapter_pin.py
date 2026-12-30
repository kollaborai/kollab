"""The Claude Code adapter pin serves ACP v2 and old installs keep working (#3430)."""

import json
import os
import re

import pytest

from kollabor.llm import acp_bridge
from kollabor.llm.acp_bridge import ACPProfile
from kollabor.llm.acp_state import ACPBinding
from kollabor_ai.profile_manager import ProfileManager

PACKAGE = "@agentclientprotocol/claude-agent-acp"
OLD = "0.89.0"
NEW = "0.119.2"


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setattr(acp_bridge.Path, "home", lambda: path)
    monkeypatch.setattr(acp_bridge, "_on_windows", lambda: False)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(ACPProfile, "_login_shell_path", lambda self: "")
    monkeypatch.setattr(acp_bridge.shutil, "which", lambda command, path=None: None)
    return path


def package_install(prefix, version):
    """An installed adapter package as files only; nothing here is ever run."""
    package = prefix / "node_modules" / PACKAGE
    target = package / "dist/index.js"
    target.parent.mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({
        "name": PACKAGE, "version": version, "bin": {"claude-agent-acp": "dist/index.js"},
    }))
    target.write_text("#!/bin/sh\n")
    target.chmod(0o755)
    path = prefix / "node_modules/.bin/claude-agent-acp"
    path.parent.mkdir(parents=True)
    path.symlink_to(target)
    return path


def managed(home, version):
    return package_install(home / ".local/share/kollab/acp-adapters" / f"claude-{version}", version)


def resolved(home):
    return ACPProfile.builtin("claude-code", cwd=str(home)).resolve()[0]


def saved(home, executable):
    return ACPBinding("saved-session", os.path.realpath(home), "claude-code", (str(executable),), {})


def test_both_pin_sites_name_the_new_release():
    builtin = ACPProfile.BUILTIN_PROFILES["claude-code"]
    guidance = ProfileManager.DEFAULT_PROFILES["claude-code"]["install_guidance"]
    assert guidance == f"Install with: {builtin['install']}"
    assert re.findall(r"claude-agent-acp@(\S+)", builtin["install"]) == [NEW]
    assert builtin["managed_dir"] == f"claude-{NEW}"
    assert f"acp-adapters/claude-{NEW} " in builtin["install"]
    assert f"claude-{OLD}" in builtin["previous_managed_dirs"]


@pytest.mark.parametrize("version,trusted", [(NEW, True), (OLD, True), ("0.119.3", False)])
def test_prompt_usage_trusts_only_checked_releases(tmp_path, version, trusted):
    assert acp_bridge._known_prompt_usage(str(package_install(tmp_path, version))) is trusted


def test_old_folder_is_used_until_the_new_one_is_installed(home):
    old = managed(home, OLD)
    assert resolved(home)[0] == str(old)
    new = managed(home, NEW)
    assert resolved(home)[0] == str(new)


def test_saved_session_from_the_old_adapter_may_resume_on_the_new_one(home):
    old, new = managed(home, OLD), managed(home, NEW)
    profile = ACPProfile.builtin("claude-code", cwd=str(home))
    assert profile._matches_managed_upgrade(saved(home, old), str(home), (str(new),))


def test_saved_session_is_kept_when_the_replacement_is_not_identified(home):
    old, unknown = managed(home, OLD), managed(home, "9.9.9")
    profile = ACPProfile.builtin("claude-code", cwd=str(home))
    binding = saved(home, old)
    assert profile._retargets_previous_binding(binding, str(home), (str(unknown),))
    assert not profile._matches_managed_upgrade(binding, str(home), (str(unknown),))
