"""LoadoutManager.rename for issue #2663: move an explicit Profile and repoint its jobs in one save."""

from kollabor_ai.loadout_manager import LoadoutManager


class _Config:
    """Config fake with ConfigService's get() and save_keys() contract."""

    def __init__(self, values):
        self.values = values
        self.saves = []

    def get(self, path, default=None):
        node = self.values
        for segment in path.split("."):
            if not isinstance(node, dict) or segment not in node:
                return default
            node = node[segment]
        return node

    def save_keys(self, changes, save_target=None):
        self.saves.append(dict(changes))
        for path, value in changes.items():
            node = self.values
            segments = path.split(".")
            for segment in segments[:-1]:
                node = node.setdefault(segment, {})
            node[segments[-1]] = value
        return True


def _loadout(model):
    return {"provider_profile": "primary", "model": model, "effort": "", "description": ""}


def _base():
    return {
        "kollabor": {
            "llm": {
                "loadouts": {"Fast": _loadout("gpt-fast"), "Keep": _loadout("gpt-keep")},
                "jobs": {
                    "default": {"use": "Fast", "fallback": ""},
                    "voice": {"use": "", "fallback": "Fast"},
                    "utility": {"use": "Keep", "fallback": ""},
                },
            }
        }
    }


def _manager(values):
    config = _Config(values)
    return LoadoutManager(profile_manager=None, config=config), config


def _llm(config):
    return config.values["kollabor"]["llm"]


def test_rename_moves_the_entry_and_repoints_default_and_fallback_in_one_save():
    manager, config = _manager(_base())

    assert manager.rename("Fast", "gpt-5.6-luna") is True

    llm = _llm(config)
    assert set(llm["loadouts"]) == {"gpt-5.6-luna", "Keep"}
    assert llm["loadouts"]["gpt-5.6-luna"]["model"] == "gpt-fast"
    assert llm["jobs"]["default"]["use"] == "gpt-5.6-luna"
    assert llm["jobs"]["voice"]["fallback"] == "gpt-5.6-luna"
    assert llm["jobs"]["utility"]["use"] == "Keep"
    assert len(config.saves) == 1


def test_rename_refuses_a_name_another_profile_already_has():
    manager, config = _manager(_base())

    assert manager.rename("Fast", "Keep") is False

    assert config.saves == []
    assert set(_llm(config)["loadouts"]) == {"Fast", "Keep"}


def test_rename_refuses_a_missing_old_name():
    manager, config = _manager(_base())

    assert manager.rename("Nope", "Fresh") is False

    assert config.saves == []


def test_rename_refuses_an_empty_new_name():
    manager, config = _manager(_base())

    assert manager.rename("Fast", "   ") is False

    assert config.saves == []
