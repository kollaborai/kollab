# PhoneLink push transport

Issues #2051, #2052, #2055, #2057, and #2058.

Draft owned by the PhoneLink and engine maintainers.

## Problem

On PhoneLink 0.26.3, opening two Terminal tabs and switching to Records left the
phone waiting for application data. Idle event streams and terminal long
polls competed for request slots. A large app download required a separate
request for every chunk. Cached launches waited for a new relay connection.

## Goal and scope

A current phone loader and engine exchange one authenticated session handshake,
then share one push channel for HTTP, SSE, Terminal, voice, and diagnostics.
The existing relay routes the channel through its current worker backplane.
A verified cached app can render while the loader reconnects.

Older deployed loaders still use the bounded request protocol. Records paging
is tracked in #2054. Terminal fallback and legacy wake recovery are tracked in
#2053 and #2056. Signed bundle chunking is tracked in #2099.

## What people see

Terminal opens its engine socket while the chat streams continue. A verified
cached app appears while the phone reconnects. An updated bundle is verified
and saved for the next launch. The sidebar updates from session events and a
15-second foreground poll over PhoneLink.

## Contract

### Session

The existing `phone_session` request and reply authenticate each side with
its approved relay identity. They convey ephemeral X25519 public keys, the
phone's 1,184-byte ML-KEM-768 public key, and the engine's 1,088-byte
encapsulation ciphertext. A host that supports the hybrid suite echoes
`pq_kem: "ml-kem-768"`. A present but malformed PQ field fails the handshake.

Hash the domain `kollab-phonelink/1:x25519-mlkem768\n`, both decoded 16-byte
relay session IDs (host then phone), both X25519 public keys (host then phone),
the ML-KEM public key and ciphertext. Use that SHA-256 transcript hash as the
salt for [HKDF-SHA-256](https://www.rfc-editor.org/info/rfc5869/). The input key
material is the ML-KEM shared secret followed by the X25519 shared secret.
The info is the domain followed by `session keys\n`. Split the 64 output bytes
into the 32-byte phone-to-host and host-to-phone keys, in that order.

The hybrid exchange protects recorded session traffic against future
decryption. Long-term device identity and app signing use Ed25519.

### Push channel

Both peers advertise `mux` to enter the hybrid push channel. Through the relay's
normal `send` and `message` envelopes, the ciphertext is Base64 of
`KMX1 || nonce[24] || SecretBox(seq[8] || flags[1] || batch)`. Integers are
big endian. Bit 0 of flags indicates gzip when negotiated. Each frame in a
batch contains type (1 byte), stream ID (4 bytes), length (4 bytes), and
payload. The frame registry and codecs live in `phone_mux.py` and
`phone-mux.ts`.

The outbound pumps coalesce control, interactive, and bulk frames. Each batch
fits within 34 KiB before sealing, at most 46,492 Base64 characters after
sealing. Both sides pace at 8 packets per second with a 12-packet burst. HTTP
response streams start with 256 KiB of credit, refill as the consumer reads,
and release their queue when cancelled. Closing the viewing stream preserves
the agent's explicit Stop workflow.

Terminal opens only the session's `/sessions/{id}/code/terminal` ASGI WebSocket.
The engine supplies loopback auth internally. Terminal messages, voice calls,
and diagnostics stay inside the encrypted channel. Session changes invalidate
the previous keys and their stream state. Legacy HTTP requests use a bounded
replay window for reordered requests.

### Loader and bundle

The phone verifies the signed manifest and every stored file before executing
cached code. It reconnects and fetches a verified update in parallel with
cached rendering. The transaction commits the next bundle to IndexedDB.
A temporary manifest HTTP error leaves the verified app available. A failed
signature is surfaced as a refusal.

Current loaders fetch the signed gzip CSS variant. The engine signs the plain
CSS variant for earlier loaders. The frontend build leaves the phone audio
bridge in place and excludes the desktop LiveKit browser client from the phone
bundle. PhoneLink lists plugins on startup, with the desktop plugin event
stream reserved for pages that load plugin code.

## Scenarios and failures

- A newer loader and engine use push after a single authenticated session exchange.
- An earlier loader can launch and style the same signed app via the request protocol.
- An open SSE stream, multiple terminals, and a response larger than the initial credit window can coexist.
- A cancelled upload drops its queued frames. A closed socket retires its stream and pending handlers.
- A malformed key, oversized frame, invalid path, or stale session fails at its own boundary.
- An unavailable computer leaves a verified cached app and its reconnection UI available.

## Verification

Use `test_issue_2051_phonelink_pq_mux.py` for Python and Node interoperability,
two-worker forwarding via scratch Redis, concurrent terminal and SSE streams,
and response credit. Use the web test suites for the loader, terminal selection,
pacing, and plugin inventory. Run `phonelink-browser-e2e.mjs` against the built
loader and signed app for pairing, history, voice, cache recovery, and relink at
the recorded viewport sizes. Verify the installed phone separately before a release.

## Documentation and changelog

See [Phone access](../features/phone-access.md) and `changes/2051.changed.md`.
