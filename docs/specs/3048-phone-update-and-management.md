# PhoneLink update and management controls

Issue: #3048, #3081  
Status: Implemented  
Owner: Web UI and Engine  
Priority score: N/A: this records the accepted behavior of already implemented issues; the issues' work was not ranked with this document. Blocks go-live: no

## Problem

Issue #3048 reports that the Web UI showed an update notice for a current
install, did not retain a dismissed notice, and could not check for or control
updates from a paired phone. Issue #3081 adds PhoneLink and network controls to
the paired phone's Web UI. The reported issues establish the user-visible
problems; their frequency has not been measured.

## Goal and non-goals

A paired phone can use the supported update notice, PhoneLink management, setup,
and network panels through the engine. Update notices appear only when a release
is available and has not been closed or deferred. The computer and its paired
phones share the same notice state.

This does not enroll a phone as an agent-network member, expose arbitrary engine
routes, or move provider calls and tools onto the phone. Plugin management, voice
settings, and the operator-only PhoneLink review invitation remain computer-only.

## Value and priority

N/A: the behavior is implemented against the acceptance criteria in issues #3048
and #3081; scoring it now would not rank planned work.

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1, 3, 5 | N/A | Retrospective contract record, not a prioritization request. |
| Reach | 1, 3, 5 | N/A | Use frequency was not measured in the linked issues. |
| Confidence | 1, 2, 3 | N/A | The issues report the behavior; this document does not estimate adoption. |
| Effort | 1, 2, 3, 5, 8 | N/A | Implementation is complete. |
| Upkeep | 0, 1, 2 | N/A | No separate maintenance estimate was made. |

## User experience

- On page load, a current update result and a passive check failure stay quiet.
  An available release shows its notice unless that release was closed or put
  off. **Check Again** shows the manual result, including current or failed.
- Closing an available release hides that release on every browser and paired
  phone for this computer. **Remind me later** hides it for 24 hours. A newer
  release can show again. A failed desktop installation does not close the
  release.
- A paired phone can use **Update Now**, open Settings > PhoneLink to invite,
  approve, or revoke phones, and use the setup, connect, network, Halt, and
  Resume panels for this computer. Link invitations still require approval.
- The phone uses the same authenticated engine APIs as the desktop Web UI. The
  update notice adds one engine check on page load; manual checks run only when
  requested. The PhoneLink and network panels use their existing panel requests;
  this work adds no polling loop. No measured maximum response size is recorded
  in the issue evidence, and no bulk response was added.
- Controls keep their visible labels and accessible names. Dialogs continue to
  identify the phone or network action being confirmed, and failures remain
  visible in the relevant panel.

## Surfaces

- Web UI at desktop, tablet, and phone widths: update notice and PhoneLink
  management controls are available.
- Phone over PhoneLink: update, PhoneLink management, setup, connect, network,
  Halt, and Resume engine routes are available to an authenticated paired
  phone. The store app retains its separate Paired Computer section.
- TUI and CLI: N/A; this change adds Web UI controls.
- Desktop and iOS/Android wrappers: the desktop continues using the engine; a
  phone browser uses the paired Web UI. No wrapper packaging change is required.
- Agents and hub: N/A; a phone is not an agent-network member.
- Engine routes and hook events: existing engine routes own update and panel
  behavior. PhoneLink approval and revocation events record a phone actor when
  the action comes from a paired phone.

## What people see

The update notice offers **Check Again**, **Update Now**, close, and **Remind me
later** when a release is available. The PhoneLink panel offers **Link a
Phone**, lists paired phones, and provides approval and revocation actions. The
setup and network panels provide the existing **Connect**, **Halt**, and
**Resume** actions on a paired phone.

## Contract

The engine owns `GET /update/check`, `POST /update/dismiss`,
`POST /update/remind-later`, and `POST /update/apply`. The `update` PhoneLink
route root lets an authenticated paired phone use these APIs. Dismissal and
reminder state is stored in `update-notice.json` beside `config.json`; dismissal
is per release and reminder expires after 24 hours.

PhoneLink management and network panels use the existing `phonelink`, `setup`,
and `network` route roots through the management allow-list. A phone can invite,
approve, and revoke phones and use the computer's network controls. The
operator-only `POST /phonelink/review-invite` route remains computer-only. The
phone is not enrolled in the computer's agent network.

## Configuration

The existing update-check settings remain in the computer's global
configuration. The 24-hour reminder delay is fixed in code. No new user setting
or environment variable is added.

## Packaging

This behavior belongs to the core engine routes and the existing Web UI. It is
not a plugin feature: update state and PhoneLink panel access are engine-owned
and shared by the desktop and paired phone.

## Security and privacy

Only an authenticated, already paired phone can reach the added PhoneLink route
roots through the relay. The relay continues to dispatch the allow-listed
engine routes rather than proxying arbitrary destinations. Pairing approval
pins the phone key; approval and revocation from a phone are recorded with the
phone client kind. Update Now can invoke this computer's existing updater from
any paired device. The phone does not receive provider credentials or an agent
identity.

## Scenarios

- If the install is current or a passive check fails, then page load shows no
  update notice; Check Again shows its result.
- If a release is available and has not been closed or deferred, then the
  notice appears on the computer and its paired phones.
- If a user closes a release or defers it, then all browsers and paired phones
  hide it for that release or for 24 hours, respectively.
- If a paired phone user selects Update Now, then the computer's existing
  updater handles the request.
- If a paired phone user opens PhoneLink, then they can invite, approve, and
  revoke phones, with approval still explicit.
- If a paired phone user opens setup or network controls, then actions manage
  the computer's network; the phone itself is not enrolled as a network agent.

## Failure modes

- If an update check fails on page load, the notice stays quiet; a manual check
  shows the failure.
- If saving a dismissal or reminder fails, the release notice stays open and
  the user sees the save failure.
- If a desktop update installation fails, the notice returns with retry and
  release-page actions.
- If a paired phone loses its authenticated relay session, engine requests fail
  and the phone must reconnect before using these controls.
- If a link invitation expires or is refused, no phone is approved and the
  PhoneLink panel reports the result.
- If approval or revocation fails, the phone list remains authoritative and
  the panel reports the failure.
- If another engine owns PhoneLink, management remains with that owner instead
  of changing stale state.

## Decisions

- Issues #3048 and #3081: paired-phone controls use the existing engine and
  PhoneLink trust boundary.
- Issue #3048: reminders last 24 hours, and Update Now is available to any
  authenticated paired device.
- Issue #3081: phone approvals and revocations are explicit and logged as phone
  actions; the phone does not become a member of the agent network.

## Build plan

The implementation is complete. The engine lane owns update routes, persisted
notice state, and PhoneLink route access. The Web UI lane owns notice lifecycle,
PhoneLink management, and network panel access. Unit, frontend, and browser
acceptance lanes cover those contracts.

## Test plan

- `tests/unit/test_issue_3048_update_notice.py` and
  `tests/unit/test_issue_3048_phone_network.py` cover engine update state and
  paired-phone route access.
- `tests/unit/test_issue_3081_phone_management.py` covers phone management.
- `packages/kollabor-webui/frontend/tests/update-notice-3048.test.ts` and
  `packages/kollabor-webui/frontend/tests/phonelink-phone-manage-3081.test.tsx`
  cover the UI behavior.
- `packages/kollabor-webui/frontend/tests/issue-944-update-check-browser-acceptance.mjs`
  covers notice lifecycle and update results in the browser. A real paired
  phone through the relay was not exercised for this PR.

## Measuring success

Acceptance tests verify that current and passive failed results stay hidden,
dismissal and reminders persist, and paired-phone controls reach the same
engine routes. No telemetry is added. Real-device success remains unmeasured.

## Docs, site and changelog

The behavior is described in `docs/features/phone-access.md` and
`docs/features/updates.md`. User-visible entries are in
`changes/3048.fixed.md`, `changes/3081.added.md`, and `changes/3081.fixed.md`.
No landing-page or release-changelog change is part of these issues.

## Open questions

The PR body asks reviewers to confirm the scope of allowing Update Now from any
paired device. A real paired-phone walkthrough through the relay is also not
recorded in the acceptance evidence.
