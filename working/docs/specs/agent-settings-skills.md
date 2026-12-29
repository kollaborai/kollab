# Agent Settings: Skills

Issue: #2109 (part of #1677)  
Status: Draft  
Owner: Web UI

## Problem
An agent's skills are set only by editing its `agent.json` by hand or with `/skill default` in the terminal. The Agent Settings dialog (#1946) has Appearance and Session; the approved design (`proto/mockups-1681` at `02c627a26`, `src/proto/AgentSettings.tsx`) adds a Skills tab that the web UI does not have.

## Goal and non-goals
Add the design's Skills tab to Agent Settings. It lists the skills in the library and saves which bundled skills the agent's definition assigns. Skills the user added (global `~/.kollab/skills/` or project `.kollab/skills/`) go to every agent whatever `skills` says (`SkillLibrary.get_skills_for_agent`, `agent_manager.py`), so their rows read assigned and cannot be turned off.

Non-goals: System Prompt, Agent Type, Tools, MCP Servers and Plugins tabs (later parts of #1677; Agent Types is #2050); `default_skills`; skill activation inside a running chat; any engine change.

## What people see
- A Skills tab in Agent Settings: label `Skills`, icon `LampChargeFilled`, as in the design. The design puts it after Tools; System Prompt, Agent Type and Tools are not built yet, so it sits right after Session.
- The body is the design's `ChoiceList`: one shaded block (`rounded-xl bg-white/[0.035] p-1`) of `SelectableRow` buttons. Each row: icon `LampChargeFilled` (skills carry no icon of their own), title = the skill's `name` as written, detail = its `description`, `aria-pressed` = assigned. Rows come in the order `/skills` returns (by name). Markup and classes are copied from the design file.
- A row whose `layer` is `global` or `project` is `aria-pressed="true"` and `disabled`, with `disabled:cursor-default disabled:hover:bg-transparent` added so it does not look clickable. No copy is added for it.
- Clicking a row flips it at once and saves.
- While the first read is pending: `MetaballLoader`, as `SchedulesPanel.tsx` uses it.
- No skills in the library: `No skills found.` in the design's muted line style (`text-muted-foreground flex-1 px-4 py-5 text-sm sm:px-6`).
- A failed read or save: the error text in `<p role="alert" className="text-destructive text-sm break-words">` above the list, the pattern `PanelHost.tsx` already uses.

## Contract
- Target: the dialog's target session (`session.agent`, `session.workspace`), never the active chat.
- Rows: `api.listSkills(workspace)` -> `GET /skills?workspace=` -> `{skills: [{name, description, layer}]}`.
- Assigned set: `api.getAgentDefinition(agent, workspace)` -> `GET /agents/bundles/{agent}?workspace=` -> `skills: string[]`.
- Save: `api.updateAgentDefinition(agent, {skills, scope: "project", workspace})` -> `PUT /agents/bundles/{agent}/definition`. The engine copies a bundled or global definition into `<workspace>/.kollab/agents/<agent>/` on the first write and merges only `skills`.
- Files: `components/panels/AgentSettings.tsx` (tab list), a new `components/panels/AgentSkills.tsx` (the tab body), `components/panels/PanelHost.tsx` (render it for `skills`). No `api.ts` change: the client methods exist.

## Scenarios
- If the target session has an `agent` and a `workspace`, then the Skills tab shows; if either is empty, the tab is not listed and a stored `skills` tab falls back to Session. The tab never calls the routes without a workspace (an empty one means the engine's own folder, which may be another project).
- If `skills` is exactly `["*"]`, then every row reads assigned; turning a bundled row off saves every bundled row's name except that one; turning rows back on saves the explicit list, never `"*"`.
- If `skills` holds `"*"` beside other names (for example `["*", "tdd"]`), then the runtime treats `"*"` as an unknown name, so the tab does too: only the named rows read assigned and `"*"` is kept on save.
- If a skill's `layer` is `global` or `project`, then its row reads assigned and is locked, and saves never add or remove its name.
- If a project or global skill has the same name as a bundled one, then `/skills` returns one row with the later layer, so the row is locked; the runtime also gives that skill to every agent.
- If `skills` holds a name the library does not list, then it stays in every saved list and no row shows it.
- If two rows are clicked quickly, then both flip at once and the saves run one at a time in click order, each sending the full list as of its click.
- If a save fails, then the tab re-reads the definition, shows the server's assigned set and shows the error; later clicks still save.
- If the agent's chat is not running but the engine is up, then the tab works the same: it edits the definition on disk. If the engine is unreachable, then the reads fail and the error line shows.
- If the agent's chat is running, then that chat keeps the skill list it started with; the next chat of that agent in this folder gets the saved list. No copy is added for this (the design has none).
- If the definition was bundled or global, then the first save copies it into the project (the engine copies whenever the project folder has no `system_prompt.md` for the agent) and later reads return `layer: "project"`.

## Failure modes
- Bundle not found (404): no rows, the error line shows `detail`.
- Bad `agent.json` (500, e.g. skills not a list): no rows, error line.
- The workspace is missing, not a folder or outside the allowed roots (400): no rows, error line with the engine's `detail`.
- `/skills` itself fails (network or 5xx): no rows, error line; nothing is saved. Unreadable skill folders are skipped by the engine and simply do not show.
- Save fails (400/500/network): re-read, server state shown, error line.
- Dialog closes, or its target session, agent or workspace changes, while a save is pending: the save completes for the agent and workspace it was clicked for; its result and any error are applied only while the tab still shows that same agent and workspace.
- Empty library: `No skills found.`, nothing to save.

## Decisions
- Project scope only (lead, from the design): the dialog is opened for an agent in one folder; a global write would change every project's agent.
- Title is the skill's `name`, not a Title Case rewrite (lead): it is the name `/skill` uses, and word rewrites break acronyms.
- No running-chat reload (lead): no engine route reloads a session's agent; adding one is engine scope. Filed as #2110.
- User-added skills locked on (lead): the runtime gives them to every agent; a toggle for them would show a state the runtime ignores. Changing that runtime rule is out of scope.
- One icon for every row (lead): the design's per-skill icons are mock data; skills have no icon field.

## Test plan
Red first, committed alone: `packages/kollabor-webui/frontend/tests/agent-settings-skills-2109.test.tsx` covering the tab entry and fallback, rows and assigned set, the PUT body, exact and mixed `"*"`, unknown names kept, locked user-added rows, ordered saves, stale-target results ignored, failure re-read and alert, empty library. Then `npx tsc --noEmit`, full `npx vitest run`, node tests, `vite build`, control inventory refreshed. Live proof on a real engine: toggle a skill, read `<workspace>/.kollab/agents/<agent>/agent.json`, start a new chat and run `/skill list`. Screens at 1280, 820 and 390 beside the design build; sibling tabs (Appearance, Session) re-shot.

## Docs and changelog fragment
`changes/2109.added.md`. This spec at `docs/specs/agent-settings-skills.md`.

## Open questions
None.
