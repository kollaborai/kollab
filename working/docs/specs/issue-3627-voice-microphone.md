# The microphone in the message box shows what voice is doing

Issue: #3627
Status: Implemented
Owner: Web UI voice room
Priority score: 22.5 | Blocks go-live: no

## Problem

While voice was on, the web UI put up to five lines of text above the message box: a mute control with its own status
text, a red stop button, a status word, four timings, what is being downloaded, and a note about the model. Nothing of
it helps while you talk, and it moved the page. The microphone itself turned red and only meant "stop".

Seen in every voice state of version 0.35.0 (left column of the first picture): nobody could tell at a glance whether
Kollab hears them, whether they are muted, or whose turn it is. When voice ended with an error, its text was the
engine's own ("Voice worker exited before joining."), without a way to go on.

Assumed, not measured: how many people stop using voice because of it.

## Goal and non-goals

Goal: you look at one button and know whether Kollab hears you. Nothing to read while you talk.

Not part of this:

- The setup on one page, and the ring at the top right of every screen (#2976). Until then the ring around the
  microphone and one line show the download, and the X stops it.
- Naming the chat or the computer that has voice, and choosing where voice runs (#904, #3393).
- The terminal's `/voice` row.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | "Does it hear me?" is the first question in every talk |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 5 | Every second of every talk; the send and stop buttons change for everybody |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for by the person who uses it most, and approved on the pictures |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | One package, one small addition to the Mac app |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | Less code than before |

Priority score = 3 x 5 x 3 / (2 + 0) = 22.5.

## User experience

Before: press the microphone, read a strip, look for the word that says Kollab listens. After:

1. You press the white microphone. It turns grey with a ring around it, and an X opens beside it. The microphone stays
   where your finger is.
2. It turns green and breathes: talk. The glow follows your voice, so you see that it hears you.
3. The agent's face thinks, then its mouth moves while you hear it. Talk over it and it stops.
4. A press mutes, a press unmutes, the X ends the talk.

- Loading: the ring spins, or fills with what is downloaded. While something is installed or downloaded, a line says so.
- Empty: voice off is one white microphone.
- Failure: one line and the one button that fixes it. The line goes when you type.
- Remote budget over PhoneLink: no new requests and nothing that polls.
- Accessibility: every button is reachable with Tab and says what a press does. A status for screen readers says when
  voice starts, hears you, is muted or is off, and stays silent until voice is used. After the X was pressed with a key,
  the keyboard goes on from the microphone. Buttons are 44 px on touch screens. With reduced motion nothing breathes,
  spins or follows.

## Surfaces

- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: all changed the same way. On a phone three buttons leave
  too little room to type, so there they go under the text.
- TUI: N/A, `/voice` keeps its status row.
- CLI flags, slash commands and pipe mode: N/A.
- Desktop app: Kollab.app gives the page a link to the Mac's microphone settings. The phone apps: N/A.
- Agents and the hub: N/A.
- Engine routes and hook events: N/A, the page reads the events it already got.

## What people see

![The microphone, today and new](issue-3627-voice-microphone/microphone-today-and-new.png)

| What happens | The buttons | A press on the microphone |
|---|---|---|
| Voice is off | White microphone | Talk |
| Voice starts | X, grey microphone with a ring | Nothing yet |
| Kollab listens | X, green microphone that breathes | Mute |
| You talk | X, green microphone whose glow follows your voice | Mute |
| The agent works | Stop, X, green microphone; the agent's face thinks | Mute |
| The agent talks | X, green microphone; the agent's mouth moves | Mute |
| You are muted | X, grey microphone with a line through it | Unmute |
| You type while voice is on | Send, X, microphone | Mute or Unmute |
| You type while voice is off | Send | |

Cards on hover: **Talk** "Talk instead of typing. The first time, Kollab sets voice up for you.", and once the engine
said where the words go: "Talk instead of typing. Your voice stays on this computer. Only the words go to chatgpt.com."
**Mute** "Kollab hears you now." **Unmute** "Kollab cannot hear you now." **Turn Voice Off** "You can keep typing."

![When something goes wrong](issue-3627-voice-microphone/when-something-goes-wrong.png)

| Line | Button | What it does |
|---|---|---|
| The microphone is blocked. | Allow Microphone | Kollab.app: opens the Mac's microphone settings. A browser: asks again |
| Press the icon next to the address, then switch the microphone on. | Try Again | After a browser said no again |
| Turn the microphone on for Kollab in your phone's settings. | Try Again | The same on a phone |
| No microphone found. | Try Again | Starts again |
| The microphone did not switch. | Try Again | Mutes or unmutes again |
| Voice is on in another chat. | Use It Here | Ends it there, starts it here |
| Voice needs a speech model. | Install (2.5 GB) | Picks Parakeet v3, downloads it and starts |
| Voice cannot run on this computer. | | |
| This computer ran out of memory. | Start Again | Starts again |
| Voice stopped. | Start Again | Starts again. The engine's own words show when the pointer rests on the line |
| Setting up voice: 900 MB of 2.5 GB. | | Only while something is installed or downloaded |

The other cards of the second picture (the internet drops, the disk is full, pause) belong to #2976, and the last two
rows (another computer) to #904.

## Contract

All in `packages/kollabor-webui/frontend`:

- `src/voice/microphone.ts` turns the voice room's state into a `Microphone` (look, ring, press, X) and a `VoiceNotice`
  (line, button). No React, so every state is a plain test.
- `src/voice/voice-buttons.tsx` draws the X, the microphone, its ring and its glow, and the one line.
- `src/voice/voice-room.tsx`: `useMicrophone()` and `VoiceNotice` connect them to the room. A page that cannot reach the
  room gets the same buttons from `terminalMicrophone()` in `src/voice-mode.tsx`, which types `/voice`.
- `composerButtons()` in `components/assistant-ui/thread.tsx` decides which buttons stand in the message box. It
  replaces the slot whose buttons lay on top of each other.
- `RoomLike.level()` is how loud the local microphone is, 0 to 1: LiveKit's own analyser on a computer, the frames that
  go to the computer on a phone. The glow reads it once per frame and only while the person talks.
- `VoiceRoomState.trouble` says why there is no microphone (`blocked`, `denied`, `missing`), from the name of the
  browser's error. `latency`, `bargedIn` and the `voice.metrics` event are no longer read by the page.
- `desktop/src-tauri/src/desktop.rs`: `window.kollabDesktop.microphone` on macOS, a link the window answers by opening
  the settings.
- `packages/kollabor-voice`: a room asks the voice service every second whether it still has voice. When another chat
  took it, the room says "Voice is active in another chat" and ends. Before, it stayed open and its page went on showing
  that Kollab listens.

## Configuration

No settings.

## Packaging

Core web UI: it replaces a part of the message box.

## Security and privacy

Nothing new leaves the computer. The loudness is worked out in the page and never sent or kept. The link to the
microphone settings opens one fixed page, whatever else the link says.

## Scenarios

- If voice is off and the message box is empty, then the microphone shows; if there is text, then send shows in its place.
- If voice is on and there is text, then send joins the X and the microphone; if the text goes, then send goes.
- If the engine says that voice is ready but the microphone is not connected yet, then the microphone is not green.
- If the person mutes and the agent talks, then the microphone stays grey while the agent's mouth moves.
- If the X is pressed while voice starts, then the start ends and the microphone is white.
- If the microphone is pressed again while the last talk still closes, then voice starts as soon as that talk is gone.
- If `/voice` listens already, then the microphone is green and a press turns `/voice` off.
- If voice ends by itself, then the line says why; if the person types, then it goes.
- If a hiccup is reported and the talk goes on, then its line goes with the next turn.
- If another chat starts voice, then this chat turns white at once and says "Voice is on in another chat."; if it takes
  voice back, then the other one says it.

## Failure modes

- The microphone is blocked in the browser: the line, and the button asks again. If the answer stays no, the line says
  where to change it.
- The analyser cannot start: the microphone works, the glow stays small.
- The change of the microphone fails while muting: the look stays at the last confirmed state, and the line offers
  Try Again.
- The voice program ends: "Voice stopped." with Start Again. The reason that came first wins over "The voice worker
  stopped.", which always comes last.
- The page is in the background: the glow stops with the frames of the browser; voice goes on.
- A page on another computer: the buttons switch `/voice` on the computer that runs Kollab, and wait while a turn runs.

## Decisions

- No words for what voice does, and no timings (product owner, on the pictures above). The timings stay in the voice
  service's log.
- Green instead of red while it listens, and a press mutes instead of ending the talk (product owner).
- The microphone never moves (product owner). So the X opens beside it, and a new button never lands under the pointer.
- Stop stands left of the X, and send never covers it (product owner).
- A start that only loads the models shows the turning ring and no line, also when it is slow: nothing is set up then.
- The X also shows during the first setup, other than in the first picture, until the setup page of #2976 has its own
  way to stop.

## Build plan

One lane: the page's state, the buttons, the message box, the Mac app's link, the texts.

## Test plan

- `tests/voice-microphone-3627.test.tsx`: every look, button, card, line, status text and the glow, red first.
- `tests/acceptance/voice-microphone-3627.browser.mjs`: the whole app at 1280, 820 and 390 px through every state with a
  pretend engine. Same place for the microphone, same height of the message box, nothing outside of it, 44 px on touch,
  nothing that moves with reduced motion.
- `desktop.rs`: `page_gets_the_links_the_window_answers`.
- Live: a real talk through the engine, two chats that take voice from each other, and a blocked microphone.
- Sibling surfaces: the message box of a room (one stop or send button), the phone's recorded voice test, the store
  pictures.

## Measuring success

How much the message box grows when voice starts: 0 px, checked by the browser proof at the three sizes (before: by up
to five lines of text). Lines of text shown during a talk that works: 0 (before: up to 5).

## Docs, site and changelog

- `docs/features/voice-mode.md`, `docs/specs/voice-microphone-mute.md`, `docs/specs/shell-look.md`.
- Learn: one sentence of the voice lesson; the new lesson is #2333.
- kollabor.ai: N/A, no page shows the strip.
- `changes/3627.changed.md`.

## Open questions

None.
