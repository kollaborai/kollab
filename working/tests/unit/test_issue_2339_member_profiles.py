"""CLI and OrgLauncher per-member Profile selection (#2339)."""

import asyncio
from types import SimpleNamespace

import pytest

import kollabor_ai
from kollabor import cli
from plugins.hub import rosters
from plugins.hub.org_launcher import OrgLauncher


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(rosters, "get_config_directory", lambda: tmp_path / "home" / ".kollab")
    return tmp_path


def test_org_cli_parses_and_forwards_repeatable_member_profiles():
    args = cli.parse_arguments(
        plugin_classes=[],
        argv=[
            "--hub", "org", "marketing", "plan", "the", "launch",
            "--member-profile", "campaign-lead=Opus Max",
            "--member-profile", "copywriter=Haiku Fast",
        ],
    )

    assert cli._hub_args_with_org_options(args) == [
        "org", "marketing", "plan", "the", "launch",
        "--member-profile", "campaign-lead=Opus Max",
        "--member-profile", "copywriter=Haiku Fast",
    ]


def test_org_launcher_passes_each_members_selected_profile(home, monkeypatch):
    launched = []
    monkeypatch.setattr(OrgLauncher, "_launch_agent", lambda self, *args: launched.append(args))
    monkeypatch.setattr(OrgLauncher, "_online", lambda self: set())
    monkeypatch.setattr(OrgLauncher, "_wait_online", lambda self, name: True)

    launch = OrgLauncher(str(home)).launch_org(
        "marketing",
        member_profiles={"campaign-lead": "Opus Max", "copywriter": "Haiku Fast"},
    )

    assert launch.started
    assert {args[0].split("/")[-1]: args[4] for args in launched} == {
        "campaign-lead": "Opus Max",
        "brand-strategist": "",
        "copywriter": "Haiku Fast",
        "growth-analyst": "",
        "social-lead": "",
        "content-editor": "",
    }


def test_org_cli_rejects_malformed_member_profile_with_exit_two(capsys, monkeypatch):
    monkeypatch.setattr(cli, "_apply_hub_project_scope_from_config", lambda: None)
    with pytest.raises(SystemExit) as result:
        asyncio.run(cli._handle_cli_hub(["org", "marketing", "--member-profile", "bad-value"]))

    assert result.value.code == 2
    assert "bad-value" in capsys.readouterr().err


def test_org_cli_rejects_unknown_member_and_profile(home, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_apply_hub_project_scope_from_config", lambda: None)
    monkeypatch.setattr(rosters, "get_config_directory", lambda: home / ".kollab")

    for selection, expected in (
        ("ghost=Haiku", "ghost"),
        ("campaign-lead=No Such Profile", "No Such Profile"),
    ):
        with pytest.raises(SystemExit) as result:
            asyncio.run(
                cli._handle_cli_hub(
                    ["org", "marketing", "--member-profile", selection]
                )
            )
        assert result.value.code == 2
        assert expected in capsys.readouterr().err


def test_org_cli_accepts_loadout_name(home, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_apply_hub_project_scope_from_config", lambda: None)
    monkeypatch.setattr(rosters, "get_config_directory", lambda: home / ".kollab")

    class Profiles:
        active_profile_name = "active"

        def __init__(self, local_folder=None):
            pass

        def get_profile(self, name):
            return object() if name == "provider" else None

    class Loadouts:
        def __init__(self, profile_manager, config=None):
            pass

        def get(self, name):
            return SimpleNamespace(provider_profile="provider") if name == "Opus Max" else None

    monkeypatch.setattr(kollabor_ai, "ProfileManager", Profiles)
    monkeypatch.setattr(kollabor_ai.loadout_manager, "LoadoutManager", Loadouts)
    forwarded = []

    def launch_org(self, name, **kwargs):
        forwarded.append((name, kwargs))
        return SimpleNamespace(started=["campaign-lead"], failed=[], notes=lambda *_: [])

    monkeypatch.setattr(OrgLauncher, "launch_org", launch_org)
    asyncio.run(
        cli._handle_cli_hub(
            ["org", "marketing", "--member-profile", "campaign-lead=Opus Max"]
        )
    )

    assert forwarded[0][1]["member_profiles"] == {"campaign-lead": "Opus Max"}
    assert "launched 1 agent" in capsys.readouterr().out
