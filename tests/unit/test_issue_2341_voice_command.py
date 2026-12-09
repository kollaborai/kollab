"""The Voice fallback notice offers a usable terminal command (#2341)."""

from types import SimpleNamespace

import pytest

from kollabor.commands.system_commands.handlers.loadout import LoadoutCommandHandler
from kollabor_events.models import SlashCommand
from kollabor_ai.jobs import get_jobs


class Config:
    def __init__(self):
        self.values = {
            "kollabor": {
                "llm": {
                    "jobs": {
                        "default": {"use": "Chat"},
                        "voice": {"use": "Old Voice"},
                    }
                }
            }
        }

    def get(self, key, default=None):
        value = self.values
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value

    def save_keys(self, changes, save_target=None):
        for key, value in changes.items():
            node = self.values
            parts = key.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
        return True


class Manager:
    def __init__(self):
        self.profiles = {
            "Chat": SimpleNamespace(name="Chat", provider_profile="chat", model="chat-model"),
            "New Voice": SimpleNamespace(
                name="New Voice", provider_profile="voice", model="voice-model"
            ),
            "Harness Voice": SimpleNamespace(
                name="Harness Voice", provider_profile="harness", model="harness-model"
            ),
        }

    def resolve(self, query):
        return self.profiles.get(query), []

    def list_loadouts(self):
        return list(self.profiles.values())


class ProfileManager:
    def get_profile(self, name):
        return SimpleNamespace(provider="acp") if name == "harness" else SimpleNamespace(provider="openai")


def handler():
    config = Config()
    services = {"profile_manager": ProfileManager(), "config_manager": config}
    instance = LoadoutCommandHandler(
        None,
        SimpleNamespace(get_service=services.get),
    )
    instance._get_manager = lambda: Manager()
    return instance, config


@pytest.mark.asyncio
async def test_profiles_voice_sets_voice_job_and_preserves_default():
    command_handler, config = handler()

    result = await command_handler.handle_profiles(
        SlashCommand(name="profiles", args=["voice", "New", "Voice"])
    )

    assert result.success
    assert result.message == "Voice: New Voice."
    assert get_jobs(config)["voice"].use == "New Voice"
    assert get_jobs(config)["default"].use == "Chat"


@pytest.mark.asyncio
async def test_profiles_voice_refuses_harness_without_changing_jobs():
    command_handler, config = handler()
    before = config.get("kollabor.llm.jobs")

    result = await command_handler.handle_profiles(
        SlashCommand(name="profiles", args=["voice", "Harness", "Voice"])
    )

    assert not result.success
    assert result.message == "Voice needs a direct connection"
    assert config.get("kollabor.llm.jobs") == before


@pytest.mark.asyncio
async def test_profiles_voice_unknown_profile_is_reported():
    command_handler, _ = handler()

    result = await command_handler.handle_profiles(
        SlashCommand(name="profiles", args=["voice", "Missing"])
    )

    assert not result.success
    assert result.message == "No Profile matching 'Missing'."


@pytest.mark.asyncio
async def test_profiles_default_still_sets_default_job():
    command_handler, config = handler()

    result = await command_handler.handle_profiles(
        SlashCommand(name="profiles", args=["default", "New", "Voice"])
    )

    assert result.success
    assert result.message == "Default: New Voice."
    assert get_jobs(config)["default"].use == "New Voice"
    assert get_jobs(config)["voice"].use == "Old Voice"


@pytest.mark.asyncio
async def test_profiles_voice_without_name_lists_choices_and_help():
    command_handler, _ = handler()

    result = await command_handler.handle_profiles(
        SlashCommand(name="profiles", args=["voice"])
    )

    assert result.success
    assert "Choose a Profile for the Voice job:" in result.message
    assert "Use: /profiles voice <name>" in result.message
