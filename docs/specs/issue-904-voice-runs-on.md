# Voice can run on another of your computers

Issue: #904, #3393
Status: Approved
Owner: Voice service, network, engine, web UI settings
Priority score: 11 | Blocks go-live: no

## Problem

Hearing and speaking need a Mac with an Apple chip. On every other computer the microphone button looked ready, and a press
answered "Voice mode requires an Apple Silicon macOS host." Settings > Voice said "Not installed yet. Voice sets itself up
the first time you turn it on", which was not true there (#3393).

A person with a Mac and a small Linux computer could not talk in the web UI of the Linux computer, although the Mac beside it
can hear and speak. With two Macs, voice had to be downloaded to both, 5 GB each.

The paths before this change, checked in the code and on two linked copies of Kollab:

| You are at | The agent runs on | Works | Who hears and speaks |
|---|---|---|---|
| The Mac's web UI | the same Mac | yes | the Mac |
| The Mac's web UI | another computer of the network | yes, tried for this change | the Mac; only words go to the other computer |
| The phone, linked to the Mac | either | yes | the Mac |
| The web UI of a computer without an Apple chip | anywhere | no | nobody |
| A terminal that is attached to an agent elsewhere | another computer | yes | the computer with the terminal |

## Goal and non-goals

Goal: voice works in the web UI of any computer as soon as one of a person's computers can hear and speak. Which one does
it is one choice for all of them, and most people never have to make it.

Not part of this:

- A server of one's own or an online service that hears and speaks. The next step uses the same seam.
- The terminal's `/voice`. It keeps its sound on the computer with the terminal.
- Voice models on computers without an Apple chip. The terminal can use Whisper Base and Kokoro there; the web UI does not.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 5 | Voice in the web UI of a Linux or Windows computer |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Everybody with a second computer |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for and approved on boards by the product owner |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 3 | One link, one request, one page |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | One more thing that crosses the network |

Priority score = 5 x 3 x 3 / (3 + 1) = 11.

## User experience

Most people see nothing new. Automatic takes this computer when voice is set up here, else another one that is on and has it,
else this one if it can run voice, else another one that can.

On a computer without an Apple chip, with a Mac on the same network:

1. You press the microphone. Set Up Voice opens, as on the Mac, and brings 0.1 GB instead of 5 GB.
2. The ring fills in a minute. The Mac brings its models if it does not have them yet, and the ring counts both. If it has
   them, it loads them in the meantime, and voice is ready when both are.
3. You talk. The Mac hears you and speaks, and the agent answers wherever it lives.

To choose a computer: Settings > Voice > Runs On.

- Loading: the list turns until every computer of the network has answered, six seconds at most. One that needs longer is Off.
- Failure: a computer that is off keeps its row for 30 days and says Off. One that lets nobody in says so.
- Remote budget over PhoneLink: Settings > Voice as before. Runs On adds one request of about 1 KB every five seconds while it
  is open, and one a second while a download runs.
- Accessibility: each computer is a button that says whether it is picked, as in the list of microphones. One that cannot be
  picked is disabled, and its row says why.

## Surfaces

- Web UI at 1280, 820 and 390 px: Settings > Voice > Runs On, the row Runs On, the setup page, the microphone's messages.
- The phone over PhoneLink: the same pages, about the computer that it is linked to.
- Desktop app and the phone apps: they show the same pages.
- Terminal, CLI flags, pipe mode: N/A.
- Agents and the hub: no tool and no prompt. A new kind of channel between two computers of a network, see Contract.
- Engine routes: below. No hook events.

## What people see

![Runs On](issue-904-voice-runs-on/runs-on.png)

![On a phone](issue-904-voice-runs-on/phone.png)

Your Own Server and Online Service come with the next step and are not on the page yet.

| Row | What it says |
|---|---|
| Automatic | Takes the best one that is on. Right now that is devbox |
| This computer | This Mac, Apple chip / This computer, Linux, no Apple chip |
| Another computer | Mac with an Apple chip / Linux, no Apple chip |
| Right side | Ready / 5 GB to download / a bar with the percentage / Cannot run voice / Off / Closed to other computers / Needs a newer Kollab |

The computer in use gets the button Download, 5 GB when something is missing, and Resume or Try Again after a stop. Its models
are listed below once voice is there.

| State | What the person reads |
|---|---|
| Nothing here or on the network can run voice, microphone pressed | Voice cannot run on this computer. / Choose Where It Runs |
| The picked computer is off, microphone pressed. Also with Automatic, when this one cannot run voice and studio has it | studio is off. Voice runs there. / Change |
| The microphone is pressed before the page knows that voice is missing | The setup opens, as with every other first press |
| The same, Settings > Voice | Voice Cannot Run on This Computer / It needs a Mac with an Apple chip. Another of your computers can hear you and speak. / Choose Where It Runs |
| No computer that is on can run voice, Runs On | Voice needs a Mac with an Apple chip that is on. You can add one in Network. / Open Network |
| The picked computer is off, Settings > Voice | studio Is Off / Voice runs there. Turn it on, or pick another computer. / Choose Where It Runs |
| The picked computer lets nobody in, or its Kollab is too old | The same page with studio Is Closed to Other Computers, or studio Needs a Newer Kollab, and what to do there |
| The link breaks during a talk | Nothing for two seconds, then "Looking for studio". After 20 seconds: studio does not answer any more. |
| Last line of the page | Your voice stays on this computer. / Your voice goes to studio, your own computer, and stays there. |

## Contract

The room of a talk stays on the computer whose web UI or phone app is used. Only the two jobs move: writing down what was
said, and speaking a sentence. A room asks for them in one place (`SpeechAdapter`), one spoken line or one sentence at a time.

- `kollabor_voice/far_speech.py`, class `FarSpeech`: the same methods as `SpeechAdapter`, for a computer that is not this one.
  One WebSocket for the whole talk. Its sound is Opus, 2 KB a second to the computer that hears and 5 KB a second back, and
  only spoken lines travel.
- `kollabor_voice/speech_link.py`, class `SpeechLink`: the other end, in the voice service, on `link.sock` in the voice folder.
  It holds the service's lease for the talk, so one talk at a time hears and speaks there, as before.
- `kollabor_voice/opus.py`: packs and unpacks the sound with the libraries that LiveKit brings along.
- `plugins/hub/network_attach.py`: a channel may lead to the voice service of a computer (`attach_voice`) instead of one of its
  agents (`attach_open`). It is the tunnel that opens an agent on another computer: sealed, ordered, paced, checked again on
  every frame. The engine asks its own network process for one with `relay.voice_link`, and gets a local socket.
- `plugins/hub/secure_conversation.py`: a sealed message crosses in pieces, and each waits for its answer. A piece is now 11 KiB,
  as much as every Kollab takes, and was 4. A line of four seconds is one piece.
- `relay.agent_settings`, operation `voice`, data `{"ask": "status", "with": {}}`: asks another computer about its voice, and
  changes it. It runs in that computer's own network process, so no web UI has to be open there. Questions that change no
  setting are `status`, `settings`, `wake` (the voice service runs) and `load` (its models are in memory too). Those that change
  something are `start`, `pause`, `pick_voice`, `save`, `bring`, `forget_own_voice`, `record`, `read`, `cancel`, `forget` and
  `runs_on`.
- A link is opened first and `wake` is asked only when that fails, so a talk with a Mac whose voice runs needs one question less.
  While this computer still brings its own part, the other one already loads its models.
- `kollabor_engine/voice_here.py`, class `HereVoice`: one computer's voice, asked the same way from here and from elsewhere.
- `kollabor_engine/voice_computers.py`, class `VoiceComputers`: the list, the choice, and who hears and speaks now.
- `GET /voice/computers`, `PUT /voice/computers {"id": ""}`. An empty `id` is Automatic. The `id` is the one that a computer has
  in the network, because two computers may have the same name, and one computer may be there with several folders.

```json
{"choice": "", "now": "3f0c", "automatic": "3f0c", "computers": [
  {"id": "3f0c", "name": "devbox", "here": true, "system": "Darwin", "apple_chip": true, "state": "ready",
   "downloaded": 5033888689, "total": 5033888689}]}
```

  `now` hears and speaks, and `automatic` would if Kollab picked. Each is empty when that computer cannot. `state` is one of the
  setup's, or `off`, `closed`, `old`.

- `GET /voice/setup` and `GET /voice/settings` are about the computer that hears and speaks. `here` says whether it is this one.
  While it does not answer, the setup's `state` is `away` and its `problem.kind` is `off`, `closed` or `old`.
- `POST /voice/sessions/{id}/link`: the room's process asks for a new link. Only for the engine's own token.
- `POST /voice/sessions` answers 409 `voice_not_set_up`, "Voice is not set up yet.", when a part is missing here or there. The
  page then opens the setup.
- `kollabor_voice/manifest.json`, `room`: the packages that a room needs on a computer that neither hears nor speaks. No
  model and nothing that opens a sound device, so it works on Linux without system packages.

## Configuration

- `voice.runs_on` in the global `config.json`: `{"id": "3f0c", "name": "studio"}`, the name for the messages while it is off.
  Empty, the default, is Automatic. It travels with the settings that the network's main computer hands out. A change on another
  computer is sent to the main one first, and refused with a reason when that one would put the old choice back.
- `voice-computers.json` beside it: the computers that were seen in the last 30 days, with name, system and whether they had
  voice, for the rows that say Off and for the message that names the one with voice.
- Voice, speed, models and Only My Voice stay on the computer that hears and speaks (`~/.kollab/voice/preferences.json` there).
  How the agent talks stays in `config.json`.
- Fixed in code: how long a lost link is looked for (20 s) and the bit rates. Nobody can judge these by ear or name.

## Packaging

Core. It is part of voice, and the network part is a few lines in a channel that exists.

## Security and privacy

- Sound and words travel inside the network's sealed channel. The relay sees sizes and times, never content.
- Only member computers under trust open may use a computer's voice. Contacts and computers under trust agents or manual are
  refused, a halt closes the channel, and the rules are asked again on every frame.
- A computer can refuse changes from the network with its switch for remote settings. Then others can use its voice as it is,
  and cannot download, pick or record anything there.
- The channel reaches the voice service only: it writes down sound and speaks text. It opens no file, no agent and no
  microphone of that computer.
- Neither computer keeps the sound.

## Scenarios

- If this computer has voice and Automatic is chosen, then nothing goes over the network.
- If this computer cannot run voice and another one that is on has it, then that one hears and speaks.
- If two can, then this computer is preferred, and a setup that runs here is not left for another computer.
- If the picked computer is off, then no other one takes over, because the person chose it, and the message names it.
- If a computer is off when a talk starts, then the microphone says so after a second or two. Only a talk that has begun waits
  20 seconds for it.
- If a computer comes back, then the next press finds it: an answer without any voice counts for three seconds only, and
  the network asks a computer for its agents as soon as its connection is back (before, up to 15 s later).
- If the link breaks while a line is written down, then the line is sent again and is heard once.
- If the link breaks while a sentence is spoken, then that sentence ends there and the next one is spoken in full.
- If somebody at that computer starts a talk, then the newest talk wins, as on one computer.
- If two computers talk through the same Mac, then the newest one wins and the other one says that voice is on in another chat.

## Failure modes

1. The other computer sleeps or loses the network: "Looking for studio", then the talk ends with its name.
2. Trust is changed during a talk: the channel closes, the talk ends with "studio does not allow this any more".
3. The voice service there stops: it is started again when the link is opened again.
4. The disk there is full: the setup says so with the same words as here.
5. The network's process on either side ends: the engine finds another agent of the network and opens the link again.
6. An older Kollab on the other computer: its row says that Kollab needs an update there.

## Decisions

- The room stays, the ears and the mouth move. WebRTC needs a direct path between the page and its room, and only this
  computer is sure to have one. Decided while building, from the numbers of the relay: 10 frames a second and client.
- One choice for all computers, in the synced settings. Decided by the product owner.
- A chosen computer that is off is not replaced. Decided by the product owner on the board of messages.
- No LiveKit server on the internet. Rooms stay on 127.0.0.1.

## Build plan

1. Voice package: Opus, the link and its two ends.
2. Network: the channel to the voice service, the operation `voice`.
3. Engine: list, choice, room without models, routes.
4. Web UI: Runs On, setup and messages.

## Test plan

- `packages/kollabor-voice/tests/test_issue_904_speech_link.py`: a line and a sentence over the link, cancel, lost link,
  a line that is sent again, the lease, sound in the wrong shape. `test_issue_904_adpcm.py`: the sound of a recording for Only
  My Voice, packed without a library.
- `tests/unit/test_issue_904_voice_channel.py`: who may open it, halt, trust that is changed during a talk, an agent's name
  that equals the channel's, contacts.
- `packages/kollabor-engine/tests/test_issue_904_voice_computers.py`: the order of Automatic, the choice, a computer that is
  off, the room's own setup, forwarded settings.
- `packages/kollabor-webui/frontend/tests/runs-on-904.test.tsx`, and `tests/acceptance/voice-runs-on-904.browser.mjs` at 1280,
  820 and 390 px.
- Live: two copies of Kollab with their own homes, joined over the real relay, one of them told that it has no Apple chip.
  A spoken line in, an answer out, the link cut and back, a talk on both at once.

## Measuring success

From the end of a line to the first sound of the answer, with the agent's own time taken out: at most 1.5 s more over the
relay than on one computer.

Measured on two linked copies of Kollab over the public relay:

- A line is written down 0.38 to 0.63 s later than on the computer itself.
- The first sound of a sentence comes 0.42 to 0.55 s later.
- After a break, the talk is on again about two seconds after the other computer is back.

## Docs, site and changelog

- `docs/features/voice-mode.md`, `docs/reference/agent-guide/hub.md`, the Learn topic Voice.
- `changes/904.added.md`, `changes/3393.fixed.md`.
- kollabor.ai: the voice page, with the release that has this.

## Open questions

None.
