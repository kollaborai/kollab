# Unpair and erase this store phone

Issue: #2156
Status: Implemented
Owner: PhoneLink and mobile UI maintainers
Priority score: 3 | Blocks go-live: yes

## Problem

A person selling or wiping a phone needs to remove its approved PhoneLink identity
and locally saved app data from the phone itself. The computer already has a
revoke action, but a store reviewer also needs an in-app path to demonstrate data
erasure. Report frequency is not measured.

## Goal and non-goals

In the iOS and Android store app, show the paired computer in Settings >
Computers and let the phone owner unpair it. An online computer removes the
calling phone from its PhoneLink list before local erasure. An offline computer
does not receive a revoke; the phone still erases its local data and says that
the computer may retain the phone in its list.

This does not add native Keychain or Keystore storage, erase computer-side data,
or add self-unpair to browser Home Screen installs.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Removes a real privacy and device-transfer problem. |
| Reach | 1–5 | 3 | Every store PhoneLink user may need to remove a phone. |
| Confidence | 1–3 | 2 | The store-review and device-transfer need is known; frequency is unmeasured. |
| Effort | 1, 2, 3, 5, 8 | 5 | Covers authenticated revocation, local storage erasure, offline boot, and UI. |
| Upkeep | 0–2 | 1 | Newly added browser stores must join the erase inventory. |

Priority score = 3 × 3 × 2 / (5 + 1) = 3.0.

## User experience

- In the store app, open Settings > Computers. The screen shows the saved
  computer name and whether it is online, with the last-seen time.
- Tap **Unpair This Phone**. If online, confirm with the online copy below; if
  offline, confirm with the offline copy. The screen refreshes the copy if the
  connection changes while the dialog is open.
- Online confirmation sends one authenticated `phone_unpair` request with an
  empty body. The computer uses the relay session's phone id, removes that
  saved link, and acknowledges before the phone closes its transport.
- After acknowledgement, or immediately when offline, the phone closes its
  transport, deletes its saved identity and every Kollab IndexedDB database,
  clears session storage and Cache Storage, then opens the app's first pairing
  screen. A new QR scan can create a fresh identity without reinstalling.
- Online path: one new request, no subsequent polling; response is a boolean
  acknowledgement under 1 KiB. Offline path: no network request. Settings and
  confirmation copy render from the bundled app and local identity, so they
  remain available without the computer.
- If the app starts while the computer is offline, it stays on its offline
  screen and never mounts the session UI with no data behind it (#2147).
  That screen offers **Unpair This Phone** with the same offline confirmation.
- Buttons use the app's existing alert dialog, have touch-sized controls, and
  preserve screen-reader labels.

## Surfaces

- **Web UI:** Only the Tauri store app changes. Its PhoneLink Settings tab is
  labeled Computers and works at 390 and 820 px. Browser-served phone sessions
  and desktop PhoneLink management are unchanged.
- **TUI:** N/A: the feature is store-phone UI and PhoneLink protocol behavior.
- **CLI and slash commands:** N/A: no command or CLI setting changes.
- **Desktop and mobile wrappers:** iOS and Android store apps expose self-unpair.
  Native wrapper code and native secure storage are unchanged.
- **Agents and hub:** N/A: no agent or agent-network behavior is added.
- **Engine routes and hook events:** An authenticated PhoneLink application
  method, `phone_unpair`, revokes only the phone identified by the active relay
  peer. It emits the existing `revoked` event and adds no hook event.

## What people see

Settings > Computers shows the computer name, `Online` or `Offline`, its last
seen time, and **Unpair This Phone**.

Online confirmation:

> Unpair from <computer name>? This phone loses access and its saved data is erased.

Offline confirmation:

> Your computer is offline. This phone's saved data is erased now, but the computer keeps this phone in its list until you remove it there (Settings > PhoneLink).

## Contract

- The phone calls the authenticated relay application method
  `phone_unpair` with `{}`. The host binds the action to the caller's
  `identifier` supplied by the active PhoneLink client closure; a phone id in
  the request body is rejected.
- The host calls the existing `PhoneLink.revoke` implementation. It keeps the
  relay client open long enough to return `{ "revoked": true }`; the phone then
  closes its connection, and the peer-session listener closes the orphaned host
  client.
- The existing `phone_session` response includes `computer_name`. The phone
  saves that display label and its last successful host response time in its
  local identity record.
- Local data erased: `kollab.phonelink.identity.v1`, the pending invitation,
  `kollab-phonelink-keys`, `kollab-phonelink-app`, `kollab-chat-rows-v1`,
  `kollab:webui:composer-attachments:v1`, any other enumerated Kollab
  IndexedDB, session storage, and Cache Storage.
- No OS Keychain or Keystore is used by the current PhoneLink implementation.

## Configuration

N/A: self-unpair, the copy, and the set of local stores to erase are fixed
privacy behavior, not user settings.

## Packaging

PhoneLink engine and the bundled Web UI used by the iOS and Android Tauri store
apps. No native plugin or hosted account is needed.

## Security and privacy

The computer derives the phone identity from the approved relay peer, not a
caller-provided id. The request carries no identity, key, or user content. The
host name is sent only to the already approved phone in the encrypted session
hello. Local secret keys and app caches are removed before the pairing screen
opens. A computer that is offline keeps its record and the confirmation says
so plainly.

## Scenarios

- If the computer is online and the request succeeds, then its phone list drops
  this phone and local data is erased.
- If the request body tries to name another phone, then the computer rejects it
  and does not revoke either record.
- If the computer is offline, then local data is erased and the dialog explains
  how to remove the remaining computer-side record.
- If an IndexedDB name enumerator is unavailable, then the known Kollab stores
  are still deleted.
- If another tab blocks database deletion, then the app shows an error instead
  of claiming erasure or opening the pairing screen.
- If the phone has been erased, then scanning a new invitation starts a new
  pending identity and can be approved without reinstalling.

## Failure modes

- Online revoke request is refused or times out: leave local identity intact and
  show the error so the user can retry when the computer is reachable.
- IndexedDB deletion is blocked: clear the other available stores, show a
  visible erasure error, and do not relink.
- IndexedDB enumeration is unsupported: delete the checked-in Kollab database
  names as a fallback.
- Cache Storage is unavailable: skip it; IndexedDB and identity removal still
  run.
- The host does not send a computer name: show `your computer` and use the
  persisted last-seen time.
- No Tauri relink hook is available in a browser harness: reload; the missing
  identity returns the user to the first pairing screen.

## Decisions

- The store app has a Computers screen and self-unpairs; browser installs keep
  their current computer-managed screen. Decided in the #2156 writer brief.
- An offline unpair erases local data immediately and leaves the computer-side
  list untouched. Decided in the #2156 writer brief.
- The new request has no phone id in its body; its peer identity is authoritative.
  Decided in the #2156 writer brief.
- The existing revoke function owns removal and event emission. The relay
  response must reach the phone before it closes its transport.
- No Keychain or Keystore storage is added because current phone keys are in
  browser storage; this is confirmed by source inspection.

## Build plan

One lane owns the PhoneLink relay handler and allowed application method, phone
transport and store loader, Computers UI, erase routine, tests, feature spec,
PhoneLink documentation, and `changes/2156.added.md`. It builds on the #2150
version-handshake branch already at this worktree's base.

## Test plan

- `packages/kollabor-engine/tests/test_issue_2156_phone_unpair.py` checks
  caller-only revoke and rejection of a body naming another phone.
- `packages/kollabor-webui/frontend/tests/phonelink-unpair-2156.test.tsx`
  checks online request and erasure order, offline copy and local erasure,
  first-screen relink, and a fresh mock pairing.
- Capture Settings > Computers and both confirmation dialogs at 390×844 and
  820×1180.
- Physical iOS and Android checks remain separate from these browser tests.

## Measuring success

Both confirmation copies and the Computers screen render at the requested
viewports; engine and frontend tests prove the online and offline paths; a fresh
mock invitation can be created after erase. Device-level store review remains
external evidence.

## Docs, site and changelog

Update `docs/features/phone-access.md` and add `changes/2156.added.md`. No site
or help command changes are needed.

## Open questions

None.
