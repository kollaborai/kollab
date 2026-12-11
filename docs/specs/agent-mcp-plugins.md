# Per-Agent MCP Servers and Plugins

Issue: #2129  
Status: Implemented  
Owner: Web UI

## Problem

The approved Agent Settings design (#1677) includes MCP Servers and Plugins
tabs. The current MCP state belongs to a session daemon, and the UI needs to
show the state of the chat that Agent Settings targets. Neither tab provides
per-agent selection in this phase. The current plugin inventory is not a
session's initialized plugin state, so Phase 1 does not show plugin data.

## Goal and non-goals

Phase 1 adds a read-only MCP Servers tab backed by the existing session MCP
read path. The Plugins tab contains only the note **Per-agent choice is not
built yet.** Both tabs make that limitation explicit. Phase 1 adds no engine
or daemon code, changes no route or snapshot, and adds no selection or write
behavior.

Phase 2 is a list of questions only. This spec defines no Phase 2 contract.
Agent Type storage and the agent definition API in
`docs/specs/agent-types.md` and `docs/specs/agent-definition-api.md` are
unchanged.

## What people see

Agent Settings' **MCP Servers** tab shows the server name and connected or not
connected state from the response, and the tool count where the response
provides one. Only registered connections are listed. A successful connected
row shows its reported count, including zero. A not-connected row is not
labeled as a confirmed failure: a failed attempt or a server never attempted
can be absent, and Phase 1 does not tell those cases apart. The tab does not
show tool names or response error details, and does not add rows from shared
configuration. The server and tool names in the existing response are
unrestricted strings; showing a server name does not guarantee it is free of
sensitive text.

When Agent Settings has no target session, the tab shows **Start a chat to see
its MCP servers.** This wording is generic when there is no agent identity.
While the MCP request is pending it shows a loading state. A successful
response with no listed servers shows **No MCP servers are listed for this
chat.** An empty response can mean there are no registered connections, MCP is
disabled, no MCP integration exists, or a read failed inside the daemon and
was converted to an empty snapshot. A failed or never-attempted server can be
absent rather than listed as not connected. The fixed sentence **MCP server
status is unavailable.** is for a failed HTTP or transport request, including
a non-2xx response, network error, or malformed reply. A reply is well formed
only when it is a JSON object whose `servers` value is an object of rows, each
with a `status` of `connected` or `disconnected` and, on a connected row, an
integer `tool_count` (`sessions.py` `get_session_mcp`); the tab checks this at
runtime instead of trusting the TypeScript cast in `api.ts`.
Malformed daemon data that the daemon already normalizes to an empty snapshot
arrives as a well-formed empty reply and follows the empty state. The page
never inserts response error detail into its content.

The **Plugins** tab shows only **Per-agent choice is not built yet.** It does
not request or display plugin inventory or session plugin state in Phase 1.
Both tabs show that same note, including while MCP is loading, empty, or in an
error state.

The panel target is the exact session selected when Agent Settings is opened:
opening it from a chat uses that chat's `session_id`; opening agent properties
for a session uses the session selected for those properties. If one agent has
several sessions, the panel uses only the active or explicitly selected
session that opened Agent Settings; it does not choose another session or
combine their MCP state. Phase 1 reuses the existing selection in
`packages/kollabor-webui/frontend/src/App.tsx:1500-1502` as-is: it resolves the
explicitly selected settings session (falling back to the session captured
when settings opened), or the active session when there is no explicit
selection, and passes that target to `PanelHost` at `App.tsx:1710-1715`.
`packages/kollabor-webui/frontend/src/components/panels/panel-model.ts:300-312`
mounts the host on an active, unhalted session and otherwise supplies a
sessionless setup/halt target. A target without a `session_id` does not trigger
an MCP read. If an explicitly selected halted session still has an ID, the
existing `App.tsx` selection remains that session; the read result (including
unavailable on request failure) is shown without silently switching to another
active session. A target change starts the read for the new `session_id`; a
late response for the previous target is ignored. The issue test covers a
halted target and a selected session disappearing while another session
remains active. No `App.tsx` or `panel-model.ts` change is in scope unless that
test proves the wrong session is shown; any such change must be named in the
implementation plan.

| Approved prototype control | Phase 1 or Phase 2 treatment |
| --- | --- |
| Agent Settings **MCP Servers** tab and its sample selectable rows | Phase 1: show read-only names, connected/not-connected state, and reported tool counts from the target session response. No selectable controls. |
| Agent Settings **Plugins** tab and its sample selectable rows | Phase 1: replace sample choices with the per-agent-choice note. Plugin selection is a Phase 2 question; no plugin state is claimed. |
| Agent Type **MCP Servers** defaults group and selectable rows | Phase 2 question; no Phase 1 control or contract. |
| Agent Type **Plugin Defaults** group and selectable rows | Phase 2 question; no Phase 1 control or contract. |

Tools, Skills, prompt sections, and Agent Type assignment retain their #1677
and #2050 contracts and are outside this issue's controls.

## Contract

### MCP session read

Reuse the existing `GET /sessions/{session_id}/mcp` route in
`packages/kollabor-engine/src/kollabor_engine/routes/sessions.py:1738-1784`.
It calls `session.state.get_mcp_state()` through `_mcp_snapshot`. The local
state implementation at `kollabor/state/local.py:1301-1355` builds its
snapshot from the daemon's `MCPIntegration.server_connections` and
`tool_registry`; it does not retain failed attempts that return before a
connection is registered. The route lists registered connections only. It
returns server names and connected or disconnected status; connected rows
include `tool_count` and tool names, and disconnected rows include a generic
error but no tool count. Server and tool names are unrestricted strings. The
existing response is not redacted at the response level: in particular,
`_mcp_snapshot` puts daemon exception text in a 502 detail, and successful
responses include tool names. Phase 1 promises only page-level display
behavior: show server name, connection state, and reported count; never show
tool names or error detail. The frontend test checks the page, not the HTTP or
RPC response. Response-level redaction is a Phase 2 question.

When a server is present in the snapshot but not connected, the route reports
it as `disconnected`. This can describe a failed attempt or a server that was
never attempted; Phase 1 does not distinguish those cases. The route and
snapshot remain unchanged. In particular, do not filter or reshape this
response: `POST /sessions/{session_id}/mcp/{server_name}/connect` in
`sessions.py:1787-1809` and its session-panel control continue to use the
existing snapshot contract.

The daemon RPC already exists as `state.get_mcp_state`: it is declared by
`kollabor/state/interface.py:206`, implemented by
`kollabor/state/local.py:1301`, serialized by
`kollabor/state/handlers.py:234-236` and registered at `handlers.py:933`, and
called by `kollabor/state/remote.py:344-352`. This path applies to daemons
that answer `state.get_mcp_state`; Phase 1 adds no RPC method. An unsupported
method, malformed reply, remote disconnect, or missing session that causes
the request to fail is shown as **MCP server status is unavailable.** and is
never rendered as empty. A daemon-side read error that is caught and returned
as an empty snapshot instead follows the successful-empty behavior described
above.

### Plugins tab

Phase 1 reads no plugin endpoint and adds no plugin snapshot, RPC, or session
route. The existing engine `GET /plugins` is inventory, not evidence of
initialized plugin state in the target daemon. The tab shows only **Per-agent
choice is not built yet.**

### Frontend owners

Implementation owns `packages/kollabor-webui/frontend/src/components/panels/AgentSettings.tsx`
for the tabs and their content, `PanelHost.tsx` for the target session and
rendering, and `packages/kollabor-webui/frontend/src/api.ts` to reuse the
existing `getSessionMcp` client. Any extracted tab component is also in scope.
The existing MCP endpoint/client are at `api.ts:2025-2028`; the panel target
and session pass-through are in `PanelHost.tsx:255` and `PanelHost.tsx:906-936`.

Phase 1 performs no writes and adds no `mcp_servers` or `plugins` fields to
`agent.json` or `type.json`. It adds no catalog, launch selection, connection,
plugin enable/disable behavior, or engine/daemon code. Existing MCP
connect/disconnect controls keep their current endpoints and snapshot
behavior; Phase 1 adds no stronger outcome guarantee.

## Scenarios

- If the target session response contains a connected server with three tools,
  its row shows the server name, connected state, and `3`.
- If a target server reads as disconnected, its row says not connected; the UI
  does not claim whether an attempt failed or never happened.
- If a connected server reports zero tools, its row shows connected and `0`.
- If the successful response has no listed servers, the MCP tab shows **No MCP
  servers are listed for this chat.**; this does not assert why none are listed.
- If Agent Settings has no target session, the MCP tab shows **Start a chat to
  see its MCP servers.**
- If the target session changes while a read is in flight, a response for the
  previous `session_id` is ignored.
- If the HTTP or transport request fails, the MCP tab shows **MCP server status
  is unavailable.** and not exception or response detail. If the daemon catches
  an internal read failure and returns an empty snapshot, the empty state is
  shown instead.
- A failed or never-attempted server that was never registered can be absent
  from the response; the UI does not create a row from configuration.
- The Plugins tab shows **Per-agent choice is not built yet.** and no plugin
  names or status values.
- The existing session-panel MCP connect/disconnect controls continue to use
  their current endpoints and snapshot behavior.

## Failure modes

- No target session: show the specified start-a-chat sentence; do not request
  `/sessions/{id}/mcp` with an empty ID.
- MCP request pending: show loading and retain the per-agent-choice note.
- Successful response with no listed servers: show **No MCP servers are
  listed for this chat.** regardless of why the daemon returned an empty list.
- Failed HTTP or transport request: show the fixed unavailable sentence,
  without rendering response error details. A daemon-side read failure caught
  and returned as an empty snapshot follows the empty state.
- Response arrives after target switching: ignore it unless its target still
  matches the current session.
- A server has a failed connection attempt or was never attempted: a row that
  is present and disconnected shows as not connected; a server that never
  registered a connection can be absent from the list. Phase 1 cannot tell the
  cases apart.

## Decisions

- **Phase 1 scope — feature lead, round-five brief:** use existing state only;
  adding daemon state would require lifecycles for failure attempts, plugin
  instances, old daemons, and remote daemons, which are outside this phase.
- **MCP source — existing engine/daemon contract:** reuse the session MCP route
  and RPC without changing them, keeping the existing session connect control
  contract intact.
- **Plugin display — feature lead, round-five brief:** show no plugin data
  until per-agent plugin choice and authoritative plugin state are designed.

## Test plan

No tests are run for this specification-only change. During implementation,
write and first run the red-first frontend test file
`packages/kollabor-webui/frontend/tests/agent-settings-mcp-2129.test.tsx`.
It covers each state below, the target switching rule, and ignoring a stale
response for the previous target. It also verifies that both tabs show the
per-agent-choice note and that neither tab exposes selection or write controls.

- **No session:** verify the MCP start-a-chat sentence and no session request.
- **Loading:** verify loading appears while the MCP request is pending and the
  note appears on both tabs.
- **Empty:** verify a successful connected-session response with no listed
  servers shows **No MCP servers are listed for this chat.**, distinct from
  loading and request error; it must not claim why the list is empty.
- **Error:** verify a failed HTTP/transport request shows one fixed
  unavailable sentence and the server's error detail is absent from the page.
  Verify that a successful empty reply follows the empty state; the frontend
  cannot distinguish whether it came from no connections or an internal
  daemon read failure. Verify that invalid JSON and a 200 reply that is not a
  well-formed envelope (no `servers`, `servers` of the wrong type, a row whose
  `status` is neither value, a connected row without an integer `tool_count`)
  show the unavailable sentence, never the
  empty state, and never break the page.
- **Per-agent-choice note:** verify the exact note appears on both tabs in all
  MCP states and is the only content of the Plugins tab.
- **Target switch/stale response:** verify the new session is queried and a
  reply for the previous target cannot replace its result. Cover a halted
  target and a selected target disappearing while another session remains
  active; neither case may silently display the other session's MCP state.
- **Read-only rows:** verify MCP names, connection state and returned counts
  render without selectable controls.

**Live proof:** use a scratch engine and open Agent Settings for an agent with
a running chat whose MCP setup includes one connected server and one server
that failed to start. Record the exact `GET /sessions/{id}/mcp` response
(including whether the failed server is absent), then record the MCP Servers
and Plugins tab contents. Confirm the page shows no tool names or error detail
and the Plugins tab shows only the note. In the existing session panel,
disconnect and reconnect a server that is listed in the response and record
both endpoint results and the subsequent route snapshot. If disconnect returns
success but the subsequent snapshot still reports connected, record that
existing behavior. If trying to connect an absent configured server returns
404, record that as the existing limitation; connecting an absent server is
not a Phase 1 requirement.

A tmux spec does not apply because this is a web UI-only change: the target
screen and interactions run in the web frontend, not the terminal UI. Record
the scratch-engine session ID, actual route response, whether the failed
server is absent, both tab observations, connect/disconnect results, and any
404 for an absent configured server. Sweep the session panel MCP controls and
Agent Settings tabs for regressions.

**Done when — no session:** the MCP tab shows **Start a chat to see its MCP
servers.** when there is no target session and issues no MCP request without a
target session ID.

**Done when — loading:** the MCP tab has a distinct loading state while the
read is pending and both tabs show the per-agent-choice note.

**Done when — empty:** a successful response with no listed servers shows
**No MCP servers are listed for this chat.** distinct from loading and failed
request; this state does not infer whether MCP is disabled, absent, or the
daemon returned an empty snapshot after an internal read failure, which the
frontend cannot distinguish.

**Done when — error:** a failed HTTP or transport request shows only **MCP
server status is unavailable.**, never response error detail, and does not
look empty. A successful empty reply uses the empty state.

**Done when — note:** both tabs display **Per-agent choice is not built yet.**;
the Plugins tab contains no plugin data or controls.

**Done when — switching:** changing target sessions loads the new target and
ignores stale responses from the previous target; halted and disappeared
selected targets never fall through to another active session's MCP state.

**Done when — read-only MCP:** rows show only response-backed server name,
connected/not-connected state, and reported tool count; no selection/write
control is present. Live evidence records the listed-server
connect/disconnect outcomes and any existing snapshot mismatch. The page test
does not assert response-level redaction.

## Docs and changelog fragment

This spec is the only file changed for this specification revision. A later
implementation PR that changes user-visible behavior adds
`changes/2129.added.md`; feature PRs do not edit `CHANGELOG.md`.

## Open questions — Phase 2 outline only

Each item is an unresolved question for future per-agent selection and plugin
state work; no answer or selection contract is defined here.

- **Review 1, finding 1:** What session context, canonical plugin IDs, and
  state-isolation model must plugin hooks and other entry points use, and which
  plugin features can support per-agent selection?
- **Review 1, finding 2:** How will tri-state MCP selection and validated
  definitions reach daemon startup before configured and manifest discovery?
- **Review 1, finding 3:** How will launch snapshots, attach, live controls,
  reload, recovery, and daemon adoption preserve the selected definitions?
- **Review 1, finding 4:** How will global types and global/project agent writes
  validate workspace-local MCP names while preserving stale values for edits,
  copies, and restores?
- **Review 1, finding 5:** How will missing versus corrupt type data affect
  effective MCP/plugin values and the accepted untyped fallback?
- **Review 1, finding 6:** What are the exact selection union, caller-name,
  disabled-server, startup failure, cleanup, and user-feedback rules?
- **Review 1, finding 7:** What stored/effective/unavailable/launch fields and
  UI controls represent inherited, empty, selected, stale, and running states?
- **Review 1, finding 8:** How will type POST, GET, PUT, copy, restore, and
  workspace validation preserve the #2050 request/response contract?
- **Review 1, finding 9:** Which implementation paths, phase dependencies,
  issue-named red-first tests, live checks, and sibling surfaces prove the full
  behavior?
- **Review 1, finding 10:** Which source-scope and precedence claims must be
  corrected or verified before documenting MCP and plugin behavior?
- **Review 1, finding 11:** Which decisions, test evidence, sibling-surface
  checks, and changelog section must future implementation phases record?
- **Review 2, finding 1:** Where do definitions for a live connect outside the
  launch set come from, and how do changed/removed definitions behave through
  reload and adoption?
- **Review 2, finding 2:** How are unavailable, removed, unsupported, or
  disabled plugins represented at save, launch, attach, and restore?
- **Review 2, finding 3:** How are per-agent plugin features persisted and
  recovered across daemon adoption without rereading changed definitions?
- **Review 2, finding 4:** How do plugin selection and state isolation cover
  hooks, slash commands, model tags, background work, and concurrent sessions?
- **Review 2, finding 5:** How do definition edits preserve existing
  `sections` overrides, including `null` and `[]`, under the #1677/#2050
  clear-on-omission contract?
- **Review 2, finding 6:** How do direct CLI startup, engine startup, agent
  resolution, MCP discovery, and reload implement the same selection rules?
- **Review 2, finding 7:** What is the consistent success/failure rule for
  connected MCP servers with no tools, including servers exposing other
  capabilities?
- **Review 2, finding 8:** What catalog and session response fields, optional
  values, descriptions, errors, and plugin status let both editor surfaces
  render state accurately?
- **Review 2, finding 9:** Which untyped/missing/corrupt type, selection, CLI,
  readiness, and both-editor cases must acceptance tests prove?
- **Review 3, finding 1:** How are type and agent writes, copies, full PUTs,
  and restores validated across global/project scope while retaining stale
  names and allowing precise repair?
- **Review 3, finding 2:** How does attach/adoption locate the existing daemon
  before resolving current agent, type, catalog, or caller selection data, and
  which identity checks still apply?
- **Review 3, finding 3:** What bounded readiness handshake distinguishes
  successful zero-tool connections from failures and defines timeout,
  cancellation, cleanup, and CLI behavior?
- **Review 3, finding 4:** How does plugin status authoritatively describe the
  target daemon's initialized instances, startup errors, unavailable state,
  and changes after launch?
- **Review 3, finding 5:** What precedence and user-visible outcomes apply
  when process-wide MCP is disabled with inherited, empty, or nonempty
  selection?
- **Review 3, finding 6:** How are MCP commands, arguments, environment
  values, credentials, snapshots, events, logs, RPC access, storage
  permissions, and cleanup protected throughout launch, failure, adoption,
  and shutdown?
- **Review 3, finding 7:** What exact stored/effective/source/unavailable
  fields distinguish no type, type inheritance, workspace fallback, explicit
  empty, and stale values?
- **Review 3, finding 8:** How do catalog and launch share resolution rules
  for malformed files, invalid entries, missing executables, and project
  overrides of global definitions?
- **Review 3, finding 9:** Which named tests and acceptance prove untyped-agent
  behavior, both editor surfaces, stale restore, readiness, disabled MCP, and
  secret redaction?
- **Review 4, finding 1:** What authoritative per-attempt MCP runtime state
  must selection expose for pending discovery, success, failure, retry,
  reload, and removal, given the current read path cannot distinguish failed
  from never-attempted servers?
- **Review 4, finding 3:** How should per-agent selection identify a target
  session, handle several sessions for one agent, and distinguish no session
  from a stopped or unreachable daemon?
- **Review 4, finding 4:** What unsupported/old-daemon detection and user
  behavior must plugin state support for local, remote, and adopted daemons?
- **Review 4, finding 5:** Which MCP/plugin fields and error paths are safe to
  expose, and how are raw exceptions and untrusted server/tool strings handled?
- **Review 4, finding 6:** What authoritative plugin identity, alias
  deduplication, pre-initialization, and initialization-failure states are
  required for per-agent plugin selection?
- **Review 4, finding 2:** How can a future MCP state projection preserve the
  existing live-connect server lookup, including configured servers absent
  from the registered-connection snapshot?
- **Review 4, finding 7:** Which frontend files, issue-named tests, and
  separate acceptance criteria will own the future per-agent settings UI and
  its loading, empty, no-session, error, and read-only states?
- **Review 4, finding 8:** Which scratch-engine live checks and sibling
  session-panel or CLI surface sweeps will demonstrate the future behavior,
  and what evidence must be recorded?
- **Review 5, finding 1:** Which daemon and HTTP response fields and error
  paths must be redacted, including untrusted server/tool names and raw
  exceptions, and what sentinel tests will prove response-level secrecy?
- **Review 5, finding 2:** What daemon-side signal will distinguish an
  actually empty MCP connection list from an internal `get_mcp_state` failure
  that the current daemon converts into a successful empty snapshot?
- **Review 5, finding 3:** How will a live check show a server whose first
  connection failed, when today it never enters the snapshot and connecting
  it by name returns 404?
- **Review 5, finding 4:** Which earlier review findings does each phase 2
  question answer, so none is dropped when the selection spec is written?
- **Review 5, finding 5:** Which session does a per-agent view read when the
  agent has several chats, none, a halted one, or a selected chat that goes
  away while another stays active?
- **Review 5, finding 6:** How will the UI list configured servers that failed
  or were never attempted, which the current snapshot leaves out?
- **Review 5, finding 7:** How are daemons that lack `state.get_mcp_state` or
  answer with an older schema detected and shown, locally and on another
  device?
