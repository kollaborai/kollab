# Phone store app bundle

Issue: #2147
Status: Implemented
Owner: Mobile
Priority score: N/A: the issue identifies store approval as a launch blocker.

## Problem

The current PhoneLink loader downloads JavaScript and CSS from the paired computer
on launch. Store builds must ship the phone UI in the app binary.

## Goal and non-goals

Store builds load their phone UI from the packaged frontend assets and never
download executable phone app files. Browser Home Screen builds keep the signed
download flow. This does not redesign PhoneLink pairing or the plugin system.

## Value and priority

N/A: store approval is a go-live blocker in issue #2147.

## User experience

The store app renders the bundled interface immediately, then connects to the
paired computer. When the computer is unavailable, the existing reconnecting
status remains visible while the interface stays rendered. Browser Home Screen
users continue to see the existing verified-download flow. Accessibility and
screen labels are unchanged.

## Surfaces

- Web UI at desktop/tablet/phone sizes: no change.
- Phone over PhoneLink: store startup loads packaged UI; browser startup remains
  signed and computer-served.
- TUI and CLI: N/A.
- Desktop and iOS/Android wrappers: iOS and Android `frontendDist` contain the
  loader plus `dist/phonelink/app` assets.
- Agents and hub: N/A.
- Engine routes and hooks: existing PhoneLink transport only.

## What people see

The packaged app renders immediately. When disconnected it shows the existing
“Reconnecting to your computer…” status.

## Contract

`KOLLAB_STORE_BUILD=1` is a build-time Vite define. It selects the packaged-app
loader branch and tree-shakes the signed `/phone-app/*` download implementation.
The build writes the raw phone app JavaScript and CSS under
`desktop/mobile/dist/phonelink/app/` and a loader entry under
`desktop/mobile/`. The default browser build keeps its signed app download.

## Configuration

`KOLLAB_STORE_BUILD` is a build-only environment variable set by the store build
script; it is not a runtime setting.

## Packaging

The app UI and loader are built into Tauri's existing `desktop/mobile` frontend
directory. Dynamic plugin web parts are disabled in store builds because they
are executable code served by the computer. Data returned through the existing
engine API remains available; plugin-provided UI is not loaded (#1203).

## Security and privacy

Store-mode startup does not fetch executable app or plugin code from the paired
computer or relay. Normal authenticated PhoneLink data requests continue over
the existing transport.

## Scenarios

- If a store build boots with a paired computer available, then it runs the
  packaged app and connects over PhoneLink without requesting `/phone-app/*`.
- If the paired computer is offline, then the packaged app remains rendered and
  the existing reconnect status is visible.
- If a browser Home Screen loader boots, then it continues to fetch and verify
  the signed app from the paired computer.

## Failure modes

- If the app bundle is missing at build time, the store build fails.
- If the packaged script fails to load at runtime, the loader shows its failure
  screen with retry.
- If the paired computer is offline, the app renders and shows reconnecting.
- If the saved phone identity cannot be read, the loader shows the existing
  pairing or storage error screen.
- If PhoneLink transport setup fails, the loader keeps the app visible and
  reports the existing reconnect state.

## Decisions

- Marco, issue #2147: store builds must include the UI and remove remote code
  loading at build time.
- Store builds do not load web plugin parts (#1203); plugin UI is executable
  remote code, while data-only API responses remain available.

## Build plan

- One lane owns the Vite loader/app builds, store script, regression test, docs,
  and changelog. No parallel lane is needed.

## Test plan

- Red-first Vitest regression builds the store loader and asserts its output has
  no `/phone-app/` request path.
- Run `npx vitest run`, `node --test $(node scripts/node-test-files.mjs)`, and
  `npx tsc --noEmit` in the frontend package.
- Build store assets and inspect that the app and loader are present. A physical
  iOS/Android device check is outside this worktree run.

## Measuring success

The store loader bundle has no `/phone-app/` request path; the compressed app
asset size is reported in the PR body.

## Docs, site and changelog

Update `docs/features/phone-access.md` with a “Store app” section and add
`changes/2147.added.md`.

## Open questions

None.
