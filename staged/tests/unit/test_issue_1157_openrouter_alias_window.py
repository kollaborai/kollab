"""OpenRouter ~alias ids resolve their context window from the registry (#1157)."""

from kollabor_ai import model_registry


def test_openrouter_tilde_alias_resolves_the_glm_latest_window(monkeypatch):
    monkeypatch.setattr(model_registry, "_REGISTRY", None)

    assert (
        model_registry.resolve_context_window("~z-ai/glm-latest", "openrouter")
        == 1048576
    )
