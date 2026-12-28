# Voice microphone mute

Issue: #1412
Status: Implemented
Owner: Web UI voice room

## Problem

During an active voice conversation, a person needs to pause microphone input
without stopping the voice session or losing its room.

## Goal and non-goals

Let the person mute and unmute the local microphone in the active web voice
session. Muted input is not read by the web audio pipeline or sent to the voice
service. Playback, transcription state, and the active voice session continue.
Terminal `/voice` behavior is outside this change.

## What people see

Since #3627 the microphone in the message box is the control: a press mutes it, a
second press turns it on again, and its look says which one it is. A failed change
leaves the last confirmed look and shows one line with **Try Again**. See
[the microphone in the message box](issue-3627-voice-microphone.md).

## Contract

`VoiceRoomController.toggleMicrophone()` changes local capture while preserving
the active voice session. Desktop sessions use the existing LiveKit room's
`setMicrophoneEnabled`. PhoneLink sessions use `PhoneAudio.setMuted`; muting
disconnects and stops the microphone stream while leaving the audio worklet and
call open for playback. Unmuting requests a fresh stream and reconnects it to
the existing worklet. Local mute state belongs to `VoiceRoomState` and is not
sent to or persisted by the engine.

## Scenarios

- If desktop voice is active and the person mutes, then LiveKit microphone
  publishing is disabled while the room stays connected.
- If desktop voice is muted and the person unmutes, then microphone publishing
  resumes in the same room.
- If PhoneLink voice is active and the person mutes, then microphone frames are
  no longer captured or sent while call playback and the call remain active.
- If PhoneLink voice is muted and the person unmutes, then a new microphone
  stream feeds the same call and session.
- If microphone access fails during unmute, then the UI stays muted and reports
  the failure.

## Failure modes

- A repeated mute request is idempotent and does not stop the session.
- A failed desktop track update preserves the prior mute state and exposes an
  error.
- A denied PhoneLink microphone request leaves the call muted and exposes an
  error.
- A late PhoneLink permission grant after the voice call stops has its tracks
  stopped and is not connected to the worklet.
- A mute request during session teardown is ignored; teardown still releases
  the room and call.

## Decisions

- Keep session mute local to the browser; the engine needs no protocol change.
- Stop PhoneLink microphone tracks on mute so the application does not keep
  capturing audio, then reacquire on unmute.

## Test plan

- `tests/issue_1412_voice_mute.test.ts`: desktop and PhoneLink mute transitions
  preserve the active session.
- `tests/issue_1412_phone_mute.test.ts`: muted phone tracks stop and no new
  microphone frames reach the transport; unmuting reconnects a fresh stream.
- Browser proof shows both accessible control states and saves screenshots.
- Sibling surfaces: desktop LiveKit and PhoneLink frame streaming.

## Docs and changelog fragment

- `docs/features/voice-mode.md`
- `changes/1412.added.md`

## Open questions

None.
