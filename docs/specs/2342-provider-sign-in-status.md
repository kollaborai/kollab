# Provider sign-in status

Issue: #2342  
Status: Implemented  
Owner: Kollab maintainers  
Priority score: 6 | Blocks go-live: no

## Problem
People cannot tell from Settings > Providers whether an ACP harness or the ChatGPT OAuth profile is signed in. The linked issue requests this state in the provider list and detail. This is a reported product gap; frequency and reach have not been measured.

## Goal and non-goals
Show `Signed In` or `Not Signed In` when Kollab has current evidence for a harness or sign-in profile. Leave the label absent when the state is unknown. Do not add background checks, start a model turn during page load, or expose credentials.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Shows whether an existing provider can authenticate. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | People using ACP or ChatGPT sign-in can inspect it when configuring providers. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | The gap is tracked in #2342; usage frequency is unknown. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | Reuses connection-check and OAuth login state. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Status must remain tied to the evidence that produced it. |

Priority score = 3 x 3 x 2 / (2 + 1) = 6.

## User experience
- A person opens Settings > Providers. A row with known sign-in evidence shows the plain muted label `Signed In` or `Not Signed In`; unknown state shows no label.
- Selecting the provider shows the same label in its detail subtitle.
- For an ACP harness, Check Connection is the only action that runs a turn. Success means `Signed In`; an `authentication_required` response means `Not Signed In`; other failures leave the state unknown. The UI refreshes the list after the check.
- For the ChatGPT OAuth profile, the engine reads the existing local login marker without refreshing tokens. No marker means `Not Signed In`; a marker means `Signed In`.
- No status is persisted for ACP checks across engine restarts. Changing the launch inputs invalidates a harness result.
- Remote budget: one existing profile-list request on page load; no new request, poll, or response data. The connection check remains an explicit user action. PhoneLink uses the same 390px web surface.
- Accessibility: labels are text in the existing provider row and detail subtitle. The provider button keeps its accessible name and touch target.

## Surfaces
- Web UI at 1280, 820 and 390 px, including PhoneLink: labels appear in provider rows and details without overflow.
- TUI: N/A; its provider screen has no Check Connection and does not expose the web profile list.
- CLI flags, slash commands and pipe mode: N/A; no new command or output is added.
- Desktop app and iOS / Android wrappers: use the web UI surface.
- Agents and the hub: N/A; status is account-local UI state and is not an agent tool or remote setting.
- Engine routes and hook events: GET `/profiles` and GET `/profiles/{name}` return optional `sign_in_status`; POST `/profiles/{name}/test` records ACP evidence. No event is emitted.

## What people see
The exact labels are `Signed In` and `Not Signed In`. Unknown state has no label. A failed or incomplete connection check does not claim either state.

## Contract
`Profile.sign_in_status?: "signed_in" | "not_signed_in"`. The engine owns status evidence in `packages/kollabor-engine`; provider rendering is in `packages/kollabor-webui/frontend`. ACP evidence is keyed to a keyed digest of launch inputs and held in memory. OAuth evidence reads the existing stored login marker and never returns the marker or tokens.

## Configuration
No setting is added. Check Connection is an existing button; OAuth state comes from the existing local sign-in flow.

## Packaging
Core feature: all providers in Settings > Providers should report status when Kollab has evidence; this is not optional plugin behavior.

## Security and privacy
The browser receives only the two status strings. ACP launch inputs are compared using a keyed digest. OAuth token and login-marker values remain engine-side. Reading OAuth state must not refresh tokens, access the network, or read a keychain.

## Scenarios
- If an ACP check completes successfully, then the row and detail show `Signed In` for the checked launch inputs.
- If an ACP check reports `authentication_required`, then the row and detail show `Not Signed In`.
- If an ACP check times out or otherwise fails, then neither label is shown.
- If ACP launch inputs change, then the prior check is no longer shown.
- If a ChatGPT OAuth login marker exists, then the row and detail show `Signed In`; if it does not, they show `Not Signed In`.
- If the engine restarts after an ACP check, then the ACP status is unknown until another check.

## Failure modes
1. ACP adapter missing: show no status and the existing connection-check error.
2. ACP startup timeout: clear the prior status and show no label.
3. ACP prompt failure: clear the prior status and show no label.
4. Profile launch environment changes: digest mismatch hides the old result.
5. OAuth marker read fails: report no signed-in evidence without exposing the storage error or token.
6. Profile list refresh fails after a check: retain the existing UI error behavior; do not claim a refreshed status.

## Decisions
- #2342 defines the requested list and detail state for harness and sign-in profiles.
- Use Check Connection for ACP because it is the available proof and already requires an explicit user action.
- Read OAuth marker state without refreshing credentials, so viewing Providers stays read-only.
- Unknown is represented by an absent field so stale or unproven state is never presented as fact.

## Build plan
- Engine and engine tests: expose read-only OAuth state, retain launch-bound ACP evidence, and cover both result sources and races.
- Web UI and frontend tests: render both known states in rows and details, refresh after ACP checks, and cover desktop and phone widths.
- Docs: keep this spec and the issue changelog fragment current.

## Test plan
Add failing engine tests for signed-in OAuth state and a profile edit during an ACP check, commit each test before its implementation, then verify engine and route neighbors. Run frontend type checking, Vitest, the browser proof, and the workflow-control inventory check.

## Measuring success
Success is measured by engine response tests for signed-in and unsigned states, frontend row/detail assertions, and the browser proof at 390, 820 and 1280 px. No usage analytics are collected.

## Docs, site and changelog
- Repository docs: this feature spec.
- In the app: no separate Learn topic or What's New entry is required.
- kollabor.ai: N/A; no site content changes.
- Changelog: `changes/2342.added.md`.

## Open questions
None.
