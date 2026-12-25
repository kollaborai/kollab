"""A profile made from KOLLAB_<NAME>_* variables can use Azure OpenAI (#3446)."""

from kollabor_ai.profile_manager import ProfileManager
from kollabor_ai.providers.registry import create_config_from_profile


def _profile_from_env(monkeypatch, stored=None, **fields):
    mgr = ProfileManager.__new__(ProfileManager)  # skip config I/O
    mgr._profiles = {"azure": stored} if stored else {}
    for field, value in fields.items():
        monkeypatch.setenv(f"KOLLAB_AZURE_{field}", value)
    assert mgr._try_create_profile_from_env("azure") is True
    return mgr._profiles["azure"]


def test_endpoint_version_and_deployment_reach_the_provider(monkeypatch):
    profile = _profile_from_env(
        monkeypatch,
        PROVIDER="azure_openai",
        API_KEY="0123456789abcdef" * 2,
        MODEL="gpt-5.4",
        AZURE_ENDPOINT="https://your-resource.openai.azure.com",
        API_VERSION="2025-01-01-preview",
        DEPLOYMENT_ID="my-deployment",
    )

    config = create_config_from_profile(profile.to_dict())
    assert config.azure_endpoint == "https://your-resource.openai.azure.com"
    assert config.api_version == "2025-01-01-preview"
    assert config.deployment_id == "my-deployment"


def test_only_the_endpoint_is_needed(monkeypatch):
    profile = _profile_from_env(
        monkeypatch,
        PROVIDER="azure_openai",
        API_KEY="0123456789abcdef" * 2,
        MODEL="gpt-5.4",
        AZURE_ENDPOINT="https://your-resource.openai.azure.com",
    )

    config = create_config_from_profile(profile.to_dict())
    assert config.azure_endpoint == "https://your-resource.openai.azure.com"


def test_a_stored_profile_keeps_the_fields_no_variable_names(monkeypatch):
    stored = _profile_from_env(
        monkeypatch,
        PROVIDER="azure_openai",
        API_KEY="0123456789abcdef" * 2,
        MODEL="gpt-5.4",
        AZURE_ENDPOINT="https://first.openai.azure.com",
        DEPLOYMENT_ID="my-deployment",
    )
    monkeypatch.delenv("KOLLAB_AZURE_DEPLOYMENT_ID")

    profile = _profile_from_env(
        monkeypatch, stored, AZURE_ENDPOINT="https://second.openai.azure.com"
    )
    assert profile.azure_endpoint == "https://second.openai.azure.com"
    assert profile.deployment_id == "my-deployment"
