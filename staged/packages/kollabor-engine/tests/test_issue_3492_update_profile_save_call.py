from kollabor_ai import LLMProfile, ProfileManager


def test_update_without_rename_keeps_one_argument_save_call():
    manager = ProfileManager.__new__(ProfileManager)
    manager._profiles = {
        "work": LLMProfile(
            name="work", provider="openai", model="gpt-4", description="before"
        )
    }
    manager._invalid_profile_errors = {}
    manager._active_profile_name = "default"
    manager._pending_active_profile = None
    saved = []

    def save(profile):
        saved.append(profile)
        return True

    manager.save_profile_values_to_config = save

    assert manager.update_profile("work", description="after", save_to_config=True)
    assert len(saved) == 1
    assert saved[0].description == "after"
