# Per-Agent MCP Servers and Plugins

Issue: #2129  
Status: Draft  
Owner: Engine + Web UI

## Problem

The approved Agent Settings design (#1677) and Agent Type design (#2050) show
MCP server and plugin selection controls. The current MCP state belongs to each
session daemon, while plugin instances are initialized in that process. The
settings surface must report the selected agent's actual running state without
claiming that per-agent selection exists.

## Goal and non-goals

Phase 1 adds read-only MCP Servers and Plugins tabs for the selected agent's
session daemon. MCP rows report server name, connected or failed status, and
tool count. Plugin rows report the plugin instances that are on in that daemon.
Both tabs include the one-line message: **Per-agent choice is not built yet.**
No selection fields are added, and the tabs do not write settings.

Phase 2 is an outline of questions only. It covers per-agent selection and the
open points raised in reviews 1–3. This spec defines no Phase 2 contract.

This spec does not change Agent Type storage or the agent definition API in
`docs/specs/agent-types.md` and `docs/specs/agent-definition-api.md`.

## What people see

In Agent Settings, the **MCP Servers** tab lists the MCP servers loaded by the
selected agent's session daemon. Each row shows name, **Connected** or
**Failed**, and tool count. Failed servers show a count of zero. Rows are
read-only and do not expose connection settings. If no session daemon exists,
the tab says: “Start a session to view this agent's loaded MCP servers.”

The **Plugins** tab lists plugin instances initialized in that session daemon,
with status **On**. It is read-only and does not present an enabled toggle. If
no session daemon exists, it says: “Start a session to view this agent's
plugins.” Both tabs display the per-agent-choice message above.

The approved prototype's Agent Type **MCP Servers** and **Plugin Defaults**
groups are not implemented as editable or read-only status rows in Phase 1;
they remain Phase 2 selection controls. The mapping below accounts for every
MCP/plugin control in the prototype. Tools, Skills, prompt sections, and Agent
Type assignment are outside this issue's controls and retain their #1677/#2050
contracts.

| Approved prototype control | Phase 1 or Phase 2 treatment |
| --- | --- |
| Agent Settings **MCP Servers** tab and its sample selectable rows | Phase 1: replace sample rows with read-only rows for the selected session's loaded servers; show actual name, status, and tool count. |
| Agent Settings **Plugins** tab and its sample selectable rows | Phase 1: replace sample rows with read-only rows for plugin instances on in the selected session daemon. |
| Agent Type **MCP Servers** defaults group and its selectable rows | Phase 2: per-agent/type MCP selection questions; no Phase 1 control or contract. |
| Agent Type **Plugin Defaults** group and its selectable rows | Phase 2: per-agent/type plugin selection questions; no Phase 1 control or contract. |

## Contract

### MCP session state

The engine already exposes `GET /sessions/{session_id}/mcp` in
`packages/kollabor-engine/src/kollabor_engine/routes/sessions.py`. It calls
`session.state.get_mcp_state()`, which uses `state.get_mcp_state` over the
daemon RPC (`kollabor/state/interface.py`, `local.py`, `handlers.py`, and
`remote.py`). The current response reports connected servers with their tool
count and reports other servers as disconnected with a generic error; it does
not distinguish a failed connection from one not attempted.

Extend this existing read path only as needed to report every MCP server
attempted or loaded by that daemon as `{name, status, tool_count}`, where
`status` is `connected` or `failed`, and `tool_count` is an integer (zero on
failure). A successful initialized connection with no tools is `connected`
with count zero. Keep the existing `servers`, `tools`, and `total_tools`
response envelope/data; clients of the `status` field accept `failed` as the
explicit result for a failed attempt. Use a sanitized error string only if
needed for the existing `error` field. Never return server commands,
arguments, environment values, or credentials.

The status source is the session daemon's `MCPIntegration` connection and
discovery result, not shared MCP configuration or the engine's global `/mcp`
CRUD route. The UI may not infer that a server is loaded from its configured
enabled value. Manifest-discovered servers are included only if that session
daemon actually attempted or loaded them. A state RPC failure is an error
state, not an empty server list.

### Plugin session state

There is no current engine route or daemon state RPC that reports the plugin
instances initialized in a particular session daemon. Engine `GET /plugins`
is an inventory and does not prove which plugins the target session daemon has
loaded. Add the smallest read-only daemon-backed path:

- Add `PluginSnapshot` (a list of initialized plugin instance names) to
  `kollabor/state/snapshots.py` and `get_plugin_state()` to
  `kollabor/state/interface.py`.
- Implement `get_plugin_state()` in `kollabor/state/local.py` from the actual
  plugin instances installed on that daemon's LLM service prompt builder
  (`llm_service._prompt_builder._plugin_instances`), and expose it as
  `state.get_plugin_state` through `kollabor/state/handlers.py` and
  `kollabor/state/remote.py`.
- Add `GET /sessions/{session_id}/plugins` in
  `packages/kollabor-engine/src/kollabor_engine/routes/sessions.py`. It returns
  `{session_id, plugins:[{name,status}]}`, with `status: "on"` for each
  initialized instance. It reads only the target session's daemon state.

The plugin list means initialized instances in that daemon; it is not a claim
that every configured or installed plugin is active. The route returns no
plugin configuration, commands, environment values, or credentials. Missing
sessions return `404`; daemon read failures return `502` using the existing
session state-route error pattern. The UI shows loading, empty, and retryable
error states separately.

### Scope and safety

Phase 1 performs no writes and adds no `mcp_servers` or `plugins` fields to
`agent.json` or `type.json`. It adds no catalog, launch selection, server
connection, or plugin enable/disable behavior. Existing MCP connection
controls elsewhere in the session UI keep their existing contract. The new
tabs only read state for the selected session ID.

## Scenarios

- If a loaded MCP server is connected and exposes three tools, its row says
  **Connected** and shows `3`.
- If an MCP connection attempt failed, its row says **Failed** and shows `0`;
  it is not presented as a configured-but-running server.
- If an MCP server is configured but the daemon has not loaded or attempted it,
  it does not appear as a loaded server.
- If a plugin instance is initialized in the selected session daemon, its row
  says **On**; a plugin merely present in engine inventory is insufficient.
- If either daemon state read fails, the tab shows an error/retry state and
  does not render an empty list as if the read succeeded.
- If no daemon exists for the selected agent, the tab shows its start-session
  message and the per-agent-choice message.
- If an Agent Type MCP Servers or Plugin Defaults control is encountered, it is
  tracked as a Phase 2 control and this spec provides no selection behavior.

## Failure modes

- Unknown session ID: route returns `404`.
- Unreachable or failed daemon state RPC: route returns `502`; the UI offers
  retry and does not substitute inventory/configuration data.
- MCP connection failure: the row reports `failed` with zero tools; command,
  argument, environment, and credential values are not exposed.
- Plugin not initialized in the daemon: it is absent from the active instance
  list; installation or engine inventory does not imply **On**.
- Missing session daemon: show the no-session state rather than an empty
  successful snapshot.

## Decisions

- **Read-only Phase 1 — feature lead, round-four brief:** limit this spec to
  actual daemon state because prior rounds found selection unsafe to specify
  without broader daemon-start changes.
- **MCP state source — existing engine and daemon contract:** extend
  `GET /sessions/{id}/mcp` and `state.get_mcp_state`; the existing global `/mcp`
  route reports configuration, not session state.
- **Plugin state source — feature lead, round-four brief:** add the smallest
  read-only daemon state RPC and session route because existing `GET /plugins`
  reports engine inventory, not the session daemon's initialized instances.
- **Selection controls — feature lead, round-four brief:** Agent Type defaults
  and any write/select behavior are Phase 2 questions; this spec defines no
  selection contract.

## Test plan

No tests are run for this specification-only change. During implementation,
write and first run the red-first file
`tests/unit/test_issue_2129_readonly_state.py`. Cover the existing MCP read
path's connected and failed rows, tool counts, no command/argument/environment
or credential disclosure, plugin instance status from the session daemon,
engine inventory differing from daemon instances, missing session, daemon RPC
failure, and UI loading/empty/error/read-only states for both tabs.

**Done when:** `GET /sessions/{id}/mcp` and the corresponding state RPC report
actual daemon-loaded MCP names, connected/failed status, and tool counts;
`GET /sessions/{id}/plugins` and its daemon RPC report actual initialized
instances; the two tabs render those read-only results for the selected agent,
show the one-line Phase 2 message, and expose no selection/write controls; and
all failures remain distinguishable from empty state.

## Docs and changelog fragment

This spec is the only file changed for this specification revision. A later
implementation PR that changes user-visible behavior adds
`changes/2129.added.md`; feature PRs do not edit `CHANGELOG.md`.

## Open questions — Phase 2 outline only

Each line is an unresolved question for a future per-agent selection spec; no
answer or selection contract is defined here.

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
  target daemon's initialized instances, startup errors, unavailable state, and
  changes after launch?
- **Review 3, finding 5:** What precedence and user-visible outcomes apply
  when process-wide MCP is disabled with inherited, empty, or nonempty
  selection?
- **Review 3, finding 6:** How are MCP commands, arguments, environment values,
  credentials, snapshots, events, logs, RPC access, storage permissions, and
  cleanup protected throughout launch, failure, adoption, and shutdown?
- **Review 3, finding 7:** What exact stored/effective/source/unavailable
  fields distinguish no type, type inheritance, workspace fallback, explicit
  empty, and stale values?
- **Review 3, finding 8:** How do catalog and launch share resolution rules
  for malformed files, invalid entries, missing executables, and project
  overrides of global definitions?
- **Review 3, finding 9:** Which named tests and done-when evidence prove
  untyped-agent behavior, both editor surfaces, stale restore, readiness,
  disabled MCP, and secret redaction?
