"""Provider removal must not persist dependent cleanup before deletion succeeds."""

from types import SimpleNamespace

from kollabor.panels.providers import remove_provider


class Config:
    def __init__(self):
        self.values = {
            "kollabor": {
                "llm": {
                    "profiles": {"conn": {"provider": "openai"}},
                    "loadouts": {"Model": {"provider_profile": "conn", "model": "m"}},
                    "jobs": {"default": {"use": "Model"}},
                }
            }
        }
        self.saves = 0

    def get(self, key, default=None):
        current = self.values
        for part in key.split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    def save_keys(self, changes):
        self.saves += 1
        if self.saves == 2:
            return False
        for key, value in changes.items():
            current = self.values
            parts = key.split(".")
            for part in parts[:-1]:
                current = current.setdefault(part, {})
            current[parts[-1]] = value
        return True


class Profiles:
    active_profile_name = None

    def __init__(self):
        self.profile = SimpleNamespace(name="conn", provider="openai")
        self.remove_calls = []

    def get_profile(self, name):
        return self.profile if name == "conn" else None

    def remove_profile(self, name):
        self.remove_calls.append(name)
        return False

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


def test_rejected_profile_delete_does_not_persist_dependent_cleanup(monkeypatch):
    import kollabor.panels.providers as panel

    monkeypatch.setattr(panel, "LoadoutManager", Loadouts)
    config, profiles = Config(), Profiles()

    assert callable(getattr(profiles, "remove_profile", None))
    assert callable(getattr(profiles, "add_profile", None))

    assert remove_provider(config, profiles, "conn", confirm=True) == []

    assert profiles.remove_calls == ["conn"]
    assert config.saves == 0
    assert config.get("kollabor.llm.loadouts") == {
        "Model": {"provider_profile": "conn", "model": "m"}
    }
    assert config.get("kollabor.llm.jobs.default.use") == "Model"
    assert config.get("kollabor.llm.profiles") == {"conn": {"provider": "openai"}}
