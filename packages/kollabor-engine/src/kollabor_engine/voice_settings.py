"""How the agent talks in a voice talk, and who answers (docs/specs/voice-mode/livekit-web/contracts/config-prompt.md).

No second store: the values are global config keys under ``voice.livekit.*``
(``ConfigService.save_key``) and the instructions are a ``PromptOverrideStore`` file.
Which model answers is the Voice column of Settings > Providers. Nothing here touches a
normal chat's profile or system prompt: the note of voice mode carries it (#3506).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from .voice_runtime_host import RuntimeHostError

PREFIX = "voice.livekit."
PROMPT_BUNDLE = "voice"
MAX_PROMPT_BYTES = 32 * 1024
# The voice mode note holds the rules of speaking (kollabor/llm/voice_mode.py).
DEFAULT_PROMPT = "Say what you did, not how you did it."
PERSONALITY_LINES = {
    "casual": "Talk like a very online gen z friend: lowercase energy, slang, warm and fast.",
    "neutral": "Speak plainly and neutrally.",
    "professional": "Speak formally and precisely, like a professional assistant.",
}
REASONING = ("chat", "low", "off")  # "chat": the agent thinks as long as it does in its chat

Personality = Literal["casual", "neutral", "professional"]


class VoicePromptPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    personality: Personality


def invalid(message: str) -> RuntimeHostError:
    return RuntimeHostError("invalid_request", 400, message)


def parse_model(model: type[BaseModel], payload: Any) -> BaseModel:
    """Validate without echoing submitted values."""
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        fields = ", ".join(sorted({".".join(map(str, e["loc"])) or "body" for e in exc.errors()}))
        raise invalid(f"Invalid voice request: {fields}.") from None


def _default_profiles() -> Any:
    from kollabor_ai.profile_manager import ProfileManager

    return ProfileManager()


def _default_config() -> Any:
    """The shared configuration as it is now: other programs write the file too, an agent after each answer."""
    from kollabor_config.config_utils import get_global_config_path
    from kollabor_config.service import ConfigService

    config = ConfigService(get_global_config_path(), fast_mode=True, initialize=False)
    config.reload()
    return config


class VoiceSettingsService:
    def __init__(
        self,
        *,
        config: Any = None,
        profiles: Callable[[], Any] = _default_profiles,
        prompts: Any = None,
    ) -> None:
        self._config = config
        self._profiles = profiles
        self._prompts = prompts

    def read(self, path: str) -> Any:
        return self._cfg().get(path)

    def write(self, changes: dict[str, Any]) -> None:
        """Save several settings at once, so that nobody reads some of them without the others."""
        if not self._cfg().save_keys(changes, save_target="global"):
            raise RuntimeHostError("runtime_unavailable", 503, "Kollab could not save this.")

    # --- lazy collaborators (nothing opens a file at import) ---

    def _cfg(self) -> Any:
        return self._config or _default_config()

    def _store(self) -> Any:
        if self._prompts is None:
            from kollabor_ai.prompt_overrides import PromptOverrideStore

            self._prompts = PromptOverrideStore()
        return self._prompts

    def _choice(self, name: str, options: Any, default: str) -> str:
        """A saved choice, or the default when an older Kollab saved something else."""
        value = self._cfg().get(PREFIX + name, default)
        return value if value in options else default

    def _save(self, name: str, value: str) -> None:
        if not self._cfg().save_key(PREFIX + name, value, save_target="global"):
            raise RuntimeHostError("runtime_unavailable", 503, "Kollab could not save this.")

    # --- who answers ---

    def answering_profile(self, chats: Any = None) -> Any:
        """The provider profile that gets the words of a talk, as kollabor/llm/voice_turn.py picks it."""
        from kollabor_ai.jobs import resolve

        if getattr(chats, "provider", "") == "acp":
            return chats  # an agent CLI answers its own talks
        profiles = self._profiles()
        pick = resolve(self._cfg(), profiles, "voice")
        profile = profiles.get_profile(pick.provider_profile) if pick else None
        return chats if profile is None or profile.get_provider() == "acp" else profile

    def answers(self) -> dict[str, Any]:
        """Who answers a talk, and where the words go. `job`: the column of Providers that says so."""
        from kollabor_ai.jobs import get_jobs, resolve

        from .voice_control import llm_disclosure

        config = self._cfg()
        pick = resolve(config, self._profiles(), "voice")
        remote, host = llm_disclosure(self.answering_profile())
        job = "voice" if get_jobs(config)["voice"].use else "default"
        return {"with": pick.name if pick else None, "job": job, "remote": remote, "host": host}

    # --- which computer hears and speaks ---

    def runs_on(self) -> dict[str, str]:
        """The pick for all of the person's computers: `id` and `name`. Both are empty while Kollab picks (#904)."""
        saved = self._cfg().get("voice.runs_on")
        if not isinstance(saved, dict) or not all(isinstance(saved.get(key), str) for key in ("id", "name")):
            saved = {"id": "", "name": ""}
        return {key: saved[key] for key in ("id", "name")}

    def save_runs_on(self, choice: Any) -> None:
        if not isinstance(choice, dict) or set(choice) != {"id", "name"} or not all(
            isinstance(value, str) and len(value) <= 255 for value in choice.values()
        ):
            raise invalid("Pick one of your computers.")
        if not self._cfg().save_key("voice.runs_on", choice, save_target="global"):
            raise RuntimeHostError("runtime_unavailable", 503, "Kollab could not save this.")

    # --- how the agent talks ---

    @staticmethod
    def _prompt_key(agent_id: str | None) -> str:
        from kollabor_ai.prompt_overrides import is_valid_section_key

        if not agent_id:
            return "default"
        if is_valid_section_key(agent_id):
            return agent_id
        return "agent-" + hashlib.sha256(agent_id.encode()).hexdigest()[:16]

    def get_prompt(self, agent_id: str | None) -> dict[str, str]:
        store = self._store()
        text = store.get_override(PROMPT_BUNDLE, self._prompt_key(agent_id))
        if text is None and agent_id:
            # No prompt of its own: Settings > Voice > How It Talks (#295).
            text = store.get_override(PROMPT_BUNDLE, "default")
        return {
            "text": text if text is not None else DEFAULT_PROMPT,
            "personality": self._choice("personality", PERSONALITY_LINES, "casual"),
        }

    def update_prompt(self, agent_id: str | None, payload: Any) -> dict[str, str]:
        patch = parse_model(VoicePromptPatch, payload)
        if len(patch.text.encode()) > MAX_PROMPT_BYTES:
            raise invalid("Voice prompt is larger than 32 KiB.")
        key = self._prompt_key(agent_id)
        store = self._store()
        before = store.get_override(PROMPT_BUNDLE, key)
        if patch.text.strip() and patch.text != DEFAULT_PROMPT:
            store.save_override(PROMPT_BUNDLE, key, patch.text)
        else:
            store.delete_override(PROMPT_BUNDLE, key)
        try:
            self._save("personality", patch.personality)
        except RuntimeHostError:
            # Put the old text back, so a refused save changes nothing.
            if before is None:
                store.delete_override(PROMPT_BUNDLE, key)
            else:
                store.save_override(PROMPT_BUNDLE, key, before)
            raise
        return self.get_prompt(agent_id)

    def overlay(self, agent_id: str | None) -> str:
        """How the user wants the agent to talk, for the note that voice mode gives it."""
        prompt = self.get_prompt(agent_id)
        return f"{prompt['text']}\n{PERSONALITY_LINES[prompt['personality']]}"

    def prompt_revision(self, agent_id: str | None) -> str:
        return hashlib.sha256(self.overlay(agent_id).encode()).hexdigest()[:12]

    def reasoning(self) -> str:
        """How long the agent thinks in a talk: as in its chat (the default), low, or off."""
        return self._choice("reasoning", REASONING, "chat")

    def update_reasoning(self, value: str) -> None:
        if value not in REASONING:
            raise invalid("Thinking is chat, low or off.")
        self._save("reasoning", value)
