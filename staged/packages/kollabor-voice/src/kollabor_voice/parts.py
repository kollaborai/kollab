"""What voice needs on this computer: its support, and the engines that are picked to hear and to speak (#3004)."""

from __future__ import annotations

from .control import manifest


def vibevoice_files(preferences: dict) -> dict[str, dict]:
    """The code, the tokenizer, the model and one voice. A person's own model or voice is on this computer already."""
    spec = manifest()["tts"]["vibevoice"]
    bundles = dict(spec["bundles"])
    if preferences["vibevoice_model"] != spec["model"]:
        del bundles["vibevoice"]
    if not preferences["vibevoice_prompt"]:
        voice = spec["voices"][preferences["vibevoice_voice"]]
        bundles["vibevoice-prompts"] = {
            "revision": spec["revision"],
            "base_url": spec["preset_base_url"],
            "files": [voice],
        }
    return bundles


def setup_parts(preferences: dict) -> dict[str, tuple[dict | None, dict[str, dict]]]:
    """For each part, its packages (a manifest entry with "runtime") and its files, as bundles for ensure_models."""
    spec = manifest()
    parakeet, vibevoice = spec["stt"]["parakeet"], spec["tts"]["vibevoice"]
    hearing = {
        "whisper": (None, {"whisper-base": spec["bundles"]["whisper-base"]}),
        "parakeet": (parakeet, {"parakeet-v3": parakeet["bundle"]}),
    }
    speaking = {
        "kokoro": (None, {"kokoro": spec["bundles"]["kokoro"]}),
        "vibevoice": (vibevoice, vibevoice_files(preferences)),
    }
    return {
        "support": (spec, {}),
        "hearing": hearing[preferences["stt_engine"]],
        "speaking": speaking[preferences["tts_engine"]],
    }
