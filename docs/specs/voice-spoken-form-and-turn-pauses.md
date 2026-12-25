# Voice spoken form and turn pauses

Issue: #3500, #3501  
Status: Implemented  
Owner: Voice runtime  
Priority score: N/A: the source issues do not include factor scores | Blocks go-live: no

## Problem

Voice replies can sound like written technical text: paths, links, commit ids,
versions, percentages, issue numbers, and emoji are not spoken in a useful way.
In the web voice room, a person can also be cut off by a short pause, and a
transcription that finishes late can split one sentence across turns.

## Goal and non-goals

Make shared voice output speak common technical text naturally, while keeping
the on-screen transcript unchanged. Let people pause to think and keep transcript
segments that belong to one utterance together.

This does not add a pause setting, alter written replies, change date/time/money/
fraction/phone-number handling, or change voice screens or controls.

## Value and priority

N/A: issues #3500 and #3501 do not record the factor scores needed to rank this
work. This spec does not assign new scores.

## User experience

- A person uses voice as before. Spoken replies describe a path as a file or
  folder, a URL as a link, a commit id as a commit, and technical numbers in
  conversational words. The chat keeps the original reply.
- A person can pause mid-sentence for between 0.7 and 4 seconds. LiveKit uses
  dynamic endpointing to adapt within that range. If transcription is still
  running when speech ends, the worker waits for it and sends the complete
  utterance as one message.
- Loading and error states do not change. Empty speech produces no new UI state.
- No screens or network request sequence change, so screen-size remote budgets
  do not apply. No new controls are introduced; existing keyboard, screen reader,
  and touch behavior is unchanged.

## Surfaces

- Web UI at 1280, 820, and 390 px: voice audio uses the shared spoken form and
  voice turns wait for the configured pause; layout and visible transcript stay
  unchanged.
- TUI: spoken output uses the shared formatter where voice output is available;
  no TUI control or layout changes.
- CLI flags, slash commands, and pipe mode: N/A; no command surface changes.
- Desktop app and iOS / Android wrappers: same shared voice behavior where the
  voice room is available; no wrapper-specific contract changes.
- Agents and the hub: N/A; neither is changed.
- Engine routes and hook events: N/A; no route or event contract changes.

## What people see

The transcript remains exactly as written. In speech, a path is described as a
file or folder, a plain URL as “a link,” and a markdown link keeps its visible
words. A commit id is “a commit”; a version is spoken group by group; percentages
and issue / PR numbers are spoken as words. Emoji and struck-through text are
not spoken. Sentence punctuation after a path is retained.

## Contract

- `kollabor_voice.spoken_form.spoken_form` owns the deterministic transformation
  of visible response text for speech. Applying it more than once is idempotent.
- Markdown and emoji filtering runs on each complete sentence clip so LiveKit's
  streaming filters do not split filtering at spaces.
- Dates, times, money, fractions, and phone numbers retain their existing
  handling. The chat display text is not rewritten.
- The voice worker creates the LiveKit session with dynamic endpointing:
  `mode=dynamic`, `min_delay=0.7`, `max_delay=4.0`, and `alpha=0.9`.
- When an endpoint arrives while transcription is still in flight, the worker
  waits for that transcription and publishes the parts as one user message.
  Non-speech noise after the words does not hold the completed turn open.

## Configuration

No new setting. The endpointing values are fixed defaults; LiveKit adapts within
the minimum and maximum delay.

## Packaging

The shared implementation belongs to `packages/kollabor-voice`; all voice
surfaces reuse it rather than adding surface-specific formatters.

## Security and privacy

The change applies to existing visible response text before speech synthesis. It
adds no data route, setting, secret, or new remote disclosure. Existing speech
review and filtering remain in force.

## Scenarios

- If a reply names a file path and a commit id, then speech says “a file” and
  “a commit” while the transcript keeps the path and id.
- If a reply includes `0.36.1`, `85%`, an issue number, or a PR number, then
  speech says the groups and values in words.
- If a reply includes a plain URL or markdown link, then speech says “a link” or
  retains the markdown link's visible words, respectively.
- If a person pauses in the middle of a sentence, then the room waits within the
  dynamic 0.7-to-4-second range before ending the turn.
- If transcription is still finishing at the speech endpoint, then the worker
  sends the completed transcript as one message.
- If the text contains dates, times, money, fractions, or phone numbers, then
  their existing speech handling remains in effect.

## Failure modes

- A path at sentence end must retain its period in spoken output.
- A second formatting pass must not change the first pass's result.
- An emoji or struck-through span must not be spoken.
- An in-flight transcription after the endpoint must not be dropped or published
  as a separate partial turn.
- A cough or other short noise after the words must not keep a completed turn
  waiting for another transcript.

## Decisions

- Reuse the shared speech formatter so web, phone, and terminal voice output do
  not diverge.
- Use LiveKit dynamic endpointing with the issue's stated bounds and alpha,
  rather than adding a user setting.
- Preserve written text independently from spoken text.

## Build plan

- Completed: extend the shared spoken form and its regression coverage in
  `packages/kollabor-voice/src/kollabor_voice/spoken_form.py` and
  `packages/kollabor-voice/tests/test_issue_3500_spoken_words.py`.
- Completed: configure endpointing and join late transcription in
  `packages/kollabor-voice/src/kollabor_voice/livekit_worker.py`, covered by
  `packages/kollabor-voice/tests/test_issue_3501_pauses.py`.
- Completed: document the user-facing behavior in `docs/features/voice-mode.md`.

## Test plan

- `test_issue_3500_spoken_words.py`: each normalization rule, idempotence, and
  long-input behavior.
- `test_issue_3501_pauses.py`: session endpointing values, sentence filters,
  in-flight transcription joining, and noise after the spoken words.
- Live voice-room check: pause after the first half of a sentence, finish it,
  and verify it arrives as one message.

## Measuring success

The listed spoken-form examples match their expected words, all relevant tests
pass, and a live mid-sentence pause produces one complete user message. Measure
turn latency from the last word to the agent's turn when evaluating the pause
change.

## Docs, site and changelog

The user-facing behavior is documented in `docs/features/voice-mode.md`. The PR
has separate changelog entries for issues #3500 and #3501.

## Open questions

None.
