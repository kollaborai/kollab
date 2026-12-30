# Knocks: Let In Once, answer a knock without saving the device

- Issue: #3073
- Status: Draft
- Owner: Hub (agent network)
- Priority score: 2.0 | Blocks go-live: no

## Problem
Accepting a knock always saves the knocking device as a peer. `_accept` in `plugins/hub/knocks.py` calls `bind_incoming`, which is `_bind_knock_peer` in `plugins/hub/relay_agent.py`. That names the device, sets its trust to `agents`, approves its key and links it. After that it stays on the network until someone removes it. A one-off exchange (a delivery agent confirming a time, a stranger's question) leaves a permanent entry the owner has to clean up.

Measured: `_accept` and `_bind_knock_peer` in the current code. Assumed: how often people take one-off knocks.

## Goal and non-goals
Goal: a ringing knock offers **Let In Once** beside Accept. It lets that device message one of your agents, the one named on the button's row. It is never saved as a contact, and its access ends after an hour or when you press End Now.

Non-goals: per-contact trust (#3071); screening (#3072); changing what Accept does.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Removes cleanup after one-off knocks |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 1 | One-off knocks are occasional |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | Came up in the knocks design review, as one choice among several |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | A time-limited binding and its expiry |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Expiry must stay correct across restarts |

Priority score = 3 x 1 x 2 / (2 + 1) = 2.0

## User experience
- Before: Accept (device saved) or Decline.
- After: step 1 of the ringing walkthrough (#3075) offers Accept, Let In Once, Decline, Block. Let In Once skips step 2, because access goes to one agent only: the agent whose chat you answer from, named beside the button. A knock addresses a device and never names an agent. The Knocks card shows the device under "In For An Hour" with time left, and End Now.
- Loading: "Letting <device> in…". Failure: the panel's error line, and the knock keeps ringing, as Accept does today.
- Remote budget over PhoneLink: no new requests; the card's existing `connect-knocks` read (about 2 KiB, every 2 s while open).
- Accessibility: same button row as Accept; 44 px targets on touch.

## Surfaces
- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: the walkthrough's step 1 and a card section for temporary guests.
- TUI: the knock screen: `o` on a ringing knock, and a Let In Once section where `e` ends a guest.
- CLI flags, slash commands and pipe mode: N/A. A ringing knock is answered on the knock screen; no command answers one today.
- Desktop app (Kollab.app) and the iOS / Android wrappers: through the web UI.
- Agents and the hub: the chosen agent sees the guest like any allowed contact for that hour.
- Engine routes and hook events: `connect-knocks` gains `accept_once` and `end_guest`.

## What people see
- Button: Let In Once, only when the agent it opens is known. Hover help: "<device> can message <agent> for one hour. It is not added to your Knock List." The lines under the buttons name the agent too.
- Card section "In For An Hour": "<device>", then "<agent> · 52 min left", and End Now.

## Contract
- `plugins/hub/knocks.py`: `act("accept_once", {"id", "agent"})` answers the knock as accept but calls a new `bind_guest` instead of `bind_incoming`. An unwired `bind_guest` refuses. `act("end_guest", {"route"})` ends a guest now.
- `plugins/hub/relay_agent.py`: `_bind_guest_peer(sender_key, device, agent, expires)` binds the key as `_bind_knock_peer` does (name, trust `agents`, link, approval), grants exactly one agent, and records the guest with its expiry in the relay state (`guests` in `relay_state.py`). The link stays, because the link is what keeps a stranger out of attach, settings and the member list. Ending a guest removes its grants, name, trust, link, approval and record. A failed answer undoes the same set. Expiry is checked on every call from a guest, on the one-second tick, and at start before the relay connects; a saved expiry more than an hour ahead of the clock counts as expired.
- `kollabor/panels/connect.py`: `accept_once` action; `_card_data` gains `guests`.

## Configuration
- Time limit: one hour, fixed in code. A setting can follow when someone needs another length.
- Fixed in code: one agent per guest, no tool approvals beyond that agent's own permissions.

## Packaging
Core, in the bundled hub plugin, beside the existing accept path.

## Security and privacy
- A guest key is approved for a limited time. The expiry has to survive a restart, so it is written to the relay state, not held in memory only.
- The guest can reach only the agent you picked; trust is `agents` with one grant. `/connect trust` and `/connect allow` refuse to widen it.
- The relay sees the same frames as an accepted knock.

## Scenarios
- If the device is already a contact or a member, then Let In Once is refused and nothing it has changes.
- If the owner presses End Now, then the guest is removed at once.
- If an agent finishes a turn, then the guest stays and can message again until its hour ends.
- If the limit passes mid-conversation, then the guest's next message is refused, and a reply the agent is still writing is dropped.
- If the owner Accepts a device that is currently a guest, then the guest is ended first and it becomes a normal contact with nothing allowed yet.
- If this device restarts while a guest is in, then the guest is still removed at its saved expiry.
- If the same device knocks again after its guest time ended, then it rings like any new knock.

## Failure modes
1. Expiry write fails: Let In Once is refused and the knock keeps ringing.
2. The device restarts mid-guest: expiry is checked on start; expired guests are removed before the relay connects.
3. The answer cannot reach the knocker: the binding is undone, as for Accept.
4. Name clash with an existing device: refused with the existing "already on this network" line.
5. Guest cap reached (20 at once): refused with "too many guests right now".

## Decisions
- Access goes to one agent only. Decided in this spec so a one-time guest never gets more than one agent.
- One hour, or End Now, ends it. A finished turn does not: the hub has no "conversation over" signal, only a frame after every single turn, so ending on that frame would cut a guest off after one exchange. The button, the card and the hover help all say one hour. Issue #3073 first proposed ending with the conversation; this replaces it. The hour matches the knock redial window (`REDIAL_MINUTES = 60`).
- Whether to offer this at all comes from the owner's knocks design review in December 2026. It stays a separate issue so the walkthrough in #3075 ships without it.

## Build plan
1. Lane hub: `relay_agent.py` `_bind_guest_peer`, `guests` state and expiry; `knocks.py` `accept_once`. Waits on nothing.
2. Lane panel: `kollabor/panels/connect.py` action and data. Waits on lane 1's contract.
3. Lane web UI: walkthrough button and card section (`SessionKnocks.tsx`). Waits on #3075.
4. Lane terminal: the knock screen in `plugins/altview/knocks_altview.py`. Waits on lane 1.

## Test plan
- Red first: `tests/unit/test_issue_3073_let_in_once.py`. It covers: binding is one agent; removal at expiry and on End Now; a contact and a member refused; expiry after restart; Accept over a guest; undo on a failed answer.
- Web: `frontend/tests/let-in-once-3073.test.tsx`.
- tmux spec: N/A. A ringing knock lives in the running daemon, so a spec without a second device cannot seed one; `test_issue_3073_let_in_once.py` drives the knock screen's keys instead.
- Live proof: two devices, a knock, Let In Once, one exchange, then confirm removal; on the phone too.
- Sweep: Settings > Network > Knocks.

## Measuring success
On a two-device fixture: after End Now, the device is absent from approvals, grants and the Knock List within 5 seconds. After a restart past the expiry, it is absent before the relay reconnects.

## Docs, site and changelog
- `docs/specs/agent-network-simple-flow.md` Story 5 (a stranger knocks), and `docs/reference/agent-guide/hub.md`.
- In the app: hover help on the button.
- kollabor.ai: the knocks paragraph.
- `changes/3073.added.md`.

## Open questions
None.
