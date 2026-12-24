# Agent Settings: Tools

Issue: #2112 (part of #1677)
Status: Implemented
Owner: Web UI and Engine

## Problem
An agent's tools are set only by editing `tools` in its `agent.json`. The approved design (`proto/mockups-1681` at `02c627a26`, `src/proto/AgentSettings.tsx`) has a Tools tab with All Tools / Selected Tools and a list of tools. The engine has no route that lists the tool names an agent can be given, and `GET /agents/bundles/{name}` reports a missing `tools` key as `[]`, which the runtime reads as "every tool" while `[]` in the file means "no tools".

## Goal and non-goals
Add an engine route that lists the built-in tools, make the definition route report a missing `tools` key truthfully, and add the design's Tools tab to Agent Settings.

Non-goals: MCP server tools and the MCP Servers tab; plugin-registered tools; reloading a running chat's tools (same gap as #2110); per-run tool scopes.

## What people see
- A `Tools` tab with the design's icon (`BriefcaseFilled`). The design's order is Appearance, Session, System Prompt, Agent Type, Tools, Skills, MCP Servers, Plugins; System Prompt and Agent Type are not built, so on main it reads Appearance, Session, Tools, Skills.
- The design's header line `Choose which tools {name} can use in this workspace.`, where `{name}` is the dialog's display name for the agent, then the design's segmented control `All Tools` / `Selected Tools` (`segmentedTrack`, `segmentedItem` as in the design).
- All Tools: the design's line `All available tools are enabled for this agent.`
- Selected Tools: the design's `ChoiceList` of `SelectableRow`s, one per registered built-in tool: icon `BriefcaseFilled` (the tab's icon) for every row, title = the canonical `ToolDefinition.name`, detail = the first non-empty line of its description, trimmed (empty when the description is empty), `aria-pressed` = that canonical name is in the list. Rows in the order the route returns (by name).
- Loading, empty and error states as the Skills tab has them (`MetaballLoader`; `No tools found.`; `role="alert"` error line). The design draws none of these states; they are additions, as in Skills.

## Contract
- New `GET /tools` (engine, `routes/agents.py` beside `/skills`): `{tools: [{name, description, category}], count}` from `kollabor_agent.tool_registry.get_registry().list()`, sorted by name: every registered definition, including ones not exposed as native schemas (`expose_native`) or hidden when `kollabor.tool_registry.use_registry` is off, because a bundle list matches names, not what is advertised. No workspace parameter: the registry does not depend on a folder.
- `GET /agents/bundles/{name}`: `tools` is `null` when `agent.json` has no `tools` key, the list otherwise. Today the route defaults a missing key to `[]` and rejects anything that is not a list, so both the default and the validation change; a present `tools` must still be a list of strings (500 otherwise). No web UI code reads `definition.tools` today (`AgentSkills.tsx` reads only `skills`). `skills` is unchanged. `docs/specs/agent-definition-api.md` and the `AgentDefinition` type in `api.ts` (`tools: string[] | null`) follow.
- New `api.listTools()` in `api.ts`.
- Save: existing `PUT /agents/bundles/{agent}/definition` with `{tools, scope: "project", workspace}`.
- Runtime meaning (`packages/kollabor-agent/src/kollabor_agent/runtime.py` `get_agent_tool_scope`): `tools` absent or containing `"*"` anywhere = every tool; a list = only those names. The registry matches canonical names (`get_for_bundle`); the executor also accepts native underscore names and XML tags, so other forms may already sit in a hand-written list. Under a list, enabled and connected MCP server tools stay available only when the list holds `mcp`, `mcp-tool` or their own names (`packages/kollabor-agent/src/kollabor_agent/mcp_integration.py` around line 1790).
- Files: `routes/agents.py`, `docs/specs/agent-definition-api.md`, `api.ts`, `AgentSettings.tsx`, new `AgentTools.tsx`, `PanelHost.tsx`. The save queue in `AgentSkills.tsx` (serial saves; re-read after a failure only when no later save is queued) moves into one shared hook used by both tabs.

## Scenarios
- If `tools` is `null` or contains `"*"`, then the tab shows All Tools.
- If `tools` is a list without `"*"`, then the tab shows Selected Tools with those names on.
- If the user picks Selected Tools from All Tools, then it saves every canonical name `/tools` returned plus `mcp-tool`, so every built-in tool and every enabled, connected MCP tool stays available until a row is turned off. Plugin tools follow their own registration and are outside this list.
- If the user picks All Tools, then it saves `["*"]`.
- If a row is turned off or on, then it saves the list with that canonical name removed or added; every other string already in the list (`mcp`, `mcp-tool`, `mcp:<server>:<tool>`, native underscore names, XML tag names, unknown names) is kept on every save, untouched.
- If the list holds a non-canonical form of a tool (for example `file_read`), then that tool's row reads off, because rows match canonical names only, and the alias is still kept on save.
- If every row is off, then the saved list keeps only the kept names; the agent has no built-in tools.
- If the target session has no `agent` or no `workspace`, then the tab is not listed and a stored `tools` tab falls back to Session.
- If clicks or mode changes come quickly, then saves run one at a time in order, each sending the full list as of its click; a failed save re-reads only when no later save is queued.
- If the target changes while a save is pending, then its result applies only while the tab still shows the same agent and workspace.
- If the agent's chat is running, then it keeps the tools it started with (#2110 covers reloading).

## Failure modes
- `/tools` fails (network or 5xx): no rows, error line; nothing saved.
- Bundle not found (404) or bad `agent.json` (500): error line, no mode control.
- Workspace invalid (400): error line with the engine's `detail`.
- Save fails: re-read (when no later save is queued), server state shown, error line.
- Empty registry: `No tools found.` under Selected Tools.
- `tools` holds a non-string or is not a list: the definition route's existing 500.

## Decisions
- `mcp-tool` is added when switching to Selected Tools (lead): MCP access belongs to the MCP Servers tab, so the Tools tab never takes it away by accident.
- One icon for every row (lead): the design's per-tool icons and plain-word titles are mock data for four tools; the registry has 73 tools with canonical names and no icons.
- The design's copy `All available tools are enabled for this agent.` is kept as written (lead): under All Tools the agent gets every registered tool and every enabled MCP tool.
- `GET /tools` lists only the engine's built-in registry (lead): plugin tools register inside session daemons, not the engine.
- One shared save hook for Skills and Tools (lead, steering rule on copies).
- Missing `tools` reported as `null` (lead): `[]` already means "no tools" to the runtime.

## Test plan
Red first, each committed alone before its fix:
- `packages/kollabor-engine/tests/test_issue_2112_tools_route.py` (beside `test_issue_1677_agent_definition_routes.py`, same patterns): `/tools` lists `file-read` with its category; the bundle route returns `tools: null` for an `agent.json` without `tools` and the list when present.
- `packages/kollabor-webui/frontend/tests/agent-settings-tools-2112.test.tsx`: every scenario above a unit test can reach.
Then the frontend checks (tsc, full vitest, node tests, e2e runner, build), the engine package tests, ruff, and a screen check at 1280, 820 and 390 beside the design.

## Docs and changelog fragment
`changes/2112.added.md`; this spec at `docs/specs/agent-settings-tools.md`; `docs/specs/agent-definition-api.md` updated for `tools: null` and `GET /tools`.

## Open questions
None.
