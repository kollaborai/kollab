# Knocks: per-contact trust (Always Allow, Ask Me)

- Issue: #3071
- Status: Draft
- Owner: Hub (agent network)
- Priority score: 4.5 | Blocks go-live: no

## Problem
A device accepted from a knock can only get trust `agents`: it reaches the agents it was allowed, and nothing else. A household device the owner fully trusts and a stranger's device that should check with the owner on every message get the same rule. `set_peer_trust` in `plugins/hub/relay_agent.py` refuses any other per-peer level ("a peer's trust can only be set to agents; open and manual apply to the whole network"). There is also no "ask me first" for incoming messages at any level. Network trust `manual` is about sending: a first message *from* this device needs a human `/connect authorize`. An incoming message on a `manual` device still gets in only from a device and agent the owner allowed, and then runs without asking (`docs/specs/agent-network-simple-flow.md`, Story 7).

Measured: the refusal in `set_peer_trust`, and `effective_trust`, where network `manual` wins over any peer value. Assumed, not measured: how many contacts a person keeps, and how often they want different rules for different contacts.

## Goal and non-goals
Goal: each contact on the Knock List has its own trust, chosen when the knock is accepted and changeable later from the list:
- **Always Allow**: its agents can message any of yours without asking. Messages only: it cannot open your agents, approve their tools or change their settings.
- **Ask Me**: a message from it to an allowed agent is held until the owner accepts or declines it. This is new: nothing holds an incoming message for the owner today.
- The existing per-agent allow (`agents`) stays the default between the two.

Non-goals: Agent Decides (#3072); answering a knock without saving the device (#3073); a log of contact messages (#3074); changing member devices that joined by code.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | A household device that never has to be allowed agent by agent, and a check on each message from a stranger's |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Anyone with contacts outside their own devices |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Asked for by the owner while testing knocks |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 5 | A new hold queue for incoming messages, the trust rule and its gates, two surfaces, tests |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | A third per-peer level every trust gate must respect |

Priority score = 3 x 3 x 3 / (5 + 1) = 4.5

## User experience
- Before: Accept a knock, then allow agents one at a time. An allowed agent's messages always go straight through.
- After: Accept, then pick Always Allow, Allow Some Agents (today's default) or Ask Me. Change it later from the contact's row in the Knock List (session panel Knocks card, #3075) or Settings > Network > Knocks.
- Loading: the choice shows the saved value once the knocks panel answers. Empty: a new contact shows Allow Some Agents. Failure: the panel's error line, and the old value stays.
- Remote budget over PhoneLink: no new requests. The choice rides the existing `connect-knocks` panel read (about 2 KiB, polled every 2 s only while the card is open) and one action call per change.
- Accessibility: a radio group with a label per choice, hover help on desktop only, 44 px targets on touch.

## Surfaces
- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: the contact view in the Knocks card and Settings > Network > Knocks get the trust choice.
- TUI: the knock screen lists each held message, with keys to accept or decline it; `/connect trust <device> open|agents|ask` sets it.
- CLI flags, slash commands and pipe mode: `/connect trust <device> <level>`; pipe mode unchanged.
- Desktop app (Kollab.app) and the iOS / Android wrappers: through the web UI.
- Agents and the hub: agents cannot change trust (`_require_human_network_context` already refuses remote model turns) and do not see a held message until it is accepted.
- Engine routes and hook events: no new route; the `connect-knocks` panel gets `trust`, `accept_message` and `decline_message` actions.

## What people see
- Choice labels: Always Allow, Allow Some Agents, Ask Me.
- Hover help: "Always Allow: this device's agents can message any of yours without asking. They cannot open your agents or approve their tools." / "Ask Me: new messages wait for you first." / "Allow Some Agents: it reaches only the agents you allow below."
- Contact row subtitle: "Always allowed", "May message N agents", "Asks you first".

## Contract
- `plugins/hub/relay_agent.py`: `set_peer_trust` accepts `open`, `agents` and a new per-contact level `ask` for a contact (a peer in `state.links`), and puts the old level back if the save fails. It keeps refusing a member device that joined by code. `ask` is a contact level only (`PEER_TRUST_LEVELS` in `device_names.py`, also used by the state loader); it never becomes a network level. `manual` stays network-wide, because it governs sending. `effective_trust` keeps network `manual` winning over `open`. The hold reads the saved level (`state.peer_trust`), so `ask` applies under `manual` too.
- Directory: a contact sees only the agents it was allowed. An Always Allow contact sees every published agent of this folder, with the same reduced fields, or it could not address one.
- Hold queue: where an incoming message passes the grant check (`require_grant=self.effective_trust(peer) != "open"`), one from an `ask` contact is stored in `plugins/hub/relay_conversations.py` with a new `held` state instead of being delivered. Accept moves it to `queued` once, and only if the contact, its grant and the agent are still there; Decline ends it. An answer to a message this device's own agent sent is not held: its `reply_to` must name that message, on the same thread, before its deadline, and at most 10 pass per message (fewer once the contact's end-of-turn frame has counted them). A held message expires at the deadline its sender set (10 minutes today). At most 20 are held per contact, and its held messages may leave at most 200 rows a day. Held rows do not use the shared active-task limits; accepting one for an agent whose queue is full leaves it waiting. The sender's receipt stays `queued`, and a decline or expiry sends nothing back: silence, as for a knock.
- Attach stays closed to contacts at every level: `attach_target` and `_invalidate_denied_attach_leases` refuse any peer in `state.links` before they read trust, and accepting a knock always adds the peer there. Keep that check first. A contact's `open` therefore only removes the grant check on messages (`require_grant`), so no new level is needed for message only.
- `kollabor/panels/connect.py`: `connect-knocks` gains a `trust` action (`{"key": <peer key>, "level": "open"|"agents"|"ask"}`) and the two message actions; `_card_data` contacts gain `"trust"` and `"held"`. Settings > Network > Knocks shows the same choice and the held messages as rows. A message too long to show whole there is accepted on the card, which reads all of it first.
- `plugins/hub/relay_agent.py` `_knock_allow`: lists contacts of every per-peer level, not only `agents`.
- Docs: `docs/specs/agent-network-simple-flow.md` section 4 (the model) lists three network-wide levels; it gains the per-contact ones.

## Configuration
- Saved per network in the relay state's `peer_trust` map (existing), per folder.
- Changed from the Knocks card, Settings > Network > Knocks, or `/connect trust <device> <level>`.
- Fixed in code: network `manual` removes a contact's `open`. That is the safety switch and stays a rule, not a setting.

## Packaging
Core, inside the bundled hub plugin (`plugins/hub/`), because trust gates live there.

## Security and privacy
- Always Allow widens who a contact can message, not what it can do: the receiving agent runs its tools under its own permissions, and the contact cannot open the agent, approve its tools or change its settings. The choice must say that, and only a human at this device can set it.
- Nothing new leaves the computer; the relay sees the same frames.
- A wrong default would be a hole, so new contacts stay at `agents` with nothing allowed.

## Scenarios
- If a contact is Always Allow and the network is `open` or `agents`, then its agents can message every local agent without asking, and a request to open one is still refused.
- If a contact is Always Allow and the network is set to `manual`, then that contact can message only the agents it was allowed.
- If a contact is Ask Me and the network is `open`, then only that contact's messages are held; member devices still go straight through.
- If a contact is changed from Always Allow to Ask Me after a message was delivered, then that message is not pulled back, and its next message is held.
- If a member device that joined by code is set to Ask Me, then the request is refused with the existing message.
- If a contact knocks again and is accepted, then it keeps the level and agents it had, and the card opens on them.

## Failure modes
1. Relay state write fails: the action returns the error, and the old level stays in memory and on disk.
2. A remote model turn tries to set trust: refused by `_require_human_network_context`.
3. The contact is removed while the choice is open: the action fails with "no longer on your Knock List", and the card returns to the list.
4. The owner never answers a held message: it expires with the message's own deadline, and the sender's own wait runs out.
6. This device restarts with messages held: they stay held until their deadline. Accept refuses one whose agent stopped or restarted, because a new session never inherits an old one's messages, and says to ask the sender to send it again.
5. Network trust is `manual`: the per-contact choice still saves, and the card says the network setting currently wins.

## Decisions
- Network `manual` beats a contact's `open`. Decided by the existing `effective_trust` rule ("manual always wins"); this spec keeps it so the owner has one switch.
- The default for a new contact stays `agents` with nothing allowed. Decided by `_bind_knock_peer` today; kept so accepting a knock never grants more than before.
- The choice set (Always Allow, Ask Me, plus today's per-agent allow) comes from the owner's knocks design review in December 2026.
- Always Allow is message only. A contact is someone else's device, and the attach check already refuses contacts whatever their trust; this spec keeps that.

## Build plan
1. Lane hub: `plugins/hub/relay_agent.py` (`set_peer_trust`, `_knock_allow`, the receiving check), the `held` state in `relay_conversations.py`, and tests. Waits on nothing.
2. Lane panel: `kollabor/panels/connect.py` (`trust` action, `_card_data`) and its tests. Waits on lane 1's contract only.
3. Lane web UI: `SessionKnocks.tsx` contact view and Settings > Network > Knocks. Waits on #3075 merging.
4. Lane TUI and command: `plugins/hub/relay_commands.py` `/connect trust <device>`. Waits on lane 1.

## Test plan
- Red first: `tests/unit/test_issue_3071_contact_trust.py`. It covers: set open, agents and ask on a contact; refuse it on a member device; network manual wins over open; an `open` contact's message is admitted with no grant while `attach_target` still refuses it; a message from an `ask` contact is held, delivered once on accept, refused on decline, and expires.
- Web: `frontend/tests/contact-trust-3071.test.tsx` covering the choice, labels and the network-manual note.
- tmux spec `tests/tmux/specs/connect_contact_trust.json`: `/connect trust` and the knocks screen.
- Live proof: two devices, a knock, each level, and one message per level; on the phone over PhoneLink too.
- Sweep: Settings > Network > Knocks Allow list and the session panel card.

## Measuring success
On a two-device fixture: an Always Allow contact's message reaches the agent with 0 prompts, and an Ask Me contact's message produces exactly 1 pending item. Both are checked by the live test on every release. There is no field telemetry yet (#421).

## Docs, site and changelog
- `docs/specs/agent-network-simple-flow.md` section 4, and the knocks section of `docs/reference/agent-guide/hub.md`.
- In the app: hover help on each choice.
- kollabor.ai: the network page's trust paragraph.
- `changes/3071.added.md`.

## Open questions
None.
