# Voice mode

Run `/voice on` in the chat that should respond to you. Kollab sets voice up by itself: it
downloads what the selected engines need (Parakeet v3 and VibeVoice on a Mac with Apple
silicon, Whisper Base and Kokoro elsewhere), loads them, then starts the microphone.
The input box stays usable during setup.

What you say goes straight to the agent: every final transcript becomes a turn in
the responding chat, with no intent or style gate in front of it. Your
words keep the normal conversation queue and permission flow.

The classifier modules, their models and workers stay in Kollab for other
features. Voice does not start or call them, and no voice screen (`/voice`,
the status row, Settings → Voice, the web voice mode) shows classifier
controls, status or decisions.

## In the web UI

The microphone in the message box starts voice in the browser, with the browser's
microphone. The agent greets you and hears you through Parakeet. You talk to the agent
itself: it knows that you listen, and it says out loud, with the selected speech engine
(Kokoro or VibeVoice), only what it chooses to say. The chat shows what it said and
everything else it writes.

Talk to it while it works. Your words reach it after the step it is on, and the work goes
on. Before long work it says a short line, and when you have heard nothing for 20 seconds
it is asked to say one, unless it told you that it will be quiet until it is done.

Talk over it and it stops talking, not working. It is told what you heard of its line and
what you did not. A cough or a short noise only pauses it; after 2 s it carries on. Say
"stop" to end the work, and "bye" to end voice. When a line was not for it, such as the
TV, it stays silent and nothing shows up in the chat.

At its [spend limit](spend-limit.md) the agent says that it paused, and says it again when you
talk to it. Raise the limit on the screen and it goes on with what you asked.

The buttons at the end of the message box are the whole voice screen. The
microphone stays in its place and shows what voice does:

| The microphone | What it means | A press |
|---|---|---|
| White | Voice is off | starts voice |
| Grey with a ring | Voice starts, or the first setup runs and the ring fills with what is downloaded | opens the setup while it runs; while voice starts it does nothing, and the X stops the start |
| Green, breathing | Kollab hears you | mutes the microphone, voice stays on |
| Green, the glow follows your voice | You are talking | mutes the microphone |
| Grey with a line through it | The microphone is muted | turns the microphone on again |

The X beside it turns voice off. The square button stops the agent while it works.
The agent's face shows the rest: it thinks while the agent works, and its mouth
moves while you hear it. When you type while voice is on, the send button joins
them. When voice is off, it takes the place of the microphone while there is text.
Rest the pointer on a button to read what a press does.

When something goes wrong, one line above the message says so, with the button that
fixes it: **Start Again** after voice stopped, **Use It Here** when another chat took
voice (one chat at a time has it), **Allow Microphone** when the microphone is
blocked. In Kollab.app that button opens the Mac's microphone settings. The line goes
away when you start to type.

If a voice room stops while audio is still being sent, the room receives the
service's reason for stopping so it can show the appropriate recovery action.

Voice waits while you think: a pause ends your turn after 0.7 to 4 seconds, and it learns
from how you talk where in that range to wait.

Speech leaves out what nobody says aloud. A path is "a file" or "a folder", a web address is
"a link", a commit id is "a commit", v0.36.1 is "version zero point thirty-six point one" and
85% is "eighty-five percent". Code blocks, emoji and struck-out text are not said. The chat
still shows the reply as it was written.

Brief event-stream interruptions reconnect automatically, and healthy voice
events reset the retry delay. PhoneLink calls stay active while the phone bridge
is in the LiveKit room, even if its event stream reconnects.

The first press of the microphone sets voice up. **Settings > Voice** opens on one page, and the
download runs already: the packages and the models of the selected engines come at the same time,
counted together. Press a name to hear that voice; the samples come with Kollab. Close the page and
keep working. A ring at the top right of every screen shows how far it is. Its card shows the three
parts and the time left, pauses the download, and says what stopped it with the button that helps.
When everything is here it says **Voice Is Ready**, and **Start Talking** starts voice in the open chat.

The setup belongs to the computer, not to a chat. It goes on when you switch chats, reload the page,
close it, or restart Kollab. Only **Pause** holds it, until you press **Resume**. On a connection of
220 Mbit/s the download takes a bit more than three minutes. Then hearing and speaking load at the same
time, which is all that a later start does. A connection that drops for a minute ends nothing: the
download goes on from the same byte, and when the internet is away longer Kollab tries again every 30
seconds. When the disk has too little space, voice says how much it needs before it downloads anything.
The voice service keeps the code of the
Kollab that started it, so after an update voice replaces a service running
other code the next time it starts with no chat using it (`/voice status` shows
which code runs, as Service code). A page that goes away without stopping voice
(a crashed browser, a sleeping laptop, a lost network) has its voice ended
within a minute and a half; turning voice back on within a minute rejoins the
same room.
Web voice uses two more programs: `livekit-server` for the voice room and, to
install voice support, `uv`. Kollab uses the copies on your login shell's PATH
when they are there. Otherwise the first start downloads a pinned build of each,
checks its size and checksum, and keeps it in `~/.kollab/voice/tools`, so nobody
installs anything by hand. The Python that this `uv` gets, and its cache, stay in
the same folder. Kollab.app opened from the Dock searches your login shell's
PATH too, as a terminal does.

Synthesized audio is clipped to the playable PCM range before it is sent to the
voice worker. Non-finite samples still fail the speech stream.

The local web UI joins the computer's voice room directly. PhoneLink carries
the phone's microphone and speaker audio through its encrypted connection to
the computer. Both LiveKit signaling and its UDP media socket stay on loopback;
PhoneLink bridges the audio locally. Other remote web pages use
the computer's `/voice` toggle.

## In the terminal

Use `/voice status` to inspect setup/download progress, microphone activity,
model warmup, transcription, speech playback and errors. The transcript file uses
UTC timestamps. The compact status row shows a three-bar input level and what voice
is doing (`starting`, `listening`, `hearing`, `transcribing`, `speaking`),
`sending` or `stopped` with how many lines wait, and, when space permits, the
latest transcript. A browser on another computer cannot reach the voice room. There
the microphone in the message box turns `/voice` on and off on the computer that
runs Kollab, and shows green while it listens.

- `/voice` toggles voice for this chat.
- `/voice on` makes this chat the responding conversation.
- `/voice off` releases its microphone lease and cancels unplayed speech.
- `/voice status` shows the service and the code it runs, owner, devices, transcript and queues.
- `/voice retry` retries now. Voice also retries on its own (see Recovery).
- `/voice dismiss` clears spoken requests whose delivery outcome is unknown after a restart. Voice never resends these; `/voice status` lists them.
- `/voice context` shows the transcript window sent with each request (default 10 lines).
- `/voice context 20` changes it to 20 lines; the allowed range is 1–50.
- `/voice enroll` saves your voiceprint from your next 30 seconds of speech; `/voice
  enroll forget` deletes it. Settings → Voice has buttons for both. See [Echo cancellation and the speaker gate](#echo-cancellation-and-the-speaker-gate).
- `/voice config` opens Voice Configuration in the TUI or Settings → Voice in the web UI.
  Change the transcript context there, then save for this device.
  Select Whisper Base or Parakeet v3 under Transcription Engine (see
  [Select a transcription engine](#select-a-transcription-engine)), and Kokoro or
  VibeVoice and their voices under Speech Engine. The panel also shows whether voice is
  installed (Voice Setup), microphone, operating state, transcription readiness and speech readiness. Saving does not enable the microphone.
  Preferences are shared across chats on the device running Kollab; an attached
  remote host's web settings apply to that host.
  `/voicemode`, `/vm`, `/voicemodels` and `/vmodels` are no longer registered.


## Flow at a glance

```mermaid
flowchart TD
    Mic[Microphone] --> Echo{"Voice's own playback?"}
    Echo -->|Yes| Kept["Kept in the transcript, never sent"]
    Echo -->|No| Gate{"Speaker gate on and another voice?"}
    Gate -->|Yes| Context["Kept as context, never sent"]
    Gate -->|No| Turn["Final transcript becomes an agent turn"]
    Turn --> Reply["Agent answers with display_text and spoken_text"]
    Reply --> Speak["spoken_text to the speech queue"]
```

## What is local

One process per OS user owns the microphone, speech models and speaker. On a Mac
with Apple silicon it hears with Parakeet v3 and speaks with VibeVoice, both on the
GPU. Elsewhere it uses Whisper Base and Kokoro ONNX on the CPU. Only the engines you
select are downloaded and loaded. The lightweight agent client
has no audio dependencies. First use installs the pinned audio dependencies into
`~/.kollab/voice/runtimes/`; it does not install them into your agent environment.
Downloads resume and must match the sizes and SHA256 hashes in the bundled
manifest before loading. Verified models work offline: no start asks the internet for
anything. Models that Hugging Face tools downloaded before (`HF_HUB_CACHE`, `HF_HOME` or
`~/.cache/huggingface`) are checked and used without a second copy.

Data lives in `~/.kollab/voice/`:

- `transcripts/YYYY-MM-DD.jsonl`: timestamped recognized speech, including speech
  the AI ignores. Partial audio and explicit gaps are marked and never dispatched.
- `models/`: verified models.
- `cache/speech/`: audio of voice's own still-working lines so they play without synthesis, one file per line
  and voice, deleted three days after it last played. Agent replies are never
  kept.
- `speech.jsonl`: queued, synthesizing, playing, played, failed or cancelled
  sentence receipts. Played means the audio device completed playback.
- `consumers/`: per-chat cursors and pending records for interrupted delivery.
- `admissions.sqlite3`: durable request identities used to avoid duplicate turns.
- `preferences.json`: device voice settings; never microphone activation.
- `voiceprint.json`: your voiceprint, 192 numbers made by the
  speaker model, never audio. Readable only by you; never synced or sent.
- `logs/service.log`: setup and worker diagnostics.

Raw microphone audio is not saved. Owned, closed daily transcript files expire
after 30 days. Active files and legacy project transcripts are preserved. The
socket and transcript files are restricted to the current OS user.

## When the AI responds

After speech is written to the transcript and capture settles (a pause and no
pending transcription), the complete utterance is sent to the responding agent
as one turn, together with the previous 10 transcript lines by default
(`/voice context`) and any overlapping assistant playback. Prior transcript
lines are context only and cannot be submitted again. The window clears when
capture is restarted and never includes a different microphone owner's session.
The agent answers normally, or returns exactly `.` to stay silent. A response
containing only that period never reaches speech synthesis.

A line that repeats what the assistant itself just spoke (the microphone hears
its own playback) is matched against the overlapping playback text. Echo stays in
the transcript but is never delivered. A reply under three words counts as echo
only when it equals a whole spoken sentence, so "stop" over a reply that says
"stop" still arrives. Talking over voice merges both into one line: runs of three
or more words matching the playback are cut, and only the human's words are sent.

The first voice turn of a session carries the full voice rules (the
`<display_text>`/`<spoken_text>` fields and the silence rules). Later turns
carry only `[voice mode on: the user said this aloud]`. A new voice session, or a
history that compaction emptied of the rules, sends them again.

Assistant responses have separate `display_text` and `spoken_text` fields. The
full answer and code examples stay on screen. Only the spoken field reaches the
device queue; there is no fallback that reads display text. Tool calls, tool
results and private reasoning never become spoken content.

Before playback, a format check rejects code, lists, links and paths. A rejected
spoken reply gets one tool-free nudge to the responding agent to rewrite it. A
missing spoken field is created on that host first, and that counts as the one
rewrite. A reply still rejected after its one rewrite is spoken with code, links,
paths and markup taken out; it is skipped only when nothing speakable is left,
and status shows the reason. Length alone never causes a rewrite. An empty spoken
field or `.` means silence.

Brief updates before tools and final narration use the same sentence queue.
The `voice_out` tool uses that adapter for intentional spoken updates and returns
a nudge when its text is rejected. Repeating an admission does not repeat matching
sentences. Cancellation and ownership changes prevent a late rewrite from playing.

If delivery fails, the transcript remains pending and voice retries on its own.
Speech more than 30 seconds old by the time voice can deliver is kept as context
and is never sent. Once a request is admitted, its progress and final spoken
replies can arrive after that deadline while the same conversation still owns
voice. An ambiguous admission is reconciled with the durable host record rather
than blindly submitted again. Restarting or changing the owner starts at the
current transcript position and does not replay old speech.

Attached chats keep audio on the device running the TUI. Request admission runs
through the attached agent; spoken replies come back to the local speaker queue.
No audio model or microphone starts in the remote agent process. Recognition can
be imperfect; use `/voice off` to close the microphone immediately.

## What voice says itself

While the agent works on a turn it has not answered, voice says a still-working
line ("Still working on it.") after 8 and 25 seconds, unless the agent has spoken
first. Each line's audio is kept in `cache/speech/`, so a line voice has said
before plays at once.

## Echo cancellation and the speaker gate

Two filters sit in front of transcription. Both are off until you turn them on
under Echo and Speaker in `/voice config` (terminal) or Settings → Voice (web).

**Echo Cancellation** removes voice's own speech from the microphone. The speaker
queue records what it plays and when; WebRTC's echo canceller (AEC3) subtracts
it from each microphone frame. Only voice's playback is removed: a TV, other
people and other apps keep their sound. With it on, voice's replies stop showing
up as heard speech. Talking over voice gets harder, though: while voice speaks,
the canceller also turns down your words, so an interruption is heard less
reliably. See the [measurements](../../packages/kollabor-voice/bench/README.md#echo-cancellation).

**Speaker Gate** passes only your voice to the agent. It needs a voiceprint:

- **Web:** Settings → Voice → Echo and Speaker → **Record Voiceprint**. Read the
  text aloud, alone in a quiet room; a bar counts the 30 seconds and it stops by
  itself. **Cancel** ends it, **Record Again** makes a new voiceprint (the saved
  one stays until the new one is done), **Delete** asks first. The recording uses
  the microphone of the computer running Kollab. If voice is off, it is turned on
  for the recording and off again after it. Closing Settings ends the recording
  within 15 seconds. If another chat or a voice conversation in the browser is
  using voice, turn that off first.
- **Terminal:** turn voice on and run `/voice enroll`; it prints a passage you can
  read, and the status row counts the seconds.

Lines heard while voice speaks, and lines unlike the rest, are left out of the
voiceprint. Nothing you say during the recording reaches the agent. Then turn on
Speaker Gate. It filters the computer's microphone (`/voice`) and voice
conversations in the browser and phone. Each line of a second or more is compared
with your voiceprint; a line below Speaker Threshold (default 0.45) is marked
another speaker and never reaches the agent. In `/voice` it stays in the
transcript as context; in a voice conversation a notice says a line was left out.
Lines under a second are not checked and pass.
`/voice status` shows both filters.

The speaker model (3D-Speaker ERes2Net, Apache-2.0, 26.5 MB) downloads once,
pinned and checked like the other models, the first time the gate or enrollment
needs it. On recorded speech it rejected 1.6% of a speaker's own lines and let
through 0.5% of other people's and 0.01% of a TV film's
([measurements](../../packages/kollabor-voice/bench/README.md#speaker-gate)).
Raising the threshold keeps out more of the TV and more of you.
**Delete**, or `/voice enroll forget`, deletes the voiceprint; a new speaker model
needs a new recording.

## Recovery

Voice recovers on its own; nothing waits for `/voice retry`:

- When the voice service dies, the connection lease expires, setup fails or
  capture stops with an error, the client starts again after 5 seconds, doubling
  up to 2 minutes. A run that stays healthy for a minute resets the wait. The
  status row shows `starting` until the microphone is live again.
- A failed speech engine (a VibeVoice worker that timed out or exited) is
  prepared again on the next sentence, and on the next start.
- A failed delivery keeps speech pending and retries with a growing wait.
- A voice service call that answers late (models loading, a worker starting) is
  waited for, not treated as a stop.
- Another chat taking the microphone is not a failure: this chat shows Active
  Elsewhere and stays off.

`/voice retry` skips the wait and `/voice off` cancels it.

## Agent integration

The owner can issue an output-only capability with the local `delegate` request.
Pass that capability explicitly to a background producer. It cannot read the
transcript, open the microphone, transfer ownership or extend the owner's lease.

```python
from kollabor_voice.client import VoiceClient

await VoiceClient().voice_out(
    text="The build finished. All checks passed.",
    reply_id="build-42-result",
    owner_epoch=capability["epoch"],
    producer_id=capability["producer_id"],
    token=capability["token"],
)
```

Queue overflow is an explicit rejection. Cancelled synthesis results cannot play
later, and cancelled playback is stopped. Speech interrupted by a service restart
is recorded as cancelled and is never automatically replayed.

Implementation and measured platform/acceptance coverage are recorded in
[`implementation-status.md`](../specs/voice-mode/implementation-status.md).


## Select a transcription engine

Open `/voice config` (terminal) or Settings → Voice (web), choose Transcription
Engine and save for this device. **Parakeet v3** is the default on Apple silicon,
since voice in the web UI transcribes only with it; **Whisper Base** is the default
elsewhere. Parakeet v3 is NVIDIA's Parakeet TDT 0.6B v3 (CC-BY-4.0, the
`mlx-community` MLX conversion)
running on the GPU through `parakeet-mlx`; it needs an Apple silicon Mac and is
not offered elsewhere. The choice applies without restarting voice.

Selecting Parakeet installs its own pinned runtime into `~/.kollab/voice/runtimes/`
and downloads 2.5 GB of weights once, at a pinned revision checked against the
manifest's SHA-256 before loading. It runs in its own worker process, loaded once.
When you switch from Whisper, Whisper transcribes until Parakeet is ready. When
Parakeet stops, Whisper takes over; it is downloaded then (148 MB) if it was never
used. Parakeet is prepared again five minutes after a failure. Transcription Readiness
and `/voice status` show which engine is live and any download progress or error. The
same voice activity detector cuts speech into utterances for both.

On an M2 Max, Parakeet took a median 69 ms per utterance against Whisper Base's
562 ms, with half the word errors on clean speech and the same share with a
second voice talking
([benchmark](../../packages/kollabor-voice/bench/README.md#speech-to-text-whisper-base-vs-parakeet-v3)).
Differences to know:

- Whisper is told the agent names; Parakeet has no way to be. In the benchmark it
  still wrote aquamarine, lapis and zircon right, but never "Kollab" ("Column",
  "Colab", "Colib").
- On a Mac short of memory the first utterance after a pause can stall while
  macOS brings the idle worker back: one run saw 14–113 s. A line that takes over
  30 s is transcribed by Whisper instead, and Parakeet is prepared again five
  minutes later.
- Parakeet transcribes 25 European languages but does not report which one, so
  its text is treated as English. Whisper's non-English speech goes to the agent as heard.

## Select a speech engine

Open `/voice config` (terminal) or Settings → Voice (web), choose a Speech Engine and
save for this device. **VibeVoice** is the default on Apple silicon, and **Kokoro**
elsewhere. VibeVoice runs in an isolated runtime. Its code (17 files of a pinned commit of
Microsoft's repository), its model, its tokenizer and the selected voice are verified by hash,
and it warms up without opening the microphone. It takes about 3 GB of memory. Read Speech
Readiness or `/voice status`. A setup error retries on its own; `/voice retry`
retries now.

Readiness reports the engines running in the device service. Check that active
engine when verifying a speech change; the configured engine name alone does
not establish which engine is running.

VibeVoice uses Microsoft VibeVoice-Realtime-0.5B. Presets are Carter, Davis, Emma,
Frank, Grace, Mike and Samuel. A trusted cached `.pt` file in Custom VibeVoice
Prompt overrides the preset. Model accepts the default Microsoft model name or
an existing absolute model directory; an installed model in the usual local
VibeVoice directory is detected. Auto device chooses MPS, then CUDA, then CPU.
Diffusion Steps (1–20) and Guidance (1.0–3.0) control generation.

Kokoro is the small one: 142 MB, on the CPU, with its English voice presets and Speed
(0.5–2.0). It is downloaded when you select it.
Inactive engine settings are retained. A change applies at the next sentence;
failed VibeVoice inference is shown as an error and never silently becomes
Kokoro. Both engines return waveform samples to the same serialized speaker
queue. Cancellation and ownership changes still suppress late synthesis. The
VibeVoice worker never plays audio itself or changes the Codex speech hook.

VibeVoice speaks in the voice of a recording: before each sentence it gets the sound and the words of that recording.
A sentence that begins like the recording can pull it over, and then it reads out the recording instead. The worker
sees at which word the model looks and stops it in less than a second. Then it says "Sorry," and the sentence again: with
a word in front it no longer begins like the recording (#3702).

Dependencies, voice presets and default weights download on first use and are
cached. Heavy libraries stay out of the main Kollab process. Custom model
directories and custom voice prompts are user-owned files and are preserved.

## Voice Prompt settings

Settings → Voice → Voice Prompt in the web UI, or `/voice config` in the terminal, holds three settings. The agent
gets them while you listen to it, and never otherwise.

- **Instructions**: how the agent should talk, up to 32 KiB. Clear it to go back to the default: "Say what you did, not
  how you did it." It is saved as `~/.kollab/prompt-overrides/voice/default.md`, the file the engine's
  `PUT /voice/settings/prompt` writes. How to use the speak tool is not part of it: Kollab tells the agent that itself.
- **Personality**: Max Gen Z (the default), Neutral or Professional. Saved as `voice.livekit.personality` in
  `~/.kollab/config.json`.
- **Reasoning**: Off (the default, and the fastest) or Low. Saved as `voice.livekit.reasoning` in
  `~/.kollab/config.json`. Typed messages keep the chat's own effort.

These settings are the default voice prompt: every agent without a voice prompt of its own speaks
with them. An agent given its own voice prompt through the engine API keeps it. In
the terminal, Instructions is a one-line field; a line break typed in the web UI shows there as ⏎.
