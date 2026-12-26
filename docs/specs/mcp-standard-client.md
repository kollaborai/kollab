# MCP client and connections

Issue: #3467

Status: Draft

Owner: Kollab maintainers

Priority score: 2.5 (5 × 3 × 3 / (5 + 1)) | Blocks go-live: no

## Problem

Kollab's current MCP integration runs local subprocesses and exposes their
registered tools. It rejects HTTP server definitions. A request to connect a
protected remote server therefore cannot be satisfied directly. Agent Settings
→ MCP Servers currently displays session state without management controls,
and App Settings has no MCP entry. The user requested a complete standards
contract and both surfaces.

The current MCP revision is **2026-07-28**, verified 2026-12-25 against the
[official versioning page](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning).
Older, widely deployed Streamable HTTP servers implement 2025-era revisions.
Supporting one transport or one successful tool call does not establish full
MCP support.

## Goal and non-goals

A person can add a local or remote server, authorize it when needed, control
which agents use it, and use its supported capabilities with accurate status,
permissions and errors. The implementation negotiates current MCP and the
relevant older server revisions using the official SDK. Capability support is
explicit: no unsupported feature is advertised or silently emulated.

This is client support. Hosting an MCP server, a public marketplace, remote
installation of arbitrary code, and a release or deployment are not part of
this issue. Legacy HTTP+SSE is deprecated; document actual compatibility and
support it only if the selected SDK and verification cover it. Do not describe
Streamable HTTP's SSE responses as the deprecated transport.

## Value and priority

Value 5 (unlocks direct integrations), reach 3 (estimated recurring use),
confidence 3 (observed request), effort 5 (multiple surfaces and protocol
boundaries), upkeep 1 (SDK and interoperability maintenance). Score 2.5. Reach
and effort are estimates, not measured adoption or a delivery commitment.

## Standards and compatibility contract

References: [2026 HTTP transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http),
[2026 stdio transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio),
[versioning](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning),
[changes since 2025-11-25](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/changelog.mdx),
[SDK transports](https://py.sdk.modelcontextprotocol.io/client/transports/), and
[SDK OAuth](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/client/oauth-clients.md).
Pin the supported SDK line and record actual tested versions in the PR.

- Implement stdio and Streamable HTTP. HTTP supports JSON and request-scoped
  SSE responses, protocol headers, cancellation and timeouts as specified.
  The SDK's supplied stdio transport escalates shutdown to a forced process-tree
  termination. Kollab must instead use an owned-process transport that follows
  the requested no-force policy, bounds messages and diagnostic handling, and
  reports a child that does not exit. Test both protocol eras, cancellation,
  concurrent calls, startup failure, and cleanup on every supported platform.
- For 2026-07-28, negotiate discovery and per-request metadata; support
  server-initiated input through the current multi-round request mechanism and
  opted-in subscription notifications. The new protocol has no HTTP protocol
  session or initialize handshake.
- For 2025-03-26 through 2025-11-25, negotiate the applicable initialize
  handshake and implement session ID, notification stream, server-initiated
  requests, reconnection and session termination as specified by the negotiated
  revision. Handle unsupported-version responses without silently downgrading
  recognized modern errors. Exact revision support must be proven by tests.
- Implement paginated tool discovery and invocation; preserve input and output
  schemas, structured and multimodal results, tool errors and progress. Preserve
  unique server/tool identity through model exposure, permissions, execution,
  events, history and all UI surfaces. Two servers with the same tool name must
  not overwrite or invoke each other's tools. Follow the canonical-name and
  provider-alias contract in [MCP server management](mcp-server-management.md).
- For current Streamable HTTP, enforce the specification's `x-mcp-header`
  schema rules, exclude tools with invalid annotations, and send the prescribed
  `Mcp-Param-*` headers for valid annotated arguments. Do not log argument values.
  The pinned SDK behavior has an offline fixture for valid and invalid cases;
  see the [current tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).
- Implement server resources and resource templates, URI reads, pagination,
  change notifications and supported subscriptions; expose them to people and
  agents through an explicit user-controlled context path. Preserve content type,
  binary and structured data, URI identity and size limits.
- Implement server prompts, paginated listing, arguments and retrieval; make
  prompts discoverable and usable by people without treating untrusted content
  as system instructions.
- Implement current elicitation/input-required handling, including safe user
  interaction, cancellation and timeout. Roots, sampling and MCP-level logging
  are deprecated in the current SDK documentation; negotiate them only when
  explicitly supported and apply existing user permissions. Never claim these
  capabilities solely because the SDK defines them.
- Implement protocol extensions only when explicitly negotiated; a server's
  unsupported extension must be visible without breaking unrelated capabilities.
  In particular, task support and extension lifecycle need an actual host
  implementation and tests, not just a dependency.
- Update dynamic tools/resources/prompts when supported change notifications
  arrive. Avoid stale agent schemas and revoke stale grants correctly. Handle
  zero tools, partial pages, malformed schemas and capability changes honestly.

## User experience

### App Settings → MCP

Place **MCP** immediately below **PhoneLink** in the app settings navigation.
The page manages server definitions on the selected computer. It lists server
name, transport, saved/enabled state and an honest aggregate where available;
per-session connection state must not be presented as a global fact. Provide
Add, Edit, Enable/Disable and Remove, with confirmation for removal. Add/edit
accepts either a local executable plus arguments/environment or a remote URL;
never suggest installing a bridge. Existing global and project scopes remain
visible, and a project override is labeled. Secret values are never displayed
or returned to the browser after saving. Keep existing unrelated definitions.

A remote connection starts authorization only after user intent to connect.
When required, expose a browser authorization action on the user's device;
show pending, connected, denied, expired, cancelled and retryable states.
Credentials belong to the configured server/issuer and account, not to a URL
name alone. A user can disconnect and explicitly forget/revoke authorization.
Deletion and disconnect have distinct consequences.

### Agent Settings → MCP Servers

Show the actual selected agent/session's available servers and per-server
connection/tool state, including saved but disconnected definitions and
session-only entries. Let the person connect or disconnect a server for this
agent without silently enabling it for all others. Present tools, resources and
prompts from that server, availability and permissions. The control for adding
or editing global server definitions leads to App Settings → MCP. Sessionless,
loading, offline device, failed, empty, connected with zero tools, authorization
pending, rejected and stale-session states are distinct. Switching agents must
never show or mutate the previous agent's state.

If a connection cannot be stopped, the daemon must not acknowledge disconnect
or authorization cleanup. Keep the failed connection and its lease for a
retry; both agent settings and session controls show **Stop Failed** and offer
**Retry Disconnect**. Retrying an abandoned authorization must not close a
replacement connection. Controlled RPC and UI fixtures cover this path; they
do not prove an installed agent or device. The current engine checks stop
capability before issuing the action and requests an explicit acknowledgement
over RPC; an older running agent that cannot
confirm it produces restart guidance rather than a successful disconnect or
authorization cleanup. Existing clients that do not request this acknowledgement
retain their original RPC response shape.

### Other surfaces

The existing session sidebar/dialog, TUI `/mcp`, CLI/attach flow and engine/RPC
paths use the same underlying definitions and honest state. Web UI, desktop,
phone and remote devices must not require terminal commands or manual config
edits. A remote engine must never open the browser on its own host when the
person is using another device. Offline or insufficient access yields an
explanation, not an apparently successful action.

The exact layout and copy are subject to the repository's UI review gate.
Implement keyboard labels, focus handling, error announcements, visible loading,
and phone touch targets. Verify at 1440, 820 and 390 px in both themes; verify
PhoneLink against its authenticated transport and size limits. No continuous
polling while a panel is hidden. State the measured request sequence and largest
payload in UI evidence rather than inventing a budget.

## Ownership and configuration

- `kollabor-agent`: SDK transport, capability discovery, per-server connection
  lifecycle, auth coordination, tool/resource/prompt identities and dispatch.
- `kollabor-ai` and existing secure credential storage: OAuth account/client
  credentials and model exposure. Do not duplicate credential stores.
- `kollabor/state` and RPC: selected-session association, status, change and
  cancellation semantics for local and attached agents.
- `kollabor-engine`: authenticated definitions and session APIs; validation,
  redaction and atomic persistence through one shared config owner.
- `kollabor-webui`: app-level and agent-level management using shared APIs.
- TUI manager and docs: equivalent behavior where the surface supports it.

Use interoperable saved definitions: `type: stdio` with command/args/env, and
`type: http` with URL and optional approved headers/auth configuration. Existing
local definitions and actual persistent state remain usable. Clearly separate
saved global/project definitions from per-session connection choices. A project
entry can shadow a global name only with an explicit indication. No credential
material belongs in project config, logs, events, screen output or exports.
Existing stdio `env` values can be stored in the local MCP settings file; masking
the API response does not encrypt that file. Any move to protected storage must
preserve those existing definitions and be tested before claiming they are
protected at rest.

The original engine MCP list endpoint returned stored server dictionaries,
including `env`. The current draft masks those values and URL queries across
the configuration API and preserves unchanged values on edit; OAuth secrets
use the protected store instead. API masking does not encrypt existing settings.
Web settings, Apps, and the terminal manager coordinate their file mutations
with the same cross-process lock. The long-running setup wizard rejects a save
if the file changed while it was open. Direct manual edits and external writers
that do not use that lock remain outside this guarantee.
Attach rollback captures whether each per-session override was absent, enabled,
or disabled without sending its credentials to the engine, and restores those
overrides without changing global settings. Attach connects only the requested
servers and rollback closes only newly connected servers. The full transaction
is not isolated from changes made directly in the daemon; concurrent-edit
handling remains open. Session enable and client-supplied server configuration
now take the same reload lock as snapshot and restore, preventing those writes
from interleaving with an individual snapshot or restore. That lock does not
cover the interval between them and does not solve the attach transaction race.

The remaining transaction needs agent-owned, per-server mutation generations
and a unique attach operation bound to the daemon image. Under the same lock,
capture the original override and connection, and record which generation each
attach-owned change creates. Every other path that changes the override or
connection must advance the generation, including disconnect, reconnect, client
configuration, reload, authorization and connection loss. Compare generations
and connection identity, not just enabled values: disconnecting and reconnecting
can return the setting to its earlier value while creating a new connection.
Before each attach step and rollback, reject stale or unknown operations. A
rollback may restore or close only state still owned by that operation; if a
later action or replacement is observed, preserve it and report the incomplete
rollback. Bind acknowledgements to the daemon image so a restarted agent cannot
apply its predecessor's snapshot. Bound and retire operation records on success,
failure, cancellation and abandoned clients; a timed-out or delayed request
must not reconnect or alter a later session. Exercise concurrent attaches, a
direct disconnect followed by reconnect, connection loss, cancellation,
timeouts and daemon replacement before treating this transaction as complete.
The local draft observes session-setting and connection-map mutations with
bounded, expiring watches, including nested dictionaries and lists in session
settings. Those containers are copied when assigned; later mutation of the
original input object does not change the stored setting. Deep copies are
detached plain-container snapshots and do not notify the original watch. An
attach scope belongs only to the initiating task and thread; a child task's
write is treated as a separate change. The draft owned-attach RPCs use this
observer; the engine does not yet call them. It rejects late publication, and
tracked dictionary and list mutations share a lock with capture, publication,
final restore and confirmation.
Disconnect cleanup checks ownership again after awaited close and preserves a
later settings change. These checks do not prove every cross-thread or
awaited cleanup path is fenced; untracked value types are rejected.
Agent-local begin, connect, rollback and finish methods now use these watches.
They reject untracked setting values, preserve later disconnects and
reconnections, and report conflicting servers instead of restoring them.
Expired records can be reaped locally, and a connect that completes after expiry
attempts cleanup before returning. Failed close and grant removal retain their
record for retry. A local timer now triggers cleanup for an expired idle
operation and retries a failed cleanup. If scheduling the retry itself fails,
the record remains and the agent logs the failure; an actionable user-facing
recovery path is still needed. The engine still uses the older snapshot and
restore RPCs. Do not treat the agent-local methods as the completed transaction
until the RPC, cancellation, cross-thread and installed-daemon paths are fenced
and verified.

The RPC client can time out after sending a request while the agent continues
processing it. Before exposing these methods, define and test recovery for lost
begin, connect, rollback and finish acknowledgements. In particular, retrying
or querying a completed operation must distinguish a confirmed attach from an
unknown outcome without reconnecting a server or undoing later work. Bind that
answer to the daemon image, bound its retention, and provide an actionable
recovery path if the image changes or the outcome can no longer be verified.
The agent-local draft retains at most 1,024 terminal outcome receipts for two
hours after completion, with capacity reserved before a tracked attach starts.
It reports pending cleanup separately from expiry and returns unknown after a
receipt expires. A confirmed receipt records a past commit; it does not claim
the server is still connected. These receipts are in memory, so an agent restart
loses them. The draft RPC methods require a local operator and acknowledge the
daemon image and operation token; the engine does not yet use them. An
agent-local reservation now allocates a random token without changing server
state; an unused reservation expires after
two minutes. A begin using that token captures state at most once, and retries
with the same ordered server names return the same token; status reports any
retained outcome separately.
Once the reservation or receipt expires, a delayed begin with that token is
rejected. A lost reservation reply can leave only an unused, bounded reservation.
Rolling back an unused reservation records a rollback outcome, so a delayed
begin cannot activate it.
The in-process RPC tests cover mismatched images and lost replies. A Unix socket
fixture also exercises the authenticated daemon transport and image binding.
Installed-daemon, Windows transport and engine integration tests remain required.

For a running scoped agent, an explicitly connected server follows the existing
`plugins.mcp.auto_grant_mcp_tools` setting. Session-added tools are batched,
remain bounded by run and plugin limits, and still pass the normal permission
hook. Disconnect and reload remove session-added grants while preserving
explicit agent declarations. If the grant owner is unavailable during cleanup,
reconnection stays blocked until the pending revocation can be reconciled.
The agent's MCP declaration and plugin-run limit are evaluated separately by
server-qualified identity; a generic MCP grant can therefore intersect a
specific server tool without granting unrelated built-in tools. Session grants
cannot enlarge the plugin-run limit.
OAuth completion uses the same grant path, and explicit disconnect and shutdown
invalidate successful sign-in status. Dynamic tool refresh retires the affected
server's session-added grants before publishing its updated definitions.

The stdio migration replaces tests that called the old private JSON-RPC reader
with SDK-backed peers and bounded transport tests. The replacement covers
fragmented UTF-8, multiple and invalid frames, limits, pagination, concurrent
and interrupted calls, no-replay behavior, reconnect, diagnostics, cancellation,
and process cleanup. Invalid UTF-8 is rejected instead of being replaced. The
Windows-specific launcher and cleanup paths still require Windows CI evidence.

A loopback TCP fixture runs the engine's MCP settings router and a separate
SDK server listener. It saves a remote server, loads it into an MCP integration,
discovers and invokes a registered tool, refuses configuration removal while
connected, and permits removal after disconnect. Both listeners run in the test
process. This does not exercise a full installed daemon, browser sign-in, or
an authenticated provider.

## Interactive server requests

The [current elicitation specification](https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation)
defines form and URL modes. The current protocol carries these inside
`input_required` results for tool calls, resource reads and prompt retrieval;
the client sends the approved answers and opaque request state when continuing
the original operation. Older negotiated revisions can send a server-initiated
elicitation request. The SDK must not advertise a mode until its entire user
interaction, validation and cancellation path is implemented.

The prompt identifies the requesting server and the owning chat. Form requests
support the specification's flat string, number, integer, boolean, single-select
and multi-select schemas, including titles, descriptions, defaults and declared
constraints. Display plain text, never execute or automatically link server
content, and let the person inspect and change answers before submitting. Explain
that passwords, API keys and payment credentials belong in an external URL flow,
not the form. Validate the submitted object against a bounded supported schema;
reject nested schemas, external references, oversized input and unsupported forms
without sending the server an invented answer.

For URL requests, show the full URL and its host before any navigation. Do not
prefetch it or open it until the person explicitly chooses to do so. Open it on
the person's device in a browser context the agent cannot inspect; warn about
ambiguous hosts and reject unsafe schemes or embedded credentials. Accept means
the person consented to the external interaction, not that it succeeded. Provide
separate Continue, Decline and Cancel actions, and permit retry when the server
still needs input.
The 2025-11-25 URL flow may signal completion with
`notifications/elicitation/complete` and its `elicitationId`. This client does
not use that optional notification to replay calls or assert completion; if a
future UI reacts to it, correlate it to the exact outstanding interaction.
The current multi-round-trip flow has no such completion notification and
resumes by sending the response and server-provided request state.

Pending requests and answers remain ephemeral, scoped to the exact session,
server connection and originating operation. Switching sessions hides the old
session's prompts without canceling an operation that may be visible on another
device; a late response cannot appear in the new session. Connection replacement,
turn cancellation, timeout or shutdown cancels its own pending requests; a stale
or duplicate response cannot satisfy another request. Bound
pending counts, form size and wait duration. The host must not persist answers or
copy them into logs, analytics, model context or unrelated sessions. Legacy requests whose
origin cannot be safely associated with an active operation must be declined
rather than assigned to an arbitrary concurrent call. Verify both modes over
current and older HTTP/stdio peers, including concurrent requests, stale replies,
denial, timeout, cancellation and device handoff.

The in-progress implementation caps each current-protocol input batch at 16
before the SDK dispatches callbacks, limits human input to a total additional
two minutes per operation, and preserves the normal network deadline outside
that interval. Legacy `-32042` URL requirements are shown for consent and do
not automatically replay the original call. The user must decide whether to
retry after finishing the external step. Legacy completion notifications,
session-switch isolation and installed-device browser handoff still need
end-to-end proof. Form `pattern` validation now uses the pinned
`corvus-regex-ecma262` engine with ECMAScript 2020 Unicode semantics and a
25 ms match limit. The JSON Schema meta-schema check excludes patterns already
validated by that engine, so Python's regex syntax cannot reject valid
ECMAScript groups. Matching preserves UTF-16 code units, including lone
surrogates in values; a literal lone surrogate in a pattern is rejected before
display because the engine otherwise replaces it. An escaped surrogate remains
supported. The engine is a beta native dependency; packaging on supported
platforms and broader conformance require CI and release validation. Offline
tests compare representative results to Node and exercise an HTTP MCP request;
they do not establish interoperability with every server or installed device.

### Typed tool results

MCP tool output can contain text, images, audio, resource links and embedded
resources. Keep their order and type; do not flatten binary payloads into
conversation text or logs. Preserve structured content alongside readable
text. Embedded text is untrusted tool output, and resource links are not
automatically fetched. Enforce per-item and per-session memory limits; invalid,
unsupported or expired content must produce an explicit, safe explanation.

Use the existing session-local media store for supported images and pass only
opaque references through conversation history. Resolve bytes only when a
compatible provider request is constructed. The
[Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)
and [Anthropic tool results](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls)
support image parts inside a tool result. OpenAI Chat Completions accepts only
text in a tool message; do not send an invalid image block or silently promote
untrusted tool content to a user instruction. Other providers and models need
their own verified capability handling. When a provider cannot consume a
media type, tell the model and the user rather than claiming it saw the data.
Non-image binary resources, persistence across restart, and every provider's
exact wire contract remain open until implemented and tested.
The draft now retains supported image blocks in bounded session memory for
native tool calls, passing opaque references through history. Known vision
models using Responses or Anthropic receive image parts; Chat Completions and
other paths receive an explicit unavailability notice. XML tool calls remain
text-only. The image store accepts at most 16 images per result and stops adding
MCP images when the session store has 64 entries. Byte limits still apply.
Images expire when the session store is cleared; the stored textual history
does not restore image bytes. The current proof uses offline provider fixtures;
an actual model and the installed runtime still need verification.

For audio, the [Responses API tool-output contract](https://developers.openai.com/api/reference/resources/responses/subresources/input_items/methods/list)
accepts an `input_audio` part with exactly one data URL or file ID, and supports
container audio as well as explicitly described raw PCM. The
[audio input contract](https://developers.openai.com/api/reference/resources/responses/methods/create?translationFallback=es-419)
limits a clip to 20 minutes and the data URL to 50 MiB; raw PCM also requires a
declared sample rate and format. Model support must be verified separately:
[GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
advertises audio input, but an image-capable model must not be assumed to accept
audio. The draft retains validated uncompressed WAV clips in a separate bounded
session store and forwards them to GPT-6.3 Astra on the Responses API outside
the Codex OAuth backend.
Other models, XML tool calls, other audio formats, malformed WAV, clips longer
than 20 minutes, and clips above the session limits receive a text notice. The
stored audio is ephemeral and is redacted from provider diagnostics. Support
for the remaining standard audio formats and real-provider interoperability
still needs implementation and verification.

Verify mixed text/image order, embedded text and binary resources, invalid
base64, resource limits, unsupported providers, model capability failures,
history reload, cancellation and the absence of raw bytes in logs. Use a
synthetic image and an offline provider fixture for end-to-end proof.

## Authentication and safety

Use the SDK's OAuth authorization-code flow with PKCE, protected-resource and
authorization-server discovery, current client registration/metadata rules,
issuer validation, audience binding and automatic refresh where supported.
Honor server scopes and show consent; do not grant write scope silently. Persist
credentials in an existing suitable protected store scoped to issuer, endpoint,
client and user. Handle refresh rotation and concurrent agents without losing a
valid token. The challenge and callback may carry the minimum OAuth values over
their intended, authenticated or state-bound path. Tokens, authorization codes,
secret headers and sensitive URLs must not enter logs, model context, unrelated
API responses, screenshots or exports.

The deployed DSK endpoint was probed anonymously on 2026-12-25. Its initialize
request returned a Bearer challenge referencing protected-resource metadata;
that metadata identifies an authorization server advertising PKCE S256 and
dynamic client registration. This establishes the discovery path only: an
authenticated registration, consent, tool call and refresh against DSK still
need verification using the user's own authorization.

An isolated loopback issuer fixture exercises protected-resource discovery,
client registration, a state-bound callback and PKCE exchange with the real
encrypted vault. It calls a registered MCP tool, disconnects, then reconnects
with an expired stored token and verifies refresh-token rotation and another
tool call. The callback is driven by a test HTTP client, the keyring is
disabled, and the issuer and MCP server are synthetic; this does not verify a
browser, operating-system keyring, installed daemon, or the deployed DSK flow.

### Remote-device authorization contract

The current implementation deliberately limits browser sign-in to the agent's
computer. A browser on a phone or another computer cannot use that computer's
loopback listener: its loopback address points to the browser's own device.
Complete the remote path before presenting it as supported.

1. Establish a trusted HTTPS callback origin that the user's browser can reach
   and that the authorization server accepts. Obtain it from trusted deployment
   configuration and the device-access policy, never from an arbitrary Host,
   forwarded header, URL parameter, or untrusted server response. Do not assume
   the existing PhoneLink relay or connection directory has the required privacy
   or callback behavior until those properties are verified. Hosting or changing
   a public callback service needs its own deployment authorization.
2. Bind each short-lived, single-use attempt to the selected agent, server,
   initiating authenticated device, callback URI, OAuth state, PKCE verifier,
   and expected issuer. The browser can deliver the callback only to the owning
   attempt over an authenticated, integrity-protected path. The daemon performs
   token exchange and protected storage; the model and other sessions receive no
   codes, tokens, or verifier. A callback for an expired, cancelled, replaced,
   completed, or different-device attempt fails without connecting a server.
3. Prevent code disclosure through request logs, analytics, referrers, browser
   history, screenshots, and error pages. Use a minimal callback response with
   no third-party content, no-store and no-referrer policy, and remove sensitive
   URL data promptly. Require actual deployment evidence for any intermediary
   that can observe the callback; browser-side redaction alone is insufficient.
4. Show pending, denied, expired, cancelled, disconnected, and retry states on
   the initiating device. Switching agents, closing the panel, device access
   revocation, or a dropped relay must not authorize a different session or
   silently complete a stale attempt. Retain a safe way to reopen an unexpired
   sign-in page when popup blocking occurs.
5. Verify with a disposable OAuth issuer, two independently authenticated
   devices, and the real PhoneLink route: successful consent, wrong device,
   wrong state or issuer, replay, cancellation, expired callback, stale session,
   unreachable relay, and device access revocation. Inspect callback and relay
   logs and network behavior for credential leakage. Separately rerun the
   same-device loopback flow and an authenticated DSK read on the final head.

The draft rejects a start or status response if its engine session was replaced.
It requests cancellation of a newly issued challenge from the old session and
keeps cleanup running if the HTTP caller cancels during startup or cleanup.
Cancellation failures are logged without callback details. Cleanup of an abandoned start uses an
internal attempt marker on its connection, including when it connects without a
challenge. The daemon verifies that marker under the server lock before closing
the connection, so it cannot close a replacement. It also prevents an older
authorization from granting tools belonging to a replacement connection.
Cleanup is best effort if the daemon cannot be reached; compatibility with an
older daemon lacking the cleanup method still needs installed-runtime testing.

The daemon callback path accepts the engine's selected public callback URI on
each attempt over the local operator-authenticated RPC channel. The engine picks
that URI from its trusted callback configuration, never from the phone request;
the daemon requires a clean HTTPS URI, normalizes it consistently with the SDK,
binds the challenge to that callback, and validates the original state and issuer
before accepting a single success or denial. The daemon RPC methods accept only
a locally verified operator; they do not establish a phone's identity. A local
operator is trusted to select a callback, so this is not isolation between
processes running as the same OS user. An experimental engine broker and HTTP routes
bind attempts to the server-owned PhoneLink context and live agent session;
they require both the configured callback URI and
`KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL=1`. Offline fixtures cover registration,
PKCE, token exchange, ownership, revocation, rejection and cleanup. There is no
deployed callback service or production-ready end-user browser handoff yet. The routes have not
been tested through a real relay or an installed device, and the existing phone
route must not be used as a public callback substitute. Off-computer agent RPC
also needs an authenticated caller model.

An isolated integration fixture now sends the experimental route over the
PhoneLink encrypted request path for two separately approved phone identities,
using an in-memory relay and in-process state RPC. It checks wrong state, a
different phone, replay, and revocation of a pending attempt, and checks that
the synthetic state and code do not appear in captured relay frames or logs.
Another fixture crosses that phone path and the state RPC to a disposable
in-process issuer and MCP server: the SDK registers a client, completes a
PKCE exchange, discovers a tool, and invokes it through the agent registry.
The issuer checks the verifier against the challenge. Captured relay frames and
logs do not contain the synthetic code, token, state, or verifier.
Neither fixture exercises a real relay, browser callback, separate daemon, installed
device, or external authorization server.

The deployed DSK authorization-server metadata observed on 2026-12-25
advertised only the `query` response mode and the authorization-code and refresh
grants. A fragment-only callback or a device-code flow therefore cannot be
assumed to work with DSK. The checked-in PhoneLink proxy template does not
explicitly suppress query-string access logging for its general phone route;
the relay process disabling its own access log does not establish the deployed
proxy's behavior. A callback that receives a code in its query needs a trusted,
audited HTTPS boundary and actual proxy-log verification before use. Do not
send that callback through the existing phone route merely because it is
reachable, or weaken PhoneLink's end-to-end privacy claim.

#### Proposed dedicated callback mailbox

One implementation path is a separate, explicitly trusted HTTPS callback
service. This is Kollab infrastructure, not an MCP or OAuth extension. The
service and every TLS-terminating intermediary can see an authorization code;
they must not be the PhoneLink relay, and the operator must approve and verify
their deployment and logging policy separately. The engine registers the
SDK-generated state with the callback service before returning the sign-in URL
to the phone. It authenticates with a configured service credential and creates
a separate random, per-attempt retrieval secret. The callback service accepts
one matching success or denial, keeps it in bounded short-lived memory, and
returns it once only to an authenticated engine presenting that retrieval
secret. The daemon still checks state and issuer and performs the token exchange;
the engine's broker retains the initiating phone and session binding. Revocation,
cancellation, expiry, lost service state, or ambiguous delivery fails closed and
requires another attempt. In this design, neither authorization codes nor
retrieval secrets pass through the PhoneLink relay. The existing experimental
manual-completion route can carry a code inside the encrypted PhoneLink path;
it is not the proposed browser handoff. A service restart may discard pending
attempts.

The browser callback response must be generic, non-cacheable, and contain no
third-party resources. It removes its query from browser history immediately.
Service endpoints reject ambiguous or oversized input, never reflect values,
bound both pending and consumed records, and do not log request targets or
bodies. The reverse proxy and any other intermediary must be independently
verified not to record callback queries, secret-bearing headers or bodies; this
includes tracing and request instrumentation. The prototype accepts one
high-entropy service credential and is single-operator, not a multi-tenant
service. Initial deployment is one process until shared storage has an explicit
atomic, isolated design; multiple workers would route callbacks to different
memories.

For cleanup after a retrieval secret has been erased, the single-operator
prototype exposes an authenticated, cleanup-only action keyed by the SHA-256
digest of the state. It never returns the callback response or authorization code.
It closes an existing entry or creates a bounded fence for an unknown
digest, so a delayed arm request cannot recreate it during that service
instance's lifetime. Each accepted arm also retains its digest, even after
the response expires. Its
success response does not reveal whether an entry existed; an unavailable or
full service is not a successful cleanup. At capacity, an authenticated caller
can distinguish an existing digest from an unknown one because only the latter
needs a new slot. The service credential and digest can be used to deny that
attempt, so the credential remains operator-scoped and this action must not be
treated as a multi-tenant authorization design.
The service assigns each instance a random generation. The engine client pins
the authenticated generation and requires it on every control request and
response; a restarted or different instance rejects requests bearing the old
generation. Fences are bounded and retained until the instance ends, so a busy
service can exhaust capacity and require operator intervention. An actionable
capacity message and a safe recovery procedure remain open. The journal binds
its cleanup record to this generation. Offline process tests cover recovery
around mailbox arming and reject a replacement service generation; they do not
establish deployed proxy behavior. The
polling API still requires the separate retrieval secret; the
service and its TLS intermediaries can see the callback data. A normal
cancellation 404 can mean a missing entry, a closed entry, or a secret
mismatch. The client requires a successful cleanup-only acknowledgement
before treating that response as cancelled.
The remaining recovery and ownership limitations are described below.
The wiring is experimental and disabled by default. Do not enable it for real
use until the service, authenticated engine polling, initiating-device status
and cancellation, deployment configuration, and actual proxy log behavior have
been tested together.

The draft contains a standalone single-process mailbox application, a bounded
engine HTTP client, a loopback-only POSIX service runner, and optional broker and
UI paths. The runner reads an owned private credential file and disables its own
access log; it does not configure TLS, proxies, or their logs. Engine startup
can create the client only with the experimental flag, an explicitly configured HTTPS
callback, and a scoped credential reference in protected storage. The protected
record binds its service credential to the exact normalized callback URI; a
different configured endpoint cannot use that credential. There is no
user-facing setup for that service credential, and the service is not deployed.
Passing the selected URI over authenticated local RPC lets an already-running
compatible daemon use the engine's current callback without inheriting a new
environment. A separate-process fixture exercises the real Unix socket peer
check and daemon RPC dispatch with a synthetic connection; it does not prove a
full installed agent, Windows IPC, or an off-computer daemon. Daemons without
this RPC contract must fail closed: even an immediate connected result must
confirm the selected callback, or the broker abandons the marked attempt.
The agent settings and session controls explain that the agent could not confirm
the sign-in address and suggest restarting it; the error does not disclose the
callback URI or an authorization code. The same guidance applies when the local
daemon explicitly reports that it does not have the remote-authorization RPC;
other RPC or provider failures are not assumed to mean an upgrade is needed.
Installed-runtime update and reconnect behavior still needs verification.
The engine's internal reference is `KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF` and
must use the `mcp-callback-service-` namespace followed by 32 lowercase hex
digits. The protected record holds only `callback_uri` and `secret`. The runner
reads its credential from the private file named by
`KOLLAB_MCP_CALLBACK_SERVICE_SECRET_FILE` and requires an explicit loopback
port in `KOLLAB_MCP_CALLBACK_PORT`; neither setting is an end-user setup flow.
An offline fixture carries the phone request
through the mailbox, SDK OAuth exchange, and agent tool registry without
sending the synthetic code or retrieval secret over the phone request path.
It runs against both an in-process mailbox and a loopback TLS mailbox using a
test-only certificate; DNS is restricted to that loopback listener. This does
not verify an installed device, public callback host, or reverse proxy.
Other offline tests cover authentication, one-time delivery, expiry,
cancellation, malformed input, response limits and redirects. Those tests do
not prove a deployed service, installed device, or real proxy privacy. Verified
mailbox cancellation or delivery clears the retrieval secret immediately. For
failed cleanup, a timer clears the broker's copy 100 seconds after the
authorization deadline, allowing one bounded cleanup pass; shutdown also
clears it. An in-flight operation can temporarily retain its own copy, and a
stopped event loop cannot run the timer. After erasure, the running broker can
retry the cleanup-only action using the state digest. It keeps the attempt
blocked until the service explicitly acknowledges the tombstone and daemon
cleanup also succeeds. If the original arm request never settles, cleanup
remains blocked because its eventual outcome is unknown. This path has offline
fixture coverage. The recovery path below persists cleanup obligations; its
full production behavior still needs the remaining crash and device checks.

The broker retains failed daemon cleanup without a mailbox, removes the state
from that pending record, and retries before allowing another start for the same
session and server. A simultaneous retry returns a temporary error rather than
waiting behind an in-flight cleanup. Offline fixtures cover cancellation,
concurrent starts, replacement sessions and shutdown. A rejected or cancelled
start with a known agent attempt marker uses the same pending-cleanup record;
that record holds neither the rejected URL nor callback state and does not arm
a mailbox. An in-flight cleanup can temporarily retain its original response.
Offline fixtures cover failed cleanup, revocation, concurrent retries
and unaffected servers. The engine now uses the durable record below when it
exposes this experimental path. The path is not production-ready.

#### Required restart recovery contract

The following is the required contract. A durable digest alone does not cover a
crash before the daemon returns an attempt ID, or a start request that reaches
the daemon after cleanup. Implement and validate the whole sequence before
enabling the mailbox for real use:

The draft engine claims one private POSIX journal before exposing remote
sign-in. The broker records an operation before the agent start and records the
state digest before arming the mailbox. An image-bound agent RPC supplies an
opaque identity for the effective endpoint, so aliases cannot bypass a pending
record without putting URL queries into the journal. Before an agent accepts a
start, it checks that the engine's claimed journal is the same private
directory used by that agent's configuration; the broker and agent recheck
that identity at dispatch. Startup retries agent and
mailbox cleanup independently and preserves records when either cannot be
confirmed. The journal is shared across engine ports in one config directory;
only its owner can use this path. Completion also requires the original agent
image, operation and endpoint and cannot run after cleanup begins. A PhoneLink
fixture exercises the journal, OAuth SDK exchange, callback and tool invocation
together. Separate-process fixtures cover an engine exit after the agent
receives a start but before it replies, exits before and after callback arming,
and a callback service restart. They do not cover every crash point or a
deployed service.

The journal currently refuses Windows; a tested Windows persistence and
ownership implementation is required before claiming cross-platform recovery.
Fixtures reject an engine using a different config directory through the state
RPC. A separate-process fixture accepts the matching directory and rejects a
different one. A Unix-socket fixture also executes a replacement agent image
in place, retains the PID, and checks that its new image cannot settle the old
record. The installed daemon's replacement path remains unverified. A fence
survives replacement of the MCP
integration in one process, but cleanup through a different integration fails
closed. Agent and mailbox fence stores remain bounded until their respective
processes exit; actionable capacity recovery remains open.

- The engine reserves an unguessable operation ID and durably records it
  before asking the daemon to start. The record identifies the engine owner,
  session, server, exact daemon generation and callback service identity. The
  daemon must confirm and use that operation ID; an older daemon that cannot
  do so cannot start this remote flow. Do not write callback responses, raw
  state, retrieval secrets, authorization codes, tokens or PKCE verifiers to
  the journal. Record the state digest before sending an arm request.
- Use a private, bounded, atomically updated journal with exclusive ownership
  across engine processes. Check file type, ownership and permissions and reject
  symlink substitution, malformed records and incomplete writes. A journal
  error or uncertain owner blocks affected starts rather than discarding the
  record or assuming cleanup. A callback service credential stays in protected
  storage and is bound to its exact service identity, not copied into a record.
- Cleanup is generation-bound and idempotent. The daemon must acknowledge that
  the reserved operation is stopped or fenced even if cleanup arrives before
  start, and must not touch a newer operation or another connection. The fence
  must remain effective against late requests for that daemon generation; if
  the daemon cannot establish this or its bounded fence storage is exhausted,
  return an actionable failure and keep the journal entry. A timeout, lost RPC
  response or absent session is not a cleanup acknowledgement.
- A daemon can execute a replacement image in place without changing its PID,
  process start time or socket path. Capture and revalidate the `agent_id` from
  the authenticated attach acknowledgement as the image identity as well as
  the process identity; a missing or changed image ID blocks the old operation.
  Carry the expected image ID on each start and cleanup RPC and have the daemon
  validate it before acting; checking it only in the engine leaves a race with
  an in-place replacement. Test a request delayed across that replacement.
- Recovery takes exclusive ownership before acting and independently confirms
  the exact daemon generation and callback service. Cancel the daemon operation
  and obtain a mailbox cleanup acknowledgement when an arm could have been
  sent; retain the record until both obligations are verified. A missing or
  changed daemon, inaccessible remote computer, changed service credential,
  capacity error, restart of the mailbox or uncertain in-flight arm must have
  a documented safe recovery path; none counts as success by itself. Keep new
  sign-ins for the affected server blocked while the outcome is uncertain,
  without blocking unrelated servers.
- Specify how old records and daemon fences are retired only after late starts
  and arms are impossible, including service restart, multiple engines, clock
  changes and the case where the previous engine died before receiving an RPC
  result. A fixed tombstone TTL alone is insufficient. Test each crash point
  with actual separate processes and controlled message ordering, including
  repeated recovery, a replacement daemon, a concurrent live engine, storage
  failure, service unavailability and capacity exhaustion. Inspect the journal,
  errors and logs for credentials and verify unaffected sessions keep working.

The installed Python SDK 2.3.0 loads a stored token and client record without
reconstructing `token_expiry_time` or discovered authorization-server metadata.
Its refresh request falls back to the resource origin's `/token` when metadata
is absent, which is not the token endpoint for every server. Persistence must
retain expiry and re-establish verified issuer metadata before refresh; test a
restart and a non-root issuer. Serialize refresh-token rotation across processes
that share a credential. A successful first sign-in alone is not evidence of
durable authorization.

Validate endpoint URLs, reject embedded userinfo and unsafe redirect/credential
forwarding, and keep TLS verification enabled. Support legitimate local
self-hosted HTTP endpoints without sending credentials over insecure networks;
state the exact restrictions in user-facing errors. Consider remote/phone trust
boundaries and SSRF: server connections run on a selected device with its
network access; creation and changes require that device's existing access
policy. Never auto-execute a mutating tool again after a transport failure where
its outcome is unknown. Apply existing permission gates to every tool and user
interaction, including dynamically discovered tools and resource content.

## Scenarios and failure modes

- Anonymous server: add, connect, list, call a read tool, disconnect and
  reconnect without presenting a login prompt.
- Protected server: discover the challenge, authorize in the user's browser,
  call a permitted tool, refresh, restart and reconnect using stored identity.
- Sign-in rejected, callback state mismatch, expired callback, unsupported
  registration or missing scopes: stop, explain and retry without exposing data.
- Bad URL, DNS/TLS error, remote offline, 401/403, 404/405, malformed or
  mismatched protocol response: retain the definition and report actual failure.
- Mid-call network loss or cancellation: cancel the waiting request, close owned
  streams, preserve sibling sessions and report an unknown outcome where needed.
- One server disconnects or changes its tools while another is active: update
  only the affected server's registry and permissions; names cannot collide.
- While Agent Settings → MCP Servers is open, refresh its session status and
  tool list; a late refresh must not overwrite a newer connection action.
- Immediately before tool dispatch, recheck the live permission scope, tool
  definition and connection after any awaited hooks or reconnects. A changed
  target or revoked grant must prevent the pending call.
- Pagination loops or very large payloads: stop with a bounded, explicit error.
- An agent is replaced, moved, or a UI tab changes while requests are pending:
  no stale result may authorize, mutate or present state for the new target.
- PhoneLink cannot reach a device or permission denies global edits: explain
  the blocker while preserving local state; never create a false success.
- Existing stdio config, disabled settings, reload, reconnect, cancellation,
  tool permissions and shutdown continue to function.

## Decisions and build plan

Marco requested both settings locations and standards coverage. This spec uses
SDK negotiation and a common configuration/runtime owner to avoid divergent
transports and duplicated UI truth. Implementation lanes, in dependency order:

1. Standards inventory and spec: enumerate the SDK's supported revisions and
   each host capability; document actual gaps rather than assuming conformance.
2. Transport, config and identity: connect stdio and HTTP through SDK-backed
   lifecycle, integrate discovery/dispatch and secure/redacted definitions.
3. OAuth and device handoff: establish same-device and remote/phone callbacks,
   durable secret storage, expiry, reauthorization and cancellation.
4. Server primitives and events: tools, resources, prompts, changes and
   interactions, permission identity and tested negotiated extensions.
5. UI: shared App Settings → MCP and Agent Settings → MCP Servers, plus existing
   sidebar and terminal consistency. Obtain required visual approval/review.
6. End-to-end, docs, change entry, independent exact-head review and CI; merge
   only when repository gates pass. Lanes may run in parallel only when their
   files and contracts do not overlap.

## Test plan

Use official SDK server fixtures for the current revision and separately pinned
2025-era fixtures. Test stdio and HTTP JSON/SSE, negotiated versions, sessions,
pagination, concurrent servers with duplicate tool names, errors, cancellation,
timeouts, notification refresh, scoped tool permissions, resources, prompts,
input-required and negotiated extensions. Use deterministic events and clocks;
unit tests never reach the internet. Exercise auth discovery, PKCE, client
registration, refresh rotation, denial, callback mismatch, redirect handling,
credential redaction and multi-agent isolation using a disposable local issuer.
Run every changed required-gate Python test file 20 times per repository policy.

Run an actual anonymous HTTP server and an OAuth-protected server end-to-end,
then verify the real DSK flow only with an appropriately scoped user login.
Separately verify app and agent settings in a running UI, desktop and phone
responsive states, and independent visual review. Record server revision,
selected session, scope, exact source head and outcomes. No test, screenshot or
health check alone proves merge, deployment or the other surfaces.

## Measuring success

For each tested revision, the acceptance run records successful connection,
capability list and a read operation; OAuth runs additionally survive a refresh
and reconnect. Track successful first connection and authorization failures only
through existing privacy-preserving telemetry if explicitly enabled; otherwise
use test evidence without introducing telemetry.

## Docs, site and changelog

Update `docs/features/mcp.md`, `docs/specs/mcp-server-management.md`, setup and
agent guidance, in-app Learn/help where applicable, and
`changes/3467.added.md`. Update public site and screenshots only if the approved
release workflow requires them; this issue does not authorize publication.

## Open questions

The draft can browse local and HTTP server resources, templates, and prompts on explicit
user request, displaying text and the full structured response. A person can add
the text to the matching open agent draft without sending it automatically.
The draft refreshes tool definitions after 2025 notifications and current
tool-change subscriptions. When a current subscription drops, it retires the
affected server's tools while retrying, then refetches after re-subscription;
exhausted retries disconnect the server. Resource and prompt list changes mark
open content views stale for both 2025 notifications and current subscriptions;
a content-only monitoring failure leaves tools connected and warns the user.
Explicit resource reads subscribe to updates where the server advertises that
capability: current servers use `subscriptions/listen`, while older servers use
`resources/subscribe`. Each connection retains at most 64 monitored URIs until
disconnect and warns when it cannot monitor another. Current subscriptions retry
after a lost stream and invalidate content across the gap. For older HTTP
servers the SDK does not expose notification-stream liveness, so the UI warns
that updates cannot be verified even after the subscription is accepted.
Automatic agent use of resources and prompts, and full binary handling, still
need implementation and end-to-end verification. Interactive input requests
are implemented and passed an isolated engine and browser fixture; installed
device behavior remains unverified.
HTTP non-SSE response bodies are limited while
streaming; SSE is limited per event by the SDK rather than by total stream
length. The client requests uncompressed responses and rejects unexpected
content encoding so decompression cannot bypass those limits. The state
boundary also applies its own response limit.
Structured tool results reach the agent as JSON text alongside any text content.
Supported images and WAV audio have a native tool-result path. Other audio and
binary content still need implementation and proof.

The current provider alias binds the server name, command or URL, and raw tool
name. Local environment changes do not rotate that alias; permission persistence
and revocation across such changes still need a safe identity policy. Registry
events carry canonical and raw names, but their propagation through every
history, reporting, and remote-client surface still needs end-to-end proof.

Which deprecated transports and protocol extensions the pinned SDK actually
supports must be established by executable interoperability tests. The OAuth
callback route for remote/phone devices and any existing device-access policy
must be verified before choosing its implementation. HTTP URLs can contain
query parameters. Client transport diagnostics are redacted while an MCP
request is running, and the configuration API masks saved query values. Queries
saved through Kollab's settings, Apps, bulk or setup writers use the existing
credential store and are restored when a server loads. Re-entering the same
query for the same endpoint reuses the stored reference when it can be read;
a changed or unavailable value requires a new reference. Existing query values
written directly into a settings file remain there until that entry is edited;
the store is device-local and a missing credential blocks connection. Replaced
query credentials are retained until a safe, reference-aware cleanup policy is
implemented. The draft settings-sync boundary substitutes a disabled placeholder
for a server with device-local credentials; the receiving device keeps any local
definition and prompts for setup or review. It rejects foreign credential
references and uses the shared MCP settings lock while applying changes. Offline
fixtures cover both devices and concurrent writers. Older sync peers that do not
understand this boundary still require an upgrade and have not been verified.
The web API, command writer and sync now refuse an endpoint change or removal
while a current-version session holds that identity's connection guard. The
draft also treats a prior OAuth lock or an incomplete credential marker as
owned credentials, and only marks the identity clean after checked removal and
settings persistence. New writes mark it dirty first. Tests cover disconnected
ownership and retries; older processes that do not update the marker remain an
open ownership gap.
Before a credential write, the dirty marker's file, identity directory and
OAuth directory are synced in that order where directory syncing is available.
A sync failure stops the secret write; the clean marker uses the same boundary.
Offline tests check ordering and injected failure. This does not establish
power-loss durability on filesystems or platforms without directory syncing.
The HTTP transport pins
resolved addresses for its lifetime. The explicitly selected server origin may
be private; other discovered origins are limited to public, non-reserved
addresses. TLS uses the original hostname, and configured proxies receive the
pinned destination. The engine must resolve destinations locally, so proxies
that require proxy-side DNS are not supported. This blocks a separate private
authorization server, and reserved translation ranges are not supported for
discovered origins. DNS is
resolved again when a connection is recreated; the device browser also resolves
authorization URLs independently. Establish and test the browser trust boundary,
private identity-provider opt-in and connection renewal policy before exposing
OAuth broadly. Apps registry entries with no custom
headers now use native Streamable HTTP; entries requiring headers and older SSE
still use the existing bridge. Implement secure native headers and decide the
deprecated transport policy before removing that dependency. Avoid guessing or
silently narrowing the requested capability set.

The pinned SDK parses authorization metadata issuer URLs into a normalized URL
object. The draft retains the original validated metadata issuer, checks it
against the selected advertised issuer, and compares callback `iss` without
case folding, default-port elision, trailing-slash changes, or percent-encoding
normalization. It adapts the already-validated value for the SDK afterward.
Offline fixtures cover initial authorization, scope step-up, refresh, exact
spelling variants, success and denial callbacks, and cached metadata across
reauthentication. A cached issuer missing its original spelling or disagreeing
with the current advertised issuer stops the sign-in attempt. Real-provider
behavior remains unverified.

The current authorization code uses dynamic client registration (DCR). The
[2026-07-28 registration requirements](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration)
prefer existing pre-registered client information, then Client ID Metadata
Documents (CIMD) when advertised by the authorization server, then DCR when
advertised, then a user prompt for client information. DCR is deprecated but
remains available for compatibility. Implement that selection order and test
each branch, including servers that advertise neither registration mechanism.

For CIMD, the HTTPS client ID must identify a published metadata document with
the exact same `client_id` and redirect URIs covering the actual callback. A
dynamic local loopback port and a remote HTTPS callback both need to be accepted
by the registered metadata and the issuer; do not assume that a document for
one callback makes the other valid. Configure only an operator-trusted metadata
URL, validate the document and callback contract, and test advertised support,
fallback, malformed metadata, and unavailable or mismatched redirects. A live
metadata document is a separate deployment step.

The internal authorization wrapper can accept a metadata URL and the SDK
fixture selects it when advertised, with dynamic registration as a fallback.
It fetches a bounded JSON document before the initial challenge and cached
scope step-up, verifies the exact client ID and actual callback, and stops on
bad content or an unsupported response. It currently rejects document HTTP
redirects and client authentication methods other than `none`. The exact
identifier is retained, dot path segments are rejected, and allowed query
strings are public client-identifier data: the UI must state that they are sent
to authorization servers and must never contain credentials. App Settings now
offers an optional public metadata URL for an HTTP server, and an offline
engine-to-agent fixture exercises it through a complete SDK connection. No
Kollab metadata document is published yet: a person using this option must
provide a document the authorization server can reach. Cross-origin private
metadata hosts remain restricted by the current network boundary. Where issuer
metadata advertises neither an available document nor a registration endpoint,
the draft stops instead of guessing a registration URL.

An internal authorization path now accepts explicitly supplied, issuer-bound
client information and prefers it over metadata documents and dynamic
registration. It rejects a changed issuer, callback mismatch, expired client
secret and a cached client that differs from the supplied registration; it also
sanitizes token-response errors. Offline fixtures exercise public clients and
the client-secret basic and post methods. Protected configuration and agent
wiring are in the draft; safe removal, real issuers and the
remaining client authentication methods still need implementation or proof.

Stored credentials are associated with the configured client metadata URL as
well as server and issuer. Changing the URL withholds the old client's token
without deleting it; it remains in the server's protected inventory for the
future forget action. A non-interactive reconnect stops at an authorization
challenge instead of registering a new client or opening a sign-in flow.

For pre-registration, provide a user-facing way to configure the client ID and
any issuer-required credentials, keep secrets in protected storage, and bind
stored credentials to the exact validated issuer and configured server. Test
changes to the issuer, client, server URL, callback and account; do not reuse
credentials across issuers or expose them in settings responses, logs, history,
or errors. Support public clients without a secret. Dynamic registration must
send the appropriate OIDC `application_type`; the pinned SDK defaults to
`native`, so verify the remote browser deployment's classification instead of
assuming the default applies to every callback. Publishing a callback service is
also a separate deployment step and is not implied by this draft PR.

Use a dedicated, bounded registration input that never returns submitted
values in validation errors. Store the registration under the exact server
identity in the protected credential inventory and save only an opaque reference
in configuration. Each replacement must use a new reference so a changed client
or secret cannot select an old token. Loading must verify the server identity,
issuer and registration record before a token or client secret can leave the
computer. A definition change must not attach the old registration to a new
server URL. Save and replacement must be serialized with configuration changes,
hold the credential lease while writing, and remain recoverable if a write or
request is interrupted. Settings may report that a registration exists but must
not return its secret. Keep retired records discoverable for explicit removal;
do not present disconnect or configuration removal as provider-side revocation.
The internal store can now reserve an issuer-scoped registration record before
writing it, validate that a reference belongs to the server's inventory, and
include it in the existing checked-deletion routine. An isolated encrypted-vault
fixture covers storage and removal with a simulated keyring. App Settings can
save or replace the registration and an offline engine-to-agent fixture covers
authorization and reconnect. Registration input is accepted only from the
computer running Kollab, with guards in both the web proxy and engine. Removal
in the UI is not implemented, so deleting the server or changing its URL or
transport while a registration is saved is blocked. The
user-facing forget action and cross-process session coordination remain open;
do not ship this lifecycle until removal and recovery are complete.

The draft now reserves a connection slot before an agent reads saved OAuth
credentials and holds it until that connection closes. Pending sign-in and
registration writes also take slots. An experimental local-only removal route
holds the per-identity guard through credential deletion and config persistence;
it is disabled unless `KOLLAB_MCP_FORGET_EXPERIMENTAL=1` and is not exposed in
the UI. Offline tests cover multiple live fixture connections, an agent integration
running in a separate process, failed close, concurrent registration, partial
deletion, and retry. An engine route fixture also refuses deletion while a
separate agent integration is connected, then succeeds after it disconnects.
Those tests
do not prove coordination with actual daemons, older processes that do not use
the guard, remote devices, or the OS keyring. Lock files remain in the private
OAuth directory so an active lock is never invalidated by automatic cleanup;
they may be removed only after all Kollab processes using that identity have
stopped and its credentials have been removed. Do not enable or ship this route
until those ownership and recovery gaps are resolved.

The draft now keeps issuer-specific credential records beneath the server
identity, with an active record selected only after the new client record is
written. It copies older issuer-bound records without deleting them; records
without an issuer are withheld for a new sign-in. Offline tests cover issuer
switches and interrupted copies. The SDK normalizes the issuer before assigning
it to client information; the draft retains its separately validated original
metadata spelling when writing a new record. Offline checks reject a changed
original issuer before refresh or reuse on a new challenge. Older stored records
do not necessarily preserve that spelling and may require a new sign-in. Verify
their migration and recovery, account changes, and concurrent refresh before
calling the OAuth implementation complete.

Credential generations are reserved in a protected inventory before any new
secret is written, including interrupted attempts. The inventory is bounded to
256 entries. An internal removal routine takes a verified store-deletion
callback, holds the credential lease, and keeps the inventory until secret
deletions finish. A checked adapter verifies both keyring and vault and returns
failure when either cannot be checked; offline tests include an isolated real
vault and simulated keyring. Inventory reads combine verified copies from both
stores, and writes retain a vault copy before updating an inspected keyring.
MCP vault writes load an existing encrypted vault under its lock without using
a permissive existence check, preserving unrelated entries on a stat error.
If the keyring is inaccessible, normal use can fall back to the vault without
overwriting an unseen keyring inventory; removal instead refuses to proceed.
Conflicting active credential records cause an error. Cancelled writes retain
their lease until the storage worker finishes. Offline fixtures cover these
cases, not a real OS keyring.

The experimental removal route uses session coordination, but there is no
user-facing action or confirmation. The draft scopes keyring service names to a
private random marker and the filesystem identity of the OAuth lock directory;
the marker and its directory entry are synced before the scoped service is used.
Platforms without a supported directory sync fall back to the vault and cannot
yet complete checked keyring removal. Offline fixtures cover separate roots,
aliases, concurrent scope creation, and
recreated directories. Older unscoped keyring entries have ambiguous ownership:
they are not silently adopted or deleted, and can block sign-in or removal. An
actionable recovery flow and testing against real keyrings remain necessary.

The draft also records the OAuth directory identity in its parent and checks it
before connection and credential operations. If the directory is replaced,
new operations stop, including operations for another server. Offline tests
cover an active connection in a separate process, existing credential reads and
writes, a damaged record, concurrent initialization, interrupted sync, and
restoring the original directory after the connection stops. These checks do
not establish safety against older processes that do not use the record, a
configuration root replaced while an operation is in flight, or a filesystem
change between an individual check and its storage operation. Directory-sync
durability on Windows and a user-facing recovery flow also remain unverified.
The ownership record is persistent: do not remove or replace it automatically.
Recovery must first establish that all processes using the old directory have
stopped and preserve the original credentials and record.
When the guard detects a mismatch before connection or local sign-in starts,
Agent Settings and App Settings explain that sign-in storage changed and tell
the user to stop all Kollab processes on the relevant computer and keep the
current files. Agent Settings names the agent computer; App Settings names the
computer running Kollab. Local sign-in carries a fixed error code across the agent RPC;
unrelated errors remain generic. When the HTTP connection reports this
ownership mismatch while an interactive local sign-in is still starting, the
attempt status also carries a fixed code to the shared sign-in UI and shows the
same recovery guidance. An offline SDK transport fixture replaces the directory
after the challenge starts and checks this status; unrelated authentication
failures remain generic. This does not establish detection or user guidance for
a mismatch during operations on an already established connection, or for the
experimental remote-device callback. The message does not authorize automatic
restoration or removal of either copy.
Do not ship the new storage lifecycle until those boundaries, interrupted
removal, vault-lock handling, and the capacity error have usable recovery and
test coverage.

An offline HTTP fixture with two SDK client instances verifies that removal
waits for an in-flight request holding the shared lease and that the other
client's next request no longer contains its stored token. A separate-process
fixture also exercises the shared file lease and an isolated encrypted vault:
removal waits for the other process and its subsequent credential read is
empty. These fixtures do not prove coordination with actual daemons, long-lived
streams, or a real provider; the keyring in the process fixture is simulated.

#### Forgetting authorization

- Present **Forget Sign-In** separately from disconnect and server removal.
  Before acting, explain that the saved sign-in is shared by sessions using the
  same server identity, and ask for confirmation. Say that deleting local
  credentials does not itself revoke access at the provider. If provider-side
  revocation is offered, it is a distinct, explicitly confirmed action and its
  result must not be inferred from local deletion.
- Resolve the exact server name, full effective URL and owning computer from
  trusted state; do not accept vault keys, issuer identities or deletion paths
  from a client. Recheck the definition and the user's device permissions when
  performing the action. A changed definition or inaccessible owner stops the
  operation without touching another identity's records.
- Coordinate all affected local sessions and processes: prevent new sign-ins
  and refreshes for that identity, cancel pending authorization, disconnect
  existing connections, and take the same cross-process credential lease used
  for token rotation before deleting. If a tool call may already have executed,
  report its outcome as unknown rather than retrying. A failed disconnect or
  uncertain ownership must not be presented as a successful forget.
  The identity gate must remain held while the coordinator asks existing
  sessions to stop, then checks every connection slot. It must reject new
  connections throughout that interval. A cancelled caller retains the gate
  until its stop operation actually finishes, then exits without deletion; a
  failed stop or still-held slot also prevents deletion.
  Other server identities must remain available. The stop operation must check
  the effective server identity and owner before disconnecting, because a
  project can shadow a global server name.
  The internal guard now accepts a stop callback under the identity gate and
  waits for it even when the caller is cancelled. Offline fixtures exercise
  cancellation, failed stops, remaining connections and unrelated identities.
  The agent can now compare a live connection's existing credential identity
  and OAuth-directory device/inode against a requested owner before stopping it;
  it refuses mixed or unidentifiable work. Offline fixtures cover same-name
  endpoint shadows, separate storage roots and failed stops. A local-operator
  RPC binds the stop to the daemon image and rejects mismatched replies. RPC
  timeouts can leave a stop request in flight.
  Fence each drain with a fresh operation nonce and an owner-held lock. A stop
  must hold an identity-specific stop lock while checking that the owner lock
  and nonce still match, and while stopping the connection. New connections,
  definition changes and credential removal must refuse while that stop lock is
  held. Issuing a new nonce also takes the stop lock, preventing an old request
  from observing a new owner with the previous nonce. If the owner exits before
  a delayed request starts, the request must stop without touching a connection;
  if it exits while a stop is running, new connections remain blocked until the
  stop ends. Never delete or recreate these coordination files while in use.
  Verify separate-process exit, late delivery, replacement, cancellation and
  owner changes before enabling this mechanism. The experimental
  removal route remains disabled.
  The local guard now issues a fresh nonce under an owner lock and holds a
  separate stop lock during identity-checked shutdown. New connections,
  definition changes and removal refuse while that stop is in progress. Offline
  fixtures cover an expired request, a replacement owner and a stop held in a
  separate process after the initiating operation exits. Abrupt process loss,
  installed daemons, Windows lock behavior and the real daemon RPC handoff
  still need independent verification; this is not an enabled removal flow.
  The engine coordinator must hold the identity gate before visiting local
  sessions, bind each request to the same daemon image, and recheck session
  identity after the reply. Remote-device sessions are not local owners. It
  must re-read the saved server revision and effective URL under the settings
  lock immediately before deletion. An unavailable or replaced local session,
  failed stop, changed settings, or any remaining slot prevents deletion.
  The experimental route now uses that coordinator. Fixtures exercise matching
  and same-name unrelated sessions, changed settings or daemon image,
  cancellation, remote-device exclusion, and a timed-out RPC delivered later.
  An in-process fixture also exercises the engine's attach client and agent
  socket server over a Unix socket, through the removal route and RPC handler.
  These fixtures do not establish installed-daemon, abrupt-crash, Windows or
  real-keyring behavior.
- Delete only the inventoried generations and their legacy records. Keep the
  inventory and active pointer until all corresponding secret removals have been
  confirmed in every applicable store; an unavailable keyring, locked vault,
  partial deletion, or cancellation must leave a retryable record and a clear
  failure status. Do not report success based on a helper that swallows deletion
  failures or only checks one store. Erase inventory metadata last and make a
  retry idempotent. The capacity error must direct the user to this recovery.
- Verify multiple sessions, repeated issuer and account changes, pending OAuth,
  concurrent refresh, interrupted deletion, keyring and encrypted-vault
  failures, retry, unrelated server preservation, and a restarted process. Run
  the real vault and UI paths as well as controlled failure fixtures; inspect
  responses and logs for credentials. Provider revocation needs its own
  disposable issuer test and a distinct user-visible outcome.
