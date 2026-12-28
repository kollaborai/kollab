# ACP protocol migration

Issue: #1649

Status: Draft

Owner: Kollab maintainers

## Problem

Kollab pins `agent-client-protocol==0.12.1` (`pyproject.toml:89`), requests protocol 1 and rejects other answers (`kollabor/llm/acp_bridge.py:981`), while its editor-facing agent returns 1 (`kollabor/acp_server.py:107`). The issue calls for v2 in both directions and accepts upstream experimental churn. The pinned adapters having SDK schemas is not proof that either adapter implements v2.

## Goal and non-goals

Move both ACP endpoints to v2; preserve existing session, permission, cancellation, streaming and saved-state behavior. Temporarily accept v1 on the client until both named adapters pass live v2 proof; then remove v1 paths. Step 3 waits for #1648. No new compatibility commitment, adapter upgrade, release, or unrelated feature is implied.

## What people see

For each active ACP session expose `ACP protocol: v2` or `ACP protocol: v1 (transition)` in its existing session details/status, using the actual initialize response for that connection. Before initialization or after a failed handshake show `ACP protocol: unknown`, never a guessed version. Discovery probes have their own version and must not overwrite the active session. On an unsupported or malformed peer show `ACP protocol negotiation failed`; on a v2 contract violation show `ACP adapter protocol error` and stop that session. Exact placement must use the existing TUI and web session surfaces and their shared engine state; no new settings or false ready indicator.

Step 3 places that status in the terminal session-ready message and the web Session Panel, backed by the engine's live session status. A session without a known handshake displays `ACP protocol: unknown`. The steering extension is Kollab's own and predates v2: it is available only when the active connection's own initialize response advertises it, on v1 as on v2. An advertisement from another handshake (the refused v2 offer, an earlier process, a discovery probe) never enables it; each start clears it before negotiating.

## Contract

Evidence key: `B` = `kollabor/llm/acp_bridge.py`; `S` = `kollabor/acp_server.py`; `V2` = unpacked Python SDK 1.1.0 `acp/experimental/v2`; `N` = `acp/experimental/negotiation.py`. SDK references below are to the unpacked `agent-client-protocol==1.1.0` wheel. Wire comparisons also checked against the installed Codex SDK `schema/v1/schema.json` and `schema/v2/schema.json`; Python SDK v2 identifies schema `schema-v2.0.0-alpha.7` (`V2/meta.py:1`). References describe the checked base, not future line numbers.

### Methods and notifications

`C→A` means Kollab client to adapter; `A→C` means adapter to Kollab client; `E→K` means editor to Kollab agent; `K→E` is the reverse. Requests unless marked notification. The v2 SDK method inventory is `V2/meta.py:3` and `V2/interfaces.py:35`.

| Today and call site | v2 equivalent and classification | Required behavior |
|---|---|---|
| `initialize` C→A `B:983`, E→K `S:107` | same wire name; changed fields and strict version (`V2/schema.py:5511`, `:6087`) | Use `info`/`capabilities`, not v1 `clientInfo`/`clientCapabilities` or `agentInfo`/`agentCapabilities`; validate selected version. |
| `session/new` C→A `B:1048`, E→K `S:135` | same; changed response (`V2/schema.py:4980`, `:5806`) | Preserve cwd/MCP; receive config and initial commands, not `modes`. |
| `session/load` C→A `B:1017`, E→K `S:197` | removed; `session/resume` with `replayFrom: {type: start}` (`V2/schema.py:5014`) | Replay history only for load-equivalent; no replay for ordinary resume. |
| `session/resume` C→A `B:1006`, E→K `S:335` | same; changed replay and capability semantics (`V2/client.py:179`, `V2/schema.py:5014`) | Preserve opaque binding, workspace checks, no duplicate replay, attached ownership and failure handling. |
| `session/set_mode` E→K `S:348`; #1648 will add client usage | removed; use advertised mode-category `session/set_config_option` (`V2/client.py:212`, `V2/schema.py:5294`) | Map approval mode to advertised option ID/value; never assume adapter IDs or offer attached-daemon mutation. Update #1648 after merge. |
| `session/set_config_option` C→A `B:861` | same; changed typed select/boolean request (`V2/client.py:211`, `V2/_params.py`) | Validate advertised values, send `id` for select or `boolean` for boolean (`V2/_params.py:25`); use returned complete option set. Server must implement mode config. |
| `session/prompt` C→A `B:1815`, E→K `S:358` | same; changed completion (`V2/schema.py:3644`, `:1395`) | Response is message ID, not turn completion; wait for correlated foreground `state_update` idle and stop reason. Buffer updates arriving before response; never prematurely drain queue. |
| `session/cancel` notification C→A `B:2308`, E→K `S:576` | same wire name; SDK method renamed `cancel_session` (`V2/client.py:243`) | Wait for observed idle/cancel outcome; preserve bounded cleanup and ownership. |
| `session/close` E→K `S:581` | same (`V2/client.py:204`) | Save and clean up owned session; attached session detaches. |
| `session/update` notification A→C `B:641`, K→E `S:286`, `:333`, `:461` | same; changed variants (`V2/interfaces.py:245`) | Translate message, tool, plan, config, usage and state updates in both directions; preserve IDs, order, patch semantics and ownership. |
| `session/request_permission` A→C `B:644`, K→E `S:557` | same; changed request (`V2/schema.py:6039`) | Use title, optional description and structured subject instead of bare `toolCall`; bind choice to advertised opaque option and originating generation. |
| `session/steering` extension C→A `B:1939` | no standard equivalent identified; extension, not a v2 core method (`V2/client.py:416`) | Retain only if adapter explicitly advertises and v2 extension transport accepts it; on unsupported disable steering, on uncertain receipt never retry/queue automatically. |
| unknown extension request/notification E→K `S:629` | extension dispatch (`V2/client.py:416`, `V2/agent.py:207`) | Unknown requests return method-not-found; unknown notifications are ignored. Do not claim generic extension support. |
| none today | `elicitation/create`, `elicitation/complete` new (`V2/meta.py:35`) | Step 7; advertise only once shipped. |

The SDK also exposes other methods, including providers, auth, MCP messages, documents and NES (`V2/meta.py:5`). Kollab doesn't call them today. Steps 6-13 (Full v2 feature scope) implement them, and each one is advertised only once it ships. `acp_discovery.py:187` starts the same runner, `panels/model.py:165` consumes its options, `routes/profiles.py:451` warms discovery, and `server.py:235` stops it; none adds another wire method.

### Types and update mapping

| v1 use | v2 mapping and classification | Implementation rule |
|---|---|---|
| initialize `protocolVersion`, `agentCapabilities`, `_meta` (`B:991`, `S:109`) | `protocolVersion`, `capabilities`, `info`, `_meta`: changed (`V2/schema.py:5511`, `:6087`) | Read version explicitly; translate capabilities per version, do not default missing version to 1. |
| `modes.currentModeId`, `availableModes` (`S:126`, `:139`, `:205`) | removed in favor of `configOptions` select with mode category (`V2/schema.py:5294`, `:5806`) | Preserve labels and mode restrictions; return authoritative current value after change. |
| `configOptions` select/group/value/currentValue, boolean (`B:819`, `:841`; `acp_orchestrator.py:282`; `panels/model.py:165`) | same concept; changed typed variants (`V2/schema.py:1051`, `:1079`, `:3512`, `:4509`, `:5294`, `:5390`) | Map v1 `id` to v2 `configId`; replace the full set on update. Preserve grouped options, exact bool/string type, model/effort persistence, discovery isolation and unknown variants safely. |
| permission `toolCall`, `options[].optionId/name/kind`, selected/cancelled (`B:2150`, `:2228`; `S:540`) | changed subject/title; option ID and outcomes retained (`V2/schema.py:3059`, `:5143`, `:5725`, `:6039`) | Unknown subject/kind must not grant; select only offered ID; reject/cancel/timeouts fail closed and preserve attached restrictions. |
| text/image content, agent/user/thought chunks (`B:1815`, `:2026`; `S:286`, `:320`, `:461`) | changed: v2 message updates and chunks carry message identity, full updates differ from append (`V2/schema.py:4837`, `:4884`, `:5417`) | Apply full replacement versus chunk append; deduplicate user echo and preserve order; reject unsupported content rather than invent text. |
| `tool_call` start and `tool_call_update` (`S:300`, `:325`, `:472`) | changed to `tool_call_update` and `tool_call_content_chunk` (`V2/schema.py:5636`, `:5866`) | Treat first update for an ID as start; merge later patches distinguishing absent from null; retain unique IDs and permission ownership. |
| `available_commands_update`, `config_option_update`, plan and usage (`B:2029`, `:2043`; `S:325`) | retained/changed variants (`V2/interfaces.py:245`, `V2/schema.py:5493`) | Handle initial commands as well as replacement updates, replay filtering and usage without leaking between turns. |
| prompt `stopReason` (`B:1824`, `S:428`) | removed from response; idle state `stopReason`/optional usage (`V2/schema.py:1395`, `:3644`) | Associate state with active session/generation; no success until idle is observed; unknown/missing reason remains unknown. |
| session binding and load replay (`B:1000`, `S:197`, `:335`) | `sessionId`, resume `replayFrom` (`V2/schema.py:5014`) | Keep stored opaque IDs and workspace ownership; never overwrite a binding after uncertain upgrade failure. |

### v2 features

| Feature | When | Reason and boundary |
|---|---|---|
| Session states | now | Required to establish foreground completion after prompt acknowledgement; represent running, requires-action, idle and unknown honestly (`V2/schema.py:1322`, `:1395`). |
| Resumability | now | Preserve existing resume and replay behavior with one method and explicit replay cursor (`V2/schema.py:5014`; `S:197`, `:335`). |
| Elicitation | step 7 | Structured form/URL input covers agent requests beyond permissions. Advertise only once its UI, security, cancellation and tests ship in that step (`V2/interfaces.py:288`). |
| Subagent sessions | step 8 | Parent/child identity and state give attribution. Keep them distinct from Kollab's own hub agents (`V2/schema.py:3890`). |

### Full v2 feature scope

Every v2 method is in scope; none is deferred. Each one ships in its own step after step 5, in both directions where the role applies (client: Kollab driving adapters; server: `kollab acp` serving editors). A capability is advertised only in the PR that implements and tests it.

| Step | v2 methods | Client side (Kollab → adapter) | Server side (editor → Kollab) |
|---|---|---|---|
| 6 Session management | `session/list`, `session/delete`, `session/fork` | List and delete adapter sessions from the existing session views; fork a chat into a new session | Serve Kollab conversations as listable, deletable and forkable sessions |
| 7 Elicitation | `elicitation/create`, `elicitation/complete` | Render adapter form/URL requests in TUI and web UI; fail closed on cancel or timeout | Ask the editor for structured input instead of free-text prompts |
| 8 Subagent sessions | subagent session updates and state (`V2/schema.py:3890`) | Show adapter subagents nested under their parent session | Expose Kollab sub-agents to editors as child sessions |
| 9 Auth and providers | `auth/login`, `auth/logout`, `providers/list`, `providers/set`, `providers/disable` | Drive adapter login/logout and provider choice from `/llm` and the web UI | Let editors log in and pick Kollab's provider |
| 10 MCP over ACP | `mcp/message` (both directions) | Route Kollab's MCP servers to adapters over the ACP channel | Accept editor MCP servers over ACP |
| 11 Editor documents | `document/didOpen`, `didChange`, `didClose`, `didSave`, `didFocus` | n/a (adapters do not consume these from Kollab) | Track the editor's open buffers as context for the turn |
| 12 Next edit suggestions | `nes/start`, `nes/suggest`, `nes/accept`, `nes/reject`, `nes/close` | n/a | Serve next-edit suggestions to editors from the active Kollab model |
| 13 Request cancellation | `$/cancel_request` | Cancel in-flight requests (discovery, config, auth) | Honor editor cancellation of any pending request |

Every step uses the same rules as steps 3 and 4: red-first fake-connection tests, a live run against the real CLIs (server-side steps also need a real v2 editor client), and rollback to the previous step.

### Negotiation and lifecycle

The SDK's `AgentProtocolRouter` selects an agent implementation from the first `initialize` request, validates version, and rejects reinitialization (`N:86`, `:95`, `:152`); it is agent-side, not an automatic client negotiation API. In step 4 configure the v2 factory and preserve stdio isolation and shutdown (`S:650`); the router rejects v1 when no v1 factory is configured. A future-numbered request can be normalized to 2 by the router (`N:103`); test that selection explicitly. Editor compatibility is a real peer contract: test it, report unsupported versions clearly, and do not silently claim an editor works.

For client transition, start a fresh adapter process and try strict v2 (`V2/client.py:50`; `V2/_initialization.py:24`). A v1 response is not accepted by that connection: on a positively identified version incompatibility before any session or prompt, close/reap it and start a fresh process using the v1 SDK. Do not downgrade on timeout, auth failure, malformed v2 frames, or failure after work begins. A peer that returns 2 but fails v2 behavior is an error, not evidence of support or a reason to replay work. Record the selected version on the runner/session generation; propagate it to the existing engine session readout. Do not persist it as a property of a profile or infer it from installed schema files. Step 5 removes fallback after the live gate.

## Scenarios

- If a v2 adapter acknowledges a prompt before or after updates, then correlate its message ID and finish only on the matching foreground idle state; replay and stale-generation updates cannot finish a new turn.
- If a peer explicitly supports only v1 during step 3, then restart cleanly on v1 and display the actual version; after step 5, fail clearly.
- If a saved session resumes with no replay cursor, then do not replay; if an editor requests load-equivalent replay, send from start exactly once.
- If a permission subject is absent, unknown, stale, or its option is not offered, then do not grant it. If explicitly selected, return the exact advertised ID.
- If #1648 has merged, then changing Approval Mode uses the actual v2 advertised mode option; an attached editor cannot change the daemon's mode.
- If either adapter claims v2 but omits mandatory state or emits invalid frames, then fail boundedly, preserve the binding and do not resend a possibly executed prompt.

## Failure modes

| Failure | Response |
|---|---|
| Experimental SDK changes schema | Pin 1.1.0, validate against its exact v2 models and version; stop on incompatibility. |
| False v2 claim or missing idle | Bounded protocol error; no silent downgrade, duplicate prompt or decorative success. |
| Incompatible version | Transition-only fresh-process v1 retry on explicit incompatibility; otherwise stop. |
| Process exits, times out, or auth fails | Clean owned process, report actual error, preserve saved binding; no protocol fallback. |
| Permission reply late, invalid or cancelled | Fail closed and fence by session, owner and generation. |
| Resume workspace mismatch or lost session | Refuse mismatch; follow existing fresh-session policy only when safe; preserve managed-upgrade binding. |
| State/update ordering or missing stop reason | Buffer and correlate; unknown is not success; bound waiting and preserve queue ownership. |
| Unsupported mode/config type or extension | Do not send invented IDs or claim steering succeeded; surface unavailability. |

## Decisions

| Decision | Owner and reason |
|---|---|
| Five separate steps; client v1 only temporarily; #1648 precedes step 3 | Issue #1649 maintainer: avoid overlap and remove transition code after actual adapter proof. |
| Accept experimental SDK risk | Issue #1649 maintainer; pin and verify the specific schema. |
| Use state-based completion and fresh-process version fallback | Spec author recommendation from strict SDK initialization and v2 response shapes (`V2/client.py:50`, `V2/schema.py:3644`); no replay of uncertain work. |
| Implement every v2 feature (steps 6-13) | Issue #1649 maintainer. Each capability is advertised only in the PR that ships it. |

## Test plan

Each step is a separate PR. Existing ACP fake-connection tests stay green; add issue-specific tests beside the relevant suite and run each new or changed Python test file 20 times per `AGENTS.md`. For each live run record commit, SDK and adapter versions, CLI, selected wire version, session ID (redacted where needed), prompt result, observed state and errors. Use a throwaway workspace and account-safe prompt; never log credentials. A schema present on disk is not a live run.

| Step | Files and red-first tests | Live proof and rollback |
|---|---|---|
| 1 Spec | This spec and `changes/1649.added.md`; validate template, references and schema map. | Run Codex and Claude real CLIs against current client; record actual v1 response and basic prompt. Roll back the spec PR only. |
| 2 SDK 1.1.0, still v1 | `pyproject.toml`, lockfile, ACP imports and existing `tests/unit/test_acp_bridge.py`, `test_acp_server.py`, `test_acp_orchestrator.py`, engine discovery tests. Red-first: v1 init, prompt, permission, resume, cancellation and cleanup with fakes. | Run both real CLIs and record v1 handshake, prompt and permission/cleanup. Roll back dependency PR as a unit. |
| 3 Client v2 negotiation | After #1648: `B`, `acp_orchestrator.py`, `acp_discovery.py`, `panels/model.py`, engine session/status and `routes/profiles.py` as needed; fake adapter tests for v2/v1, no unsafe downgrade, update/idle ordering, mode/config, permissions, resume, queue and discovery. | Each CLI: capture v2 handshake, prompt/stream/idle, mode and permission where supported, cancellation and resume; explicitly record v1 if fallback occurred. Roll back client PR to step 2; keep saved state and do not replay work. |
| 4 Server v2 | `S`, `acp_stdio.py` if needed, inbound session store and `tests/unit/test_acp_server.py`, `tests/integration/test_acp_inbound_stdio.py`. Fake editor tests cover router, v1 refusal, v2 new/prompt/state, replay, config mode, permission, attach and close. | Run the inbound stdio suite in CI on every change. Keep a real v2 editor/client run against `kollab acp` as a separate gate tracked by #3432; record handshake, prompt, state, permission, resume/replay and close before claiming editor-app validation. Roll back server PR to prior server; preserve session store. |
| 5 Remove v1 | `B`, `S`, dependency callers and transition tests/docs; tests reject v1 cleanly and prove no fallback while preserving v2 behavior. | Gate removal on separate successful v2 live runs for both named adapters, then rerun both on the resulting head and the editor flow. Roll back removal PR to restore transition client only; preserve stored sessions. |

Use a tmux session with isolated HOME/workspace for the real CLI probes, capture commands and redacted transcript per adapter, and verify process cleanup. Do not claim step 1's requested live proof from source inspection. Sweep sibling TUI/web session surfaces, discovery, profile options, attached and owned agent sessions, replay, permission, queue, process cleanup and existing #1648 mode behavior. No live run is authorized or performed by this documentation-only brief.

## Docs and changelog fragment

Update canonical ACP user/developer docs and session status descriptions alongside implementation, including transition and final supported version. This spec PR adds `changes/1649.added.md`; later implementation PRs need their own issue-scoped fragments under `changes/README.md`.

## Open questions

1. Do the exact pinned Codex and Claude adapters actually implement the v2 handshake, state updates, permission, mode and resume contracts? Recommended answer: require recorded live evidence for each; keep step 5 blocked until both pass. Their bundled schemas alone do not answer this. Handshake only, 2026-12-25 (#3430): `claude-agent-acp` 0.119.2, the current Claude pin, answers a v2 `initialize` with protocol 2 and a v1 `initialize` with protocol 1. State updates, permission, mode and resume are still unrecorded.
2. Which existing TUI and web session details surfaces can expose the per-session version without introducing a new UX? Recommended answer: use the shared existing session status/details model and verify both surfaces in the step 3 PR; source review here does not establish a single shared display location.
3. Does each real v2 adapter expose the existing steering extension under the SDK's v2 extension naming rules? Recommended answer: test explicitly and disable it when unsupported; do not retry an uncertain send.
