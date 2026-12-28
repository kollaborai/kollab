# Talk to the agent itself

Issue: #3506
Status: Implemented
Owner: Voice
Priority score: 11 | Blocks go-live: no

## Problem

Voice in the web UI did not talk to the agent. Two things stood in between:

- Words said while the agent worked were answered by a second, faster model (the Quick Model). It had no tools and no
  history, only the names of the running tools, so it could say "it is running the tests" and nothing else.
- The agent's written reply was read out, sentence by sentence. A reply is written to be read: it has paths, code,
  lists and results. The agent did not know that somebody listened, so it could not say a short version.

Seen in use: answers that sounded like a different agent, long read-outs, and "one moment" lines that led nowhere.

## Goal and non-goals

Goal: you talk to the agent you see on the screen. It hears you while it works, answers with what it knows, and says
only what is worth hearing.

Not part of this:

- Who is talking (only your voice interrupts, learning your voice). That is a later issue.
- `/voice` in the terminal. It keeps its reply format (`spoken_text`) and its own queue.
- New screens. The settings pages follow the approved mockups in their own issues.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 5 | You could not steer a working agent by voice |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Everybody who uses voice, on every turn |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for after daily use |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 3 | Worker, engine and agent change together |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | The notes to the agent need tuning with new models |

Priority score = 5 x 3 x 3 / (3 + 1) = 11.

## User experience

Before: you ask, a voice reads the whole written reply. You ask something while it works, another model answers.

After:

1. You press the microphone. The agent greets you.
2. You ask for something. The agent says one short line and starts.
3. You ask "is it green yet?" while it works. Your words reach it after the step it is on. It answers, and the work goes
   on.
4. You talk while it talks. It stops at once. It knows what you heard of its line and what you did not.
5. You say "stop". The work stops. You say "bye". Voice ends.
6. The chat keeps everything the agent wrote. What it said out loud is there too, and reads as its reply.

While the agent works, the strip above the message box shows Thinking, also in the moment before a line is heard.
Remote budget: nothing new. The page gets the same events as before; the lines come as audio.

## Surfaces

- Web UI and the phone over PhoneLink: no new screens. The Quick Model row in Settings > Voice is gone. The Voice column
  in Settings > Providers > Profiles picks the Profile that answers spoken words, as it already did.
- TUI: `/voice config` loses the same row. A window attached to the agent shows what it said.
- CLI flags, slash commands and pipe mode: N/A: nothing changes.
- Desktop app and the iOS and Android wrappers: they show the web UI.
- Agents and the hub: every agent gets the `speak` tool while somebody listens to it, and no agent has it otherwise.
  Agent CLIs (ACP) get it from Kollab's MCP server.
- Engine routes: `/voice/sessions/{id}/turns` answers with a receipt, `/voice/sessions/{id}/speech` is new, and
  `/voice/sessions/{id}/turns/{turn}/interrupted` is gone. Only the voice worker calls them.

## What people see

No new labels. What the agent reads is in `kollabor/llm/voice_mode.py`:

- when voice goes on: that the user listens, to say what they should hear with the speak tool in one or two short
  sentences, never paths, links, code, ids or lists, that the chat shows those words too, to say a line before long
  work, that a line can be misheard or come from the TV, and to answer with a single period when it was not for it or
  when nothing is left to write;
- when voice goes off: that the user reads again;
- once, when you talked over it: what you heard of its line and what you did not;
- once, after 20 seconds of silence while it works: to say a line, or to say it will be quiet until it is done;
- once, when the turn ends with only a written answer to spoken words: to say it.

A reply that is only a period never shows up in the chat, live or after a reload. Its row has no parts. Some models write
nothing at all after a line they said: that counts as the period. Any other reply that the model left empty has a blank
text part, and the page still says so.

## Contract

Voice mode is a state of the agent, not of a turn.

- `state.voice_mode {on, style}` (`kollabor/state/local.py`) turns it on or off. The engine renews it every 20 s and it
  ends by itself after 60 s, so an engine that died leaves no agent in voice mode. `on: null` changes nothing: the
  engine asks this way whether the agent is new enough, before it sets anything up.
- `speak(text, quiet=false)` (`packages/kollabor-agent/.../tool_definitions/voice.py`) publishes a `voice_say` event on
  the agent's display tap. It is offered only while voice mode is on, to native tool callers, to XML tool callers and
  to agent CLIs.
- `GET /voice/sessions/{id}/speech` is one NDJSON stream for as long as the room lives: `{"busy": true}` when the agent
  starts or stops working, `{"say": [sentence, ...]}` for a line, `{}` as a sign of life. Opening it turns voice mode
  on. Voice mode goes off when the room stops, or when the stream broke and no new one came for 15 s. The engine makes
  each line speakable (`spoken_sentences`) before it sends it.
- `POST /voice/sessions/{id}/turns` hands over the user's words and answers `{"accepted": true}`. `talk_over`, `heard`
  and `missed` say what they talked over.
- The notes ride on the newest message of a request (`QueueProcessor._attach_context`), never in the system prompt, so
  the prompt cache holds. An agent CLI gets them in front of its next words (`LLMService._acp_voice_notes`), also when
  the words are steered into a running turn.
- "Stop" and a goodbye (`kollabor_voice/responder.py`) are matched in code. No model is asked.
- At its spend limit (#2168) the agent makes no model call, so a fixed line (`VoiceMode.paused`) says that it paused:
  when the limit cuts its work, and after words the user says then. Messages of other agents do not bring it back. No
  greeting waits in the queue meanwhile. After a raise a spoken turn goes on under the voice rules and with the
  Profile picked for voice.
- A browser cancels the agent's voice only once it has heard a few seconds of it. For the first 3 s of that voice on a
  page, noise does not cut a line (it may be the line itself), and an utterance that repeats the line's words is dropped.
  Any other words are heard and cut the line. LiveKit's own guard hands the transcriber silence for those 3 s, so it is
  off (`Worker._guard`).

Replaced parts of older contracts are marked there: `docs/specs/voice-mode/livekit-web/contracts/event-stream.md`,
`speech-output.md`, `session-routing.md`, and "Talk-over" in `docs/specs/issue-301-livekit-voice-cutover.md`.

## Configuration

- Settings > Voice > Voice Prompt: Instructions and Personality reach the agent as "How to talk" in the voice note.
- Settings > Providers > Profiles, Voice column: the Profile that answers spoken words.
- Fixed in code: 20 s of silence before the reminder, 60 s lease. They are safety limits, not taste.

## Packaging

Core. The room, the engine and the agent have to agree on it; a plugin could not add the tool for a while and take it
away again.

## Security and privacy

- `speak` needs no approval in any mode: it is only the agent's own words, and it is how the agent asks for a yes.
- What may run in a voice turn does not change (`voice_tool_policy.py`, "Approvals by voice" in the issue 301 spec).
- Nothing new leaves the computer. Fewer calls do: no second model is asked.
- A spoken yes counts only for what the agent asked for out loud, and never when it was said over the agent's line.

## Scenarios

- If you ask while the agent runs a tool, then your words reach the model after that tool, the agent answers, and the
  tool is not cancelled.
- If the agent writes a long result and says one line, then you hear only the line and the chat shows both.
- If you ask while Kollab's own agent works, then your words show in the queue box at once, with Send Now and Remove,
  until the next step of the work takes them.
- If you talk over the greeting, then your words reach the agent like any others.
- If you cough while it talks, then the line goes on after 2 s and the agent is told nothing.
- If you talk over a line and two more wait behind it, then none of the three is said later, and the agent is told what
  you missed.
- If the TV says something, then the agent answers with a period and nothing shows up in the chat.
- If the model sends an empty answer after a line it said, then the turn is over, and nothing is asked again. If it said
  that it will be quiet until it is done, an empty answer is a failure and is tried again.
- If you type while voice is on, then the agent may answer in writing only. It is not asked to say it.
- If you turn voice off while it works, then the work goes on, the tool is gone from the next request, and the agent
  reads that you read again.

## Failure modes

1. The engine dies or the page's computer sleeps: voice mode ends by itself after 60 s, and the next message tells the
   agent.
2. The stream between worker and engine breaks: the worker opens it again after a second, and voice mode stays on for
   15 s. The new stream gets the lines the agent said meanwhile. Your words wait up to 5 s for it, then the page shows
   that the agent is not running.
3. The agent was started by an older Kollab and has no voice mode: the microphone shows a message that names the agent
   and says to restart it, before anything is downloaded.
4. The agent forgets to speak: it is asked once at the end of the turn, and once after 20 s of silence.
5. The turn fails (provider down, out of credit): the room says "I ran into a problem. Please look at the screen."
6. The agent says something with nothing speakable in it, such as only a code block: nothing is heard. The chat shows it.
7. The speech engine fails on a line: the page shows the error, and the chat shows the line.
8. An agent CLI cannot take words while it works: they wait for the end of its turn, and no reminder is sent.

Known limits:

- In a strict permission mode an agent CLI asks for its MCP tools itself, `speak` too, until you allow it for good.
- When voice goes off in the middle of a turn that voice started, the turn loses its voice grant, so its later tool
  calls come back refused. The agent says so in the chat.
- Words typed into a running voice turn join it without a grant of their own (fail closed), as before.

## Decisions

- The agent answers itself; no helper model (product owner): the helper could not know what the agent knows.
- Speaking is a tool, with a reminder when it is not used (product owner). A reply format with a spoken part was the
  alternative; it speaks only at the end of a message and has to be parsed out of every reply.
- The Quick Model row goes away (product owner): the Voice column in Profiles already says it.
- The notes travel with messages, not in the system prompt (voice): turning voice on or off would throw the prompt cache
  away.
- A talk-over does not stop the work (voice): talking to somebody who works is normal, and "stop" exists.
- The history is no longer cut to what was heard (voice): the agent is told instead, and the chat keeps what was written.

## Build plan

One lane, in this order: agent (voice mode, tool, notes), engine (stream, turns), worker (one line at a time), removal of
the old way.

## Test plan

- `tests/unit/test_issue_3506_voice_mode.py`, `test_issue_3506_speak_tool.py`, `test_issue_3506_agent_speaks.py`,
  `test_issue_3506_agent_cli.py`: state, notes, tool and reminders, for native agents and agent CLIs.
- `tests/unit/test_issue_3506_nothing_left_to_write.py`: a model that writes nothing after its last line.
- `tests/unit/test_issue_3506_waiting_words.py`, `test_issue_3506_quiet_reply.py`,
  `test_issue_3506_hidden_greeting.py`: words that wait for the agent, replies that stay quiet, and the greeting that
  nobody else sees.
- `packages/kollabor-engine/tests/test_issue_3506_speech_stream.py`, `test_issue_3506_running_turns.py`: the stream, the
  lease, who gets the words, and when the agent counts as working.
- `packages/kollabor-voice/tests/test_issue_3506_spoken_lines.py`, `test_issue_3506_first_words.py`,
  `test_issue_3506_stop_and_goodbye.py`: lines, the floor, talk-overs, words said over the first line, "stop" and
  goodbye.
- `tests/tmux/specs/voice-agent-answers.json`: `/voice config` without the row.
- Live: a real model and an agent CLI in a room, with recorded speech.

## Measuring success

Seconds from the end of your words to the first sound of an answer, from the strip above the message box (Total), for
a question asked while the agent works. The target is one step of the agent plus 2 s.

## Docs, site and changelog

- `docs/features/voice-mode.md`, `docs/features/learn.md`, `docs/reference/agent-guide/`.
- The Learn topic Voice Mode. Its picture is made again by the screenshot run.
- kollabor.ai: N/A: it does not name the Quick Model.
- `changes/3506.changed.md`, `changes/3506.fixed.md`, `changes/3506.removed.md`.

## Open questions

None.
