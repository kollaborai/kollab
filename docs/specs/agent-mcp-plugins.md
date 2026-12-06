# Per-Agent MCP Servers and Plugin Settings

Issue: #2129  
Status: Draft  
Owner: Engine + Web UI

## Problem

Agent Settings and Agent Type designs expose MCP server and plugin choices, but the engine has no effective per-agent contract for them. MCP definitions and plugin configuration are currently shared across sessions.

## Goal and non-goals

Let an agent definition choose the MCP servers and session-scoped plugin features a new chat starts with, with defaults from its assigned Agent Type. The agent field wins over the type default, as for tools and skills. Running chats keep their launch-time settings until restart.

Here, per-agent plugin settings mean the set of plugin IDs enabled for that agent's session. Plugin instances, hooks, services, global enablement, and arbitrary plugin configuration remain process-wide; a plugin must honor session context for its session-level feature to vary by agent. No plugin reload, separate process per agent, or general plugin sandbox is specified.

## What people see

Agent Settings adds `MCP Servers` and `Plugins` tabs to select server names and per-session plugin IDs. The Agent Type editor adds `MCP Servers` and `Plugin Defaults` groups. Both show catalog-backed choices. The UI marks a running chat as using its launch-time settings after an edit. Existing global plugin enablement and plugin value editors remain in their current settings surfaces.

The approved prototype has tabs `mcp-servers` and `plugins` with selectable rows (`AgentSettings.tsx:18-36,538-541`) and Agent Type Defaults groups (`AgentSettings.tsx:473-483`; file at `git show 02c627a26:packages/kollabor-webui/frontend/src/proto/AgentSettings.tsx`). The controls are backed by `agent.json.mcp_servers`, `agent.json.plugins`, and the corresponding `type.json` fields. Show no unbacked control.

## Contract

### Current behavior and research

- MCPIntegration reads workspace `.kollab/mcp` before global config directories and loads the `servers` map from `mcp_settings.json`; local entries override global entries (`packages/kollabor-agent/src/kollabor_agent/mcp_integration.py:768-808,900-933`). Engine CRUD uses global `~/.kollab/mcp/mcp_settings.json` (`packages/kollabor-engine/src/kollabor_engine/routes/mcp.py:27-29,93-110`).
- Session creation reads `agent.json.mcp_servers`, appends them to request names, and passes the list to `EngineSession` (`packages/kollabor-engine/src/kollabor_engine/routes/sessions.py:286-307,360-365,493-500`). Non-empty lists are enabled; empty lists do not apply an allowlist, and unknown names are skipped (`packages/kollabor-engine/src/kollabor_engine/session.py:384-397,655-677`). `/mcp` edits shared config and reloads the current runtime (`kollabor/commands/mcp_command.py:561-605,745-752`). The session panel row opens status and connect/disconnect controls (`packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx:669-677,760-775,907-919`).
- Plugin discovery loads classes from the process plugin directory (`packages/kollabor-plugins/src/kollabor_plugins/discovery.py:316-380,472-498`). Factory enablement is `plugins.<id>.enabled`, and enabled classes are instantiated and initialized at app startup (`packages/kollabor-plugins/src/kollabor_plugins/factory.py:100-125,186-204`; `packages/kollabor-plugins/src/kollabor_plugins/base.py:63-95`). Built-in values use global config; package values live in `~/.kollab/plugin-data/<id>/values.json` (`packages/kollabor-engine/src/kollabor_engine/routes/plugins.py:345-417`; `packages/kollabor-plugins/src/kollabor_plugins/settings.py:94-148,191-231`).
- The approved prototype presents both tabs and both type-default groups as selectable rows (`AgentSettings.tsx:18-36,473-483,526-541`; see the `git show` path above).

### Fields and resolution

`agent.json` may contain `mcp_servers` and `plugins`, each null/omitted or an array of unique strings. Null/omitted means no agent override; `[]` selects none; a non-empty array selects exactly those names. `mcp_servers` contains configured server names; `plugins` contains plugin IDs eligible for this session. This follows the agent-over-type rule for `tools` and `skills` (#1677 `docs/specs/agent-definition-api.md:44-56`; #2050 `docs/specs/agent-types.md:31,67`).

`type.json` may contain nullable `mcp_servers` and `plugins` default arrays. Missing/null means no type default; `[]` means select none. New types default both fields to null. Use these field names, not `default_mcp_servers` or `default_plugins`; their location makes them type defaults.

Resolve each field independently: agent array, else type array, else today's workspace/process behavior. If neither value is set, MCP uses the workspace's currently enabled effective definitions; plugins retain globally enabled process behavior. Caller-supplied session MCP names remain additive. An explicit MCP selection, including `[]`, is an allowlist and excludes other enabled workspace servers. Reject duplicates on writes.

The plugin list gates only session-aware features that consult session context. It does not unload a plugin or disable process hooks, services, global `plugins.<id>.enabled`, or arbitrary plugin setting values. Those cannot vary by agent in the shared process; plugins without session-aware behavior retain process-wide behavior. The UI must state this limit and cannot claim it disables process lifecycle.

### Routes, validation, and session snapshot

Extend `GET /agents/bundles/{name}` with stored `mcp_servers` and `plugins` (null without an override) and effective values when a type is assigned. Extend `PUT /agents/bundles/{name}/definition` to merge either field, preserve omitted and unknown metadata, and treat explicit null as clearing the override; arrays including `[]` store the exact selection. Keep #1677 `scope`, `workspace`, bundled copy-on-write, and type-lock-before-definition-lock rules. Validate agent overrides against the assigned type before publishing.

Extend Agent Type create/read/update/restore routes and snapshots with both fields. GET normalizes missing old-snapshot fields to null. Create without `copy_from` defaults them to null; with `copy_from`, omitted fields inherit and supplied fields replace. PUT null means no type default. Keep #2050 version checks, immutable snapshots, atomic publish, and per-type lock.

Validate list shape, strings, duplicates, and unknown MCP server/plugin names before writing; return `400` without mutation. Resolve MCP names from the requested workspace's effective local-over-global definitions and plugin IDs from the engine plugin catalog. Do not silently accept unknown names. Other errors follow existing conventions: missing agent/type `404`, stale type version `409`, storage/read failure `500`.

At session start, resolve the definition and one type snapshot under the type lock, then pass immutable effective selections to the session. Start exactly the resolved MCP allowlist; when both values are absent, preserve today's enabled workspace set. Capture plugin IDs in session context for session-aware consumers. An edit never mutates a running chat's captured lists. Show: “Changes apply to new chats. This chat keeps the settings it started with; restart it to use these changes.”

## Scenarios

- Agent list (including `[]`) wins; otherwise a type list (including `[]`) wins; otherwise current workspace/process behavior applies.
- An explicit MCP list starts only its configured names; unknown names fail before save or start.
- A session-aware plugin feature can vary by agent; process-wide hooks/services and global setting values cannot.
- Edits during a chat leave its launch snapshot in place until restart, and the UI explains this.

## Failure modes

- Invalid shape, non-string entry, duplicate, or unknown name: `400`, no write.
- Unknown type/section on definition update: `400`, no partial metadata write; stale type `base_version`: `409`, current snapshot intact.
- Missing/corrupt type data or unreadable MCP/plugin catalog: return an error; do not widen access or silently use an empty set.
- Server removed between save and launch: fail with a clear unavailable-server error; do not start a wider set.
- Plugin removed or globally disabled before launch: report it unavailable and omit it from session participation; do not install or enable it.
- Publish failure: `500`, clean temporary state when possible, keep prior data usable.
- Edit after launch: keep the current snapshot and report restart is required.

## Decisions

- Field names are `mcp_servers` and `plugins` in agent and type data, matching the existing agent MCP key and prototype rows.
- Null/omitted means inherit; `[]` means none, preserving an explicit off state.
- Explicit MCP lists are exact allowlists so an empty choice can exclude workspace defaults.
- Plugin selection means session participation only; process lifecycle and arbitrary config remain process-wide because plugins initialize once per process.
- Validate against current catalogs and reject stale names instead of silently widening runtime behavior.
- Snapshot at start and require restart after edits, following #1677.

## Test plan

No tests are run for this specification-only change. Add red-first tests before each phase:

1. **Engine storage and routes.** Files: `packages/kollabor-agent/src/kollabor_agent/agent_types.py`, `packages/kollabor-engine/src/kollabor_engine/routes/agents.py`, `packages/kollabor-engine/src/kollabor_engine/routes/agent_types.py`. Test: `packages/kollabor-engine/tests/test_issue_2129_agent_mcp_plugins_routes.py`. Done when nullable fields round-trip through snapshots and scoped definition routes with validation and copy-on-write.
2. **Session start.** Files: `packages/kollabor-engine/src/kollabor_engine/routes/sessions.py`, `packages/kollabor-engine/src/kollabor_engine/session.py`, MCP/plugin session context wiring. Test: `packages/kollabor-engine/tests/test_issue_2129_agent_mcp_plugins_sessions.py`. Done when precedence, exact MCP selection, fallback, and immutable running snapshots pass.
3. **Agent Settings tabs.** Files: `packages/kollabor-webui/frontend/src/components/panels/AgentSettings.tsx`, `packages/kollabor-webui/frontend/src/api.ts`, session launch-time status UI. Test: `packages/kollabor-webui/frontend/tests/agent-mcp-plugins-2129.test.tsx`. Done when tabs edit/display engine-backed values and explain restart behavior.
4. **Agent Type editor groups.** Files: Agent Type editor component and `packages/kollabor-webui/frontend/src/api.ts`. Test: `packages/kollabor-webui/frontend/tests/agent-type-mcp-plugins-2129.test.tsx`. Done when groups save, load, restore, and show catalog-backed choices.

## Docs and changelog fragment

Update this spec as phases land; add `changes/2129.feature.md` in the implementation PR. Feature PRs do not edit `CHANGELOG.md`.

## Open questions

### Questions with defaults

- **Should `plugins` name process plugins or session-aware features?** Default: store process plugin IDs, apply them only to session-aware behavior, and make no claim that shared hooks/services are disabled.
- **Does empty MCP selection inherit workspace servers?** Default: no; empty selects none and null/omitted inherits.
- **Do caller MCP names override agent/type values?** Default: remain additive, preserving the current request contract.
- **Are unknown plugin IDs preserved like unknown tools/skills?** Default: reject, because the UI selects from the current catalog and validation is required.
- **Can arbitrary plugin values vary per agent?** Default: no; current storage and initialization are process-wide. A session-aware setting API would need its own schema and runtime contract.
