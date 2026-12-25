"""A committed provider cleanup remains successful after snapshot bookkeeping fails."""

import json
from types import SimpleNamespace

from kollabor.panels import providers
from kollabor_config.service import ConfigService


class Profiles:
    active_profile_name = None

    def __init__(self):
        self.profile = SimpleNamespace(
            name="conn", provider="openai", is_provisioned=False
        )

    def get_profile(self, name):
        return self.profile if name == "conn" else None

    def remove_profile(self, name):
        self.profile = None
        return True

    def add_profile(self, profile, save_to_config=False):
        self.profile = profile
        return True


class Loadouts:
    def __init__(self, *args, **kwargs):
        pass

    def list_loadouts(self):
        return [SimpleNamespace(name="Selected", implicit=False, provider_profile="conn")]

    def get(self, name):
        return None


def test_provider_removal_is_successful_when_post_write_snapshot_fails(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(providers, "LoadoutManager", Loadouts)
    config_path = tmp_path / "config.json"
    config = ConfigService(config_path, initialize=False)
    config.config_manager.config = {
        "kollabor": {
            "llm": {
                "profiles": {"conn": {"provider": "openai"}},
                "loadouts": {
                    "Selected": {"provider_profile": "conn", "model": "model-a"}
                },
                "jobs": {"default": {"use": "Selected"}},
            }
        }
    }
    monkeypatch.setattr(config.config_loader, "_record_file_snapshot", lambda path: False)
    profile_manager = Profiles()

    removed = providers.remove_provider(
        config, profile_manager, "conn", confirm=True
    )

    assert removed == ["Selected"]
    assert profile_manager.get_profile("conn") is None
    saved = json.loads(config_path.read_text())
    assert saved["kollabor"]["llm"]["profiles"] == {}
    assert saved["kollabor"]["llm"]["loadouts"] == {}
    assert saved["kollabor"]["llm"]["jobs"]["default"]["use"] == ""
