"""One state-root owner and invocation-scoped runtime environments (#1447)."""

import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from unittest.mock import patch

import pytest

from kollabor_config import config_utils
from plugins.hub import relay_selfhost, relay_state, rosters
from plugins.hub.dns.discovery import normalize_target
from tests.unit import test_relay_build_allowlist

artifact_tree = test_relay_build_allowlist.artifact_tree


@pytest.fixture
def isolated_env(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    with patch.dict(
        os.environ,
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "KOLLAB_RUNTIME_CHANNEL": "stable",
            "KOLLAB_NO_KEYRING": "1",
            "MARCO_HOOKS_OFF": "1",
            "OPENAI_API_KEY": "stable-test-value",
            "KOLLAB_DEV_OPENAI_API_KEY": "dev-test-value",
        },
        clear=True,
    ):
        yield home


@pytest.mark.parametrize("prepared", [False, True])
def test_relay_state_uses_the_canonical_dev_root(isolated_env, prepared):
    os.environ["KOLLAB_RUNTIME_CHANNEL"] = "dev"
    expected = isolated_env / ".kollab-dev" / ".kollab"
    if prepared:
        config_utils.prepare_runtime_environment()

    assert config_utils.get_config_directory() == expected
    assert relay_selfhost.default_state_dir(normalize_target("example.test")) == expected / "relay/example.test"
    assert relay_state.is_machine_network_state_dir(expected / "network/member")
    assert not relay_state.is_machine_network_state_dir(isolated_env / ".kollab/network/member")


@pytest.mark.parametrize("command", ["relay", "app"])
@pytest.mark.parametrize("outcome", ["return", "exit", "error"])
def test_cli_restores_its_callers_environment_and_rosters(isolated_env, tmp_path, monkeypatch, command, outcome):
    import kollabor_cli_main
    from kollabor import service
    from plugins.hub import halt_runtime

    project = tmp_path / "project"
    roster_file = project / ".kollab/rosters/crew.json"
    roster_file.parent.mkdir(parents=True)
    roster_file.write_text(json.dumps({"name": "crew", "personas": [{"name": "ana-maria"}]}))
    seen = []

    def dispatch(_args):
        assert os.environ["KOLLAB_RUNTIME_CHANNEL"] == "dev"
        assert config_utils.get_local_config_directory(project) == project / ".kollab-dev"
        if command == "relay":
            seen.append(relay_selfhost.default_state_dir(normalize_target("example.test")))
        else:
            assert os.environ["OPENAI_API_KEY"] == "dev-test-value"
            assert Path.home() == isolated_env / ".kollab-dev"
            seen.append(config_utils.get_config_directory())
        if outcome == "exit":
            raise SystemExit(2)
        if outcome == "error":
            raise RuntimeError("dispatch failed")
        return 7

    monkeypatch.setattr(halt_runtime, "capture_entry", lambda: None)
    monkeypatch.setattr(halt_runtime, "boot_check", lambda: None)
    monkeypatch.setattr(relay_selfhost, "main", dispatch)
    monkeypatch.setattr(service, "main", dispatch)
    arguments = ["relay", "serve", "--domain", "example.test"] if command == "relay" else ["service", "status"]
    monkeypatch.setattr(sys, "argv", ["kollab", *arguments])
    before = dict(os.environ)
    if outcome == "return":
        assert kollabor_cli_main.cli_main() == 7
    else:
        with pytest.raises(SystemExit if outcome == "exit" else RuntimeError):
            kollabor_cli_main.cli_main()

    assert dict(os.environ) == before
    assert seen == [isolated_env / ".kollab-dev/.kollab" / ("relay/example.test" if command == "relay" else "")]
    persona = rosters.find_persona("crew/ana-maria", project)
    assert persona is not None and persona.display_name == "Ana Maria"


def test_preparation_preserves_dev_credentials_on_reentry(isolated_env):
    os.environ["KOLLAB_RUNTIME_CHANNEL"] = "dev"
    config_utils.prepare_runtime_environment()
    prepared = dict(os.environ)
    config_utils.prepare_runtime_environment()
    assert dict(os.environ) == prepared
    assert config_utils.get_provider_env_value("OPENAI_API_KEY") == "dev-test-value"


def test_standalone_dev_relay_needs_only_the_packaged_path_resolver(artifact_tree):
    home = artifact_tree.parent / "home"
    home.mkdir()
    script = """
import os, pathlib, sys
sys.path.extend([str(pathlib.Path.cwd()), SITE_PACKAGES])
import kollabor_cli_main
from plugins.hub import relay_selfhost
from plugins.hub.dns.discovery import normalize_target
before = dict(os.environ)
relay_selfhost.main = lambda args: relay_selfhost.default_state_dir(normalize_target('example.test'))
sys.argv = ['kollab', 'relay', 'serve', '--domain', 'example.test']
state = kollabor_cli_main.cli_main()
assert state == pathlib.Path(before['HOME']) / '.kollab-dev/.kollab/relay/example.test', state
assert dict(os.environ) == before
assert not any(name.startswith(('kollabor_ai', 'kollabor_config', 'kollabor_agent')) for name in sys.modules)
""".replace("SITE_PACKAGES", repr(sysconfig.get_path("purelib")))
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", script],
        cwd=artifact_tree,
        env={
            "HOME": str(home),
            "USERPROFILE": str(home),
            "KOLLAB_RUNTIME_CHANNEL": "dev",
            "KOLLAB_NO_KEYRING": "1",
            "MARCO_HOOKS_OFF": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
