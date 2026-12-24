from types import SimpleNamespace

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


def test_session_response_carries_the_daemons_override_source(monkeypatch):
    from kollabor_engine.routes.sessions import apply_profile_mirror
    from kollabor_engine.session import EngineSession

    import kollabor_ai
    from kollabor.state.snapshots import ProfileSnapshot

    profile = SimpleNamespace(
        name="openai-oauth", model="gpt-6-luna", provider="openai", effort="high"
    )
    monkeypatch.setattr(
        kollabor_ai,
        "ProfileManager",
        lambda: SimpleNamespace(get_profile=lambda name: profile),
    )
    session = EngineSession(session_id="s1", profile=profile)
    snapshot = ProfileSnapshot(
        name="openai-oauth",
        model="gpt-5.4",
        provider="openai",
        effort="low",
        model_override_env="KOLLAB_OPENAI_OAUTH_MODEL",
        effort_override_env="KOLLAB_EFFORT",
    )

    apply_profile_mirror(
        session,
        "openai-oauth",
        snapshot.model,
        snapshot.effort,
        snapshot=snapshot,
    )

    reported = session.to_dict()
    assert reported["model_override_env"] == "KOLLAB_OPENAI_OAUTH_MODEL"
    assert reported["effort_override_env"] == "KOLLAB_EFFORT"


def test_unusable_environment_effort_is_not_reported_as_the_effective_source(
    monkeypatch,
):
    profile = LLMProfile(
        name="openai-oauth",
        provider="openai_responses",
        model="gpt-6-luna",
        effort="high",
    )
    state = LocalStateService(llm_service=None, profile_manager=None)
    monkeypatch.setenv("KOLLAB_EFFORT", "not-an-effort")

    snapshot = state._profile_to_snapshot(profile)

    assert snapshot.effort == ""
    assert snapshot.effort_override_env == ""
