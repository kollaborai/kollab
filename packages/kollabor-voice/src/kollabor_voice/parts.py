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


# A part is its packages (a manifest entry with "runtime") and its files, as bundles for ensure_models.
Part = tuple[dict | None, dict[str, dict]]


def model_parts(preferences: dict) -> dict[str, Part]:
    """Every model that voice can use, picked or not."""
    spec = manifest()
    parakeet, vibevoice = spec["stt"]["parakeet"], spec["tts"]["vibevoice"]
    return {
        "parakeet": (parakeet, {"parakeet-v3": parakeet["bundle"]}),
        "whisper": (None, {"whisper-base": spec["bundles"]["whisper-base"]}),
        "vibevoice": (vibevoice, vibevoice_files(preferences)),
        "kokoro": (None, {"kokoro": spec["bundles"]["kokoro"]}),
        "match": (None, {"speaker": spec["speaker"]}),  # knows the person's voice, for Only My Voice
    }


def setup_parts(preferences: dict) -> dict[str, Part]:
    """What a talk needs: the support, and the two models that are picked. "match" comes with the first recording."""
    models = model_parts(preferences)
    return {
        "support": (manifest(), {}),
        "hearing": models[preferences["stt_engine"]],
        "speaking": models[preferences["tts_engine"]],
    }
