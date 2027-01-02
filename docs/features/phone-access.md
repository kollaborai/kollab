---
title: "PhoneLink"
created: 2026-10-20
modified: 2026-12-25
status: active
---
# PhoneLink

PhoneLink opens this computer's Kollab app in a phone browser through the same
signed discovery and outbound encrypted relay transport used by `/connect`.
The normal flow is **Settings > PhoneLink > Link a Phone**, scan with the phone's
camera, compare the pairing code and approve on the computer or on a phone
already paired with it. No VPN app,
router changes, API-key transfer, or personal server setup is required.

Under the QR code, **Open on This Phone** opens the same invitation link in a new
tab of the current browser and **Copy Link** copies it (with a visible, selectable
fallback when the browser blocks the clipboard), for linking the phone you are
already holding. It is the exact link the QR encodes, so it carries no extra
secret, works five minutes and still needs approval of the pairing code on the
computer. Only share it with yourself. Both buttons work from the keyboard (Tab,
Enter or Space) with a visible focus ring; screenshots at
[390](../screenshots/phone-access/phonelink-link-390.png),
[820](../screenshots/phone-access/phonelink-link-820.png) and
[1280](../screenshots/phone-access/phonelink-link-1280.png).

On touch browsers, the app follows the visible viewport when the software
keyboard opens, keeps editable text at a size that avoids iOS focus zoom, and
respects the safe areas on every screen edge. Pinch zoom stays enabled. The
HTTP terminal fallback pauses its long poll while the page is hidden or its
terminal view is not selected, then resumes when it is visible again.

A photo that is attached in the phone app is redrawn before it is sent: at most 2048
pixels on its long side, as JPEG. A picture of at most 2048 pixels and 1 MB goes as it
is, and so does a GIF. A picture that is still above 6 MB is not added, and the message
box says so. On a computer, pictures are sent unchanged.

The computer and its engine must remain running and online. The selected
`/connect` directory must serve the PhoneLink browser portal. Source support is
not a claim that a public directory has been updated: the app checks its
capability endpoint before offering a QR code.

Without a connection, the native phone app says what is missing: `No internet on this phone.`,
`Can't reach kollabor.ai. Trying again…` with the name of the relay in use, or `Your computer is
offline or asleep.` It keeps trying the same relay, never another one. Saved chats stay readable,
and the line goes away when the connection is back.

The text about kollabor.ai links to https://kollaborai.github.io/status/, which runs on GitHub (repository
`kollaborai/status`) and stays up when kollabor.ai does not. A relay of your own has no such link.

The native phone app checks the status endpoint for a fresh online invite. A
saved directory opens the bundled loader directly, so its signature-verified
cached app can start without a network connection. The status response allows
cross-origin reads and is never cached. The portal sends the loader compressed
when the browser supports it. A matching content revision lets the browser cache
the loader immutably; the portal page itself is never cached.

In the phone app, pinned agents appear first and each project lists the most recently active agent first. The order stays still while the list is open and updates the next time it opens, or when an always-open tablet app returns to the foreground.

## PhoneLink contract

- Pairing uses a fresh private relay room per phone, separate from the agent
  network's room. The QR carries an expiring invitation in the URL fragment,
  never a query parameter, engine token, or phone private key. The browser
  generates its own identity and keeps it on that phone. When the browser can
  save it (WebCrypto Ed25519 and X25519, and IndexedDB), the link is sealed:
  its private keys are non-extractable WebCrypto keys in IndexedDB, which
  script on the page can use but cannot copy out, and its seed is no longer
  in browser storage. Both keys must be readable after the write before the
  seed is discarded; browsers that cannot restore them keep using the seed.
  A link an older loader saved with its seed is sealed at
  the first launch that can save it, with no new pairing. Until then, and in
  a browser that cannot, the raw seed stays in browser storage, as before.
- Scanning requests access. Only an explicit approval, on the computer or on a
  phone already paired with it, pins that phone's key. An invitation admits at
  most one phone and expires after five minutes. The PhoneLink event log records
  an approval or revocation made from a phone with the client kind `phone`.
- A phone runs the app and reaches the engine roots that app calls:
  `sessions`, `agents`, `profiles`, `workspaces`, `mcp`, `hub`, `sidebar`,
  `rosters`, `teams`, `prompts`, `update`, `phone-app`, `agent-types`,
  `device-settings`, `open-on-computer`, `jobs`, `loadouts`, `media`, `skills`, `tools`, selected voice
  call routes, and
  the management roots `phonelink`, `setup` and `network` through the routes the
  app calls (`API_ROOTS` and `management_route_allowed` in
  `kollabor_engine/phone_link.py`). From a phone you check for updates, close or
  put off the update notice, run Update Now, invite, approve and revoke phones,
  open the setup and connect panels, join a network, and use the Halt and Resume
  panels, the same as on the computer (#3081). A plugin route allow-list also
  permits plugin API calls, change events, settings, usage and redacted service
  logs; plugin management remains computer-only for now (#3082).
  The operator-only review invite (`POST /phonelink/review-invite`) stays on the
  computer. The store phone app also shows its Paired Computer section, where its
  owner unpairs that phone.
- A phone is a trusted app viewer/controller, not an agent-network member.
  It is not enrolled for network configuration sync or given an agent identity.
  Provider calls and tools still run on the computer; no credential setup is
  needed on the phone. Approve only phones you trust with the app's controls.
- The chat microphone starts a voice session using the phone's microphone and
  speaker. Audio travels inside the encrypted PhoneLink session to a bridge on
  the computer; the LiveKit server remains on loopback. Muting stops microphone
  capture while silence frames keep the call active and assistant playback
  continues. Microphone samples are batched locally before conversion into
  200 ms call frames to reduce mobile audio processing overhead. Stop,
  disconnect and revocation close the call. Reconnecting a
  phone only stops calls owned by its previous session, so a call on its
  replacement session stays active. A typed `/voice` command controls the
  computer's microphone instead.
- The existing authenticated, session-bound relay envelopes carry a dedicated
  phone channel. A fresh ephemeral key exchange protects the HTTP content per
  connection; reconnect invalidates the old session and its requests.
- The initial phone session hello negotiates app and computer API versions.
  The app shows an update path when either peer is below the other's minimum,
  and only enables optional behavior listed in the computer's `features` field.
  When the computer is too old, the phone directs the user to press **Update Now**
  on the computer and offers **Try Again** after the update.
  A host that predates the version fields is API 0; a phone hello without an API
  field is API 1 for the already shipped store app.
- The engine dispatches allowed app API calls internally. No public engine
  listener, arbitrary destination proxy, or phone-management API is exposed.
  Chat streaming, explicit Stop, history, and normal tool approvals retain
  their existing engine behavior. Dropping a stream does not cancel agent work.
- Terminal tabs use the encrypted phone session to open the engine's terminal
  WebSocket route directly. Terminal input and output stay on the computer, and
  the loopback bearer token is injected there rather than sent to the phone.
  Multiple tabs have independent streams; waiting for terminal output does not
  occupy the ordinary app request lane. The HTTP fallback remains available for
  LAN proxy and older peers, with poll cancellation on close.
- Saved phone identities reconnect after an engine restart, even without a
  running terminal agent. A changed relay session triggers a new encrypted
  handshake with the same approved identity; packet keys from the previous
  session are never reused. Revoke immediately
  withdraws that phone's access. No status says connected until the phone has
  completed its authenticated session.
- Returning to the app or regaining network connectivity wakes a pending
  reconnect immediately. An open socket gets a short authenticated liveness
  probe; if the relay is no longer responding, PhoneLink replaces that socket
  promptly instead of waiting for the normal retry delay.
- One engine owns PhoneLink for this computer at a time. Another running engine
  directs you to manage phones in the owner instead of accepting changes to
  stale phone state. Closing the owner releases it. Start the next engine, or
  open PhoneLink in an already-running engine, to restore saved identities and
  approvals without pairing again. Phone retries alone do not activate a
  standby engine.
- The computer's PhoneLink tab owns linking and saved phones. The store phone
  app labels the same Settings area Computers and can unpair itself.
- In the store app, online unpair sends an authenticated `phone_unpair` request;
  the computer derives the phone identity from that relay session and reuses
  its revoke path. The phone then deletes everything the app saved on it: local
  and session storage (its link, drafts and settings), Kollab IndexedDB
  databases, and Cache Storage. Then it returns to its first screen. Offline
  erasure clears the same local data;
  the computer keeps the saved phone entry until it is removed in Settings >
  PhoneLink. Relinking from the first screen creates a fresh pairing.
- The QR display preserves the SVG's full drawing frame when resized, including
  all three corner markers and the surrounding white margin.

Verification must cover the real encrypted browser-to-engine path, rejected and
expired invitations, wrong keys, replay, reconnect, revoke, streamed responses,
and 390px/820px/desktop layouts. Public-service deployment and a physical phone
scan remain separate acceptance gates.

## Bounded chat history on the phone

PhoneLink opens a conversation with the newest 50 messages. History pages are
capped at 100 messages and 150,000 JSON bytes. The app prefetches the next older
page after the first render and loads older pages as you scroll back. Cursors are
opaque and bound to the session snapshot; a stale cursor triggers a fresh latest
page rather than silently skipping or duplicating messages.

The phone stores up to 12 bounded pages (1.8 MB per session) for up to 12
sessions in IndexedDB. On reopen, it uses the cached latest page and requests
only messages newer than the cached
cursor. If the history changed in a way that invalidates that cursor, the app
clears the stale cache and reloads the latest page. Loading, empty, and retryable
error states are shown in the thread. Large historical tool output is previewed
(up to 4 KiB); expanding the tool fetches the full result, once per session.

Current PhoneLink loaders and engines negotiate X25519 plus ML-KEM-768 during
the authenticated session handshake. One encrypted push channel carries app
requests, event streams, Terminal, and phone audio. The sender batches frames
and paces delivery to fit the relay's worker limits. Earlier loaders keep the
request protocol, with 8 KiB default chunks and up to 24 KiB when compression
is negotiated. See the [push transport contract](../specs/phonelink-pq-mux-transport.md).
The history cursor-signing key is separate
from the rotating engine token and is stored in the user's Kollab config
directory with mode 0600.

The loader queues app fetches at twelve open HTTP exchanges, below the
computer's sixteen-exchange limit. A response holds its exchange until its
body ends or cancellation is acknowledged. Reconnection invalidates queued
work from the old packet session; application actions are never replayed.

The synthetic acceptance path uses 220 messages (about 1.8 MB), including a
1.2 MB tool result. The browser/relay/engine test measured a 148,047-byte,
50-message first page and one coalesced history read; a fresh PhoneLink session
adds one handshake before the HTTP start/read pair. See
`tests/unit/test_phone_link_engine_streams.py::test_real_history_page_stays_bounded_and_loads_in_three_phone_roundtrips`,
`packages/kollabor-webui/frontend/tests/history-cache.test.ts`, and the
scratch-only Chromium/relay flow in
`packages/kollabor-webui/frontend/tests/phonelink-browser-e2e.mjs`. This is not
a substitute for the separate physical-phone/public-directory acceptance gate.


## Signed app served from the computer

The connection service never supplies the phone app. A QR opens a small
**loader** from the directory (`/relay/v1/phone/`: `index.html`, `loader.js`,
icons, manifest; built into `dist/phonelink/loader`). The loader holds no app
UI. It joins the pairing room, waits for local approval, then fetches the app
**from this computer** over the encrypted session (`GET /phone-app/...`, served
by PhoneLink itself, never by the engine's routes, read-only, confined to the
built files) and runs it from a verified copy.

- **Signature.** The computer lists the app files (name, SHA-256, size) with a
  build serial, hashes that list, and signs `kollab-phonelink-app/1`, the host
  key and the hash with the room's Ed25519 device key: the host key from the QR.
  The phone recomputes the hash itself (it never trusts the sender's), verifies
  the signature against the QR's host key, then checks every file's SHA-256
  before running anything. A wrong key, a changed file list or serial, a
  changed file, a malformed list or an older serial than the copy already on
  the phone is refused with a plain message and nothing runs.
- **Loading.** The signed app starts with chat and its stylesheet. Code,
  Terminal and other split views load their signed ES modules from the paired
  computer when opened. The phone checks and caches each module before it runs;
  Monaco workers are bundled inline so they also work from the verified module
  URLs. During a browser download the loader shows progress and retries lost
  replies while keeping bytes already received.
- **Fingerprint.** Both screens show the host key's fingerprint
  (`XXXX-XXXX-XXXX-XXXX-XXXX`) beside a 12-character pairing code. Compare both
  before approving.
- **Updates.** A new signed app replaces the stored copy only after it
  verifies. The verified copy is kept in the phone browser (IndexedDB) and is
  checked again at every launch, so a modified copy is re-fetched from the
  computer, or refused when the computer is out of reach.
- **Build identity.** Settings > Versions shows the source branch and short
  SHA embedded in the verified app bundle. This does not fetch the token-bearing
  `/api/config` response; the build values are covered by the signed app files.
- **Home Screen.** The loader is installable (manifest and icons), and the
  verified app opens from its stored copy. Safari's Home Screen app has its own
  storage (WebKit copies cookies, not local storage), so a phone linked in the
  Safari tab is not linked inside a new iOS Home Screen app. On Android and
  desktop browsers the installed app shares the link.
- **Last seen and revoke.** The computer shows each phone's last-seen time and
  a Revoke button per phone; revoke closes that phone's room at once.

Screenshots (a scratch relay and host, a stubbed engine): Settings > PhoneLink
at [390](../screenshots/phone-access/phonelink-panel-390.png),
[820](../screenshots/phone-access/phonelink-panel-820.png) and
[1280](../screenshots/phone-access/phonelink-panel-1280.png); the phone's pairing
screen ([390](../screenshots/phone-access/phonelink-pairing-390.png)), the app
served by the computer ([390](../screenshots/phone-access/phonelink-app-390.png),
[820](../screenshots/phone-access/phonelink-app-820.png),
[1280](../screenshots/phone-access/phonelink-app-1280.png)) and a refused copy
([390](../screenshots/phone-access/phonelink-refused-390.png)).

### Security notes

- The first page, the loader, still comes from the directory: a browser cannot
  verify the code that does the verifying. It is small, contains no app UI or
  secrets, and the relay can no longer change what runs after it, but a
  malicious directory could serve a modified loader to a new phone. Use a
  directory you trust for the QR scan; compare the fingerprint on both screens.
  A hash of the loader pinned in the QR would not close this: the directory
  serves the page that checks it, too. The Tauri store app packages its loader
  inside the app (#2147); browser Home Screen installs still load the loader
  from the directory.
- A sealed link's private keys cannot be read out of the browser's storage;
  an unsealed link's seed can, as before (see the PhoneLink contract). A
  script running on the page (an XSS on the directory's origin, for example)
  can still use the keys while it runs, and a relay connection it opens then
  lasts until that connection drops. Revoke the phone if you suspect that.
- The relay still sees only encrypted packets; it cannot sign for the computer.
- The signature proves the computer built the file list, not that it is
  harmless; approve only phones you trust with the app's controls.
- Fingerprints and signatures use the room's device key, so they change when a
  new invitation (a new room) is created.
- The downgrade check is per phone: the signed serial must not go down. After
  reinstalling an older Kollab, link the phone again.
- In the store app, **Settings > Security** keeps somebody who holds the phone out of the chats and the approvals.
  Turning one of its two switches off needs Face ID, Touch ID, the fingerprint or the passcode, and so does a looser
  approval mode while approvals ask. The terminal of an open, unlocked app is not covered: it runs what is typed.

Verification: `tests/unit/test_phone_link_app.py` (signature, tampered bundle,
wrong key, path confinement, last seen), `frontend/tests/phone-app-verify.test.ts`
(the phone's verifier), `frontend/tests/phonelink-browser-e2e.mjs` (real
Chromium, real relay service and PhoneLink host on scratch ports and a scratch
HOME) and `tests/tmux/specs/phonelink_signed_app.json`. A physical phone scan on
a public directory remains a separate acceptance gate.

## Store app

iOS and Android builds package the PhoneLink loader and phone UI in the Tauri
app under `frontendDist` (`desktop/mobile`). The store build runs with
`KOLLAB_STORE_BUILD=1`; Vite removes the signed `/phone-app/*` download path
from its loader bundle. The phone UI, styles, and Monaco workers are local
assets, so opening the app never downloads executable UI from the paired
computer. The computer remains the source of live Kollab data over the existing
PhoneLink transport.

The store loader mounts its bundled UI after a compatible connection, and also
mounts it from the installed bundle when the computer is offline. This keeps
Settings > Computers available for local erasure; live agent data still needs
the computer. Browser Home Screen installs continue to use the signed app files
served by the computer as described above.
Store builds rely on their distribution channel for app updates and do not run
the in-app update check.

### The Android back button

One press closes one thing: a menu or dialog, the sidebar, **Settings** (first back to its list of areas), then the
terminal, editor, Git or gallery, which leads to the chat. On the first screens it goes one screen back. With nothing
open, or on the lock screen, the app goes to the background and keeps its connection (#3401).

### Consent before the first pairing

Before the scan and paste screen, the store app says where messages go: to the
paired computer, and from there to the AI provider set up on it. **Agree and
Continue** opens the scan screen and is remembered on the phone. **Not Now**
goes back to the start screen, and nothing is sent. **Back** on the scan screen
leads there too, or to the paired app on a phone that has a link. Unpairing
erases the answer with everything else, so the next pairing asks again (#3380).

### Demo mode

The store app start screen offers **Pair a Computer** and **Try the Demo**.
Demo mode runs the same bundled phone UI against a static, read-only sample
workspace and never opens a relay connection. Sending, approving, or changing
data is blocked; the persistent demo banner offers **Pair a Computer** to return
to the scan and paste flow. The demo fixture is included only in the store
bundle, not the browser WebUI build.

Store builds do not load web plugin parts (#1203), since those are executable
code served by the computer. Data available through the existing engine API
continues to work.

### Notifications

**Settings > Notifications** in the phone app asks the paired computer to tell
this phone what its agents do while Kollab is closed (#3534). Only an app version
that can receive notifications shows the page: the iPhone app (#3536) and the
Android app on a phone with Google's services (#3537). The relay must be able to
reach Apple or Google (#3535); with any other relay the page says so.

Switching it on brings up the phone's own question. After a no, the page says so
and has a button to the phone's settings. A tap on a notification opens its chat,
also when Kollab was closed; with the app lock on, the lock comes first. While
Kollab is in front, no notification shows.

On the iPhone a small extension opens the seal before the notification shows. The
app makes the key and keeps it in the keychain, where only the app and that
extension can read it. When the extension cannot open the seal, the notification
says `An agent has news for you.` **Unpair This Phone** deletes the key, and so
does the first start after the app was deleted and installed again.

On Android the sealed text arrives through Firebase Cloud Messaging, and the app
itself opens it and shows the notification, in the channel **Agents**. The key is
in the app's own storage, encrypted with a key of the Android Keystore. The app
talks to Firebase only after a person switched notifications on, and it has none
of Firebase's analytics.

A notification comes in two cases:

- An agent finished a turn that a person started on a phone. A turn that a person
  started at the computer counts when nobody sent, approved or stopped anything
  at the computer in the last two minutes. A turn that another agent, a goal, a
  schedule or a voice call started never counts, and neither does one that was
  stopped or ended with an error.
- An agent asked for approval and nobody answered for ten seconds.

A chat sends at most one in 30 seconds, and a newer one replaces one that still
waits. With **Show What It Says** off, a notification has only the agent's name
and `Finished` or `Needs approval`. Every paired phone has its own switches. When the words of an approval are shown,
**Allow once** and **Deny** open that chat and answer only that request. The app
lock comes first; an approval can also require the phone's biometric check. Deny
does not require that extra check. After 60 seconds the button only opens the chat.
If the request has ended or the computer is offline, the chat says so. With
**Show What It Says** off, neither button appears.

The computer follows the chats its engine has open, which are all chats opened in
the web UI or on a phone. It does not follow an agent that only runs in a
terminal, and it says nothing about a turn that was running while the engine
restarted.

The page sends the phone's push token and a key of 32 random bytes to the computer
inside the encrypted PhoneLink session (`PUT /phonelink/notifications`). The
computer keeps them with the phone's pairing and deletes them with it. It seals
each notification with that key, so the relay, Apple and Google cannot read it, and
hands it to the relay on the connection it keeps for this phone. Without that
connection a notification waits, for at most five minutes.

The sealed text is AES-256-GCM without associated data: base64 of the 12-byte nonce,
the ciphertext and its tag. For an approval whose text is shown, the JSON also
contains `approval`, the permission identifier; other notifications omit it.
An example for the two apps to test against, with the
key `00` to `1f`, the nonce `00` to `0b` and the compact JSON
`{"v":1,"title":"Lapis","body":"Finished: Fixed the login test.","session":"sess_1","kind":"finished"}`:

```text
AAECAwQFBgcICQoLPCCgOf/U7jn5KOPn1MtCT8+3912DWXNeWgiB/D9TIvRofsePx6R2olTiFpXt4whMhjxA4TWxyrQf409qbM3XwtJPowmguEkPPm6IHYr8fbcJqOVAHQo9DN/HvKoRntD+o509xNl7/vr94umPKRWDtKiNEVH9
```

## Make the WebUI reachable on the home network

By default, the WebUI binds to `127.0.0.1`. To serve it on the host's LAN
address, list that explicit private interface IP in `KOLLAB_WEBUI_HOSTS` before
starting Kollab:

```sh
KOLLAB_WEBUI_HOSTS=192.168.1.20 kollab --web-ui
```

The same list can be passed per launch as `kollab --web-ui --web-ui-hosts
192.168.1.20`, which overrides the environment value for that launch. An
explicitly empty value forces `127.0.0.1` only for that launch. The desktop app
accepts the same `--web-ui-hosts IP[,IP]` argument and forwards it to kollab,
and shows the exposure warning in its own window before opening the UI.
Whenever the WebUI binds any address other than `127.0.0.1`, startup prints an
exposure warning (#674).

The WebUI port defaults to `8080` and can be changed with `KOLLAB_WEBUI_PORT`.
The engine remains on loopback; browser requests reach it through the WebUI proxy.
`KOLLAB_WEBUI_HOSTS` accepts literal loopback, RFC1918, IPv6 ULA, and link-local
addresses only. Wildcards, unspecified/public addresses, and DNS names fail at
startup with an actionable error. The WebUI verifies the Host and same-origin
API request, then allows only clients in the exact CIDR assigned to a configured
bind interface. Other addresses, including arbitrary RFC1918 networks, do not
inherit access.
IPv6 interface netmasks reported in address-mask or `/prefix` form are resolved
to the same exact assigned subnet.

The WebUI supports direct private binding only. Uvicorn proxy-header rewriting
is disabled, and WebUI requests carrying `Forwarded` or `X-Forwarded-*` client
chains are rejected. Do not place this WebUI behind a reverse proxy or public
port-forward. A request must come from a configured private subnet and use the
matching Host/Origin. The engine requires bearer authentication and accepts
engine routes only through its loopback WebUI connection. `/api/config` provides
the token only to allowed clients and every success/error response is `no-store`.
The WebUI applies local-only engine route checks before consuming uploads, streams
proxy request and response bodies, preserves repeated response headers, and bounds
the engine version probe so a stalled engine does not hold up startup configuration.

### Links to the computer in chat

A phone opens ordinary web links in its browser. When an answer links to a
computer-local HTTP or HTTPS address, the phone instead shows the address with
**Open on Computer** and **Copy Link**. Opening it uses the paired computer's
browser; the dialog reports a failure if the browser cannot open it. For a chat
running on another computer, only copying is offered, because the address refers
to that other computer. Computer browsers keep their usual link behavior.

Computer-local means `localhost`, a name ending in `.localhost`, an address in
`127.0.0.0/8`, `0.0.0.0`, `[::]`, or `[::1]`, with any port. The authenticated
engine's `POST /open-on-computer` checks this restriction before opening the URL.
