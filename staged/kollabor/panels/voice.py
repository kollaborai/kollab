"""Device voice preferences shared by the terminal and web settings."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

from kollabor_voice.bootstrap import prepared_runtime_python
from kollabor_voice.control import service_root
from kollabor_voice.speech_settings import (
    KOKORO_VOICES,
    MAX_CONTEXT_LINES,
    STT_ENGINES,
    TTS_ENGINES,
    available_stt_engines,
    speech_errors,
)
from kollabor_voice.speech_settings import (
    load_speech_preferences as load_preferences,
)

from kollabor_ai.prompt_overrides import get_overrides_dir
from kollabor_config.config_utils import get_global_config_path

from .base import (
    PanelError,
    display_path,
    error_result,
    make_field,
    make_poll,
    ok_result,
    unknown_action,
)
from .config import apply_config_changes, validate_config_changes

TITLE = "Voice Configuration"

# Voice Prompt rows (#295) live in the engine's prompt store and config.
PROMPT_FIELDS = ("voice_prompt", "voice_personality", "voice_reasoning")
PERSONALITY_LABELS = {
    "max_gen_z": "Max Gen Z",
    "neutral": "Neutral",
    "professional": "Professional",
}
REASONING_LABELS = {"off": "Off (Fastest)", "low": "Low"}
VOICEPRINT_ACTIONS = (
    "record_voiceprint",
    "voiceprint_progress",
    "cancel_voiceprint",
    "delete_voiceprint",
)
# No config service (a bare test bus): show the defaults, never open the real file.
_DEFAULTS_ONLY = SimpleNamespace(get=lambda key, default=None: default)


def voice_plugin(ctx):
    bus = getattr(ctx, "_event_bus", None)
    plugin = bus.get_service("voice_plugin") if bus else None
    if plugin is None:
        raise PanelError(
            "Voice plugin is unavailable; restart Kollab after updating", status=503
        )
    return plugin


def setup_status() -> str:
    from kollabor_voice.client import VoiceClient

    if prepared_runtime_python():
        return "Installed"
    if VoiceClient().setup_status().get("state") == "installing":
        return "Installing now"
    return "Not installed yet"


def _llm_handle(ctx, plugin):
    """The profile manager (loadout listing) and config service, or Nones.

    The web panel ctx carries them directly; the terminal /voice config view
    reaches the same objects through the event bus's llm_service.
    """
    profile_manager = getattr(ctx, "_profile_manager", None)
    config_service = getattr(getattr(ctx, "_llm_service", None), "config", None)
    if profile_manager is None or config_service is None:
        bus = getattr(ctx, "_event_bus", None) or getattr(plugin, "_event_bus", None)
        service = bus.get_service("llm_service") if bus is not None else None
        profile_manager = profile_manager or getattr(service, "profile_manager", None)
        config_service = config_service or getattr(service, "config", None)
    return profile_manager, config_service


def _quick_model_choices(ctx, plugin):
    """Quick Model options: Same as Chat, then every loadout across providers.

    The same list /llm shows: explicit loadouts, then each configured
    provider's models (registry plus cached live catalog — how an OpenRouter
    fast model appears). A saved name that no longer resolves stays listed so
    the current value is never hidden.
    """
    profile_manager, config_service = _llm_handle(ctx, plugin)
    current = ""
    labels = {"": "Same as Chat"}
    agents: set[str] = set()
    if config_service is not None:
        from kollabor_ai.jobs import get_jobs

        current = get_jobs(config_service)["voice"].use
    if profile_manager is not None:
        from kollabor_ai.loadout_manager import LoadoutManager

        for loadout in LoadoutManager(profile_manager, config_service).list_loadouts():
            profile = profile_manager.get_profile(loadout.provider_profile)
            if profile is not None and profile.get_provider() == "acp":
                agents.add(loadout.name)  # an agent CLI cannot answer one voice turn
                continue
            labels.setdefault(
                loadout.name, f"{loadout.name} · {loadout.provider_profile}"
            )
    if current in agents:
        current = ""  # the voice turn ignores it, so the panel shows what runs
    if current and current not in labels:
        labels[current] = f"{current} · missing provider profile"
    return current, list(labels), labels


def _prompt_settings(config_service):
    """The engine's voice prompt settings over this daemon's config: one store."""
    from kollabor_engine.voice_settings import VoiceSettingsService

    return VoiceSettingsService(config=config_service or _DEFAULTS_ONLY)


def _save_prompt(config_service, changes: dict) -> dict[str, str]:
    """Save the Voice Prompt rows; ``{path: reason}`` for each one refused."""
    from kollabor_engine.voice_runtime_host import RuntimeHostError
    from kollabor_engine.voice_settings import PREFIX

    if config_service is None:
        return {path: "configuration is not available" for path in changes}
    settings = _prompt_settings(config_service)
    refused: dict[str, str] = {}
    if "voice_prompt" in changes or "voice_personality" in changes:
        current = settings.get_prompt(None)
        try:
            settings.update_prompt(
                None,
                {
                    "text": changes.get("voice_prompt", current["text"]),
                    "personality": changes.get(
                        "voice_personality", current["personality"]
                    ),
                },
            )
        except (RuntimeHostError, OSError) as exc:
            for path in ("voice_prompt", "voice_personality"):
                if path in changes:
                    refused[path] = str(exc)
    if "voice_reasoning" in changes and not apply_config_changes(
        config_service, {PREFIX + "reasoning": changes["voice_reasoning"]}, "global"
    ):
        refused["voice_reasoning"] = "could not be saved to ~/.kollab/config.json"
    return refused


def voice_sections(plugin, live=None, ctx=None) -> list[dict]:
    """One field definition for both interfaces and both speech engines."""
    preferences = load_preferences()
    state = {**plugin.status(), **(live or {})}
    from kollabor_voice.control import manifest

    speech = state.get("speech", {})
    transcription = state.get("transcription", {})
    engines = available_stt_engines()
    quick_model, quick_options, quick_labels = _quick_model_choices(ctx, plugin)
    _, config_service = _llm_handle(ctx, plugin)
    prompt_settings = _prompt_settings(config_service)
    prompt = prompt_settings.get_prompt(None)
    return [
        {
            "id": "setup",
            "title": "Voice Setup",
            "open": True,  # what a new user looks for first
            "fields": [
                make_field(
                    "voice_setup",
                    "label",
                    "Status",
                    value=setup_status(),
                    help=(
                        "Voice sets itself up the first time you turn it on with the microphone "
                        "button in a chat. That first start installs voice support and downloads "
                        "the selected models, which takes a few minutes."
                    ),
                ),
            ],
        },
        {
            "id": "preferences",
            "title": "Voice Preferences",
            "fields": [
                make_field(
                    "context_lines",
                    "spinbox",
                    "Transcript Context",
                    value=preferences["context_lines"],
                    min_value=1,
                    max_value=MAX_CONTEXT_LINES,
                    step=1,
                    help="Previous microphone transcript lines sent to the agent with each new utterance (1–50).",
                ),
                make_field(
                    "quick_model",
                    "dropdown",
                    "Quick Model",
                    save_path=display_path(get_global_config_path()),
                    value=quick_model,
                    options=quick_options,
                    option_labels=quick_labels,
                    help=(
                        "Answers when you talk; typed messages use this chat's model. "
                        "Saved in ~/.kollab/config.json."
                    ),
                ),
            ],
        },
        {
            "id": "prompt",
            "title": "Voice Prompt",
            "fields": [
                make_field(
                    "voice_prompt",
                    "textarea",
                    "Instructions",
                    save_path=display_path(
                        get_overrides_dir() / "voice" / "default.md"
                    ),
                    value=prompt["text"],
                    help=(
                        "Added to the instructions of every spoken reply. Typed "
                        "messages never see it. Clear it to go back to the default."
                    ),
                ),
                make_field(
                    "voice_personality",
                    "dropdown",
                    "Personality",
                    save_path=display_path(get_global_config_path()),
                    value=prompt["personality"],
                    options=list(PERSONALITY_LABELS),
                    option_labels=PERSONALITY_LABELS,
                    help=(
                        "How spoken replies sound: Max Gen Z, Neutral or "
                        "Professional. Saved in ~/.kollab/config.json."
                    ),
                ),
                make_field(
                    "voice_reasoning",
                    "dropdown",
                    "Reasoning",
                    save_path=display_path(get_global_config_path()),
                    value=prompt_settings.reasoning(),
                    options=list(REASONING_LABELS),
                    option_labels=REASONING_LABELS,
                    help=(
                        "Spoken replies think less so they come back fast. Off is "
                        "fastest; Low thinks a little first. Typed messages keep this "
                        "chat's own effort."
                    ),
                ),
            ],
        },
        {
            "id": "engines",
            "title": "Audio and Device",
            "fields": [
                make_field(
                    "stt_engine",
                    "dropdown",
                    "Transcription Engine",
                    value=preferences["stt_engine"],
                    options=list(engines),
                    option_labels=engines,
                    help=(
                        "Local speech recognition. Parakeet v3 needs an Apple silicon "
                        "Mac and downloads 2.5 GB once; Whisper Base transcribes "
                        "until it is ready."
                        if "parakeet" in engines
                        else "Local speech recognition with Whisper Base."
                    ),
                    group="Engines",
                ),
                make_field(
                    "tts_engine",
                    "dropdown",
                    "Speech Engine",
                    value=preferences["tts_engine"],
                    options=list(TTS_ENGINES),
                    option_labels=TTS_ENGINES,
                    help=(
                        "Local synthesis. Selecting VibeVoice prepares its isolated runtime "
                        "and warms the model in the background."
                    ),
                    group="Engines",
                ),
                make_field(
                    "kokoro_voice",
                    "dropdown",
                    "Kokoro Voice",
                    value=preferences["kokoro_voice"],
                    options=list(KOKORO_VOICES),
                    group="Kokoro",
                ),
                make_field(
                    "kokoro_speed",
                    "spinbox",
                    "Kokoro Speed",
                    value=preferences["kokoro_speed"],
                    min_value=0.5,
                    max_value=2.0,
                    step=0.1,
                    group="Kokoro",
                ),
                make_field(
                    "vibevoice_voice",
                    "dropdown",
                    "VibeVoice Voice",
                    value=preferences["vibevoice_voice"],
                    options=list(manifest()["tts"]["vibevoice"]["voices"]),
                    group="VibeVoice",
                ),
                make_field(
                    "vibevoice_prompt",
                    "text_input",
                    "Custom VibeVoice Prompt",
                    value=preferences["vibevoice_prompt"],
                    help=(
                        "Optional absolute path to your trusted cached .pt voice prompt. "
                        "Leave blank to use the selected preset."
                    ),
                    group="VibeVoice",
                ),
                make_field(
                    "vibevoice_model",
                    "text_input",
                    "VibeVoice Model",
                    value=preferences["vibevoice_model"],
                    help=(
                        "Microsoft VibeVoice-Realtime-0.5B or an existing absolute model directory. "
                        "The default model download is pinned."
                    ),
                    group="VibeVoice",
                ),
                make_field(
                    "vibevoice_device",
                    "dropdown",
                    "VibeVoice Device",
                    value=preferences["vibevoice_device"],
                    options=["auto", "mps", "cuda", "cpu"],
                    help="Auto uses Apple MPS or CUDA when available, otherwise CPU.",
                    group="VibeVoice",
                ),
                make_field(
                    "vibevoice_steps",
                    "spinbox",
                    "VibeVoice Diffusion Steps",
                    value=preferences["vibevoice_steps"],
                    min_value=1,
                    max_value=20,
                    step=1,
                    group="VibeVoice",
                ),
                make_field(
                    "vibevoice_cfg",
                    "spinbox",
                    "VibeVoice Guidance",
                    value=preferences["vibevoice_cfg"],
                    min_value=1.0,
                    max_value=3.0,
                    step=0.1,
                    group="VibeVoice",
                ),
                make_field(
                    "transcription_status",
                    "label",
                    "Transcription Readiness",
                    value=(
                        f"{STT_ENGINES.get(transcription.get('engine'), 'not loaded')}"
                        f" · {transcription.get('state', 'off')}"
                    ),
                    help=transcription.get("detail", ""),
                    group="Status and Device",
                ),
                make_field(
                    "speech_status",
                    "label",
                    "Speech Readiness",
                    value=(
                        f"{TTS_ENGINES.get(speech.get('engine'), speech.get('engine')) or 'not loaded'}"
                        f" · {speech.get('state', 'off')}"
                    ),
                    help=speech.get("detail", ""),
                    group="Status and Device",
                ),
                make_field(
                    "microphone",
                    "label",
                    "Microphone",
                    value=state.get("device") or "System default (not recording)",
                    help=(
                        "Voice captures and plays audio on the device running Kollab. "
                        "This panel does not start the microphone."
                    ),
                    group="Status and Device",
                ),
                make_field(
                    "voice_state",
                    "label",
                    "Voice State",
                    value=state.get("state", "off").replace("_", " ").title(),
                    help=(
                        "Turn voice on or off with the microphone button in a chat."
                    ),
                    group="Status and Device",
                ),
                make_field(
                    "preferences_path",
                    "label",
                    "Preferences File",
                    value=display_path(service_root() / "preferences.json"),
                    help="Saved for every chat on this device; independent of Project and Global configuration.",
                    group="Status and Device",
                ),
            ],
        },
        {
            "id": "filters",
            "title": "Echo and Speaker",
            "fields": [
                make_field(
                    "echo_cancellation",
                    "checkbox",
                    "Echo Cancellation",
                    value=preferences["echo_cancellation"],
                    help=(
                        "Removes voice's own speech from the microphone before "
                        "transcription. A TV, other people and other apps are kept."
                    ),
                ),
                make_field(
                    "speaker_gate",
                    "checkbox",
                    "Speaker Gate",
                    value=preferences["speaker_gate"],
                    help=(
                        "Only your voice reaches the agent. Other voices stay in "
                        "the transcript as context. Needs a voiceprint: record one below. "
                        "A voice conversation in the browser is not filtered yet."
                    ),
                ),
                make_field(
                    "speaker_threshold",
                    "spinbox",
                    "Speaker Threshold",
                    value=preferences["speaker_threshold"],
                    min_value=0.0,
                    max_value=1.0,
                    step=0.01,
                    help=(
                        "How close to your voiceprint a line must sound (0–1). Higher "
                        "keeps out more of the TV and more of you."
                    ),
                ),
                _voiceprint_field(plugin, state, preferences["speaker_gate"]),
            ],
        },
    ]


def _voiceprint_field(plugin, state: dict, gate_on: bool) -> dict:
    """The Voiceprint row and its buttons: Record, Record Again, Delete and Cancel (#3165)."""
    from plugins.voice_plugin import ENROLL_PASSAGE

    speaker = state.get("speaker") or {}
    enrollment = speaker.get("enrollment")
    text = voiceprint_text(speaker)
    cancel = [{"id": "cancel_voiceprint", "label": "Cancel"}]
    if enrollment and speaker.get("state") != "preparing":
        return make_field(
            "voiceprint",
            "label",
            "Voiceprint",
            value=text + (" · hearing you" if state.get("speech_active") else ""),
            progress=min(1.0, enrollment["seconds"] / enrollment["target"]),
            body=ENROLL_PASSAGE,
            help=(
                "Read this aloud, alone in a quiet room. It stops by itself. "
                "Nothing you read reaches the agent."
            ),
            actions=cancel,
        )
    if enrollment or getattr(plugin, "recording", False):
        # Voice is starting, or the speaker model downloads. An error here is retried.
        waiting = speaker.get("detail") if enrollment else state.get("error")
        if not waiting and not state.get("ready"):
            waiting = state.get("detail")
        return make_field(
            "voiceprint",
            "label",
            "Voiceprint",
            value=waiting or "Getting the microphone ready",
            help="The text to read aloud appears here when the recording starts.",
            actions=cancel,
        )
    saved = text != "None yet"
    help_text = (
        "Made from 30 seconds of you reading aloud. Only the voiceprint is kept, "
        "never the audio."
    )
    if setup_status() != "Installed":
        help_text += (
            " Voice is not installed yet: recording sets it up first, which takes a "
            "few minutes."
        )
    elif not getattr(plugin, "requested", False) and not state.get("owner"):
        help_text += " Voice is off: recording turns it on, and off again when it ends."
    actions = [
        {
            "id": "record_voiceprint",
            "label": "Record Again" if saved else "Record Voiceprint",
        }
    ]
    if saved:
        question = "This cannot be undone."
        if gate_on:
            question += " Speaker Gate lets every voice through until you record again."
        actions.append(
            {"id": "delete_voiceprint", "label": "Delete", "confirm": question}
        )
    return make_field(
        "voiceprint", "label", "Voiceprint", value=text, help=help_text, actions=actions
    )


def voiceprint_text(speaker: dict) -> str:
    enrollment, saved = speaker.get("enrollment"), speaker.get("voiceprint")
    if enrollment:
        return f"Recording: {enrollment['seconds']:.0f} of {enrollment['target']:.0f} seconds"
    if saved:
        return f"Saved from {saved['seconds']:.0f} seconds of speech"
    if "voiceprint" not in speaker and (service_root() / "voiceprint.json").exists():
        return "Saved"  # the voice service is not running to say more
    return "None yet"


class VoicePanel:
    name = "voice"
    kind = "form"

    async def describe(self, ctx: Any, params: dict[str, Any]) -> dict:
        from kollabor_voice.client import VoiceClient

        plugin, live = voice_plugin(ctx), None
        try:
            live = await VoiceClient().call("status")
        except OSError, TimeoutError, ValueError, RuntimeError:
            pass
        recording = getattr(plugin, "recording", False)
        if recording:
            plugin.recording_seen = time.monotonic()  # a screen is still looking at it
        poll = {}
        if recording or ((live or {}).get("speaker") or {}).get("enrollment"):
            poll = {"poll": make_poll("voiceprint_progress", every_s=1)}
        return {
            "panel": self.name,
            "kind": self.kind,
            "title": TITLE,
            "scope_note": "Saved for every chat on the device running Kollab. Saving does not enable the microphone.",
            "sections": voice_sections(plugin, live, ctx),
            "actions": [
                {"id": "save", "label": "Save for This Device", "targets": ["device"]}
            ],
            "save_targets": {
                "device": display_path(service_root() / "preferences.json")
            },
            **poll,
        }

    async def _voiceprint(self, ctx: Any, action: str) -> dict:
        plugin, message = voice_plugin(ctx), ""
        try:
            if action == "record_voiceprint":
                await plugin.record_voiceprint()
            elif action == "cancel_voiceprint":
                message = await plugin.cancel_voiceprint()
            elif action == "delete_voiceprint":
                message = await plugin.forget_voiceprint()
            else:  # voiceprint_progress: the open screen asks again while it records
                message = plugin.recording_outcome()
                if message and not load_preferences()["speaker_gate"]:
                    message += " Turn on Speaker Gate to use it."
        except (OSError, RuntimeError, ValueError) as exc:
            return error_result(str(exc), panel=await self.describe(ctx, {}))
        return ok_result(message, panel=await self.describe(ctx, {}))

    async def act(self, ctx: Any, action: str, payload: dict[str, Any]) -> dict:
        if action in VOICEPRINT_ACTIONS:
            return await self._voiceprint(ctx, action)
        if action != "save":
            raise unknown_action(self.name, action)
        if payload.get("target") != "device":
            raise PanelError("Voice preferences must be saved to this device")
        changes = payload.get("changes")
        if not isinstance(changes, dict) or not all(
            isinstance(path, str) for path in changes
        ):
            raise PanelError("changes must be an object keyed by setting name")
        current = await self.describe(ctx, {})
        fields = {f["path"]: f for s in current["sections"] for f in s["fields"]}
        errors = validate_config_changes(fields, changes)
        # JSON numeric controls may send 20.0. The persisted contract uses integers.
        changes = dict(changes)
        for key in ("context_lines", "vibevoice_steps"):
            if isinstance(changes.get(key), float) and changes[key].is_integer():
                changes[key] = int(changes[key])
        prompt_changes = {
            key: changes.pop(key) for key in PROMPT_FIELDS if key in changes
        }
        if not errors:
            errors.update(
                speech_errors({**load_preferences(), **changes}, check_files=True)
            )
        if errors:
            return error_result("Some voice settings were not saved", errors)
        # Quick Model selects the Voice job's Profile, not a speech preference.
        quick = changes.pop("quick_model", None)
        try:
            await voice_plugin(ctx).configure_voice(changes)
        except (OSError, ValueError) as exc:
            return error_result(f"Could not save voice settings: {exc}")
        # Rows kept outside preferences.json save last: a refusal names exactly the
        # rows that were not saved, and a refused speech save above saved none.
        if quick is not None or prompt_changes:
            _, config_service = _llm_handle(ctx, voice_plugin(ctx))
            refused = (
                _save_prompt(config_service, prompt_changes) if prompt_changes else {}
            )
            if quick is not None:
                if config_service is None:
                    refused["quick_model"] = "configuration is not available"
                else:
                    try:
                        from kollabor_ai.jobs import set_job

                        set_job(
                            config_service,
                            "voice",
                            use=str(quick or ""),
                            level="global",
                        )
                    except (RuntimeError, ValueError):
                        refused["quick_model"] = "configuration is not available"
            if refused:
                return error_result("Some voice settings were not saved", refused)
        return ok_result(
            "Voice settings saved for this device", panel=await self.describe(ctx, {})
        )


PANELS = {"voice": VoicePanel()}
