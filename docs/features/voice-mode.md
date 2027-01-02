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

Muting is not turning voice off. While the microphone is muted no sound is sent, the agent goes on working, and you still
hear it. A computer keeps the microphone open meanwhile and may show it as in use; a phone lets go of it until the next
press. The X ends the talk and lets go of the microphone. The chat stays.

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

**Choose Where It Runs** on that page picks [another computer](#when-another-of-your-computers-hears-you-and-speaks) or
[a server](#when-a-server-hears-you-and-speaks) instead. The download here ends then, and what has come already stays for
later.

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

### When another of your computers hears you and speaks

Hearing and speaking in the web UI need a Mac with an Apple chip. One is enough for all of your computers. When you press
the microphone on a computer that cannot run voice, or that does not have it yet, Kollab uses another one of your
[network](../guides/connect.md) that has it: that one hears you and speaks, and the agent answers wherever it lives. Then this
computer downloads 0.1 GB instead of 5 GB, only what carries the talk.

**Settings > Voice > Runs On** shows your computers. **Automatic** (the default) takes this one when voice is set up here,
else another one that is on and has it, else this one if it can run voice, else another one that can. Pick a computer to
always use that one. The pick counts for all of your computers. A picked computer that is off is not replaced: the
microphone says **studio is off. Voice runs there.**, and **Change** opens the list.

Between the two computers only the lines you say and the lines the agent says travel, as sound, through the network's sealed
channel. The relay cannot hear them, neither computer keeps the sound, and nobody can switch on the microphone of the other
computer this way. When the connection breaks during a talk, the microphone shows **Looking for studio** and goes on once it
is back; after 20 seconds the talk ends. Your computers must trust each other: Trust in **Settings > Network** stands on
Open, which is the default. A computer that lets nobody in shows **Closed to other computers**. One whose settings cannot be
changed from other computers can still hear you and speak, but download or pick nothing.

The other computer loads its models while this one is set up, so the first talk starts at once. After a restart of that
computer the next talk waits until they are loaded again. The terminal's `/voice` always uses the computer that it runs on.

### When a server hears you and speaks

Without any such Mac, a server can do it. In **Settings > Voice > Runs On**, under **Somewhere Else**, press **Your Own
Server** (one with a graphics card, yours or your company's) or **Online Service** (a company does it, and you pay it for
what you use). Type the address and what else it needs, and press **Test**: Kollab has a sentence spoken there, sends the
sound back there and compares the words. When they are the same, voice runs there from now on, for all of your computers.
Until then nothing changes. [Let a server hear you and speak](../guides/voice-server.md) says which servers fit, and what
each message means.

Each line that you say goes to that server as sound, and each sentence that the agent says out loud as text. The page names
the server, and so does the microphone when you rest the pointer on it. **Automatic** never picks a server. A saved one stays
when you pick a computer, so one press brings it back, and **Remove** deletes it together with its key.

With a server, **Agent Voice** is the voice that you typed for it, and **Only My Voice** waits until one of your computers
hears you again. When the server does not answer during a talk, a line above the message says so and the talk goes on.

Synthesized audio is clipped to the playable PCM range before it is sent to the
voice worker. Non-finite samples still fail the speech stream.

The local web UI joins the computer's voice room directly. PhoneLink carries
the phone's microphone and speaker audio through its encrypted connection to
the computer. Both LiveKit signaling and its UDP media socket stay on loopback;
PhoneLink bridges the audio locally. Other remote web pages use
the computer's `/voice` toggle.

## Voice settings

**Settings > Voice** holds everything about voice once it is set up. It is about the computer that hears you and speaks,
whichever chat is open, and also when none is. Every change is saved at once. **More** at the end of a row holds what
most people never need.

| Row | What it does | Under More |
|---|---|---|
| **Ready** | Voice is set up. **Run Setup Again** opens the setup page | |
| **Agent Voice** | Press a name: you hear it, and the agent talks with it from its next sentence. A voice that is not on the computer yet comes by itself (2 to 4 MB) | **Speaks With** VibeVoice or Kokoro, VibeVoice's **Steps** and **Guidance**, Kokoro's **Speed**, and **Your Own Voice** |
| **Microphone** | The microphone of the device in front of you. Each computer and phone keeps its own pick | The list of microphones, and **Test**, whose bars follow your voice |
| **How It Talks** | Casual (the default), Neutral or Professional. A press plays an example in the picked voice, except in a server's or one of your own | **Instructions** and **Thinking** |
| **Only My Voice** | Helps Kollab ignore the TV and other people ([more](#echo-cancellation-and-only-my-voice)) | **How Sure It Must Be** and **Lines Remembered** |
| **Runs On** | What hears you and speaks. **Change** shows [your computers](#when-another-of-your-computers-hears-you-and-speaks) with the models on the one in use, and [servers](#when-a-server-hears-you-and-speaks) | |
| **Answers With** | The Profile that answers what you say. **Change in Providers** opens the Voice column | |

- **Microphone.** Same as This Mac (or This Computer, or This Phone) follows the device. A microphone that you pick here is used by
  Kollab only, also in a talk that is going on. When it is not connected, Kollab hears with the device's own one and
  says so: in the settings, and in a line above the message when you start to talk. A browser tells the names of
  microphones only after you allowed it to use one, so before that **Test** asks.
- **How It Talks.** The agent gets the way of talking and the Instructions together, once, when you turn voice on. The
  default instruction is "Say what you did, not how you did it."; clear the field to go back to it. **Thinking** says how
  long the agent thinks before it answers what you say: Same as Chat (the default) does its best work, Low is faster, and
  Off is the fastest. Typed messages keep the chat's own effort.
- **Models.** Each model has a **Download** button with its size and its own progress. The voice that you have goes on
  until the new model is here; then voice switches over to it by itself. Kollab looks on the computer first, also in the
  Hugging Face folder, so nothing is downloaded twice. A restart of Kollab goes on with a download that was running.
- **Your Own Voice** takes a VibeVoice voice file (`.pt`, up to 64 MB; from a phone 8 MB). Kollab keeps a copy in
  `~/.kollab/voice/own-voice/` and refuses a file that holds anything else than a voice. **Remove**, or a press on one of
  the seven, ends it. When another computer speaks, add the file in Kollab on that computer.

On a phone over PhoneLink the page is the same: it changes the computer, and the microphone in it is the phone's. In a
browser on another computer, which cannot reach the voice room, the page has no microphone.

Saved are: the voice, the models, Only My Voice and the lines in `~/.kollab/voice/preferences.json` on the computer that
hears and speaks; which computer or server that is, the servers, the way of talking and Thinking as `voice.runs_on`,
`voice.servers`, `voice.livekit.personality` and `voice.livekit.reasoning` in `~/.kollab/config.json`, with a server's key in
the keyring or in Kollab's secret store; the Instructions as
`~/.kollab/prompt-overrides/voice/default.md`; and the picked microphone in the browser. How to use the speak tool is
not part of the Instructions: Kollab tells the agent that itself. An agent that got its own voice prompt through the
engine API (`PUT /voice/settings/prompt`) keeps it.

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
- `/voice context` shows how many lines of what the microphone heard go along with each request (default 10 lines).
- `/voice context 20` changes it to 20 lines; the allowed range is 1–50.
- `/voice enroll` saves your voiceprint from your next 30 seconds of speech; `/voice
  enroll forget` deletes it. Settings → Voice has buttons for both. See [Echo cancellation and Only My Voice](#echo-cancellation-and-only-my-voice).
- `/voice config` opens Voice Configuration in the TUI or Settings → Voice in the web UI.
  The form has the same settings under the same names, and the ones that only the terminal has: Echo Cancellation, a
  model folder of your own and the device VibeVoice runs on. Change something, then save for this device. Under Audio and
  Device you choose Hears With ([Parakeet v3 or Whisper Base](#what-hears-you)) and Speaks With
  ([VibeVoice or Kokoro](#what-speaks)). The form also shows whether voice is installed (Voice Setup), the microphone,
  what voice is doing, and whether hearing and speaking are ready. Saving does not enable the microphone.
  Preferences are shared across chats on the device running Kollab.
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

## Echo cancellation and Only My Voice

Two filters sit in front of transcription. Both are off until you turn them on.

**Echo Cancellation** is for `/voice` in the terminal, under Echo and Speaker in `/voice config`. A talk in the web UI does
not need it: the browser takes the agent's voice out of its microphone itself. It removes voice's own speech from the microphone. The speaker
queue records what it plays and when; WebRTC's echo canceller (AEC3) subtracts
it from each microphone frame. Only voice's playback is removed: a TV, other
people and other apps keep their sound. With it on, voice's replies stop showing
up as heard speech. Talking over voice gets harder, though: while voice speaks,
the canceller also turns down your words, so an interruption is heard less
reliably. See the [measurements](../../packages/kollabor-voice/bench/README.md#echo-cancellation).

**Only My Voice** passes only what you say to the agent. It has to know your voice, so it needs a voiceprint:

- **Web:** Settings → Voice → turn on **Only My Voice** and press **Record Your Voice**. Read the text out loud, alone
  in a quiet room; a bar counts the 30 seconds and it stops by itself. The recording uses the microphone of the device in
  front of you, so on a phone it is the phone's. Kollab learns from the sound and keeps none of it. **Cancel** or closing
  Settings ends it, **Record Again** makes a new voiceprint (the saved one stays until the new one is done), and
  **Delete** removes it. A talk that is going on ends when the recording starts, because the agent would hear you read.
- **Terminal:** turn voice on and run `/voice enroll`; it prints a passage you can
  read, and the status row counts the seconds.

Lines heard while voice speaks, and lines unlike the rest, are left out of the
voiceprint. Nothing you say during the recording reaches the agent. The filter works for the computer's microphone
(`/voice`) and for talks in the browser and on the phone. Each line of a second or more is compared
with your voiceprint; a line that is less alike than How Sure It Must Be (default 35 percent) is left out. It is not lost:
the last lines that the microphone heard (Lines Remembered, 10) go along with the next thing you say, marked as
somebody else's words that ask for nothing, so the agent understands what you talk about. Lines under a second are not checked and pass.
`/voice status` shows both filters.

The speaker model (3D-Speaker ERes2Net, Apache-2.0, 26.5 MB) downloads once,
pinned and checked like the other models, the first time the gate or enrollment
needs it. On recorded speech at 35 percent it left out 1.0% of a speaker's own lines and let
through 3.6% of other people's and 0.3% of a TV film's; at 45 percent these are 1.6%, 0.5% and 0.01%
([measurements](../../packages/kollabor-voice/bench/README.md#speaker-gate)).
A higher number keeps out more of the TV and more of you.
A new speaker model needs a new recording.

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


## What hears you

Choose it in Settings → Voice → Runs On → **Change** (web), or as Hears With in `/voice config` (terminal).
**Parakeet v3** is the default on Apple silicon, and **Whisper Base** elsewhere. Parakeet v3 is NVIDIA's Parakeet TDT 0.6B v3 (CC-BY-4.0, the
`mlx-community` MLX conversion)
running on the GPU through `parakeet-mlx`; it needs an Apple silicon Mac and is
not offered elsewhere. The choice applies without restarting voice.

Selecting Parakeet installs its own pinned runtime into `~/.kollab/voice/runtimes/`
and downloads 2.5 GB of weights once, at a pinned revision checked against the
manifest's SHA-256 before loading. It runs in its own worker process, loaded once.
When you switch from Whisper, Whisper transcribes until Parakeet is ready. When
Parakeet stops, Whisper takes over; it is downloaded then (148 MB) if it was never
used. Parakeet is prepared again five minutes after a failure. Transcription Readiness in the terminal's form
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

## What speaks

Choose it in Settings → Voice → Agent Voice → **More** (web), or as Speaks With in `/voice config` (terminal).
**VibeVoice** is the default on Apple silicon, and **Kokoro** elsewhere. VibeVoice runs in an isolated runtime. Its code (17 files of a pinned commit of
Microsoft's repository), its model, its tokenizer and the selected voice are verified by hash,
and it warms up without opening the microphone. It takes about 3 GB of memory. Read Speech
Readiness or `/voice status`. A setup error retries on its own; `/voice retry`
retries now.

Readiness reports the engines running in the device service. Check that active
engine when verifying a speech change; the configured engine name alone does
not establish which engine is running.

VibeVoice uses Microsoft VibeVoice-Realtime-0.5B. Presets are Carter, Davis, Emma,
Frank, Grace, Mike and Samuel. A voice file of your own takes their place. In the terminal's form, VibeVoice Model
accepts the default Microsoft model name or
an existing absolute model directory; an installed model in the usual local
VibeVoice directory is detected. Auto device chooses MPS, then CUDA, then CPU.
Steps (1–20) and Guidance (1.0–3.0) control generation: more steps sound better and take longer, and a higher guidance
keeps closer to the picked voice.

Kokoro is the small one: 142 MB, on the CPU, with 28 English voices and Speed
(0.5–2.0). It is downloaded when you ask for it.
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
