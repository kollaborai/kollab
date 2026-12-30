# One voice settings page that saves by itself

Issue: #3638
Status: Implemented
Owner: Web UI settings, engine, voice service
Priority score: 15 | Blocks go-live: no

## Problem

Settings > Voice was a form of 21 fields, made for the terminal and shown on the web as it was. To change how voice
sounds, a person read names like "VibeVoice Diffusion Steps", "Speaker Threshold" and "Preferences File", and pressed Save
for This Device.

- Nobody could hear a voice before picking it.
- The microphone could not be picked. The page said "System default (not recording)".
- The personality was called "Max Gen Z", which many people do not understand.
- A voiceprint was recorded with the computer's microphone, also when the page was open on a phone.
- The engines said "Not installed yet" without a button.
- The form belonged to the agent of the open chat. Without a chat there was no form, and for a chat on another computer
  it was about that computer, which neither hears nor speaks.

## Goal and non-goals

Goal: one row for each thing that a person may want to change, in words that need no explanation, saved by itself. What
most people never need sits behind More.

Not part of this:

- Picking the computer that runs voice, a server of one's own or an online service (#904, #3393). Runs On shows this
  computer and its models until then.
- Only one person can interrupt, and a check for lines under a second.
- Another form for the terminal. `/voice config` keeps its form and gets the same names.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 5 | Hearing a voice first, another microphone and a voiceprint from a phone were not possible |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Everybody who uses voice, a few times |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for and approved on boards by the product owner |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 3 | One page, eight engine routes, a reader for voice files |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | The lists come from the engine |

Priority score = 5 x 3 x 3 / (3 + 0) = 15.

## User experience

1. You open Settings > Voice. Everything that voice does is on one page.
2. You press Emma. You hear Emma, and the agent has Emma's voice from its next sentence.
3. You press More at Microphone, pick the one on your desk and press Test. The bars follow your voice.
4. You press Professional and hear a sentence said like that. The agent talks like that from the next talk on.
5. You turn on Only My Voice, press Record Your Voice and read a text for 30 seconds. After that the TV is ignored.

- Loading: a small spinner in place of the page, which needs one answer of the engine.
- Empty: while voice is not set up, the setup page shows in its place (#2976).
- Failure: one line under the setting that it is about, and the setting goes back to what is saved. When the engine
  does not answer at all, its reason is the page.
- Remote budget over PhoneLink: one request, answered in about 1.3 KB, when the page opens and one for each change. While a model
  comes, one a second; it stops with the download and while the page is hidden. A recording sends 16 KB twice a second for
  about 35 seconds. The page and its sounds are files of the app.
- Accessibility: every row is a section with its name, More says for which row it is, the numbers have labels, a
  refused number is marked as invalid, the bars are hidden from screen readers and a line says what to do. Buttons are 40
  px or more on touch screens. Motion stops with Reduce Motion.

## Surfaces

- Web UI at 1280, 820 and 390 px: Settings > Voice, and its page Runs On.
- The phone over PhoneLink: the same page. It changes the computer, and its microphone is the phone's.
- A browser on another computer: the same page without the microphone, which a talk cannot use there either.
- Terminal: the form of `/voice config` with the same names. CLI flags and pipe mode: N/A.
- Desktop app and the phone apps: they show the same page.
- Agents: the note about voice mode carries the way of talking and what Only My Voice left out.
- Engine routes: below. No hook events.

## What people see

![The page](issue-3638-voice-settings-page/page.png)

![More for the voice and the microphone](issue-3638-voice-settings-page/more-voice-and-microphone.png)

![More for how it talks and Only My Voice](issue-3638-voice-settings-page/more-talks-and-only-me.png)

![Runs On](issue-3638-voice-settings-page/runs-on.png)

![On a phone](issue-3638-voice-settings-page/phone.png)

The boards show Runs On as it will be with #904. Until then it has the models of this computer, and the button in the row
says Models. They also show a Mac. On Windows and Linux the page says computer in its place.

| Setting | On the page | Under More |
|---|---|---|
| Ready | Run Setup Again | |
| Agent Voice | Seven names, or the 28 of Kokoro. A press plays the voice and picks it | Speaks With; for VibeVoice Steps, Guidance and Your Own Voice; for Kokoro Speed |
| Microphone | Its name, and "the one your Mac uses" or "only on this computer" | Same as This Mac, every microphone, Test |
| How It Talks | Casual, Neutral, Professional, and the example that a press plays | Instructions, Thinking: Same as Chat, Low, Off (Fastest) |
| Only My Voice | A switch. On: Record Your Voice, or Record Again and Delete | How Sure It Must Be, Lines Remembered |
| Runs On | The computer's name, "this Mac" or "this computer", Models | |
| Answers With | "The agent itself", with the pick in the Voice column, Change in Providers | |

| State | What the person reads |
|---|---|
| The browser has not said the names of the microphones yet | Press Test to see the names of your microphones. |
| The picked microphone is not connected | The device's own microphone, and "Studio Mic is not connected" |
| The microphone is blocked | The words and the button of the message box (#3627) |
| A model is not here | Kokoro Is Not Downloaded, Download, 142 MB / VibeVoice speaks until it is here. |
| A model comes | A bar with the percentage |
| A download stopped | What stopped it, and the button that helps, as in the setup (#2976) |
| The recording starts | Getting Ready / Kollab starts listening first, which can take a minute. Then you see a text here. Read it out loud, alone in a quiet room. |
| The recording runs | Read This Out Loud, the text, and "12 of 30 seconds" |
| Voice was used somewhere else meanwhile | The recording stopped, because voice was used in a chat. |
| A file is not a voice | This file is not a VibeVoice voice. |

The last line of the page says where the voice and the words go: "Your voice stays on this computer. Only the words go to
chatgpt.com."

## Contract

- `GET` and `PUT /voice/settings`, one route for a model, two for an own voice and four for the voiceprint. Every answer
  is the whole state of the page. The types, limits and errors are in
  [config-prompt.md](voice-mode/livekit-web/contracts/config-prompt.md).
- `kollabor_engine/voice_page.py`, class `VoicePage`: what the page shows and may change. No agent is asked, so it works
  with no chat open and is always about the computer that hears and speaks.
- `kollabor_engine/voice_setup.py`, class `ModelSetup`: one more model. It is a `VoiceSetup` (#2976) with one part, so it
  goes on after a dropped connection and a restart, and finds what is on the disk or in the Hugging Face folder.
- `kollabor_voice/voice_file.py`: reads a voice file with only the types that a voice needs.
- `kollabor_voice/service.py`, `read_aloud` and `learn`: a voiceprint from sound that the page sends.
- Lines that Only My Voice left out go along with the next spoken turn as `left_out`, and the agent reads them as words of
  somebody else that ask for nothing.
- `src/components/panels/VoiceSettingsPage.tsx`: the page, loaded when it is needed. `src/voice/voice-settings.ts`: the
  page's copy of the state; it shows a change at once and puts the saved state back when the engine refuses it.
- `src/voice/device-microphone.ts`: the picked microphone, kept in the browser of each device. A talk that is going on
  switches to it.
- `src/voice/tones/`: 105 short clips, one for each voice of VibeVoice and Kokoro and each way of talking. A press on one of
  Kokoro's voices plays the way of talking that is picked.
- The worklet that takes the sound of the microphone is a file of the web UI, because the page's policy refuses scripts
  from anywhere else.

## Configuration

- `~/.kollab/voice/preferences.json` as before. The default of `speaker_threshold` is 0.35 (0.45 before).
- `voice.livekit.personality`: `casual` (the default), `neutral` or `professional`. An older value reads as `casual`.
- `voice.livekit.reasoning`: `chat` (the default), `low` or `off`.
- Gone: a connection, model and key only for voice, and a second place for the engines
  (`voice.livekit.provider_profile_id`, `base_url`, `model`, `stt_engine`, `tts_engine`). No screen ever showed them. The
  Voice column of Settings > Providers picks who answers.

## Packaging

Core engine, voice package and core web UI. The clips are 105 files, 1.9 MB together, and a browser loads one only when it is
pressed.

## Security and privacy

- The routes sit behind the engine's token, and a phone reaches them only over PhoneLink.
- A `.pt` file can carry code. An own voice is read with a reader that knows the seven types of a voice and refuses everything else, its
  size is limited, and the file is copied into the voice folder under a name that cannot leave it.
- The sound of a recording is not written anywhere. Only the voiceprint is kept, as before.
- The page says where the words go, by the host of the provider that answers. No key leaves the engine.
- No text names a file path or a command.

## Scenarios

- If no chat is open, then the page works the same.
- If the open chat runs on another computer, then the page is still about this one, and Change in Providers is not there,
  because Providers then shows the other computer's.
- If a voice is pressed that is not on the computer, then it plays at once and comes in the background; if it cannot come,
  then the old one stays and the row says why.
- If Kokoro is pressed and is not here, then its size and Download show, and VibeVoice goes on speaking.
- If a voice of one's own speaks and a way of talking is pressed, then it is picked and nothing plays. The example is there
  to read.
- If another model is picked while one is still coming, then the last pick is used and the other one still comes.
- If the engine restarts during a download, then the download goes on and the pick is kept.
- If the picked microphone is unplugged, then the device's own one is used and the page and the talk say so. The pick is
  kept for when it is back.
- If a recording starts during a talk, then the talk ends, because the agent would hear the reading.
- If Settings close during a recording, then the recording ends and the old voiceprint stays.
- If a number does not fit, then it stays as it was typed, is marked, and nothing is saved.
- If Settings close while something is typed, then it is saved.
- If two pages are open, then the last change counts.
- If an agent or the terminal writes the shared settings file meanwhile, then the page shows it and the next change is saved
  all the same.

## Failure modes

- The engine refuses a change: the row shows the reason and what is saved.
- The voice service does not answer: the row says so. Everything that needs no service still works.
- The disk is full or the internet is away during a download: the words and the button of the setup.
- The own voice is not a voice, is too large or holds something else: refused, and the voice stays.
- The sample cannot play: "This sample cannot play here.", and the pick is saved.

## Decisions

- Casual, Neutral and Professional, and no other name for the first (product owner).
- The microphone belongs to the device, and the default is the one that the device uses (product owner).
- The voiceprint is recorded with the device in front of the person (product owner).
- 35 percent and ten lines (product owner). A line of the person that is left out is worse than one of somebody else that
  gets through, because the agent decides itself whether a line was for it.
- A press picks and plays in one. Hearing a voice first costs nothing, because the next press takes it back.
- An example plays in the picked voice or not at all. The browser's own voice, which could read it too, would let a person
  think that this is how the picked one sounds.
- The speech engines are not a plain setting: a pick that still has to come would send the page back to the setup.
- One request at a time, in order. Two quick presses must not end with the older one.
- Whisper Base can be picked for the web UI too. Before, only Parakeet was allowed there.

## Build plan

One lane: the voice service (files, recording, left-out lines), the engine's page and routes, the web page, the terminal's
names.

## Test plan

- `packages/kollabor-voice/tests/test_issue_3638_voice_settings.py`: voice files, models, the recording, left-out lines.
- `packages/kollabor-engine/tests/test_issue_3638_voice_page.py`: the state, every change and refusal, the routes, the
  phone.
- `tests/unit/test_issue_3638_left_out_lines.py`: what the agent reads.
- `tests/voice-settings-3638.test.tsx` and `tests/voice-device-microphone-3638.test.tsx`: the page and the microphone.
- `tests/voice-worklet-file-3638.test.ts`: both builds have the worklet as a file.
- `tests/acceptance/voice-settings-3638.browser.mjs`: the whole app at 1280, 820 and 390 px with a pretend engine.
- `tests/tmux/specs/voice-*.json`: the terminal's form.
- Live: a voice, a model, an own voice, the microphone test, a voiceprint and a talk in which somebody else speaks too.

## Measuring success

Presses until another voice speaks: 1 (before: five fields and Save, without hearing it). Fields on the page: 7 rows
(before: 21 fields).

## Docs, site and changelog

- `docs/features/voice-mode.md` and the contracts under `docs/specs/voice-mode/livekit-web/contracts/`.
- Learn: "Choose how voice sounds and hears" and its picture. The rest of the voice lesson is #2333.
- kollabor.ai: the voice page changes with the release that has this.
- `changes/3638.changed.md`, `changes/3638-2.changed.md`, `changes/3638.security.md`.

## Open questions

None.
