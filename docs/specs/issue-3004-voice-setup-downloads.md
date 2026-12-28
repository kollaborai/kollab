# Voice sets itself up fast, with VibeVoice as the default

Issue: #3004
Status: Implemented
Owner: Voice
Priority score: 14 | Blocks go-live: no

## Problem

The first press of the microphone led to a long wait, and part of it was for nothing:

- Everything came one after the other: packages, Whisper, Kokoro, more packages, one model, more packages, the other
  model. Most of the time only one server sent something.
- Whisper Base and Kokoro were downloaded and loaded for everybody, also for people who hear with Parakeet and speak
  with VibeVoice.
- The best voice was not the default. VibeVoice had to be found in the settings, and picking it started a second wait.
- VibeVoice's code came as an archive of its whole repository: 127 MB of demos and pictures around 0.3 MB of code, from a
  server that cannot continue a download. It asked for 103 packages, and speaking uses 36 of them.
- A dropped connection ended the setup with an error. A slow connection was cut off after 20 minutes, in the middle of a
  package.
- VibeVoice asked the internet for its tokenizer at every start, so it could not start without a connection.

Measured on an M2 Max on a connection of about 230 Mbit/s, with VibeVoice and Parakeet, before this change: 6 min 52 s
from nothing to "ready", and 29 to 30 s for a later start. Two of the minutes showed no progress at all.

Assumed, not measured: how many people gave up during the first setup.

## Goal and non-goals

Goal: the first press of the microphone ends in a voice that sounds good, as fast as the connection allows, and a dropped
connection costs only the time it was gone.

Not part of this:

- New screens. The progress ring, the one-page setup, pause and resume belong to #2976. This gives them what they show:
  one count over everything, and one per part.
- A setup that goes on after the page that waits for it is gone. That needs the engine to own the setup, and comes with
  #2976.
- Another computer that does the hearing and speaking (#904).

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | The longest wait in Kollab, at the first try of a feature |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Everybody who tries voice, and every later start |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Measured before and after |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | One package, no new screens |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | New engine versions are pinned as before |

Priority score = 3 x 3 x 3 / (2 + 0) = 14.

## User experience

Before: press, wait 7 minutes through steps whose names say little, hear Kokoro. After:

1. You press the microphone. The strip above the message box says "Downloading voice, 0.0 of 5.0 GB" and counts up.
2. The packages and the models come at the same time. "Installing voice support" shows only when nothing is left to
   download.
3. Hearing and speaking load at the same time. The agent greets you with VibeVoice, in the voice Carter.
4. Later starts take 18 to 25 s instead of 29 to 30 s, and need no internet.

When it fails, one sentence says what to do (see "What people see"). What is downloaded is kept.
Remote budget: nothing new. The page reads the same `detail` text from the same events.
Accessibility: no new control.

## Surfaces

- Web UI and the phone over PhoneLink: no new screens; the setup texts below.
- TUI: `/voice on` and `/voice status` show the same texts.
- CLI flags, slash commands and pipe mode: N/A: nothing changes.
- Desktop app and the iOS and Android wrappers: they show the web UI.
- Agents and the hub: N/A: agents do not start a setup.
- Engine routes and hook events: no route and no event changes. The waiting for a voice worker counts from its last
  message, not from its start.

## What people see

- `Downloading voice, 2.2 of 5.0 GB`
- `Installing voice support`
- `Voice needs 6.4 GB of free space, and this computer has 3.0 GB. Make room, then try again.`
- `The internet connection dropped. What is downloaded is kept: try again to go on.`
- `Kollab could not download a part of voice (404). Try again later.`
- `The disk of this computer is full. Make room, then try again.`
- `Kollab could not install voice support. Check the internet connection, then try again.`

In Settings > Voice, Speech Engine says VibeVoice on a Mac with Apple silicon when nothing was picked. A picked Kokoro
stays picked.

## Contract

All of it is in `packages/kollabor-voice/src/kollabor_voice/`, except the last row.

| File | Owns |
|---|---|
| `parts.py` | What the picked engines need: packages and files for `support`, `hearing` and `speaking` |
| `manifest.json` | Every pinned file with its size and SHA-256, now with VibeVoice's code, model and tokenizer, and the size of each package set |
| `bootstrap.py` | `Setup`: what is missing, the free space, three things at a time, one report twice a second. `start_with`: an engine starts first, and its packages are checked only when that fails |
| `assets.py` | One download that goes on where it stopped, and copies that Hugging Face tools left on this computer |
| `audio.py`, `speech.py`, `transcription.py`, `service.py` | Whisper and Kokoro load when they are used; hearing and speaking load at the same time |
| `vibevoice_worker.py` | Loads the code, the model and the tokenizer from this computer, in half precision on a graphics chip |
| `client.py`, `livekit_worker.py`, `kollabor_engine/voice_livekit.py` | Waiting ends when nothing moves for a while, not after a fixed time |

`~/.kollab/voice/setup.json`, which a waiting chat reads until the service answers:

```json
{
  "state": "downloading",
  "detail": "Downloading voice, 2.2 of 5.0 GB",
  "downloaded": 2200000000,
  "total": 5033888689,
  "parts": {
    "support": {"state": "ready", "downloaded": 180000000, "total": 180000000},
    "hearing": {"state": "downloading", "downloaded": 1500000000, "total": 2645532829},
    "speaking": {"state": "installing", "downloaded": 520000000, "total": 2208355860}
  },
  "pid": 4711,
  "updated_at": 1798236661.5
}
```

`state` is `downloading`, `installing`, `starting` or `error`; a part can also be `ready`. A package set counts when it is
installed, because its installer reports no bytes.

## Configuration

- `tts_engine` in `~/.kollab/voice/preferences.json`: the default is now `vibevoice` on Apple silicon and stays `kokoro`
  elsewhere, where VibeVoice would run on the processor and could not keep up with speech. Settings > Voice and
  `/voice config` change it.
- `HF_HUB_CACHE` and `HF_HOME` say where Hugging Face tools keep their files, as they do for those tools.
- Fixed in code: three things at a time, the pauses between new tries (1 to 30 s, six times, from the start again after
  every new byte). Nobody can judge better values, and wrong ones make a setup fail.

## Packaging

Core: it is how the bundled voice package sets itself up.

## Security and privacy

- Every file is pinned by size and SHA-256 and checked before it is used, also a copy from the Hugging Face folder.
  VibeVoice's code, model and tokenizer were pinned by name only.
- After the setup no start asks the internet for anything.
- Servers asked: huggingface.co, github.com, pypi.org and its file server, as before. Nothing about the person is sent.

## Scenarios

- If nothing was picked and the computer is a Mac with Apple silicon, then voice speaks with VibeVoice; elsewhere with
  Kokoro.
- If Kokoro was picked, then it stays, and VibeVoice is not downloaded.
- If VibeVoice and Parakeet are picked, then Whisper Base and Kokoro are not downloaded.
- If Parakeet stops, then Whisper takes over, and is downloaded then if it was never used.
- If the connection drops for a minute, then the setup goes on from the same byte.
- If the setup is cancelled or killed, then the next one goes on from what is there.
- If the models are in the Hugging Face folder, then they are checked and used, and take no second place on the disk.
- If the packages of an engine are damaged, then its start fails, they are installed again, and it starts.

## Failure modes

1. No internet: six new tries in about a minute, then "The internet connection dropped. …". Everything is kept.
2. A server says a file does not exist: asked once, then "Kollab could not download a part of voice (404). …".
3. The first bytes of a file are damaged: the file is downloaded once more from the start; a second mismatch is an error.
4. Too little space: said before anything is downloaded, with both numbers.
5. One part fails: the others finish first, so a new try has less to do. Then the first error shows.
6. A busy computer makes the check of installed packages slow: they count as fine, and are not installed again.
7. VibeVoice cannot start: an error that says why. Voice does not change to another voice by itself.

## Decisions

- VibeVoice is the default, and only the needed models are downloaded, at the same time (product owner).
- An error waits for the other parts (engineering): what they bring is needed anyway.
- Packages go first (engineering): when everything started together, the two model files took the connection, and the
  packages, which still have to be unpacked and checked, came last.
- VibeVoice's code as 17 files, with the five packages it imports (engineering): the archive arrived last, 3.5 minutes
  into a setup, and everything waited for it. The files come from the same commit of the same repository, and are the
  same bytes. Its other packages (a web server, a video library, a plotting stack) are not used for speaking.
- No check of the packages before a start (engineering): it took as long as the import that the start does anyway.
- VibeVoice in half precision (engineering): that is how its file is stored. It takes 3.1 GB instead of 6.6 GB of
  memory. On 16 lines, 204 words, it is as fast, and Parakeet understood 202 words of it and 203 in full precision.
- One connection per file (engineering): four and eight connections were not faster (29 and 21 MB/s, against 27).

## Build plan

One lane: the parts share `bootstrap.py` and `assets.py`.

## Test plan

- `packages/kollabor-voice/tests/test_issue_3004_voice_setup.py`: what is needed, downloads that drop, are damaged or
  gone, parts that come at the same time, the counts, free space, packages, engines that start without a check.
- `packages/kollabor-voice/tests/test_issue_3004_voice_engines.py`: only the picked engine loads, hearing and speaking
  load at the same time, Whisper takes over, VibeVoice gets local files, waiting ends when nothing moves.
- `packages/kollabor-engine/tests/test_issue_3004_worker_wait.py`: the engine waits as long as the worker reports.
- tmux: N/A: no screen changes, and the setup downloads 5 GB. The texts are covered by the tests above.
- Live: setups from nothing and later starts in an empty home, with real downloads; one with the connection cut, one
  killed in the middle; a start without internet; a real sentence spoken by VibeVoice and understood by Parakeet.

## Measuring success

On the same computer and connection as above, each start with an empty home or with everything in place:

| | Before | Now |
|---|---|---|
| From nothing to "ready" | 6 min 52 s | 4 min 32 s |
| From nothing until everything is on the computer | not measured | 3 min 14 s |
| Later starts | 30.4 and 29.3 s | 25.4 and 17.7 s |
| A start without internet | not possible | 18.4 s |
| Memory of VibeVoice | 6.6 GB | 3.1 GB |

The computer was busy and short on memory during the "now" runs, so loading took longer than it has to: earlier setups
of the same change took between 4 min 18 s and 5 min 48 s.

Three sentences went through the finished setup with the calls a voice room uses: VibeVoice spoke them and Parakeet
understood every word. The first sound came after 1.6 s for the first sentence and after 0.3 to 0.4 s for the others.

## Docs, site and changelog

- `docs/features/voice-mode.md`: setup, engines, what is local.
- In the app: the Learn topic about voice follows with #2333.
- kollabor.ai: its voice page names Kokoro as the default; that sentence changes with the release that has this.
- `changes/3004.changed.md`.

## Open questions

None.
