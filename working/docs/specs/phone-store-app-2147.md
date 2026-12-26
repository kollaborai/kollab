# Phone store app bundle

Issue: #2147
Related issue: #2173
Status: Implemented
Owner: Mobile
Priority score: N/A: the issue identifies store approval as a launch blocker.

## Problem

The current PhoneLink loader downloads JavaScript and CSS from the paired computer
on launch. Store builds must ship the phone UI in the app binary.

Issue #2173 also covers connection feedback in the phone app. One generic offline
message misdirects people when the phone itself has no internet or the relay does
not answer. Expired and damaged pairings can also stop retrying while the app
continues to say it is reconnecting.

## Goal and non-goals

Store builds load their phone UI from the packaged frontend assets and never
download executable phone app files. Browser Home Screen builds keep the signed
download flow. This does not redesign PhoneLink pairing or the plugin system.

## Value and priority

N/A: store approval is a go-live blocker in issue #2147.

## User experience

The store app first offers **Pair a Computer** and **Try the Demo**. Pairing
keeps the existing scan and paste flow. The store loader connects to the paired
computer before mounting the bundled interface. The connection screen and the
in-app status line identify whether the phone has internet, the relay can be
reached, or the computer is unavailable. A short reconnecting state appears
after a live connection drops, until the next try identifies the cause. Pairing
expiry and damaged saved pairing have their own recovery messages and stop
retrying. Retry and relink actions remain available where they apply. Once
connected, the loader loads the app stylesheet before the app script. Browser
Home Screen users continue to see the existing verified-download flow. On the
start screen, the status text and its buttons stay visible while retries run.

## Surfaces

- Web UI at desktop/tablet/phone sizes: no change.
- Phone over PhoneLink: store startup loads packaged UI; browser startup remains
  signed and computer-served.
- TUI and CLI: N/A.
- Desktop and iOS/Android wrappers: iOS and Android `frontendDist` contain the
  loader plus `dist/phonelink/app` assets.
- Agents and hub: N/A.
- Engine routes and hooks: the paired flow uses existing PhoneLink transport;
  demo mode serves a fixed fixture locally.

## What people see

While connecting, the loader shows a connection screen and keeps the session UI
unmounted. Its text distinguishes the phone's internet, the selected relay, and
the paired computer. Once connected, the packaged app renders with its bundled
styles. In the app, saved chats remain readable during connection loss and the
status line stays in place while retries run.

| Connection state | Phone text |
|---|---|
| The phone has no internet | `No internet on this phone.` |
| The selected relay cannot be reached | `Can't reach <relay host>. Trying again…` |
| The relay answered, but the computer is unavailable | `Your computer is offline or asleep.` |
| A working connection just dropped and the next try has not answered | `Reconnecting to your computer…` |
| The pairing code expired before approval | `This QR code expired before approval. Create a new one on your computer.` |
| The saved pairing is damaged | `This phone's pairing no longer works. Unpair it, then pair it again.` |

For `kollabor.ai`, the relay-unreachable text links to the status page at
`https://kollaborai.github.io/status/`. A self-hosted relay uses its own host
name and does not show that link. Browser Home Screen builds keep their existing
loader-specific reconnect message.

## Contract

`KOLLAB_STORE_BUILD=1` is a build-time Vite define. It selects the packaged-app
loader branch and tree-shakes the signed `/phone-app/*` download implementation.
The build writes the raw phone app JavaScript and CSS under
`desktop/mobile/dist/phonelink/app/` and a loader entry under
`desktop/mobile/`. The loader waits for that stylesheet before it starts the app.
Store builds do not check for app updates or render the update notice. The
default browser build keeps its signed app download and update checks.

For connection feedback, `navigator.onLine === false` means the phone has no
internet, and `online` / `offline` events update the text immediately. A relay
failure is reported until the relay admits the phone. After relay admission, a
missing, sleeping, or unresponsive computer is reported as a computer failure.
The app never switches from a self-hosted relay to `kollabor.ai` automatically.
Pairing expiry and invalid saved pairing are terminal until the person creates
or repairs the pairing; they are not reported as retrying. The Android wrapper
declares `ACCESS_NETWORK_STATE` so the WebView can detect connectivity changes;
Android does not prompt the person for this permission.

The store loader's demo branch starts the same bundled phone app with a
fixture-backed read-only transport. Its fetch and WebSocket shims never forward
to the engine or relay, and writes return a visible read-only response while
the demo banner keeps the pairing action available. This branch and its fixture
are tree-shaken from the normal WebUI build.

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

The native phone shell keeps top-level WebView navigation on its bundled app
origin (`tauri://localhost` on iOS and `http://tauri.localhost` on Android),
including the relink path and query. HTTPS and `mailto:` links open in the
phone's external browser; other schemes and hosts are blocked, and new windows
are denied. The bundled app uses the same strict Content Security Policy on
iOS and Android: scripts run only from the app origin, network access is
limited to the app and secure relay/IPC endpoints, and objects, base changes,
forms, and frames are disabled. Runtime style injection remains available for
the bundled app's terminal and component styles.

## Scenarios

- If a store build boots with a paired computer available, then it runs the
  packaged app and connects over PhoneLink without requesting `/phone-app/*`.
- If the phone has no internet, then the app identifies the phone as offline and
  updates that state when internet returns.
- If the selected relay cannot be reached, then the app names that relay and
  links to the public status page only for `kollabor.ai`.
- If the relay admits the phone but the computer is unavailable, then the app
  identifies the computer as offline or asleep.
- If a live connection drops, then the app shows a temporary reconnecting state
  until a retry determines the cause.
- If the pairing expired or its saved data is damaged, then the app shows the
  matching recovery action and does not claim another retry is underway.
- If a store build boots, then it does not check for updates or render an update
  notice.
- If a browser Home Screen loader boots, then it continues to fetch and verify
  the signed app from the paired computer.
- If a store user chooses Try the Demo, then the bundled phone UI renders its
  sample chat, records, files, and terminal transcript without a computer or
  relay connection.
- If a demo user attempts a write, then the fixture transport blocks it and the
  demo banner still offers Pair a Computer.

## Failure modes

- If the app bundle is missing at build time, the store build fails.
- If the packaged script fails to load at runtime, the loader shows its failure
  screen with retry.
- If the packaged stylesheet fails to load, the loader shows its failure screen
  with retry and does not mount an unstyled app.
- If the paired computer is offline or PhoneLink setup fails, the loader shows
  the status for the phone, relay, computer, or pairing condition until the
  connection is ready or the person repairs the pairing.
- If the phone loses internet, the status changes immediately and stays accurate
  when internet returns.
- If the relay is unavailable, the status names the selected relay; only the
  public relay's status-page link is shown.
- If a live session disconnects, the short reconnecting state remains until a
  retry reports the current failure.
- If the pairing has expired or is damaged, retries stop and the app explains
  how to create or repair the pairing.
- If the saved phone identity cannot be read, the loader shows the existing
  pairing or storage error screen.

## Decisions

- Marco, issue #2147: store builds must include the UI and remove remote code
  loading at build time.
- Issue #2173 defines distinct phone, relay, computer, and pairing failure
  states so people can act on the part that needs attention.
- Store builds do not load web plugin parts (#1203); plugin UI is executable
  remote code, while data-only API responses remain available.

## Build plan

- One lane owns the Vite loader/app builds, store script, regression test, docs,
  and changelog. No parallel lane is needed.

## Test plan

- Red-first Vitest regression builds the store loader and asserts its output has
  no `/phone-app/` request path.
- Focused Vitest regressions cover stylesheet load order, the self-contained
  session mark, update-check policy, and the store connection states.
- `issue-2173-connection-cause.test.ts` and
  `issue-2173-connection-texts.test.ts` cover cause transitions, relay host
  selection, pairing failures, and the line's text and placement.
- The connection browser proof checks the relay, computer, and phone-offline
  states at 390px and confirms the chat remains visible.
- The store demo regression renders each fixture-backed view and verifies that
  no fixture miss or relay WebSocket occurs.
- Run `npx vitest run`, `node --test $(node scripts/node-test-files.mjs)`, and
  `npx tsc --noEmit` in the frontend package.
- Build store assets and inspect that the app and loader are present. A physical
  iOS/Android device check is outside this worktree run.

## Measuring success

The store loader bundle has no `/phone-app/` request path; the compressed app
asset size is reported in the PR body. Connection-state tests verify that each
failure names the correct part and that the message updates when the phone's
internet returns.

## Docs, site and changelog

Update `docs/features/phone-access.md` with a “Store app” section and add
`changes/2147.added.md`. Issue #2173's connection feedback is documented in this
spec and recorded in `changes/2173.changed.md`.

## Open questions

None.
