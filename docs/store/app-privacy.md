# App privacy and Data safety answers

**Scope:** the iOS/Android phone app pairs with the user's own computer. The
Apple answers are the ones published in App Store Connect on 2026-12-23. The
Google Play answers are still proposals.

They are true only while the connection service keeps no record of phones.
Checked in production on 2026-12-24:

- The web server in front of the relay writes no access log for the two phone
  routes, `/relay/v1/phone/ws` and `/relay/v1/phone/`, and only critical errors
  to its error log. The [reverse proxy rules](../operations/kollabor-ai-discovery-publication.md)
  ask for this.
- `KOLLAB_RELAY_DEBUG` is off on every relay process.

Check both again before each submission.

## iOS privacy manifest findings

The resolved Tauri stack is Tauri 2.12.3, Wry 0.57.0, and Tao 0.37.1
(`desktop/src-tauri/Cargo.lock:3444-3445,3501-3502,4783-4784`). A source scan of
those crate versions found one required-reason API path: Tauri's asset protocol
calls `file.metadata().len()` to read an asset's size
(`~/.cargo/registry/src/.../tauri-2.12.3/src/protocol/asset.rs:81`). The
manifest declares `NSPrivacyAccessedAPICategoryFileTimestamp` with reason
`C617.1`, which Apple lists for reading timestamps, size, or other metadata of
files in the app container. No direct `stat`/`fstat`/`lstat`, `NSUserDefaults`,
system-boot-time, or disk-space API use was found in Tauri, Wry, or Tao. The
app's collection and tracking declarations are empty/false under the retention
condition above.
Apple's current reason definitions are in
[NSPrivacyAccessedAPIType](https://developer.apple.com/documentation/bundleresources/app-privacy-configuration/nsprivacyaccessedapitypes/nsprivacyaccessedapitype).

## What the relay can see

The relay accepts a source IP address and keeps it on the live connection for
quotas. It sees the phone's pseudonymous public peer key, session ID, a hashed
room identifier, message IDs, packet sizes, and connection timing. The backend
keeps online peer/session leases while the connection is active and expires
them after a 35-second lease; abuse limits use a hash of an IP address block
with a 60-second window. An opt-in debug setting can log peer keys and room
hashes. The relay forwards the ciphertext field without decrypting it. It does
not see chat text, tool results, project-file contents, microphone audio,
provider credentials, or API request bodies inside the PhoneLink session. The
backend does not persist messages. Source: `plugins/hub/relay_service.py:1-10,78-92,580-601,1170-1209,1300-1361,1362-1412`,
`plugins/hub/relay_service.py:807-832`, and `plugins/hub/relay_backend.py:1-6,30-51,834-852,1717-1739`.

The relay can also pass a phone push address and sealed text, which it cannot
open, to Apple or Google for delivery. It keeps neither the address nor the
sealed text and records only result counts. This happens only for a phone with
notifications switched on. The push quota retains hashes of the room and address block for a
10-minute rate bucket, not the push address or sealed text. Source:
`plugins/hub/push_sender.py` and `plugins/hub/relay_service.py` (`_handle_push`).

If the web server, the hosting provider or the relay ever keeps source IPs, peer
keys, session metadata or relay events beyond real-time service, the answers
below are no longer true. Change them in both stores before that goes live.

## Apple App Privacy (App Store Connect)

| App Store Connect question | Answer | Evidence in this repository |
|---|---|---|
| Does the app collect data? | **No, we do not collect data from this app.** Live connections and the 60-second abuse limits are only used to provide the service while it runs, and nothing about a phone is written to a log. | Relay handling and routing: `plugins/hub/relay_service.py:1170-1209,1300-1361,1362-1412`; live lease/quota state: `plugins/hub/relay_backend.py:30-51`; optional metadata logs: `plugins/hub/relay_service.py:78-92`; Apple definition: [App Privacy Details](https://developer.apple.com/app-store/app-privacy-details/). |
| Data types | **None.** | The phone has no user account or provider credentials: `docs/features/phone-access.md:66-69`. PhoneLink encrypts payloads to the user's computer: `packages/kollabor-webui/frontend/src/phonelink/phone-mux.ts:187-235,384-404` and `phone-transport.ts:1950-1979`. |
| Is data linked to the user? | **No** — no account or personal profile is created by the phone app. The relay can observe a pseudonymous phone key while connected; if retained records can reasonably be associated with a person or phone over time, reassess this answer. | Pairing uses a per-phone key and explicit host approval: `docs/features/phone-access.md:44-57`; live relay peer/session state: `plugins/hub/relay_service.py:580-601,1209-1230`. |
| Is data used for tracking? | **No**. No advertising or cross-app tracking is part of the phone app. | The mobile shell loads four plugins (`desktop/src-tauri/src/lib.rs`, `mobile` builder): the barcode scanner, Face ID or fingerprint, the opener, and our notifications plugin. The opener hands links that leave the app to the system browser. Notifications use only Firebase messaging on Android; analytics is not included. See `desktop/src-tauri/plugins/notifications` and `capabilities/phone-notifications.json`. The frontend dependency list contains no advertising SDK: `packages/kollabor-webui/frontend/package.json:47-80`. |
| Camera | Scans the pairing QR code, and takes a photo when a person taps **Add Attachment**, then **Take Photo**. The photo goes to the paired computer inside the encrypted session; not collected. | `desktop/src-tauri/capabilities/phone.json:1-16`; purpose string: `desktop/src-tauri/Info.ios.plist:7-8`; `desktop/README.md:200-206`. |
| Notifications | Off until a person switches them on. Then the phone's push token and the key that opens the notifications go to the paired computer inside the encrypted session, and the computer keeps both. It hands the token and a sealed text to the relay for each notification; the relay passes them to Apple or Google and keeps neither. Not collected by us; for Android see the Data safety table below. | `docs/features/phone-access.md`, section Notifications; `packages/kollabor-engine/src/kollabor_engine/phone_link.py`; `desktop/src-tauri/plugins/notifications/`. |
| Microphone/audio | Captured only after the user starts voice; sent through the encrypted PhoneLink session to the user's computer, not retained by the relay. Not collected. | `docs/features/phone-access.md:70-76`; encrypted packet creation/opening: `packages/kollabor-webui/frontend/src/phonelink/phone-transport.ts:1950-1979`; purpose string: `desktop/src-tauri/Info.ios.plist:9-10`. |
| Account deletion | Not applicable: there are no user accounts. To unpair, revoke the phone on the computer. This removes access but does not remotely erase phone-local storage; deleting the app removes its local app container. Android neither backs that container up nor copies it to a new phone: `res/xml/data_extraction_rules.xml` in `desktop/src-tauri/gen/android/app/src/main`. | Account/credential design: `docs/features/phone-access.md:66-69`; host revoke: `docs/features/phone-access.md:196-197`, `packages/kollabor-webui/frontend/src/components/panels/PhoneLinkPanel.tsx:341-356`. |
| Erasing data on the phone | **Unpair This Phone** in Settings > Computers ends the phone's access and erases everything that the app saved on it. | `erasePhoneData()` in `packages/kollabor-webui/frontend/src/phonelink/erase.ts`. |
| Third-party AI (guideline 5.1.2(i)) | The paired computer sends messages to the AI provider that its owner set up there. The phone app itself sends nothing to a provider. Before the first pairing it says where messages go and asks the person to agree; without that there is no way to pair. | `consentScreen()` and `linkScreen()` in `desktop/mobile/app.js`. |

**Privacy policy URL:** https://kollabor.ai/privacy  
**Privacy choices / support:** https://kollabor.ai/support

## Google Play Data safety

| Data Safety form item | Proposed answer | Evidence / condition |
|---|---|---|
| Data collection in the form | **Yes.** Include the per-phone public peer key and session/routing identifiers under **Device or other IDs**; they identify a particular phone pseudonymously. Consider the source IP separately according to its use. Google's form requires ephemeral processing to be included in the response; the public label can omit it only when it is memory-only and retained no longer than needed for the specific real-time request. The code keeps peer/session state while a phone is connected and an IP-block hash for a 60-second quota window across requests, so do not assume all of this qualifies as ephemeral. | Firebase messaging gives each installation an ID when notifications are used. Google says pseudonymous data must be disclosed under the relevant type, defines collection as off-device transmission, and defines the narrow ephemeral exception: [Data safety help](https://support.google.com/googleplay/android-developer/answer/10787469?hl=en-en). Source flow and retention: `plugins/hub/relay_service.py:1170-1209,1300-1361,1362-1412`, `plugins/hub/relay_backend.py:1-6,30-51,834-852,1717-1739`. |
| Data types and purposes | **Device or other IDs**, collected for app functionality for the per-phone peer key/session identifier and the Firebase installation ID supplied by Google's messaging library; the IP-block quota hash is used for security/abuse prevention. Mark the pairing identifiers required and encrypted in transit; Firebase messaging is optional because notifications are off until enabled. Do not declare **Approximate location** solely because the relay sees a source IP; Google requires that category when IP is used to infer physical location, which the current relay code does not do. | The peer key and live session state: `plugins/hub/relay_service.py:580-601,1209-1230`; quota hash: `plugins/hub/relay_backend.py:834-852,1717-1739`. Google's type-specific IP guidance: [Data safety help](https://support.google.com/googleplay/android-developer/answer/10787469?hl=en-en). |
| Public Data safety disclosure | **Provisional: disclose Device or other IDs as collected.** The currently visible peer key/session identifiers are not end-to-end encrypted from the relay. Do not publish “No data collected or shared” unless a privacy review confirms all relevant identifiers qualify for Google's ephemeral exception and production edge/relay logs do not retain them. The relay forwards a push address and sealed text to Apple or Google for a phone with notifications switched on. Review Google's messaging service-provider handling and host/provider access before answering the sharing question. | Google's ephemeral standard, pseudonymous-data rule, and IP-use guidance: [Data safety help](https://support.google.com/googleplay/android-developer/answer/10787469?hl=en-en). |
| Data encrypted in transit | **Yes** — TLS in transit plus the additional PhoneLink end-to-end-encrypted payload. | `docs/features/phone-access.md:78-80`; `packages/kollabor-webui/frontend/src/phonelink/phone-transport.ts:1950-1979`. |
| Account creation / deletion | No account creation; account deletion is not applicable. Explain revocation and local erasure as above. | `docs/features/phone-access.md:44-57,66-69,196-197`. |
| Location, contacts, photos, advertising ID, analytics | The app does not request location or contacts, and the relay does not use the source IP to infer location. The mobile shell has no advertising SDK or advertising-ID use. The camera scans the pairing QR code and takes photos that a person attaches. The shared Web UI supports optional image attachments; those are app content sent to the paired computer inside the encrypted PhoneLink session, not data the developer can read. | `desktop/src-tauri/capabilities/phone.json:1-16`; `desktop/src-tauri/src/lib.rs:20-23`; `desktop/src-tauri/Info.ios.plist:7-10`; image attachment flow: `packages/kollabor-webui/frontend/src/components/assistant-ui/thread.tsx:1590-1606`, `packages/kollabor-webui/frontend/src/image-attachment.ts:12-47`, `packages/kollabor-engine/src/kollabor_engine/routes/messages.py:738-772`; relay quota behavior: `plugins/hub/relay_backend.py:834-852,1717-1739`. |

Google's form rules distinguish the questionnaire from the public disclosure:
the questionnaire accounts for transmitted data, while qualifying ephemeral
processing can be omitted from the public section. The code's 60-second quota
hash spans requests, so the current recommendation is to disclose the
per-phone **Device or other IDs** publicly. Re-check the live Console form and
the deployed relay, reverse-proxy, and observability retention settings before
submission. If the service later removes or changes those identifiers, update
the answer based on the actual data flow.

## Pairing storage and deletion

The phone stores its link identity locally using session/local storage and
IndexedDB; a capable browser seals its keys in IndexedDB. This is device-local
state, not an account. Revoke the phone from the paired computer to remove
server-side access. Revocation does not wipe the phone's local identity; delete
the app from iOS/Android to clear its app container. Re-pair after reinstalling.
Sources: `packages/kollabor-webui/frontend/src/phonelink/phone-transport.ts:674-700,717-794`
and `docs/features/phone-access.md:191-197`.
