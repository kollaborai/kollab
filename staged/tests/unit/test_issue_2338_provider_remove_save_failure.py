"""A failed cleanup write must leave a provider available in memory."""

from types import SimpleNamespace

from kollabor.panels import providers as panel


class Config:
    def __init__(self):
        self.values = {
            "kollabor": {
                "llm": {
                    "profiles": {"conn": {"provider": "openai"}},
                    "loadouts": {"Model": {"provider_profile": "conn", "model": "m"}},
                }
            }
        }

    def get(self, key, default=None):
        current = self.values
        for part in key.split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    def save_keys(self, changes):
        return False


class Profiles:
    active_profile_name = None

    def __init__(self):
        self.profile = SimpleNamespace(name="conn", provider="openai")

    def get_profile(self, name):
        return self.profile if self.profile and name == "conn" else None

    def remove_profile(self, name):
        if self.profile is None or name != self.profile.name:
            return False
        self.profile = None
        return True

    def add_profile(self, profile, save_to_config=False):
        if self.profile is not None:
            return False
        self.profile = profile
        return True


class Loadouts:
    def __init__(self, profile_manager, config=None):
        pass

    def list_loadouts(self):
        return [SimpleNamespace(name="Model", implicit=False, provider_profile="conn")]

    def get(self, name):
        return None


def test_failed_cleanup_write_restores_removed_provider(monkeypatch):
    monkeypatch.setattr(panel, "LoadoutManager", Loadouts)
    config, profiles = Config(), Profiles()

    assert panel.remove_provider(config, profiles, "conn", confirm=True) == []

    assert profiles.get_profile("conn") is not None
    assert config.get("kollabor.llm.profiles") == {"conn": {"provider": "openai"}}
    assert config.get("kollabor.llm.loadouts") == {
        "Model": {"provider_profile": "conn", "model": "m"}
    }
