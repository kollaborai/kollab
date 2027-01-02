# Voice sets itself up on one page, and a ring shows how far it is

Issue: #2976
Status: Implemented
Owner: Web UI voice room, engine
Priority score: 22.5 | Blocks go-live: no

## Problem

The first press of the microphone needs about 5 GB. Nothing explained that. The setup belonged to the chat it was
started in: opening another agent ended it 11 seconds later without a message, a reload ended it too, and the only sign
of it was a line in that one chat. Settings > Voice showed the engines with "Not installed yet" and no button. All of
this was measured in version 0.35.0 with an empty home folder.

Nobody could hear a voice before it was downloaded, so the choice of a voice was a guess.

## Goal and non-goals

Goal: the first press explains voice on one page while it is already downloading, and the person can close it and go on
working. Whatever screen they are on, one ring shows how far it is, and it tells them when they can talk.

Not part of this:

- Speed and size of the download itself (#3004), and what the microphone shows during a talk (#3627). This builds on both.
- The voice settings after the setup, and picking where voice runs or lighter engines (#904, #3393). Until those pages
  exist, Settings > Voice shows only the setup while it is not finished.
- The terminal's `/voice`. It uses the same downloads and keeps its status row.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 5 | Without it the first try of voice often ends without a message |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Once for each computer, but for everybody who tries voice |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | The failures were measured, the pages were approved by the product owner |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | One engine module, one page, one ring |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | The list of voices comes from the sample files |

Priority score = 5 x 3 x 3 / (2 + 0) = 22.5.

## User experience

1. You press the microphone for the first time. Settings opens at Voice, and the download is running already.
2. You press a name and hear that voice at once, also before anything is downloaded: the samples come with Kollab. You
   read what the microphone's four looks mean.
3. You close the page and keep working. A card shows for a moment where it went: into the ring at the top right. The
   microphone has the same ring.
4. You switch chats, reload the page or close it. The download goes on. If Kollab restarts, it goes on by itself.
5. When everything is here, the card says "Voice Is Ready" and waits. Start Talking starts the talk in the open chat.

- Loading: a bar with the amount and the time left on the page, one bar for each part in the ring's card.
- Empty: before the first press there is no ring. Settings > Voice says "Talk to your agents instead of typing." with
  the button Set Up Voice and how much it downloads.
- Failure: what stopped it, what is kept, and one button. When the internet drops, Kollab also tries again by itself
  every 30 seconds.
- Remote budget over PhoneLink: one request when the app opens (under 1 KiB). While a setup runs and the page is visible,
  one such request every second; it stops with the setup and while the page is hidden. The samples are files of the app
  (106 KB together) and never come over PhoneLink.
- Accessibility: everything is a button with a name and reachable with Tab. The ring's name has the percentage, and a
  status for screen readers says when voice is setting up, stopped or ready, not every percent. Buttons are 44 px on touch
  screens. The card opens without taking the keyboard.

## Surfaces

- Web UI at 1280, 820 and 390 px: the page in Settings > Voice; the ring in the header of every page, beside the session
  panel on a desktop, in the page header on a tablet and a phone.
- The phone over PhoneLink: the same, with its own words: voice downloads to the computer, not to the phone, and the
  phone's microphone is the one that hears you.
- TUI, CLI flags, slash commands and pipe mode: N/A.
- Desktop app and the phone apps: they show the same page.
- Agents and the hub: N/A.
- Engine routes: four new ones, below. No hook events.

## What people see

![The setup page](issue-2976-voice-setup-page/setup-page.png)

![The ring and its card](issue-2976-voice-setup-page/ring-and-card.png)

![On a phone](issue-2976-voice-setup-page/phone.png)

| State | The page says | The ring's card says | Button |
|---|---|---|---|
| Not set up | Talk to your agents instead of typing. / 5 GB download, one time | No ring | Set Up Voice |
| Downloading | Kollab is downloading voice, 5 GB, only this once. Pick a voice meanwhile, or close this and keep working. | Setting Up Voice, About 4 min left, and Hearing, Speaking, Voice Support with their amounts | Close on the page, Pause on the card |
| Loading the models | Everything is here. Kollab gets it ready now. | Setting Up Voice, Almost ready | Close |
| Paused | The download is paused. | Setup Paused / 2.2 of 5.0 GB is kept | Resume |
| Internet away | The download is paused. | Internet Dropped / 2.2 of 5.0 GB is kept | Try Again |
| Disk full | The download is paused. | Not Enough Space / 7 GB needed, 3 GB free | Check Again |
| Memory full | Everything is here, but voice did not start. | Not Enough Memory / Close some apps, then try again. | Try Again |
| Anything else | The same | Setup Stopped / the reason | Try Again |
| Ready | Press Start Talking. That is all. | Voice Is Ready | Start Talking |
| Ready, no chat open | Open a chat and press its microphone. That is all. | Voice Is Ready / Open a chat and press its microphone. | |

The microphone during the setup: the ring around it, and the card "Voice Is Setting Up. Press to see the setup again."

On a computer that cannot run voice nothing downloads and no ring shows. The press says "Voice cannot run on this
computer."

## Contract

- `kollabor_engine/voice_setup.py`, class `VoiceSetup`: the one setup of a computer. The disk says what is here, and the
  file `asked` in the voice folder says what the person wants: absent, `yes` or `paused`. The engine starts it again when
  it finds `yes`.
- `GET /voice/setup` answers `state` (`needed`, `running`, `paused`, `ready`, `error`, `unsupported`), `problem` (`kind`
  is `internet`, `space`, `memory` or `other`, with `detail`, and `needed` and `free` for the disk), `downloaded`,
  `total`, `seconds_left`, `parts` (`support`, `hearing`, `speaking`), `computer` and `voice`.
  `POST /voice/setup/start`, `/pause` and `/voice` (`{"voice": "Emma"}`) answer the same. A phone may call all four.
- `kollabor_voice/control.py`, `stop_setup`: ends the setup's own process within seconds, unless somebody else still waits
  for it, such as the terminal's `/voice`. The ten seconds of #2975 stay for a chat that went away without a word.
- `src/voice/voice-setup.ts`: `VoiceSetup`, the page's copy of that state, what is open, and the words. No React.
- `src/voice/setup-ring.tsx`: the ring and its card. Each header has one, and only the one on the screen opens its card.
- `src/components/panels/VoiceSetupPage.tsx`: the page, loaded when it is needed. A voice is one file in
  `src/voice/samples`; the page lists what is there.
- `useMicrophone()` in `src/voice/voice-room.tsx` sends a press to the setup while voice is not on the computer.
- An engine without these routes: the page behaves as if there were no setup, and the microphone works as in #3627.

## Configuration

No new setting. The picked voice is the speech engine's voice that the settings already have.

## Packaging

Core engine and core web UI: the microphone is part of the message box.

## Security and privacy

The routes sit behind the engine's token like the other voice routes. `computer` is the computer's name, which the
person already sees in the sidebar. The name of a voice is checked against the list. To tell "internet away" from other
errors the engine asks pypi.org for a page, which it downloads from anyway.

## Scenarios

- If voice is not on the computer and the microphone is pressed, then the page opens and the download runs.
- If somebody opens Settings > Voice without pressing the microphone, then nothing downloads until Set Up Voice is pressed.
- If the page is closed, then the card shows for 4 seconds; if the pointer is on it or on the ring, then it stays, and if the
  pointer reaches it while it fades, then it comes back.
- If the setup is paused, then the download ends within three seconds, and nothing starts it again by itself: no press of
  the microphone, no reload, no restart.
- If the internet drops, then the ring says so and the setup tries again; if it is back, then it goes on.
- If the setup gets ready while the page is open, then the page says so and no card covers it.
- If it gets ready while Settings shows something else, then the card opens when Settings closes.
- If two pages are open, then both show the same setup.
- If the engine is away for a moment, then the ring keeps what it knew.
- If the speech engine is not VibeVoice, then the page has no list of voices.

## Failure modes

- The voice service does not answer while it loads its models: after 30 seconds the setup says so and offers Try Again.
- The memory is full: tried once more, then said with what helps.
- The disk is full: checked before the first byte, with how much is missing.
- A sample does not play: "This sample cannot play here.", and the voice is saved.
- The engine stops during the download: the parts that are here stay, and the next engine goes on from the same byte.

## Decisions

- One page instead of steps, and no check of the microphone (product owner).
- The first press starts the download at once; pausing is one press (product owner).
- The setup belongs to the computer, not to a chat (product owner).
- The recorded samples come with Kollab, because hearing a voice is the only way to choose one (product owner).
- The card of a finished setup waits. A person who went to another window must find it there.
- The engine keeps the wish in a file instead of its settings: it is gone when the setup is done.

## Build plan

One lane: the engine's owner of the setup and its routes; the page's copy of the state; the ring, the card and the page;
the headers and the microphone.

## Test plan

- `packages/kollabor-engine/tests/test_issue_2976_voice_setup.py`: states, pause, going on after a restart, every kind of
  problem, the routes.
- `packages/kollabor-voice/tests/test_issue_2976_pause.py`: a stopped setup ends soon, and goes on for whoever still waits.
- `tests/voice-setup-2976.test.tsx`: the first press, polling, the card, the page, the words.
- `tests/acceptance/voice-setup-2976.browser.mjs`: the whole app at 1280, 820 and 390 px with a pretend engine.
- Live: a real first setup with an empty voice folder: press, pause, reload, another chat, no page at all, a new engine,
  ready, and a talk.

## Measuring success

Setups that end because another chat was opened or the page was reloaded: 0 (before: every one). From the press to an
explanation of what is happening: under a second (before: none).

## Docs, site and changelog

- `docs/features/voice-mode.md`.
- Learn: the voice lesson is #2333.
- kollabor.ai: the voice page names the first setup; it changes with the release that has this.
- `changes/2976.added.md`.

## Open questions

None.
