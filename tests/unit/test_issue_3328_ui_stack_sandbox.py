"""On macOS a screenshot stack lists its own agents and nobody else's (#3328)."""

import json
import os
import shutil
import time

import pytest
from kollabor_engine.hub_bridge import HubBridge

from kollabor_config.hub_paths import hub_project_socket_key
from scripts.readme_shots import ui_stack


def test_sandbox_denies_only_listing_both_hub_roots():
    cmd = ui_stack.sandbox_cmd()
    assert cmd[:2] == ["/usr/bin/sandbox-exec", "-p"]
    rule = cmd[2]
    uid = getattr(os, "getuid", lambda: 1000)()
    for root in ("/private/tmp/kollabor-hub", "/private/tmp/kollabor-hub-dev",
                 f"/private/tmp/kollabor-hub-{uid}",
                 f"/private/tmp/kollabor-hub-dev-{uid}"):
        assert f'(deny file-read-data (literal "{root}"))' in rule
    assert "(subpath " not in rule


def test_agents_of_a_macos_stack_can_have_names_as_long_as_elsewhere(tmp_path, monkeypatch):
    """An agent's name is part of its socket's path, and macOS allows 104 characters for all of it."""
    monkeypatch.setattr(ui_stack.sys, "platform", "darwin")
    home = tmp_path / "home"
    home.mkdir()
    root = ui_stack.stack_env(home, ui_stack.Path(__file__).parents[2])["KOLLAB_HUB_SOCKET_ROOT"]
    assert len(root) <= len("/tmp/kollabor-hub-dev")


@pytest.mark.skipif(os.name == "nt", reason="the stack does not run on Windows")
def test_each_stack_lists_its_own_agents_in_every_project_and_no_others(tmp_path, monkeypatch, request):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(ui_stack.sys, "platform", "darwin")
    stacks = {}
    for name in ("one", "two"):
        home = tmp_path / name / "home"
        home.mkdir(parents=True)
        stacks[name] = ui_stack.stack_env(home, ui_stack.Path(__file__).parents[2])
        root = ui_stack.hub_dir(home.parent)
        request.addfinalizer(lambda root=root: shutil.rmtree(root))  # it is not below tmp_path
        for project in ("project", "home/.kollab-dev/demo"):  # the stack's own project, and the one of its session
            folder = root / hub_project_socket_key(tmp_path / name / project)
            folder.mkdir(mode=0o700, parents=True)
            root.chmod(0o700)
            agent = {"agent_id": f"{name} {project}", "pid": os.getpid(), "last_heartbeat": time.time()}
            (folder / "agent.json").write_text(json.dumps(agent))

    for name, env in stacks.items():
        with monkeypatch.context() as scope:
            for key in ("HOME", "KOLLAB_PROJECT_ROOT", "KOLLAB_HUB_SOCKET_ROOT", "KOLLAB_RUNTIME_CHANNEL"):
                scope.setenv(key, env[key])
            listed = {agent["agent_id"] for agent in HubBridge().get_agents()}
        assert listed == {f"{name} project", f"{name} home/.kollab-dev/demo"}
