# Per-Agent MCP Servers and Session Plugin Settings

Issue: #2129  
Status: Draft  
Owner: Engine + Web UI

## Problem

Agent Settings and Agent Type designs show MCP server and plugin choices, but
the engine currently shares MCP configuration and plugin instances across
sessions. The current session MCP name list is applied after daemon spawn and
does not constrain discovery. Plugin IDs have no session-level consumer today.
Persisting those fields alone would show controls that do not control runtime
behavior.

## Goal and non-goals

For a newly created chat, resolve MCP selection from the agent, then its Agent
Type, then the workspace's enabled MCP definitions. Start only the resulting
configured servers. Capture that selection and its resolved definitions for
the life of the daemon. A session-aware plugin feature may be selected per
agent; process-wide plugin lifecycle and settings stay process-wide.

The first supported plugin selection is Context Compaction, after its hook
callbacks read the per-session selection. Plugin IDs that have not implemented
that API remain visible as read-only with the reason “Runs for the whole
Kollab process.” They cannot be toggled per agent. This spec does not promise
per-agent plugin installation, hook/service shutdown, plugin config values,
arbitrary plugin isolation, or process-wide plugin enablement changes.

Running chats retain their daemon-owned launch snapshot through engine attach
and engine restart/adoption. Explicit MCP connect/disconnect controls remain
live session overrides. They do not rewrite the launch selection. MCP reload
reconnects from the session's captured definitions; it does not reread shared
configuration or agent/type fields. Prompt rebuild does not change either
selection.

## What people see

Agent Settings has MCP Servers and Plugins tabs; Agent Type has MCP Servers
and Plugin Defaults groups. Each editable group has two modes: **Use defaults**
(stored null) and **Select specific** (stored array; may be empty). For MCP,
the choices are the workspace-aware effective catalog. For plugins, the first
release exposes only session-aware plugin features; unsupported process
plugins are read-only and explain why.

Rows show configured selection separately from runtime connection status.
Unknown/stale values remain visible as unavailable and can be removed. A
catalog load failure has an error and retry state; it is never rendered as an
empty catalog. When a value is null, the UI explains the inherited source.
Reset returns an override to **Use defaults**. An explicit empty selection is
shown as **Select specific — none** and means none.

The session panel shows the captured launch selection and any live connect or
disconnect overrides. Editing an agent/type never changes an existing chat.
New-chat failure reports the unavailable server or startup error and leaves no
registered session/owner record behind.

The approved prototype supplies tabs and binary selectable rows
(`git show 02c627a26:packages/kollabor-webui/frontend/src/proto/AgentSettings.tsx:18-36,538-541`)
and type groups (`:473-483`). Those rows are visual starting points only: the
implementation must add mode/reset controls and supported/read-only states;
the binary selection alone cannot represent null versus `[]`.

## Contract

### Current behavior and research

- `MCPIntegration` initializes local paths first but loads global config first
  and local config second, so local values override same-name global values
  (`packages/kollabor-agent/src/kollabor_agent/mcp_integration.py:768-808`).
  Discovery connects enabled configured servers and independently scans local
  manifests (`:981-1044`). Engine `/mcp` CRUD reads the global
  `~/.kollab/mcp/mcp_settings.json` by default
  (`packages/kollabor-engine/src/kollabor_engine/routes/mcp.py:27-29,93-110`);
  it is not a workspace catalog.
- Session creation currently appends agent MCP names to caller names
  (`packages/kollabor-engine/src/kollabor_engine/routes/sessions.py:286-307,360-365`),
  spawns the daemon, then tries to enable names; unknown names are logged and
  ignored (`packages/kollabor-engine/src/kollabor_engine/session.py:319-397,659-677`).
  That path neither implements an allowlist nor fails creation. Attaching can
  add names and reload (`routes/sessions.py:367-415`); session connect adds a
  name and reloads (`:1787-1825`). `/mcp reload` reloads shared configuration
  (`kollabor/commands/mcp_command.py:561-605`).
- Plugin discovery/factory constructs enabled plugin instances for the process
  (`packages/kollabor-plugins/src/kollabor_plugins/discovery.py:316-380,472-498`,
  `factory.py:100-125,186-204`; `base.py:63-95`). Context Compaction checks
  global config when registering hooks and during callbacks
  (`plugins/context_compaction_plugin.py:513-553,1655-1672`); it does not yet
  consult session selection. The engine plugin settings route saves built-in
  settings with the global default, while the shared helper supports both
  local and global save targets (`packages/kollabor-engine/src/kollabor_engine/routes/plugins.py:383-417`,
  `packages/kollabor-plugins/src/kollabor_plugins/settings.py:94-148`).

### Stored values and precedence

`agent.json` and `type.json` may store `mcp_servers` and `plugins` as `null`
or arrays of unique strings. For each field independently:

- omitted on a definition write means unchanged, following
  `docs/specs/agent-definition-api.md:50-56`;
- explicit null clears the agent override; for a type, null means no type
  default;
- an array, including `[]`, is an explicit selection and replaces the lower
  precedence value;
- the agent array wins, then the assigned type array, then the field's runtime
  fallback.

MCP fallback is the names of enabled definitions in the workspace's effective
catalog, including global definitions overridden by workspace-local
definitions. An explicit MCP array is an exact allowlist, not additive with
caller-supplied `CreateSessionRequest.mcp_servers`. When an agent or type
selection is effective, caller-supplied names must be a subset of it or
creation returns `400`; when selection is inherited from the workspace,
caller-supplied names are likewise limited to that effective enabled set and
do not add names. `[]` therefore starts none. A selected configured server
starts even if its shared config says `enabled: false`: selection is the
session's explicit opt-in and does not change the shared enabled value.

The plugin fallback is the process's currently enabled plugin features. The
per-session `plugins` selection filters only plugins/features registered as
session-aware. In the first implementation that is Context Compaction, mapped
to the canonical plugin ID `context_compaction`; prototype IDs are not runtime
IDs. A disabled process plugin cannot be enabled by an agent. A missing,
disabled, or unsupported plugin ID is reported unavailable, never silently
treated as selected behavior. Unsupported process-wide plugins are not
included in writable choices.

New agents and types store null for these two fields. Unknown array values may
be read and removed. For compatibility with the Agent Definition API, an
unrelated edit must not fail solely because an existing stored value is now
stale; supplied values are validated, and selecting or changing a value is
validated according to the catalog rules below. Keep `tools`, `skills`,
`sections`, copy-on-write, and type precedence rules from
`agent-definition-api.md` and `agent-types.md` unchanged. In particular, null
versus empty, omitted-property behavior, lock order, and missing-type fallback
remain those specs' contracts.

### Catalogs, writes, and stale values

Add `GET /mcp/catalog?workspace=<absolute-folder>` returning
`{servers:[{name,source,enabled,selected_available}],count}`. It merges the
workspace `.kollab/mcp/mcp_settings.json` over global
`~/.kollab/mcp/mcp_settings.json` using the runtime precedence, and includes
valid configured entries regardless of their enabled flag. It does not execute
servers or enumerate manifest-only discoveries; only configured definitions
can be selected by name. `source` is `project` or `global`; `selected_available`
means the named definition currently resolves in this workspace. Invalid
workspace is `400`, malformed/unreadable catalog is `500`, and auth errors
retain the engine's existing `401` behavior. Existing `/mcp` CRUD remains
global by default.

Agent definition reads return stored `mcp_servers` and `plugins` (null when no
override), plus `effective_mcp_servers`, `effective_plugins`, and
`unavailable:{mcp_servers:[...],plugins:[...]}` for the requested workspace.
The response keeps existing `type_missing`, `layer`, and editable fields. For
a missing assigned type, use the #2050 untyped fallback: retain agent overrides;
where absent, MCP falls back to workspace enabled servers and plugins to
process-enabled session-aware features. Set `type_missing: true` and expose
those resolved values. Corrupt type data is `500`, not a missing-type fallback.

Definition writes extend `PUT /agents/bundles/{name}/definition` with the two
optional fields, retaining `scope` and `workspace`. Validate new agent MCP
names against the effective catalog for the request workspace, for either
global or project scope; validate new plugin IDs against the process plugin
catalog and session-aware capability registry. A global or project Agent
Type is workspace-independent: its POST/PUT/restore accepts syntactically
valid names without validating workspace availability. Its GET response may
include `unavailable` for an optional workspace query, and agent definition
reads always calculate availability in their requested workspace. Therefore a
project-only MCP name can be stored as a type default and appears unavailable
outside that project. Copying a type copies its values without rewriting
them. Unrelated agent/type edits and restores preserve stale values; an
explicit replacement is checked as above. Return `400` with
`{"detail":"..."}` for malformed or newly selected invalid names, without
partial writes. This permits stale values to be inspected and repaired.

Extend type POST with optional `mcp_servers` and `plugins`. Without `copy_from`,
omitted fields are null; with `copy_from`, omitted fields inherit exactly and
provided fields replace them. GET returns both normalized fields (null for
old snapshots lacking them), and may return per-workspace `unavailable` when
`workspace` is given. PUT requires the complete editable type body defined in
`docs/specs/agent-types.md:46`, plus `mcp_servers` and `plugins`; omitted fields
are `400`, explicit null means no type default, and arrays replace. Preserve
`base_version`, snapshot, lock, response, and `{"detail":"..."}` error
contracts from #2050. Restore takes only `{base_version}` and path `{n}` as
specified in `agent-types.md:48`, has no workspace parameter, and restores
stale names as stored; it validates shape and uniqueness, not workspace
availability. GET/restore and unrelated writes never silently discard stale
names.

### Session launch, snapshot, attach, and live controls

Before spawning the daemon, the engine resolves the agent and one Agent Type
snapshot, resolves MCP definitions for the checked workspace, and validates
all requested names. The daemon spawn contract carries the tri-state source
selection and immutable resolved MCP definition objects. Discovery applies the
selection before any configured-server connection or local-manifest scan;
manifest-only servers are not eligible for per-agent selection and must not be
started in this mode. With an explicit list, only those names may connect.
With inherited selection, the effective enabled configured set is captured
and only those definitions may connect. Reload uses captured definitions and
the same allowlist. No code path may first perform unrestricted discovery and
filter afterward.

Keep the launch snapshot in daemon-owned persistent session state and expose it
through the daemon RPC used by `EngineSession.adopt`; an engine restart or
reattach reads this snapshot rather than resolving edited agent/type files.
Attach to an existing `session_id` does not merge request, agent, type, or
workspace defaults and does not reload MCP. Explicit session connect/disconnect
routes may mutate a separate live override set; they report that set alongside
the immutable launch snapshot. `/mcp reload` reconnects the live effective set
using the snapshot definitions plus explicit live overrides. It must not
re-read shared definitions. Session prompt rebuild changes neither set.

Extend `GET /sessions/{id}/mcp` with `launch_selection` (the captured stored
selection, null for inherited), `launch_servers` (the resolved launch names),
`live_overrides:{connected:[name],disconnected:[name]}`, and
`servers:{<name>:{status,tool_count,error?}}`. These names do not expose
connection commands, environment values, or credentials. Extend the session
metadata response with `plugin_features_launch:[id]` so the UI can compare
captured plugin selection with current agent edits. Existing connection status
remains separate from configured selection.

Before daemon creation, an unknown selected name returns `409` with
`{"detail":"MCP servers unavailable: <names>"}`; a caller-supplied name
outside the resolved set is `400`. If connection startup fails after daemon
spawn, creation fails with `503` and
`{"detail":"MCP startup failed: <names>"}`; shut down the daemon, release
the reserved session ID, and remove owner/persistence records.
The response distinguishes configured selection from connection status;
selection does not imply successful connection. No partial session is
registered. An individual server with no tools is a startup failure for an
explicit selection. Errors retain the engine's normal `{"detail":"..."}`
shape. A UI retry can remove an unavailable item or use the catalog to repair
its definition; it must not silently broaden selection.

### Session-aware plugin API

Introduce a session context field `enabled_plugin_features: frozenset[str]`
on hook events, propagated from daemon session launch through
`packages/kollabor-events/src/kollabor_events/models.py` and
`executor.py`, and provided by `packages/kollabor-engine/src/kollabor_engine/session.py`
and the daemon's event construction. `HookExecutor` exposes a helper to ask
whether its owning plugin feature is enabled for that event. Missing context
for non-session engine uses follows the global plugin setting. Per-agent
settings cannot unregister shared hooks or stop services.

Context Compaction's pre/post/error/tool-boundary hooks use the helper before
doing compaction work, and its session state remains isolated by session ID.
Its canonical ID is `context_compaction`; the UI displays “Context
Compaction.” The engine plugin catalog marks entries with
`session_aware:true|false` and a reason; only `true` entries are writable in
agent/type selections. Any plugin without an explicit implementation of the
session context contract is false/read-only. Process-level global disablement
still disables the plugin for all sessions.

### Failure modes

- Invalid payload, duplicate name, invalid scope/workspace: `400`, no partial
  write.
- Unknown MCP name at new-chat launch: `409` with unavailable names; a caller
  name outside an otherwise valid selection is `400`; do not start a broader
  set.
- Configured MCP process fails to start or returns no tools: `503`, failed
  server names, daemon cleanup, no registered session.
- A definition becomes stale after save: retain and expose it as unavailable;
  launch fails until corrected. Unrelated edits and restores remain possible.
- Missing assigned type: apply #2050's untyped fallback and preserve agent
  overrides. Corrupt/unreadable type/catalog: `500`; never treat corruption as
  absence or empty selection.
- Engine attach/adoption: recover the daemon-owned launch snapshot and live
  overrides; never apply newly edited defaults.
- Plugin absent, globally disabled, or not session-aware: expose unavailable
  or read-only reason; do not imply it has been disabled per agent.
- Catalog read failure: show retry/error state; never convert it to an empty
  list or save a widened selection.

## Scenarios

- If an agent value is null and its type value is `[]`, then that feature is
  explicitly disabled, not inherited.
- If both agent and type MCP values are null, then the engine captures enabled
  definitions from that workspace's effective catalog at launch.
- If a caller supplies an MCP name outside the resolved selection, then
  creation returns `400` before spawning a daemon.
- If a configured selected MCP server is disabled globally but starts
  successfully, then it connects only in that session and global config stays
  disabled.
- If a server name was stored from one project and is absent in another,
  reads show it unavailable, unrelated saves preserve it, and launch in the
  second project returns `409` naming it.
- If the assigned type folder is missing, then `type_missing:true` is returned,
  agent overrides remain effective, and absent overrides use the normal
  workspace/process fallback. Corrupt type data returns `500`.
- If an existing session is attached after an agent edit, then the daemon
  retains its original launch snapshot. A user connect/disconnect changes only
  its live override set; reload reconnects using frozen definitions.
- If Context Compaction is removed from a session-aware selection, its hooks
  skip compaction for that session while other sessions retain their own
  selections. An unsupported process plugin remains visibly process-wide.
- If the selected MCP process fails after daemon spawn, then the engine shuts
  down that daemon and returns `503` without leaving a session record.

## Decisions

- **Selection fields and null rules — Marco, #2129 issue and #1677/#2050
  contracts:** use `mcp_servers` and `plugins`; omitted definition-write
  properties remain unchanged, null clears/inherits, and `[]` is explicit
  none. This matches existing definition merge semantics and preserves an
  explicit empty selection.
- **Exact MCP selection and caller names — Marco, #2129 scope; engine
  implementation to enforce:** request names do not add to an explicit
  selection. Exact allowlists are necessary for the UI's “none” state to mean
  none and prevent excluded servers from starting.
- **Workspace-specific validation — Engine + Web UI contract:** agent writes
  validate against the request workspace; global Agent Types retain names
  independent of any one workspace. Stale values stay inspectable and
  repairable because types are shared across projects.
- **Plugin scope — Engine + Web UI contract:** only registered
  session-aware features can vary per agent. Shared hook/service lifecycle
  remains process-wide because plugin factories initialize instances for the
  process.
- **First supported plugin — implementation prerequisite:** Context
  Compaction is the first selectable feature because its hooks can be gated by
  the event's session context; other plugins remain read-only until they
  implement the same API.
- **Launch and live state — Marco, #1677 running-chat decision extended to
  MCP/plugin state:** agent/type edits affect new chats; deliberate session
  connect/disconnect remains an explicit live override. Engine attach and
  reload cannot rewrite the launch snapshot.
- **Missing type — accepted #2050 contract:** behave as untyped, preserve agent
  overrides, report `type_missing`, and warn once at session start. Corruption
  remains an error so it cannot widen selection silently.

## Test plan

No tests are run for this specification-only change. Before each implementation
phase, add and first run the named tests red. In PR CI, run every changed Python
test file in required suites 20 times as required by `AGENTS.md`. Each phase's
done-when is checked against its listed tests and runtime evidence.

1. **MCP catalog and stored fields.** Files: `packages/kollabor-engine/src/kollabor_engine/routes/mcp.py`, `routes/agents.py`, `routes/agent_types.py`, `packages/kollabor-agent/src/kollabor_agent/agent_types.py`, and the definition/type API clients. Test: `tests/unit/test_issue_2129_agent_mcp_plugins_routes.py`. Cover global/local precedence, source scope, stale values, unrelated edits, copy, full PUT, old snapshots, restore and `{"detail":"..."}` errors. **Done when** all stored/effective/unavailable shapes and workspace/global-vs-project validation cases pass without partial writes.
2. **MCP launch and recovery.** Files: `packages/kollabor-engine/src/kollabor_engine/routes/sessions.py`, `session.py`, `daemon_pool.py`; daemon `SpawnRequest`/startup and state RPC in `packages/kollabor-agent/src/kollabor_agent/process_manager.py`, `kollabor/daemon.py`, `kollabor/state/handlers.py`, `kollabor/state/local.py`, `kollabor/state/remote.py`; and `packages/kollabor-agent/src/kollabor_agent/mcp_integration.py`, `native_tools_handler.py`. Test: `tests/unit/test_issue_2129_agent_mcp_plugins_sessions.py`. Cover no discovery side effects for empty selection, disabled selected server, configured and manifest paths, pre-spawn validation, startup failure cleanup, no-tools, attach, live connect/disconnect, reload, engine re-adoption and frozen definitions. **Done when** no excluded MCP process starts on any discovery/reload path, failed launches leave no owned session, and adoption returns the original launch and live snapshots.
3. **Session-aware plugin context.** Files: `packages/kollabor-events/src/kollabor_events/models.py`, `executor.py`; daemon/session context and event creation in `kollabor-engine` and `kollabor/state`; `plugins/context_compaction_plugin.py`; plugin capability catalog in `packages/kollabor-plugins/src/kollabor_plugins/registry.py` and engine `routes/plugins.py`. Test: `tests/unit/test_issue_2129_agent_mcp_plugins_context.py`. Cover selected/unselected Context Compaction across concurrent sessions, missing context fallback, globally disabled plugin, and unsupported plugin read-only metadata. **Done when** only the selected session suppresses Context Compaction work and unsupported process plugins cannot be persisted as per-agent toggles.
4. **Agent and Agent Type UI.** Depends on #2050 Phase B editor/API being merged; #2129 itself depends only on #2050 Phase A storage/routes. Files: `packages/kollabor-webui/frontend/src/components/panels/AgentSettings.tsx` (including its Agent Type editor), `packages/kollabor-webui/frontend/src/api.ts`, and `packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx`. Tests: `packages/kollabor-webui/frontend/tests/agent-mcp-plugins-2129.test.tsx` and `agent-type-mcp-plugins-2129.test.tsx`. Cover null/empty/selected/reset, inherited source, unavailable removal, catalog retry, read-only plugin reason, stale chat launch snapshot, and failed new-chat feedback. **Done when** UI states round-trip through routes and visibly distinguish stored choice, availability, connection status, and captured session state.
5. **Release acceptance.** Test file: the issue-named suites above; no additional test file. Run an engine integration session and Web UI flow under tmux: create global and project agents/types, launch in both workspaces, verify excluded MCP processes never start, force a startup failure and confirm cleanup, edit then attach/reload and compare snapshots, and toggle Context Compaction in two concurrent sessions. Sweep CLI `/mcp` reload/connect/disconnect, engine create/attach/rebuild, MCP catalog/CRUD, Agent Settings, Agent Type editor and session panel. **Done when** the recorded evidence shows the same selection and failure semantics across all surfaces and all required repeated test runs pass.

## Docs and changelog fragment

Update this spec as phases land. The implementation PR that changes user-visible
behavior adds `changes/2129.added.md`; feature PRs do not edit `CHANGELOG.md`.

## Open questions

None. The #2050 Phase B dependency applies only to the UI implementation phase;
engine storage and session behavior can proceed after #2050 Phase A.
