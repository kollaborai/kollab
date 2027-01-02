# PhoneLink app and computer API version handshake

Issue: #2150
Status: Implemented
Owner: PhoneLink and engine maintainers
Priority score: 4.5 | Blocks go-live: yes

## Problem

The store app and a computer can stay on different Kollab releases for weeks.
Issue #2150 reports that this can leave the phone with broken screens and no
clear way to recover. The specific frequency has not been measured; the
independent update schedules make version mismatch an expected failure mode.

## Goal and non-goals

Show a clear update instruction when the phone app and computer cannot use the
same PhoneLink API. Keep compatible peers connected and let the app hide optional
features the computer does not advertise.

This change does not redesign PhoneLink pairing, update installation, or the
phone app's store submission process.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Removes confusing failures after app or computer updates. |
| Reach | 1–5 | 3 | Every PhoneLink user can encounter independently updated peers. |
| Confidence | 1–3 | 2 | The mismatch is a known product scenario; frequency is unmeasured. |
| Effort | 1, 2, 3, 5, 8 | 3 | One handshake, loader states, coverage, and docs across two packages. |
| Upkeep | 0–2 | 1 | API bumps need a release checklist and three-version window. |

Priority score = 3 × 3 × 2 / (3 + 1) = 4.5.

## User experience

- A compatible phone and computer continue to the app without a version screen.
- If the computer API is below the app minimum, the phone shows the computer's
  version, the minimum supported computer version, and where to update: Update
  Now in Kollab on the computer. It names no command.
- If the computer requires a newer phone API, the phone shows the App Store
  instruction and opens the platform's store listing or the support fallback.
- The first handshake carries the only new request and response data. It adds no
  follow-up requests or polling; the version fields and feature list are well
  under 1 KiB combined.
- Both screens use the loader's existing status screen, readable text, and
  minimum 44 px buttons.

## Surfaces

- **Web UI and phone:** Store loader at 390 px and 820 px shows the two mismatch
  states; compatible peers proceed to the existing app. The normal desktop Web
  UI is unchanged.
- **TUI:** N/A: this contract only affects PhoneLink.
- **CLI and slash commands:** N/A: the phone screen names no command, and no
  command behavior changes.
- **Desktop and mobile wrappers:** The bundled iOS and Android app shows the same
  loader states and opens the platform store URL through its existing external
  link handling.
- **Agents and hub:** N/A: agents do not participate in PhoneLink app versioning.
- **Engine routes and hook events:** `phone_session` negotiation adds version
  metadata and a stable app-too-old refusal result. It emits no new hook event.

## What people see

Computer too old:

> Your computer runs Kollab `<kollab_version>`. This app needs
> `<MIN_HOST_VERSION>` or later. Open Kollab on your computer and press Update
> Now, then try again.

Below it is the button **Try Again**.

App too old:

> Update Kollab in the App Store to keep using this computer.

The action opens Google Play on Android. On iOS it opens the configured App Store
listing; while the listing ID is empty it opens Kollab support.

## Contract

The engine's `phone_session` reply adds `api_version` (integer, initially 1),
`min_client_api` (integer, initially 1), `kollab_version` (the running engine
version), and `features` (a list of optional feature names, initially empty).
The app hello sends `api_version` 1 and `min_host_api` 1. A missing host
`api_version` means API 0; a missing phone `api_version` means API 1 for the
already shipped store app. The engine refuses a phone API below
`min_client_api` with a stable `app_too_old` result before creating a session.

The pure app gate returns compatible, host-too-old, or app-too-old. Feature
checks consult only the host's advertised `features` list. The app requires host
API 1, which Kollab 0.33.0 was the first to send, and the engine requires client
API 1.

## Configuration

N/A: API numbers, minimum versions, store links, and features are protocol
constants maintained with the releases; they are not user settings.

## Packaging

Core PhoneLink transport in `packages/kollabor-engine` and
`packages/kollabor-webui/frontend`; this is necessary protocol behavior shared
by every phone app and computer.

## Security and privacy

The new fields travel in the existing authenticated PhoneLink request/response.
They contain API numbers, a Kollab version string, and optional feature names;
they add no credentials or user content. A rejected phone does not receive
session keys or an active PhoneLink session.

## Scenarios

- If both peers meet their minimum API, then the phone opens normally.
- If the host API is below `min_host_api`, then the phone shows the host version,
  minimum host release, the sentence about Update Now, and **Try Again**.
- If the app API is below `min_client_api`, then the host returns the stable
  refusal result and the phone shows the App Store update action.
- If an older host has no version fields, then it is API 0 and the phone shows
  the computer-too-old screen.
- If a host does not advertise an optional feature, then the phone's feature
  check returns false and that feature can stay hidden.

## Failure modes

- Missing host API field: treat it as API 0 and apply the app minimum.
- Missing phone API field: treat it as API 1 on the host for current store apps.
- Invalid version field: reject the malformed phone hello without creating a
  session.
- Host below app minimum: render the computer-too-old screen and stop reconnects.
- App below host minimum: return `app_too_old`, render the store update screen,
  and stop reconnects.
- Store listing ID not configured on iOS: open `https://kollabor.ai/support`.
- Host has no optional feature: `hostHas(feature)` returns false.

## Decisions

- The initial app API is 1, minimum host API is 1, engine API is 1, and minimum
  client API is 1. Decided in the #2150 writer brief to keep the current and
  already shipped app working. The minimum host API is 1 since the store app
  needs the handshake itself.
- The computer-too-old screen names no command, because people on a phone may
  never open a terminal. Decided in #3413.
- The host accepts the last three app API versions. Decided in the #2150 writer
  brief as the release policy.
- The current App Store product ID is unknown, so the iOS ID stays empty and the
  support URL is the temporary destination. Decided in the #2150 writer brief.
- No optional features are advertised initially; the list and helper establish
  the contract without changing current feature negotiation.

## Build plan

One writer lane owns `phone_link.py`, `phone-transport.ts`, the new
`version-gate.ts`, the small loader integration, the engine and frontend tests,
release/PhoneLink docs, this spec, and `changes/2150.added.md`. It delivers both
ends, the loader screens, compatibility policy, and focused evidence.

## Test plan

- `packages/kollabor-engine/tests/test_issue_2150_version_handshake.py` covers
  hello fields and refusal of an old phone API.
- `packages/kollabor-webui/frontend/tests/phonelink-version-gate-2150.test.ts`
  covers the three outcomes, missing-field defaults, copy, store links, and
  feature checks.
- Capture both mismatch screens at 390×844 and 820×1180.
- Sweep old and new PhoneLink peers through the hello path; physical store app
  installation remains a separate check.

## Measuring success

The two mismatch screens render with their exact action and copy at the two
requested viewport sizes, and compatible peers complete the existing handshake.
No production mismatch rate is available in this checkout.

## Docs, site and changelog

Update `docs/reference/agent-guide/releases.md`,
`docs/features/phone-access.md`, and `changes/2150.added.md`.

## Open questions

None. The iOS App Store ID remains intentionally empty until the product listing
exists; the approved support fallback covers that case.
