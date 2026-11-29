from kollabor.state.local import LocalStateService
from kollabor_ai.profile_manager import LLMProfile


def test_profile_snapshot_names_only_environment_overrides(monkeypatch):
    profile = LLMProfile(
        name="openai-oauth",
        provider="openai_responses",
        model="gpt-6-luna",
        effort="high",
    )
    state = LocalStateService(llm_service=None, profile_manager=None)

    monkeypatch.setenv("KOLLAB_OPENAI_OAUTH_MODEL", "gpt-5.4")
    monkeypatch.setenv("KOLLAB_EFFORT", "low")
    overridden = state._profile_to_snapshot(profile)

    assert overridden.model == "gpt-5.4"
    assert overridden.effort == "low"
    assert overridden.model_override_env == "KOLLAB_OPENAI_OAUTH_MODEL"
    assert overridden.effort_override_env == "KOLLAB_EFFORT"

    monkeypatch.delenv("KOLLAB_OPENAI_OAUTH_MODEL")
    monkeypatch.delenv("KOLLAB_EFFORT")
    unoverridden = state._profile_to_snapshot(profile)

    assert unoverridden.model == "gpt-6-luna"
    assert unoverridden.effort == "high"
    assert unoverridden.model_override_env == ""
    assert unoverridden.effort_override_env == ""
