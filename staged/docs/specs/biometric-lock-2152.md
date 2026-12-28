# Phone biometric lock

Issue: #2152
Status: Approved
Owner: Mobile
Priority score: 11.25 | Blocks go-live: yes

## Problem

A person with an unlocked or borrowed phone can currently answer a pending
command approval from the phone. The issue reports that risk for a phone app
that controls an agent able to run shell commands. Store builds also need a
native security feature as evidence for App Store review. The issue and its
research are the evidence; no usage frequency has been measured.

## Goal and non-goals

In the iOS and Android store app, ask for device authentication when the app
returns after five minutes in the background and before every command approval.
Allow the operating system's device passcode/PIN fallback. Keep both controls
enabled by default in store builds. Do not show biometric controls or prompt
for biometrics in the web app, desktop app, or browser PhoneLink.

This does not change phone pairing, computer-side approval behavior, or store
authentication on the computer.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Protects command approval on a phone controlling shell-capable agents. |
| Reach | 1–5 | 3 | Applies to people using the store phone app. |
| Confidence | 1–3 | 3 | Explicitly requested in issue #2152. |
| Effort | 1–8 | 3 | Research classifies the code-only mobile feature as large. |
| Upkeep | 0–2 | 1 | The native plugin/API and store lifecycle need occasional maintenance. |

Priority score = 5 × 3 × 3 / (3 + 1) = 11.25. This is a store go-live blocker,
so the blocker status takes precedence over the numeric score.

## User experience

- In the store phone app, Settings includes Security. Both switches start on.
- “Require Face ID” (iOS) or “Require Fingerprint” (Android) covers the app on
  return after at least five minutes hidden. The user taps Unlock and completes
  biometric or device-credential authentication before the app is revealed.
- “Require Face ID to Approve Commands” / “Require Fingerprint to Approve
  Commands” opens the system prompt for each command approval. Denying or
  cancelling leaves the command pending and shows “Approval needs Face ID.” or
  “Approval needs Fingerprint.” The approval can be retried.
- An iPhone with a Home button says “Touch ID” in all of these places (#3494).
- The app applies an opaque page cover immediately on `visibilitychange` to
  hidden and `pagehide` so content is not shown in the app-switcher snapshot.
  This is best effort from JavaScript. Tauri exposes native suspend/resume
  events, but Wry does not provide a synchronous UIKit app-switcher overlay
  hook. A guaranteed native cover needs a UIKit view added before the OS takes
  its snapshot and removed only after foreground lock state is ready.
- A missing biometric enrollment, rejected prompt, or native plugin error never
  approves a command. The device credential option remains enabled.
- Remote budget: N/A; these controls are local to the phone and make no new
  PhoneLink, relay, or engine request.
- Accessibility: switches have explicit labels and descriptions; the lock
  screen exposes a labelled Unlock button and an announced error. Touch targets
  follow the existing button and switch components.

## Surfaces

- Web UI at 1280, 820 and 390 px: Security is hidden in web builds.
- Phone over PhoneLink: store builds show Security and the lock screen. Browser
  PhoneLink keeps its current behavior.
- TUI, CLI flags, slash commands and pipe mode: N/A.
- Desktop app: N/A; the plugin is a mobile-target dependency and the feature is
  restricted to the store phone app.
- Agents and hub: N/A; no agent or hub data is read or changed.
- Engine routes and hook events: N/A; approval continues through the existing
  authenticated PhoneLink request.

## What people see

- Settings > Security.
- “Require Face ID” / “Require Fingerprint” — “Ask when Kollab returns after
  five minutes in the background.”
- “Require Face ID to Approve Commands” / “Require Fingerprint to Approve
  Commands” — “Ask before every command approval.”
- Lock screen: Kollab mark, “Kollab is locked.” and “Unlock”.
- Cancelled approval: “Approval needs Face ID.” or “Approval needs Fingerprint.”

## Contract

- `desktop/src-tauri/Cargo.toml` adds the official Tauri biometric plugin only
  for iOS and Android; `lib.rs` registers it in the mobile builder.
- `desktop/src-tauri/capabilities/phone.json` grants status and authenticate
  only. `Info.ios.plist` contains the required Face ID usage explanation.
- `packages/kollabor-webui/frontend/src/phonelink/biometric.ts` owns the native
  authenticator, injectable for tests, `requireUnlock(reason)`, device label,
  local preferences, and the five-minute lifecycle rule.
- `permission-respond.ts` gates every approve response after confirming the
  permission is still pending and immediately before sending the response.
  Deny responses do not open a biometric prompt.
- `PanelHost.tsx` registers Security only when the store build is running in the
  PhoneLink phone-app route. The App root renders the lock cover only in that
  same context.

## Configuration

- `requireAppUnlock` and `requireCommandApproval` are device-local preferences
  in the phone app's localStorage. They default to `true` in store builds and
  `false` elsewhere; no setting is sent to the computer or relay.
- People change them in Settings > Security.
- The five-minute threshold and passcode fallback are fixed because they are
  part of the security behavior, not user policy.

## Packaging

Use the official `tauri-plugin-biometric` and `@tauri-apps/plugin-biometric`
2.x packages. Rust dependency is mobile-target only. The JS package is used by
the frontend phone app. The plugin prompts through the OS on iOS and Android.

## Security and privacy

The plugin receives only an authentication reason and returns success/failure.
Kollab does not collect, persist, or transmit face, fingerprint, passcode, or
PIN data. The OS owns biometric enrollment and credential fallback. Cancellation
and all authentication errors block approval. Preferences and a background
timestamp contain no secrets. The web build does not expose Security or invoke
the plugin.

## Scenarios

- If the store app has been hidden for four minutes, then it returns without an
  app-lock prompt.
- If it has been hidden for five minutes or longer and app lock is enabled,
  then the lock screen remains until device authentication succeeds.
- If app lock is disabled, then return does not require authentication, while
  the opaque snapshot cover still hides the previous screen when backgrounded.
- If command-approval authentication succeeds, then the shared responder sends
  the approval.
- If it is cancelled, denied, unavailable, or errors, then no approval request
  is sent and the approval stays pending.
- If the decision is Deny, then it is sent without biometric authentication.
- If the same page is a web build or browser PhoneLink page, then Security is
  absent and command approvals do not call the biometric plugin.

## Failure modes

- Biometric prompt cancelled: keep the request pending, show the retry message,
  and allow the person to try again.
- Biometric hardware unavailable or unenrolled: do not approve; leave the
  system's device-credential fallback enabled and show a retryable message.
- Plugin import or native bridge fails: do not approve; retain the pending card.
- Phone preferences cannot be parsed: use the store defaults, both enabled.
- App returns after a long background with an expired local timestamp: keep the
  opaque lock screen until unlock succeeds.
- JavaScript lifecycle event is not delivered before iOS snapshots the app:
  the JS cover may miss the snapshot; report this limit and identify a native
  UIKit overlay as the next fix.

## Decisions

- Marco's writer brief for #2152: use the official Tauri biometric plugin,
  passcode fallback, store-only Security settings, both defaults on, one shared
  approval gate, and a five-minute app lock.
- The biometric label follows the plugin status type: on iOS, FaceID displays
  “Face ID” and TouchID “Touch ID”; Android always displays “Fingerprint”.
- JavaScript immediately covers the page on hide. A UIKit lifecycle overlay is
  outside this lane unless source inspection shows it can be added safely; the
  remaining snapshot timing limit is reported.

## Build plan

- One lane owns the mobile native registration, frontend biometric module and
  settings/lock UI, shared approval responder, tests, spec, and changelog.
  No other files or service changes are required.

## Test plan

- New `biometric-lock-2152.test.tsx`: pending approval waits for mocked auth;
  cancellation sends no approval and reports the retry message; app lock does
  not trigger at four minutes and does trigger at five; Security is hidden
  outside store-phone builds; store defaults are enabled.
- Capture Security and lock-screen screenshots at 390×844 and 820×1180 in
  a scratch folder outside the repo.
- Run frontend typecheck and the new Vitest file.
- Run `cargo check --manifest-path desktop/src-tauri/Cargo.toml` on the desktop
  target. Physical iOS/Android prompt and app-switcher validation are not
  available in this worktree.

## Measuring success

The mocked approval test proves that the POST waits for successful
authentication and is absent after cancellation. Lifecycle tests prove the
four- and five-minute boundary. Settings tests prove store defaults and
non-store hiding. Screenshots record the two requested screen sizes.

## Docs, site and changelog

This spec records the feature. Add `changes/2152.added.md`. No README, Learn,
site, or unrelated phone-access documentation change is needed for this lane.

## Open questions

None. The UIKit app-switcher snapshot limitation is documented for this lane's
report and does not change the requested JavaScript behavior.
