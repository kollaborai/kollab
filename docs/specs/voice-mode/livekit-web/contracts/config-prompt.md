# Voice settings and prompt: contract

Status: FROZEN FOR IMPLEMENTATION per the locked decisions in
[#295 comment](https://github.com/kollaborai/kollab/issues/295#issuecomment-6348343853), changed by the approved design
of [#3638](../../../issue-3638-voice-settings-page.md): the settings belong to the computer, and which model answers
is the Voice column of Settings > Providers.

## PURPOSE

Read and change what Settings > Voice shows, with no chat open and no agent asked, while reusing Kollab's profile,
config and prompt mechanisms. This module owns no second provider, profile or secret store.

## SIGNATURE

Every settings route answers with the whole `VoicePageState`, so a page never puts two answers together.

```text
GET    /voice/settings                -> VoicePageState
PUT    /voice/settings                JSON VoiceSettingsChanges -> VoicePageState
POST   /voice/models/{name}           JSON {use: boolean} -> VoicePageState
POST   /voice/own-voice?name=x.pt     the bytes of the file -> VoicePageState
DELETE /voice/own-voice               -> VoicePageState
POST   /voice/voiceprint              -> Reading; starts a recording and ends every talk
POST   /voice/voiceprint/sound        PCM, 16-bit, mono, 16 kHz, at most 64 KiB -> Reading
DELETE /voice/voiceprint/reading      -> {ok: true}; ends a recording
DELETE /voice/voiceprint              -> VoicePageState
GET    /voice/settings/prompt         -> VoicePrompt
PUT    /voice/settings/prompt         JSON VoicePrompt -> VoicePrompt
```

```text
VoicePageState = {
  computer: string,
  system: string,                       # what it runs on: "Darwin" is a Mac, "Linux", "Windows"
  here: boolean,                        # it is the computer of this Engine
  picked: boolean,                      # by the person, and not by Kollab
  away: string | null,                  # why it does not answer; then preferences, voices and models are missing
  server?: VoiceServer,                 # voice runs on this server; then they are missing too
  preferences: {
    stt_engine: "parakeet" | "whisper", tts_engine: "vibevoice" | "kokoro",
    vibevoice_voice: string, vibevoice_steps: 1..20, vibevoice_cfg: 1..3,
    kokoro_voice: string, kokoro_speed: 0.5..2,
    speaker_gate: boolean, speaker_threshold: 0..1, context_lines: 1..50
  },
  voices: {vibevoice: string[], kokoro: string[]},
  own_voice: string | null,             # the name of the file, never its path
  instructions: string,
  personality: Personality,
  reasoning: "chat" | "low" | "off",
  voiceprint: boolean,                  # there is one
  answers: {with: string | null, job: "voice" | "default", remote: boolean, host: string | null},
  models: {parakeet | whisper | vibevoice | kokoro | match: ModelState}
}
VoiceSettingsChanges = any of preferences except stt_engine and tts_engine, and instructions, personality, reasoning
ModelState = {state, problem, downloaded, total, use: boolean}   # as the setup: issue-2976-voice-setup-page.md
VoiceServer = {way: "api" | "websocket" | "livekit", address: string, speak_address: string, hearing_model: string,
               speaking_model: string, voice: string, host: string, company: boolean,
               has_key: boolean, has_secret: boolean}   # never the key itself: issue-3685-voice-on-a-server.md
Personality = "casual" | "neutral" | "professional"
VoicePrompt = {text: string, personality: Personality}
Reading = {state: "preparing" | "reading" | "done" | "stopped" | "error", detail: string,
           seconds?: number, target?: number}
```

Defaults: Parakeet v3 and VibeVoice on Apple silicon, Whisper Base and Kokoro elsewhere; the voice Carter, five steps,
guidance 1.5; personality `casual`; reasoning `chat`; Only My Voice off, at 0.35; ten lines.

## INPUTS / OUTPUTS

- The routes sit behind the Engine's bearer token. A phone may call all of them over PhoneLink, except the two for one
  agent's prompt.
- `PUT /voice/settings` changes only the keys that it gets. An unknown key, or a value that does not fit, changes nothing.
- `vibevoice_voice` downloads the voice first when it is missing. The change is saved after that.
- `POST /voice/models/{name}` brings a model that is missing. With `use`, voice switches over when the model is here, and
  at once when it is here already. Of two models for the same job, voice switches over to the one that was picked last.
  The wish is a file, so a new Engine goes on with it.
- An own voice is copied into `<voice folder>/own-voice/` and read with a reader that knows only the types a voice
  needs. Everything else in such a file is refused, because a `.pt` file can carry code.
- The sound of a recording goes to the speech service, which learns from it and keeps none of it.
- `session_id` and `thread_id` on the two prompt routes name one agent. Without them they are about the default, which
  is what Settings > Voice shows.
- `answers.host` is the host of the provider that gets the words, for the line at the end of the page. No key, no path
  and no whole address leaves the Engine.

## ERRORS

- `invalid_request` (HTTP 400): what does not fit, in one sentence for the screen.
- `not_found` (HTTP 404): no model with that name.
- `too_large` (HTTP 413): the file or the sound is larger than its limit.
- `voice_missing` (HTTP 503): the picked voice could not be downloaded; the old one stays.
- `voice_silent` (HTTP 503): the speech service does not answer.
- `runtime_unavailable` (HTTP 503): the settings could not be saved; the old ones stay.
- `unauthenticated` (HTTP 401) / `forbidden` (HTTP 403): no settings.

## BUDGET REF

- Reading and saving: 2 s, without a download. The page asks once when it opens, and once a second while a model comes.
- Limits: instructions 32 KiB UTF-8, an own voice 64 MiB (a phone sends at most 8 MiB in one request), 64 KiB of sound
  in one request.

## GOTCHAS

- The chat's agent stays the identity and the history owner. The Voice column's profile, the way of talking and the
  instructions count for spoken turns only; a typed message keeps the chat's own.
- The agent gets the way of talking and the instructions with the note that voice is on, so a change counts for the
  next talk. Another voice counts from the next sentence, and Only My Voice from the next line.
- A saved personality or reasoning value that this Kollab does not know reads as the default.
- The speech engines are not in `VoiceSettingsChanges`: a saved pick that still needs a download would send
  Settings > Voice back to the setup page.
- The instructions are not a security boundary. No secret enters them, a transcript or an event.
