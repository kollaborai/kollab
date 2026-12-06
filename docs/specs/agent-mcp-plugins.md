# Per-Agent MCP Servers and Plugin Settings

Issue: #2129  
Status: Draft  
Owner: Engine + Web UI

## Problem

The approved Agent Settings design (#1677) and Agent Type design (#2050) show
MCP and plugin controls, but the current engine starts MCP servers from shared
configuration and initializes plugins for the whole process. Saving per-agent
values without applying them before discovery would make the controls
misleading.

## Goal and non-goals

Phase 1 lets an agent and its assigned Agent Type select the configured MCP
servers for a new chat. Agent selection takes precedence over type selection;
otherwise the workspace's enabled configured servers are selected. The
selected server definitions are fully resolved and frozen at launch. Discovery
may start only those definitions. Running chats keep the launch snapshot.

Phase 1 does not implement per-agent plugin selection. Agent and Agent Type
plugin controls are not writable and no `plugins` selection field is added by
this phase. The Plugins tab remains visible and read-only, shows the current
process-wide plugin state, and says “Per-agent plugin choice is not built yet.”
Plugin selection is a later phase outline under Open questions.

Manifest-only MCP servers are not in the configured catalog and cannot be
selected per agent. Explicit connect cannot add a server outside the launch
set. `/mcp reload` does not reread agent, type, or shared MCP files. Prompt
rebuild does not change MCP selection or definitions.

## What people see

Agent Settings and Agent Type settings offer MCP modes **Use defaults**
(stored `null`) and **Select specific** (a stored array, including `[]`). The
agent MCP value wins, then the assigned type value, then the workspace's
enabled configured servers. Rows show the server name, configured description
(empty when absent), source, enabled state, selection state, and availability.
When no description is configured, the UI displays the server name as its
title and no description text. Stale stored names remain visible and can be
removed. Catalog errors have an error/retry state and are never shown as an
empty catalog.

The Agent Settings Plugins tab and Agent Type Plugin Defaults group are
read-only. They show which plugins are enabled process-wide and say that
per-agent choice is not built yet; they do not offer toggles or imply that a
plugin can be disabled for one chat.

The session panel keeps configured launch selection separate from live
connection status. It preserves the existing `tools` data for connected MCP
servers and the existing optional `tool_count`/`error` behavior for other
statuses. New-chat errors name unavailable or failed servers and do not leave
a registered session.

## Contract

### Stored fields and precedence

`agent.json` and `type.json` may store `mcp_servers` as `null` or an array of
unique server-name strings. For definition writes, an omitted `mcp_servers`
property remains unchanged, `null` clears the agent override / means no type
default, and an array including `[]` replaces the lower-precedence value.
Effective selection is the agent array, then the assigned type array, then the
workspace's enabled configured catalog. A missing assigned type follows
`agent-types.md`: agent overrides remain effective and, when absent, the
workspace fallback applies; report `type_missing: true`. Corrupt type data is
an error, not a missing-type fallback.

Agent definition writes retain `scope` and `workspace`, #1677 copy-on-write,
unknown-key preservation, validation, and the #2050 locking/scope rules. The
definition API explicitly clears a stored `sections` override when `sections`
is omitted or null. Therefore every MCP UI definition save must include the
currently read `sections` value: send null to keep using type enabled sections,
or send the exact array, including `[]`. This prevents an MCP edit from
silently changing prompt composition. This phase does not change the existing
sections contract or define new concurrent-write behavior.

Type POST accepts optional `mcp_servers`: omitted without `copy_from` means
null; omitted with `copy_from` inherits the source value; supplied null or an
array replaces it. Type PUT is a complete editable body and must include
`mcp_servers`; omission is `400`, null means no type default, and an array
replaces. GET returns `mcp_servers` normalized to null for snapshots without
the field. Restore preserves the snapshot value. Type values are
workspace-independent and may name a server unavailable in some workspaces.
Unrelated edits and restore preserve stale values; an explicit replacement
validates the newly supplied value. Use the existing type route `base_version`
conflict behavior and file-lock ordering in `agent-types.md`.

### Catalog and API shapes

Add `GET /mcp/catalog?workspace=<absolute-folder>`, merging project MCP
configuration over global configuration using runtime precedence. It returns
`{servers:[{name,description,source,enabled,selected_available}],count}`;
`description` is a string, empty when absent, `source` is `project` or
`global`, and `selected_available` means the configured definition resolves
in that workspace. Include valid configured definitions whether enabled or
disabled. Do not execute servers or include manifest-only discoveries. Invalid
workspace returns `400`, unreadable/malformed catalog returns `500`, and
authentication uses the engine's existing `401` middleware. Existing `/mcp`
CRUD behavior remains unchanged.

Agent definition reads retain the stored `mcp_servers` value and add
`effective_mcp_servers` and `unavailable:{mcp_servers:[...]}` for the requested
workspace, alongside the existing definition fields, `type_missing`, and
`layer`. Type GET may accept a workspace query and add the same availability
information; it does not require a workspace to read the stored value.
Unavailable values are reported without silently deleting them.

Session MCP state adds launch selection and names to `GET /sessions/{id}/mcp`.
Keep current `servers` response semantics: connected rows have `status`,
`tool_count`, and `tools`; enabled but disconnected rows have `status` and
`error`; disabled rows have `status` and `error`; `tool_count` and `tools`
remain optional as they are now. Add `launch_selection` (stored array or null
for inherited selection), `launch_servers` (resolved names), and
`live_overrides:{connected:[name],disconnected:[name]}`. Keep
`total_tools`. These shapes expose no commands, environment values, or
credentials.

### Launch, persistence, and live controls

Before starting MCP discovery, resolve the agent definition, assigned Agent
Type snapshot, and workspace-effective configured catalog. Validate the
selected names, then pass immutable resolved definitions and the tri-state
selection into the runtime. Apply the allowlist before configured-server
connection and before local-manifest scanning; no path may perform unrestricted
discovery and filter afterward. An explicit `[]` starts no MCP servers. An
inherited selection captures the workspace's enabled configured definitions
at launch. A selected configured server starts for this session even when its
shared `enabled` value is false; selection does not modify shared config.

The launch snapshot contains the full resolved definition of every selected
server, including command/arguments, environment, transport and server
settings required to reconnect. Store it in daemon-owned persistent session
state and return it through the state RPC used by `EngineSession.adopt`. Engine
restart/adoption reads this snapshot; it never re-resolves edited agent, type,
workspace, or MCP configuration. Attaching to an existing `session_id` does
not merge request or agent values and does not reload MCP.

Because definitions can contain credentials, daemon-owned snapshot storage
must retain the existing private-state file permissions and must not log or
return command, argument, or environment values through engine APIs.

Disconnect may disable a server in the launch set and records it in
`live_overrides.disconnected`. Reconnect is allowed only for a name in
`launch_servers`, uses its frozen launch definition, removes that name from
`disconnected`, and records it in `connected`. A connect request outside
`launch_servers` fails with `409` and
`{"detail":"MCP server '<name>' is outside this session's launch set"}`;
this is the phase 1 rule even if the name currently exists in shared config.
If shared configuration is later changed or the definition is removed, this
session still uses its frozen definition until it ends. `/mcp reload`
reconnects the launch set minus live disconnects plus live connects (the latter
is necessarily a subset of the launch set), using frozen definitions only.
Adoption restores both the launch snapshot and live overrides. Prompt rebuild
changes neither.

An unknown or unavailable selected name fails before daemon creation with
`409` and `{"detail":"MCP servers unavailable: <names>"}`. A caller-supplied
`CreateSessionRequest.mcp_servers` name must be a subset of the resolved set;
otherwise return `400` before spawn. A selected server connection failure
after spawn returns `503` with
`{"detail":"MCP startup failed: <names>"}`, shuts down the daemon, releases
the reserved session ID, and removes owner/persistence records. A successful
MCP connection that returns zero tools is still a successful connection; its
status is `connected`, with `tool_count: 0` and `tools: []`. This phase selects
servers, not individual tool/resource/prompt capabilities.

### Engine and direct CLI paths

The engine path resolves selection before `EngineSession.initialize` spawns a
daemon. Owners include `packages/kollabor-engine/src/kollabor_engine/routes/sessions.py`,
`session.py`, `daemon_pool.py`, and the daemon spawn/state persistence and RPC
paths in `packages/kollabor-agent/src/kollabor_agent/process_manager.py`,
`kollabor/daemon.py`, and `kollabor/state/handlers.py`, `local.py`, and
`remote.py`. The MCP runtime owner is
`packages/kollabor-agent/src/kollabor_agent/mcp_integration.py` and its
discovery/native-tool integration. On attach and reload, the engine obtains
the daemon snapshot instead of resolving configuration again.

Direct interactive CLI startup must use the same agent/type selection before
MCP discovery. It must install the frozen configured set on the runtime before
`MCPIntegration.discover_mcp_servers` can scan manifests or connect configured
servers, and `/mcp reload` must retain that set. Owners include
`kollabor/application.py` (agent selection in `__init__` and
`load_default_agent`), `kollabor/llm/llm_coordinator.py` (`initialize` and
`_background_mcp_discovery`), `packages/kollabor-agent/src/kollabor_agent/mcp_integration.py`,
and `kollabor/commands/mcp_command.py`. Both runtime paths obey the same
catalog, allowlist, and no-tools behavior; neither can fall back to unrestricted
discovery.

### Failure modes

- Invalid workspace or malformed request: `400`; no partial write.
- Unknown type: `400`; missing agent: `404`; storage/serialization failure:
  `500`, using the existing `{"detail":"..."}` engine error shape.
- Malformed or unreadable configured MCP catalog: `500`; do not present it as
  an empty catalog.
- Stale stored MCP name: keep it visible and removable; new-chat launch returns
  `409` naming unavailable names.
- Caller-supplied MCP name outside the resolved selection: `400` before spawn.
- A live connect for a server outside the launch set: `409` with the named
  outside-launch-set error above, even if currently configured.
- A selected MCP process fails to connect: `503`; clean up daemon and session
  ownership/persistence. Zero tools after a successful connection is allowed.
- Missing assigned type: use the #2050 missing-type fallback and preserve agent
  MCP selection; corrupt type data returns `500`.
- Attach/adoption or reload cannot read daemon launch state: fail the operation;
  never resolve current configuration as a replacement snapshot.
- Path traversal, unsafe names, or lock/write failure: follow the existing
  `agent-definition-api.md` and `agent-types.md` validation and atomic-write
  behavior; do not partially publish a definition or type.

## Scenarios

- If agent and type `mcp_servers` are null, launch captures enabled configured
  definitions from the workspace catalog.
- If agent `mcp_servers` is `[]`, no server connects, even when the type and
  workspace have enabled servers.
- If a selected name exists in shared config but its definition changes after
  launch, reconnect and reload use the frozen launch definition.
- If a user connects a configured server excluded at launch, the route returns
  the named `409` and starts no process.
- If a project-only type default is read in another workspace, its name is
  shown unavailable; unrelated writes preserve it and launch there returns
  `409` naming it.
- If a type folder is missing, the agent override remains effective and the
  normal workspace fallback is used only when the agent has no override.
  Corrupt type data returns `500`.
- If an MCP UI save is made for an agent with `sections: []`, it sends that
  empty array and preserves the exact prompt override.
- If a connected server returns no tools, launch succeeds and its MCP status
  reports connected with an empty tools list.
- If the engine reattaches after agent/type/config edits, the daemon's original
  launch definition and live overrides are restored.
- If the Plugins tab or Plugin Defaults group is opened, it shows process-wide
  state and the explicit read-only explanation; no per-agent plugin setting is
  read or written.

## Decisions

- **MCP selection — #2129 and #2050 contracts:** `mcp_servers` is null or an
  exact array. Agent overrides type; type overrides workspace-enabled
  definitions. Empty array means none. Type values are workspace-independent;
  availability is resolved for a requested workspace.
- **Sections on definition writes — #1677/#2050 contracts:** omitted/null
  `sections` clears the override. MCP UI saves must round-trip the current
  section value; this spec does not alter the canonical sections rule.
- **Launch freeze and live connect — round-three lead direction:** freeze the
  full resolved definitions for the selected set. Live connect cannot enlarge
  that set and fails with a named `409`. Reload uses only frozen definitions.
- **No-tools result — current MCP behavior:** successful connection is
  independent of whether the server advertises tools; zero tools is accepted
  and explicitly reported.
- **Plugins — round-three lead direction:** the first phase exposes a read-only
  tab only. Per-agent plugin selection moves to a later phase because current
  plugin instances, commands, tags, services, and mutable state are not yet
  session-isolated.

## Test plan

No tests are run for this specification-only change. Before each implementation
phase, add and first run the named test file red. In PR CI, run every changed
Python test file in required suites 20 times as required by `AGENTS.md`.

1. **MCP fields and catalog.** Files:
   `packages/kollabor-engine/src/kollabor_engine/routes/mcp.py`,
   `packages/kollabor-engine/src/kollabor_engine/routes/agents.py`,
   `packages/kollabor-engine/src/kollabor_engine/routes/agent_types.py`,
   `packages/kollabor-agent/src/kollabor_agent/agent_types.py`,
   `packages/kollabor-webui/frontend/src/api.ts`, and
   `packages/kollabor-webui/frontend/src/components/panels/AgentSettings.tsx`.
   Test: `tests/unit/test_issue_2129_mcp_routes.py`. Cover null,
   omitted, empty and selected values; catalog precedence/source/description;
   stale values; copy, full PUT, restore; missing type with and without an
   agent override; corrupt type with and without an agent override; `sections`
   round-trip including null, nonempty and empty; and error shapes. **Done
   when** API and client round-trips preserve the existing #1677/#2050
   contracts and resolve availability for the requested workspace.
2. **MCP launch and recovery.** Files:
   `packages/kollabor-engine/src/kollabor_engine/routes/sessions.py`,
   `packages/kollabor-engine/src/kollabor_engine/session.py`,
   `packages/kollabor-engine/src/kollabor_engine/daemon_pool.py`,
   `packages/kollabor-agent/src/kollabor_agent/process_manager.py`,
   `packages/kollabor-agent/src/kollabor_agent/mcp_integration.py`,
   `packages/kollabor-agent/src/kollabor_agent/native_tools_handler.py`,
   `kollabor/daemon.py`, `kollabor/state/handlers.py`,
   `kollabor/state/local.py`, `kollabor/state/remote.py`,
   `kollabor/application.py`, `kollabor/llm/llm_coordinator.py`, and
   `kollabor/commands/mcp_command.py`. Test:
   `tests/unit/test_issue_2129_mcp_sessions.py`. Cover empty and
   inherited selection, selected disabled server, configured vs manifest
   discovery, pre-spawn validation, zero-tools success, startup-failure
   cleanup, excluded live connect, disconnect/reconnect, changed/removed
   shared definition, reload, attach, engine re-adoption, and direct CLI
   discovery/reload. **Done when** both engine and direct CLI start only the
   frozen selection, excluded names never start, failed launches leave no
   session ownership, and adoption restores launch definitions and overrides.
3. **Web UI.** Depends on #2050 Phase B editor/API. Files:
   `packages/kollabor-webui/frontend/src/components/panels/AgentSettings.tsx`,
   `packages/kollabor-webui/frontend/src/api.ts`, and
   `packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx`,
   and the existing read-only plugin status in
   `packages/kollabor-engine/src/kollabor_engine/routes/plugins.py`.
   Test: `packages/kollabor-webui/frontend/tests/agent-mcp-plugins-2129.test.tsx`.
   Cover MCP null/empty/selected/reset, source and unavailable values, catalog
   retry, `sections` preservation, failed launch feedback, frozen session
   display, and a read-only Plugins tab and Plugin Defaults group with no write
   control. **Done when**
   UI state round-trips through routes and distinguishes stored selection,
   availability, connection status, and launch snapshot; plugin selection is
   visibly unavailable for editing.
4. **Acceptance gate (not an implementation phase).** Evidence owners are the
   engine integration session and Web UI flow; no additional code files or
   test file. Run under tmux after implementation: create global/project
   agents and types; launch in both workspaces; confirm excluded MCP processes
   never start; force a connection failure and confirm cleanup; edit then
   attach/reload and compare snapshots; verify direct CLI startup and reload;
   verify the Plugins tab is read-only. Sweep engine create/attach/rebuild,
   `/mcp` catalog/CRUD/connect/disconnect/reload, Agent Settings, Agent Type
   editor, and session panel. **Done when** recorded evidence shows the same
   MCP selection/failure semantics in engine and direct CLI and confirms no
   per-agent plugin toggle is presented as functional.

## Docs and changelog fragment

Update this spec as implementation phases land. The implementation PR that
changes user-visible behavior adds `changes/2129.added.md`; feature PRs do not
edit `CHANGELOG.md`.

## Open questions

- **Later plugin phase:** which plugin features can be made session-aware across
  hook callbacks, slash commands, model tags, background tasks, and mutable
  state? What session context and state isolation contract will they use?
- **Later plugin phase:** how should unavailable, removed, or process-disabled
  plugin selections behave at type save, agent save, launch, attach, and
  restore? What values may workspace-independent Agent Types store?
- **Later plugin phase:** what catalog fields and read-only reasons should be
  exposed, and how should current process-wide plugin status be represented in
  Agent Settings and Agent Type settings?
