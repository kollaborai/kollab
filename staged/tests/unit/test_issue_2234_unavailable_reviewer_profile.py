from types import SimpleNamespace

from kollabor.goals.reviewer import resolve_reviewer_profile


def test_missing_configured_reviewer_profile_does_not_fall_back_to_active():
    active = SimpleNamespace(to_dict=lambda: {"model": "active-model"})
    manager = SimpleNamespace(get_profile=lambda _name: None, get_active_profile=lambda: active)

    assert resolve_reviewer_profile(
        {"goals.reviewer_profile": "deleted-profile"}, manager
    ) is None
