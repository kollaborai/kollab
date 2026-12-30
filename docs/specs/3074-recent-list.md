# Knocks: Recent list of contact messages and their outcomes

- Issue: #3074
- Status: Draft
- Owner: Hub (agent network) and web UI
- Priority score: 13.5 | Blocks go-live: no

## Problem
Once a contact is on the Knock List, nothing shows the owner what that contact has been sending or what happened to each message. Did it reach an agent, or was it refused by trust? The records exist: `plugins/hub/relay_conversations.py` keeps incoming requests in `tasks` (peer, agent, payload, state, created, updated) and conversation events in `conversation_events` (peer, kind, payload, state, created). A message refused by trust is kept nowhere: `admit` raises before it writes. No screen lists any of this per contact.

Measured: the two tables and their columns in the current code. Finished rows are kept for a day. Assumed: a day is far enough back.

## Goal and non-goals
Goal: the Knocks card (#3075) gets a **Recent** section, newest first. Each row is a message from a contact: the device, when, the text cut at 3 lines with a hover card for the full text (tap on touch), and the outcome:
- delivered to <agent>
- refused by trust
- waiting for you (once #3071's Ask Me lands; nothing holds an incoming message today)
- declined, or let through by <agent> (once #3072 lands)

Non-goals: a search or export; messages between the owner's own member devices; changing what is stored.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | The owner cannot see contact traffic today without reading the database |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Anyone with contacts |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for by the owner in the knocks design review |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | Read-only query plus one card section |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | Reads existing records |

Priority score = 3 x 3 x 3 / (2 + 0) = 13.5

## User experience
- Before: no list; the owner sees only the ringing and missed knocks.
- After: the Knocks card lists the last 20 contact messages under Recent, and each contact's view lists its own. A message that waits for the owner (#3071) has its Accept and Decline at the top of the card, and reads "Waiting for you" here.
- Loading: the section shows nothing until the panel answers. Empty: "No messages from contacts yet." Failure: the panel's error line; the rest of the card still shows.
- Remote budget over PhoneLink: rides the existing `connect-knocks` read. 20 rows with 280-character previews add at most about 8 KiB to the current 2 KiB. It is polled every 2 s only while the card is open.
- Accessibility: each row is a list item with the device, time and outcome in its label; 44 px targets on touch.

## Surfaces
- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: a Recent section in the Knocks card and in each contact's view.
- TUI: N/A in this issue; the `/connect` conversation list already shows tasks.
- CLI flags, slash commands and pipe mode: N/A.
- Desktop app (Kollab.app) and the iOS / Android wrappers: through the web UI.
- Agents and the hub: no change; agents do not read this list.
- Engine routes and hook events: no new route; `connect-knocks` data gains `recent`.

## What people see
- Section label: Recent.
- Row: "<device> · Dec 20, 7:34 PM", the text (3 lines, full text on hover), then the outcome in muted text: "Delivered to <agent>", "Refused: not allowed to message <agent>", "Waiting for <agent>", "Ended before an answer", "Declined".
- Empty line: "No messages from contacts yet."

## Contract
- `plugins/hub/relay_conversations.py`: `recent_from_contacts(room, peers, limit=20)` returns `{id, peer, device, agent, text, at, outcome}` from incoming messages in `tasks`, bounded contact identity snapshots, and `contact_refusals`, no older than a day. Contact snapshots retain only the newest 20 per peer and 200 overall, and store the device name needed after removal. `note_refused` writes `contact_refusals` when trust refuses a contact's message. `conversation_events` is not used: it also holds this device's own replies. The text is cut to 280 characters for the list; the hover card fetches the full text by id while the message remains in the one-day recent window.
- `plugins/hub/relay_agent.py`: `knocks("list")` adds `recent` for current contacts and live one-hour guests; bounded message snapshots keep recently removed contacts visible by their saved device name. Each row carries the sender's `key`, so a contact's view shows its own messages only, also when a removed device had the same name.
- `kollabor/panels/connect.py`: `_card_data` gains `recent`; a `message` read returns one row's full text.
- Outcomes: `held` waits for the owner; `queued` waits for its agent; `delivered`, `running`, `waiting_answer`, `reply_pending` and `completed` were delivered; `rejected` was declined; `failed`, `cancelled` and `interrupted` ended before an answer; a `contact_refusals` row was refused.

## Configuration
- Row count 20 and preview length 280 are fixed in code: they size the response over PhoneLink.
- Recent contact identity snapshots and refused messages are saved in the hub's conversation database for at most a day.

## Packaging
Core hub plus the web UI card; it reads the hub's own records.

## Security and privacy
- The text shown is what a contact sent to this device. It stays on this device and is shown only to its owner.
- The full text is fetched only on hover or tap, and only for one row.
- The new local data is bounded: refused text plus contact message IDs and device-name snapshots stay in this device's database for at most a day. Nothing new reaches the relay.

## Scenarios
- If a contact's message was refused because the agent was not allowed, then the row says so and names the agent.
- If a message is held by Ask Me (#3071), then the row says Waiting for you, and the top of the card offers Accept and Decline.
- If a contact is removed, then its recent rows stay visible under its saved device name until they age out.
- If two contacts send at once, then rows are ordered by time received.
- If a member device (not a contact) sends a message, then it is not listed.
- If a device let in for an hour (#3073) sends a message, then it is listed while that guest grant is live.

## Failure modes
1. The conversation database is locked: `recent` comes back empty with a note, and the rest of the card shows.
2. The same message is refused, then sent again and allowed: it shows once, as delivered.
3. A `tasks.state` value the mapping does not know: shown as "Unknown outcome (<state>)", never hidden.
4. Very long text: the preview is cut server-side, so the list stays small over PhoneLink.
5. A row's full text is requested after it was deleted: the hover card says "This message is no longer kept."

## Decisions
- Show only contacts (peers in `state.links`), not member devices. Decided in this spec because the request was about who knocked.
- Cut at 3 lines, not 2 as first filed. Decided in the owner's knocks design review in December 2026, which set 3 lines for knock text across the card.

## Build plan
1. Lane store: `relay_conversations.py` `recent_from_contacts` and tests. Waits on nothing.
2. Lane hub and panel: `relay_agent.py` list data and `kollabor/panels/connect.py`. Waits on lane 1.
3. Lane web UI: Recent section (`SessionKnocks.tsx`, reusing `ClampText`). Waits on #3075 and lane 2.

## Test plan
- Red first: `tests/unit/test_issue_3074_recent_contacts.py`. It covers: ordering; the contact-only filter; the 20 limit; the 280 cut; every known state mapped; unknown state shown.
- Web: `frontend/tests/knocks-recent-3074.test.tsx` covering rows, empty and cut text.
- tmux spec: N/A, no terminal change.
- Live proof: two devices, two messages (delivered and refused), checked on the phone too.
- Sweep: the contact view and the top-level list.

## Measuring success
On a two-device fixture with one message of each outcome, every row appears with the right outcome within one card refresh (2 s). The `connect-knocks` response stays under 12 KiB with 20 rows.

## Docs, site and changelog
- `docs/reference/agent-guide/hub.md` knocks section.
- In the app: none beyond the section label.
- kollabor.ai: N/A.
- `changes/3074.added.md`.

## Open questions
None.
