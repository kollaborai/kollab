# Your own server or an online service hears you and speaks

Issue: #3685
Status: Approved
Owner: Voice service, engine, web UI settings
Priority score: 9 | Blocks go-live: no

## Problem

Hearing and speaking need a Mac with an Apple chip, this one or another one of the person's (#904). Two groups are left out:

- People with a graphics card in a server, their own or their company's. One such server could hear and speak for everybody.
- People with neither, who would pay a company to do it.

The room of a talk is not the problem: since #904 it runs on any computer and asks somebody else to write a line down and to
speak a sentence. Today that somebody can only be the voice service of Kollab.

## Goal and non-goals

Goal: a person types where their server is, presses Test, and talks. The same for an online service.

Not part of this:

- A voice server made by Kollab for graphics cards. This works with servers that exist.
- Only My Voice, the seven voices and the choice of models for a server. They belong to Kollab's own voice service.
- The terminal's `/voice`.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 5 | Voice without any Mac |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 2 | People with a server or a paid service |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for and approved on boards by the product owner |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | One class at a seam that exists, one form |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Three protocols that others may change |

Priority score = 5 x 2 x 3 / (2 + 1) = 10, less one point because LiveKit's protocol is not in our hands.

## User experience

Settings > Voice > Runs On has a second group under the person's computers.

1. You press Your Own Server. Its fields open under it.
2. You pick how it connects, type its address and what it needs, and press Test.
3. Kollab has a sentence spoken there, sends the sound back there and compares the words. When they are the same, the row says
   that it hears and speaks, and voice goes there from now on.
4. You press the microphone. The first time, this computer brings 0.1 GB for the room of a talk.

- Loading: the button says Testing until the answer is there, 30 seconds at most for each half.
- Failure: the page says what is wrong in one line. Nothing is saved, and voice stays where it was.
- Remote budget over PhoneLink: one request of under 1 KB for a test. Nothing is asked again and again.
- Accessibility: every field has a label. The result of a test is announced.

## Surfaces

- Web UI at 1280, 820 and 390 px: Settings > Voice > Runs On, the row Runs On, Settings > Voice, the setup, the microphone.
- The phone over PhoneLink: the same pages, about the computer that it is linked to.
- Desktop app and the phone apps: they show the same pages.
- Terminal, CLI flags, pipe mode: N/A.
- Agents and the hub: no tool and no prompt. The settings of a network carry the choice.
- Engine routes: below. No hook events.

## What people see

![Your own server](issue-3685-voice-on-a-server/own-server.png)

![An online service](issue-3685-voice-on-a-server/online-service.png)

Two things are not on the boards, because it does not work without them:

- **Voice**, a field next to the models. A server has its own voices, and most refuse to speak without a name.
- LiveKit needs the two models and the voice too.

| Connects with | Fields |
|---|---|
| API | Address, API Key, Hearing Model, Speaking Model, Voice |
| WebSocket | Address for Hearing, Address for Speaking, API Key, Voice |
| LiveKit | Address, API Key, API Secret, Hearing Model, Speaking Model, Voice |
| Online Service | Address, API Key, Hearing Model, Speaking Model, Voice. The fields start with OpenAI's |

| State | What the person reads |
|---|---|
| Nothing saved yet | Not set up, at the end of the row |
| The fields are open and voice goes somewhere else | Voice stays on devbox until the test passes. |
| Test passed | It hears and speaks |
| No answer | voice.example.com does not answer. |
| Wrong key | voice.example.com does not accept this API key. |
| Wrong address | voice.example.com has nothing at /v1/audio/speech. Check the address. |
| The server says what is wrong, for example with a model | voice.example.com says: model not found |
| MP3 instead of plain sound | voice.example.com sends sound that Kollab cannot play. It needs WAV or PCM. |
| It wrote down something else | It speaks, but it heard "..." |
| The same during a talk | The same line at the microphone. The talk goes on. |
| Settings > Voice, Agent Voice | alloy, from your own server |
| Settings > Voice, Only My Voice | Works when one of your computers hears you. |
| Last line of the page | Your voice goes to voice.example.com, your own server. / Your voice goes to api.example.com, a company's service. |

A saved server has a Remove button. It deletes the key too.

## Contract

- `kollabor_voice/speech_server.py`: `hear(server, sound)` and `speak(server, text)` for each way, and what went wrong in
  plain words. Only `aiohttp` and the standard library, because the engine's Test and the room use the same code.
- `kollabor_voice/server_speech.py`, class `ServerSpeech`: the methods of `SpeechAdapter` for a room, on top of it. The newest
  talk of a computer wins: it writes its number into `server-talk` in the voice folder, and the older one ends when it reads
  another number there.
- `kollabor_engine/voice_servers.py`, class `VoiceServers`: what is saved, the key, the test.
- `GET /voice/computers` also has `servers`, with a `server` and an `online` that are null while nothing is saved. A key is
  never in it, only `has_key` and `has_secret`. `choice` and `now` may be `server` or `online`.

```json
{"servers": {"online": null, "server": {"way": "api", "address": "https://voice.example.com/v1", "speak_address": "",
  "hearing_model": "parakeet-v3", "speaking_model": "vibevoice", "voice": "", "host": "voice.example.com",
  "company": false, "has_key": true, "has_secret": false}}}
```

- `POST /voice/servers/{server|online}` with the fields, and `key` and `secret` as null when they did not change: tests it,
  saves it and uses it. Answers as `GET /voice/computers`, or with a 4xx or 502 that says what is wrong.
- `PUT /voice/computers {"id": "server"}` goes back to a server that is saved. `DELETE /voice/servers/{kind}` forgets it.

### API

As at OpenAI. `POST {address}/audio/transcriptions` with a WAV file (16 bit, 16 kHz, mono) and `model`, answer
`{"text": "..."}`. `POST {address}/audio/speech` with `model`, `input`, `voice` and `response_format: "pcm"`. Sound that begins
with a WAV header is taken with its own rate, all other as 16 bit, 24 kHz, mono. The key goes as `Authorization: Bearer`.

### WebSocket

The key goes as `Authorization: Bearer`. One connection for each line and each sentence.

| Hearing | Speaking |
|---|---|
| Kollab: `{"type": "start", "sample_rate": 16000, "encoding": "pcm_s16le"}` | Kollab: `{"type": "speak", "text": "...", "voice": "..."}` |
| Kollab: the sound, in binary messages | Server: `{"type": "start", "sample_rate": 24000}` |
| Kollab: `{"type": "end"}` | Server: the sound, in binary messages, 16 bit, mono |
| Server: `{"type": "text", "text": "..."}` | Server: `{"type": "end"}` |

Either side may say `{"type": "error", "message": "..."}` and close. Kollab closes a sentence that nobody listens to any more.

### LiveKit

The messages of LiveKit Inference, `{address}/stt` and `{address}/tts`, signed with a token of the key and secret. An address
of LiveKit Cloud (`wss://name.livekit.cloud`) leads to its gateway. Without a hearing model LiveKit picks one.

## Configuration

- `voice.servers.server` and `voice.servers.online` in the global `config.json`. `key` and `secret` hold a reference to the
  keyring or the vault, as the keys of Providers do, and travel to the person's other computers the same way.
- `voice.runs_on`: `{"id": "server", "name": "voice.example.com"}`.
- Fixed in code: the time limits, and the shape of the sound. Nobody can judge them by ear or name.

## Packaging

Core. No new package: `aiohttp` is there on both sides.

## Security and privacy

- Lines that the person speaks and sentences of the agent go to the address that the person typed. The page names it.
- The key goes only to the address it was typed for: with another host the key must be typed again. Redirects are not followed.
- `http://` and `ws://` are taken only for this computer and a private network. Elsewhere anybody on the way could listen.
- A page never gets a key back. No key is in a log, in an error or in the state of a talk.
- What a server says is shown as plain text, 200 characters at most. Answers are limited in size and time.
- Automatic never picks a server.

## Scenarios

- If a server is saved and another computer is picked, then the server stays saved, and one press brings it back.
- If the test fails, then nothing changes.
- If the server stops during a talk, then the page says so with the next line or sentence, and the talk goes on when it is back.
- If a line gets lost with the connection, then it is sent once more.
- If a second talk starts on this computer, then the first one ends and its page says so.
- If the person talks over the agent, then the connection of that sentence is closed.
- If the main computer of the network holds the settings, then it gets the server and the key first, over the sealed channel.

## Failure modes

1. The server is off: the line of the table above, after 10 seconds at most.
2. The key was changed there: "does not accept this API key", in the test and in a talk.
3. A server that answers forever: a sentence ends after 60 seconds without new sound, and at two minutes of sound.
4. A server that sends a web page: "sends sound that Kollab cannot play".
5. The keyring is locked: "Type the API key again."

## Decisions

- One request for each line, after the person has stopped, as with Kollab's own service. Sound that is sent while the person
  talks would be faster and is possible later without a change for the person.
- Test is the only way to save. A server that was never heard would fail in the middle of the first talk.
- LiveKit means its hearing and speaking. A LiveKit server alone only carries sound.

## Build plan

1. Voice package: the three ways, the room's class.
2. Engine: saved servers, test, choice, room.
3. Web UI: the group Somewhere Else, the Voice page with a server.
4. Docs and the lesson.

## Test plan

- `packages/kollabor-voice/tests/test_issue_3685_speech_server.py`: each way against a small server in the test, every line of
  the table of errors, WAV and PCM, a redirect, limits. For LiveKit, its own client talks to the same small server first.
- `packages/kollabor-voice/tests/test_issue_3685_server_speech.py`: a room's line and sentence, cancel, the newest talk wins.
- `packages/kollabor-engine/tests/test_issue_3685_voice_servers.py`: save, key, host change, choice, sync, the room's config.
- `packages/kollabor-webui/frontend/tests/voice-server-3685.test.tsx`, and the suite `voice-runs-on-904` with a server.
- Live: a talk with a server on this computer that runs real models behind the API and the WebSocket way.

## Measuring success

From the end of a line to the first sound of the answer, with the agent's own time taken out: no more than on the computer
itself plus the way to the server and back.

## Docs, site and changelog

- `docs/features/voice-mode.md`, `docs/guides/voice-server.md` with an example server, the Learn topic Voice.
- `changes/3685.added.md`.
- kollabor.ai: the voice page, with the release that has this.

## Open questions

None.
