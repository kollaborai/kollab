# Knocks in the agent's session panel

Issue: #3075
Status: Implemented
Owner: Web UI
Priority score: 9.0 | Blocks go-live: no

## Problem

Knocks were available only in Settings > Network > Knocks. A ringing notice said
**Answer** and sent the person to Settings, where they had to understand the
Accept, Reject, and Block actions and find the separate **Allow** step. There
was no chat surface for copying this device's address, knocking another device,
or expecting a knock. Issue #3075 reports these problems after a live two-device
knock test on #3040. The assumption that people want to answer a knock from the
chat they are using was not separately measured.

## Goal and non-goals

Add a **Knocks** row below Context in a networked folder's session panel. The row
opens a card that supports the existing knock operations and guides a person
through adding a ringing device, then choosing which agents it can message.

This work does not add per-contact trust (#3071), Agent Decides (#3072), Let In
Once (#3073), a recent-message list (#3074), or per-agent knock addresses
(#3042). Those require separate backend work.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Answering a knock no longer requires Settings or prior knowledge. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Anyone on a network who gets or sends knocks. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | Requested after a live knock test. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | Uses existing panel actions plus one action. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Adds another surface for the knocks panel. |

Priority score = 3 x 3 x 3 / (2 + 1) = 9.0.

## User experience

- The row appears in every folder with a network, including when nothing is
  ringing or missed. It shows **N ringing** in the highlight color or **N
  missed**.
- The card copies this device's knock address without displaying it, accepts a
  pasted full address (`domain/c/<16 hex>`) or bare 16-hex route, and supports
  **Expect A Knock**, **Knock List**, **Missed**, and **Blocked** actions.
- A ringing knock has two steps. Step 1 offers **Accept**, **Decline**, and
  **Block** with explanations. Accept adds the device to the Knock List and
  advances to step 2. Step 2 lets the person choose which agents the device may
  message; no agent is allowed until selected. Action results appear near the
  relevant controls, with refusals distinguished from confirmations.
- Knock text is clamped to three lines. The full text is available in a hover
  card and expands on touch. Status dots align with the first line.
- The notice above the composer says **View**. It opens the card in a chat in
  the folder that received the knock, opening the session panel or phone sheet
  first. If there is no chat in that folder, it opens Settings > Network >
  Knocks.
- The card reads the existing `connect-knocks` panel once when opened, then
  every two seconds while open and visible. It stops polling while hidden and
  reads once when visible again. The measured first response was 2.19 KiB with
  one contact and two missed knocks; no response over 4 KiB was observed with
  five contacts.
- Loading waits for the panel response. Empty state: **Accept a knock and its
  device shows up here.** Read failure: **Knocks are unavailable right now.**
  Action errors remain visible in the card.
- The row has `aria-expanded` and `aria-controls`; the card is a labelled
  region. Hover help is skipped on touch, where targets are at least 44 px.

## Surfaces

- Web UI at 1280, 820, and 390 px, including a phone over PhoneLink: the session
  panel row and card. On a phone, the card sits in the session sheet and **View**
  opens the sheet and scrolls to the card.
- TUI: N/A; `/connect` keeps its knocks screen.
- CLI flags, slash commands, and pipe mode: N/A; this feature adds no CLI
  behavior.
- Desktop app and iOS/Android wrappers: the Web UI provides the feature; no
  wrapper-specific implementation is required.
- Agents and hub: N/A; no agent-facing behavior is added. The card uses the
  existing hub knocks panel.
- Engine routes and hook events: no new route or hook. The `connect-knocks`
  panel adds structured data and a `knock` action.

## What people see

- Row: **Knocks**, with **N ringing** or **N missed**.
- List view: **Copy Knock Address** (then **Copied**), **Paste an address** and
  **Knock**, **Expect A Knock**, **Knock List**, **Missed**, and **Blocked**.
- Ring step 1: **<device> is knocking**, **Step 1 of 2 · Add this device?**,
  **Accept**, **Decline**, and **Block**. The note explains that Accept adds
  the device and advances to agent choices, Decline mutes its knocks for an
  hour, and Block refuses it from now on.
- Ring step 2: **<device> is on your Knock List** and **Step 2 of 2 · Which of
  your agents may <device> message?** with per-agent Allow or Remove and **Done**.
- Contact view: **May Message**, per-agent Allow or Remove, **Knock Back**, and
  **Block Knocks**.
- A placed knock shows **Ringing, <time> left** with **Stop Knocking**, or **No
  answer yet. Redialing in <time>** with **Stop Redialing**.
- Missed actions are **Knock Back**, **Block**, and **Delete**. Delete asks for
  confirmation before sending; **Keep** backs out. Blocked knocks can be
  unblocked.
- A pasted value outside the supported address forms shows **That is not a
  knock address** and sends nothing.
- The composer notice reads **<device> is knocking.** with **View**.

## Contract

`kollabor/panels/connect.py` extends `ConnectKnocksPanel.describe` with
structured `knocks` data: address from the snapshot's `contact_route`, domain,
mode, online state, ringing knocks, calls, missed knocks, expected routes,
blocked routes, and contacts with key, device, route, and agent grants. The new
`knock` action accepts `{"address": "domain/c/<16 hex>"}` or a bare 16-hex
route.

The Web UI owns the row and card in
`packages/kollabor-webui/frontend/src/components/shell/SessionKnocks.tsx`,
three-line text in `ClampText.tsx`, the icon in `KnockIcon.tsx`, panel data and
counts in `src/knocks-card.ts`, the row and card slot in `SessionPanel.tsx`, and
notice navigation in `App.tsx`. The card reads and acts through the existing
`connect-knocks` panel.

Only the row is wrapped by its hover card. A portaled card otherwise counts as
inside its wrapper and can open the row's hover card over itself; the Context
row uses the same correction.

## Configuration

N/A: no setting is added. The two-second refresh interval is fixed in code to
match the Settings knock screen and stops whenever the card is closed or the
browser tab is hidden.

## Packaging

Core Web UI using the bundled hub's knocks panel. The feature reuses the panel
and does not add an optional plugin or separate app.

## Security and privacy

The address is copied and never drawn on screen. The card reads data already
available in Settings > Network > Knocks; no new data leaves the computer. Each
contact's public key is present in the card data because existing Allow actions
use it in their row identifiers.

## Scenarios

- If a knock rings and a chat in that folder is open, then **View** opens the
  card on step 1 in that chat.
- If a knock rings and no chat in that folder is listed, then **View** opens
  Settings > Network > Knocks.
- If the session panel is folded, then **View** unfolds it first. On a phone,
  it opens the session sheet and scrolls to the card.
- If nothing rings or was missed, then the row still shows for each networked
  folder, so the address can be copied and a knock sent.
- If a pasted address is not a supported full or bare route, then the card
  explains the error and sends nothing.
- If the tab is hidden while the card is open, then refreshes stop until the
  tab is shown, when one read runs.
- If a missed knock is deleted, then no delete request is sent until **Delete
  Knock** is confirmed; **Keep** returns without deleting.

## Failure modes

1. If the panel read fails, the card says **Knocks are unavailable right now.**
2. If an action fails, such as a device hanging up before Accept completes, the
   card shows the panel error and stays on the same step.
3. If a knock stops ringing while step 1 is open, the card says **That knock is
   no longer ringing** and provides a way back.
4. If the hub omits its summary when nothing waits, the row counts zero instead
   of disappearing.
5. If the tab is hidden with the card open, refresh stops until it is shown
   again.
6. If a missed knock is deleted by mistake, confirmation gives the person a
   chance to keep it before any request is sent.

## Decisions

- The address is copied, not displayed, per the owner decision in the December
  2026 knocks design review.
- A ringing knock offers **View** to open a guided walkthrough, per the same
  design review.
- Text is clamped at three lines with hover help, per the same design review.
- Only behavior supported by the current backend ships. Per-contact trust,
  Agent Decides, Let In Once, and Recent remain separate issues because the hub
  binds every accepted device with agent trust today.
- Delete asks for confirmation so a missed knock is not removed by one
  accidental press; Settings > Network > Knocks retains its existing behavior.

## Build plan

One Web UI lane delivered the panel data and `knock` action, the card, and the
notice change. The backend work belongs to `kollabor/panels/connect.py`; the
frontend work belongs to `packages/kollabor-webui/frontend/src/components/shell/`
and its adjacent panel data module. No separate lane or prerequisite remains.

## Test plan

- Backend regression coverage: `tests/unit/test_issue_3075_knocks_card.py` for
  structured data, contact route, missing overview, full and bare address
  knocks, and refusal of a non-address.
- Frontend coverage: `frontend/tests/knocks-card-3075.test.tsx` for card views,
  copy without printing, three-line cut, trust choices, folder counts, View
  notice, hover placement, and confirm-before-delete.
- Notice regression: `frontend/tests/knock-notice-3037.test.ts`.
- Live proof: exercise the row, card, guided answer, text expansion, and no
  horizontal overflow at 1280, 820, and 390 px, including the phone sheet.
- Sweep Settings > Network > Knocks and the Context row for regressions.

## Measuring success

On a two-device fixture, compare the clicks from the ringing notice to allowing
one agent through Settings on #3040 and through this card. The card path should
take fewer clicks. Keep the `connect-knocks` response under 4 KiB with five
contacts.

## Docs, site and changelog

- Repository docs: this spec and the knocks section in
  `docs/reference/agent-guide/hub.md`.
- In the app: hover help on every control.
- kollabor.ai: update the knocks screenshot after merge.
- Changelog: `changes/3075.added.md` and `changes/3075.fixed.md`.

## Open questions

None.
