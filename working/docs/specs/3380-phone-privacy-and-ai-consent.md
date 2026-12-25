# Phone privacy links, AI consent and local erasure

- Issue: #3380
- Status: Implemented
- Owner: PhoneLink and Web UI
- Priority score: N/A; this records completed issue behavior rather than ranking planned work.
- Blocks go-live: yes

## Problem

Issue #3380 reports that people using the phone app cannot find its privacy
policy or support contact, are not told that their paired computer sends their
messages to its configured AI provider, and can leave app data on the phone
after unpairing. The issue is the evidence for these user-visible gaps; their
frequency has not been measured.

## Goal and non-goals

Make the privacy policy and support contact easy to find in the shared Help
menu, show the privacy policy before a person pairs a store app, and ask store
app users to agree before opening the pairing flow. Unpairing must remove all
state saved by the app on the phone, including the consent answer.

This does not change provider routing or send phone content directly to an AI
provider. The computer remains responsible for sending content to the provider
configured by its owner. The demo does not send content and does not require
consent. The native phone app's external-link handoff is tracked separately in
#3381; this feature owns link placement and destinations.

## Value and priority

N/A: this records completed behavior for issue #3380 rather than ranking planned work. Usage frequency and implementation effort were not measured.

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1, 3, 5 | N/A | Retrospective contract record. |
| Reach | 1, 3, 5 | N/A | Usage frequency was not measured in the issue. |
| Confidence | 1, 2, 3 | N/A | The issue reports the behavior; this document does not estimate adoption. |
| Effort | 1, 2, 3, 5, 8 | N/A | Implementation is complete. |
| Upkeep | 0, 1, 2 | N/A | No separate maintenance estimate was made. |

## User experience

- In the shared Help menu, **Support** and **Privacy Policy** are available at desktop, tablet, and phone widths. They point to the Kollab support and privacy pages.
- The store app's first screen has a **Privacy Policy** link. It is available before pairing and on the consent screen.
- Before the store app opens its scan or paste pairing flow, **Where Your Messages Go** explains that typed, spoken, and attached content goes to the person's computer, which sends it to the AI provider configured there. **Agree and Continue** opens pairing. **Not Now** returns to the first screen.
- The store app remembers agreement on the phone until unpairing. If the phone cannot read the saved answer, the consent screen appears again. If it cannot save the answer, pairing continues for the current launch and the consent screen appears on a later launch.
- **Try the Demo** skips consent because it uses a static sample workspace and does not connect to a relay. Pairing from the demo still goes through consent.
- **Unpair This Phone** removes the app's saved data from the phone and returns to the start screen. The consent answer is removed, so a later pairing asks again.
- Rendering these screens adds no remote request or polling. Network navigation occurs only after a person taps a policy or support link. Controls use visible labels and native button or link semantics.

## Surfaces

- Web UI at 1280, 820, and 390 pixels: the Help menu includes **Support** and **Privacy Policy**.
- Phone over PhoneLink: the shared Help menu includes both links; the store app has the first-screen policy link and the pre-pair consent flow.
- TUI and CLI: N/A; this feature changes Web UI and store app screens.
- Desktop app and iOS/Android wrappers: the shared Help menu is available in the desktop app; the store app has the privacy link and consent flow. Native external-link handoff on iOS is covered by #3381.
- Agents and hub: N/A; the feature adds no agent or hub behavior.
- Engine routes and hook events: N/A; the feature adds no route or event.

## What people see

The shared Help menu lists **Support** (`https://kollabor.ai/support`) and
**Privacy Policy** (`https://kollabor.ai/privacy`). The store app's first
screen shows **Pair a Computer**, **Try the Demo**, and **Privacy Policy**. Its
consent screen is titled **Where Your Messages Go** and offers **Agree and
Continue**, **Not Now**, and **Privacy Policy**.

## Contract

The shared Help menu owns the Support and Privacy Policy links. The store app
owns the first-screen privacy link and gates scan and paste pairing through its
consent screen. The phone stores agreement as `kollab.phone.ai-consent` in
local storage. The demo and non-store Web UI do not use this store-only gate.

Phone erasure clears local storage, session storage, IndexedDB, and Cache
Storage. It repeats the local and session storage clear after the main cleanup
and on page close so state written during shutdown is removed. No new engine
route, hook event, provider connection, or server-side consent record is added.

## Configuration

N/A: the policy and support destinations and the consent requirement are fixed
product behavior. There is no new setting or environment variable.

## Packaging

This is part of the shared Web UI Help menu and the bundled iOS/Android store
app. It is not an optional plugin or a separate app.

## Security and privacy

The phone app explains the existing data path: content travels to the paired
computer, and that computer sends it to the AI provider configured there. The
phone does not send content directly to the provider. The consent answer is
stored locally on the phone and is cleared during unpairing with the rest of
the app's saved state. Policy and support destinations are external web pages.

## Scenarios

- If a person starts pairing in a store app without a saved agreement, then the consent screen appears before scan or paste.
- If the person agrees, then pairing opens and the phone remembers the answer until unpairing.
- If the person selects **Not Now**, then the app returns to its start screen without opening pairing.
- When the person selects **Back** on the scan screen after agreeing, the app returns to its start screen. On a phone that has a link already, it returns to the paired app.
- If the person chooses **Try the Demo**, then the app opens the sample workspace without asking for consent; choosing **Pair a Computer** from there shows consent first.
- If the person unpairs, then phone-local app state and the consent answer are erased; the next pairing asks again.
- If a person opens Help in the shared Web UI, then both contact links are present.

## Failure modes

- If the saved consent cannot be read, show consent again before store-app pairing.
- If consent cannot be saved, allow the current pairing flow and ask again on a later launch.
- If the person declines with **Not Now**, return to the start screen and leave scan and paste unavailable until agreement.
- If the camera cannot be used, retain **Paste Link Instead** as the alternate pairing path after consent.
- If online unpair is not ready or storage cleanup fails, surface the error and do not report that erasure completed. The storage cleanup error asks the person to close other Kollab tabs and try again.
- If a policy or support destination cannot be reached, the link remains available and the browser handles the navigation failure; the app does not require that page to load in order to pair or unpair.

## Decisions

- Ask only in the store app before real pairing; the demo is read-only and sends nothing.
- Store the answer on the phone and remove it during unpairing so it does not authorize a later pairing.
- Use the existing policy and support pages rather than copying their content into the app.
- Keep native external-link handoff as the separate #3381 dependency recorded by the issue and PR.

## Build plan

- Shared Help menu: add the two destinations in `AppSidebar.tsx` and keep the workflow control inventory aligned.
- Store app: add the privacy link and consent gate in `desktop/mobile/app.js` and its bundled page.
- Phone erasure: clear all app storage in `phonelink/erase.ts` and cover shutdown-time writes.
- Verify each surface with the issue-specific tests and store browser proof listed below.

## Test plan

- `issue-3380-ai-consent.test.mjs`: cover consent before pairing, decline, remembered agreement, storage failure, and demo behavior.
- `issue-3380-erase-everything.test.mjs`: verify that app data is gone after unpairing.
- `phonelink-store-help-links-3380-browser-proof.mjs`: verify link destinations and the store app's first screen, consent screen, and Help menu at 390x844 and 820x1180.
- Keep `webui-workflow-inventory.json` aligned with the new Help menu entries.

## Measuring success

The issue-specific consent and erasure checks pass, and the store browser proof sees the link destinations and expected screens at both viewport sizes. There is no new telemetry; success is measured by these automated checks and the manual phone flow.

## Docs, site and changelog

`docs/features/phone-access.md` describes the store consent flow, and
`docs/store/app-privacy.md` records the privacy and erasure behavior. The
existing `changes/3380.added.md` and `changes/3380.fixed.md` fragments record
the user-visible changes. No separate site update is part of this feature.

## Open questions

Native external-link handoff on iOS is tracked by #3381. The privacy and support
link destinations and their placements are defined here; the wrapper handoff
must be available for taps to open in the system browser.
