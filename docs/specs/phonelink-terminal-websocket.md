# PhoneLink Terminal WebSocket tunnel

Issue: #2053
Status: Implemented
Owner: Kollab

## Problem
PhoneLink's fetch transport cannot carry a browser WebSocket. The Terminal view used ten-second HTTP polls, which continuously occupied the phone's ordinary request slots and could start polling before the shell's open message reached the engine.

## Goal and non-goals
Carry Terminal WebSocket frames over the existing encrypted PhoneLink session, keep terminal receives in the stream lane, and make the HTTP fallback cancelable and correctly ordered. The tunnel only admits the engine's session terminal route; it is not a general WebSocket proxy.

## What people see
PhoneLink Terminal tabs connect and exchange shell input and output while other app views remain available. LAN browser terminals use the Web UI's `/engine` WebSocket proxy; the HTTP socket fallback remains for PhoneLink transports that do not carry WebSockets.

## Contract
- `WS_OPEN`, `WS_MSG` and `WS_CLOSE` are encrypted phone session packet operations, each keyed by a random 32-character stream id.
- The host accepts only `/sessions/{session_id}/code/terminal`, invokes the engine ASGI app directly, and injects the loopback bearer token into the internal auth message.
- WebSocket receives use the stream request lane. The phone never receives the bearer token.
- HTTP fallback opens the terminal link before polling, aborts polling on close/failure, ignores repeated close, and assigns `/terminal/links/{link}/poll` reads to the stream lane.

## Scenarios
- If a phone opens one or several terminal tabs, then each tab owns an independent tunneled ASGI WebSocket.
- If a tab opens a shell and sends input or resize, then engine terminal messages reach the daemon and its output returns to that tab.
- If either side closes, then the ASGI task and mux stream are canceled and removed.
- If the phone transport is unavailable, then the existing HTTP terminal path remains available and releases its poll on close.

## Failure modes
- Invalid stream ids are rejected before opening an ASGI task.
- Any path outside the terminal route is refused.
- A duplicate stream id or more than eight streams per phone is refused.
- An engine that does not accept the socket within fifteen seconds closes the stream.
- A terminal message over 256 KiB is rejected.
- A transport close aborts the phone's pending receive and cancels host streams.

## Decisions
- The tunnel invokes the existing engine ASGI WebSocket route so terminal auth and daemon behavior stay in one implementation.
- The host injects terminal auth because the phone must not receive the loopback token.
- The terminal poll fallback uses the existing stream lane because its JSON long poll is not detected as an event stream.

## Test plan
- `tests/unit/test_issue_2053_phone_websocket.py` checks two concurrent streams, host-side auth, terminal open/input/resize/output/close and stream cleanup.
- `packages/kollabor-webui/frontend/tests/issue-2053-terminal-socket.test.ts` checks native mux selection, host-side auth, fallback ordering and abort behavior.
- `packages/kollabor-webui/frontend/tests/issue-2053-phone-terminal-mux.browser.mjs` stages a phone terminal shell in Chromium and saves `issue-2053-phone-terminal.png`.
- Existing PhoneLink stream lane and Terminal HTTP socket tests cover sibling behavior.

## Docs and changelog fragment
- `docs/features/phone-access.md`
- `changes/2053.fixed.md`

## Open questions
None.
