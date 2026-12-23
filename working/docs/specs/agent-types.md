# Agent Types

Issue: #2050  
Status: Accepted (Phase A in progress)  
Owner: Engine + Web UI

Current-code references below identify fetched `origin/main` at `7a3c20b9d13a009c0c54a991e7ddb1abdd1fbfcf`.

## Problem

The Settings prototype shows named shared agent types, reusable prompt sections, per-agent assignment, and type defaults, but the current engine has no type entity, assignment, or shared-section composition contract. Current agent directories hold one agent's prompt and optional metadata; existing `_base` prompt includes share files by path rather than by named type (`packages/kollabor-agent/src/kollabor_agent/agent_manager.py:549-558`, `packages/kollabor-ai/src/kollabor_ai/prompt_renderer.py:1195-1263`).

## Goal and non-goals

Define all-project Agent Types, assignment, section composition, defaults, version history, and engine routes needed by Settings. Untyped prompt construction remains byte-for-byte identical; no bundle migration ships. Bundled agent roles are read as built-in types (#2972).

Per-agent MCP servers and plugins are a later phase, tracked in #2129. This spec does not add project-scoped types or change existing agent include resolution. Delete is out of scope: the prototype has no delete control, and adding one requires new product wording and behavior for approval. A type folder removed by hand is handled as a missing type below.

## What people see

Settings provides an Agent Types area with a list, New Agent Type, edit, versions, and restore. The list shows name, description, and the count of definitions, live sessions, and team seats using each type. Agent Settings can assign a type, create a type from an existing one for this agent, or apply edits to the shared type. Its System Prompt view shows the agent's Role Prompt and the assigned type's sections with per-agent Add/Remove controls. These labels and flows follow the approved prototype (`AgentSettings.tsx:123-185, 187-229, 287-322, 331-390, 392-441, 443-463`).

## Contract

### Storage and composition

Types live at `~/.kollab/agent-types/<slug>/`. Each type has immutable snapshots at `versions/<n>/{type.json,sections/}` and a `current` file containing the current version number. The `current` file is replaced by writing a temporary sibling, fsyncing it, and renaming it atomically. A reader reads `current` once and then reads all type metadata and sections from that version directory. Keep the latest 20 version directories; prune older directories only after a successful publish. The shared config directory is the existing global user root (`packages/kollabor-config/src/kollabor_config/config_utils.py:430-487, 798-804, 1143-1175`). No bundled types are seeded.

Bundled role types (#2972): a bundled agent role (`bundles/agents/<slug>/` with a `system_prompt.md`, skipping `_base`, `_shared`, `system`, hidden folders, and non-identifier names) is a built-in type the store overlays. Its slug is the folder name, `name` is `agent.json` `display_name` (falling back to the slug), `description` is `agent.json` `description` (falling back to empty), `tools`/`skills` are `agent.json` `tools`/`skills` (falling back to `["*"]` and `[]`), `version` is `1`, `updated_at` is the `system_prompt.md` mtime, and it has no shared sections. Built-ins are read at request time and never copied into `~/.kollab/agent-types/`, so a later bundled prompt or metadata update is picked up without shadowing (#1303). A user type with the same slug overlays the built-in in list, get, versions, and resolution. `POST /agent-types` skips a slug a built-in already uses (suffix `-2`, `-3`, ...). Saving or restoring a built-in slug materializes the built-in as user version 1 under the root lock, then writes the new version, so an edit is an explicit override. Built-in-only slugs have no user folder to lock: assignment, `GET /agents/bundles/{name}`, and session resolution read them without a per-type lock.

`type.json` stores `name`, `description`, integer `version`, UTC `updated_at`, ordered section IDs, enabled section IDs, and default `tools` and `skills`. Each section requires a base `sections/<id>.md` with exactly one string `title` YAML frontmatter field. Parse the body verbatim after the closing frontmatter delimiter; later `---` lines are body text. A provider variant `sections/<id>@<provider>.md` replaces only the body and uses the base title. Provider-only sections are invalid. Provider keys use canonical lowercase engine provider IDs, never UI display labels; the UI maps display labels (the design's "Ollama") to those IDs. Match the session's canonical provider ID exactly. Reject missing base files, duplicate IDs, and order/enabled references not present in sections. `section_order` contains every section ID exactly once; `enabled_sections` is a subset.

A type's tools and skills defaults use the agent field names `tools` and `skills`; `default_skills` is not a type field. Validate list shape and string entries only. Preserve unknown tool/skill names as configured defaults; do not silently broaden access. Runtime resolution follows existing tool/skill behavior.

Composition: render the agent's `system_prompt.md` with today's `PromptRenderer` behavior, preserving its own includes and `_base` tier fallback; then, for typed agents, insert selected type section bodies in `section_order` after the rendered role prompt and before the hub protocol, active skills, catalog, and cache sentinel. For each section, use `<id>@<provider>.md` when present for the session provider, otherwise `<id>.md`. Section bodies are trusted prompt instructions authored by users with type-write access; they are never template-rendered. This prevents include expansion but does not prevent ordinary prompt injection. Test that a literal `<trender type="include" ...>` in a section is not resolved or read. The type's section order is authoritative. Only typed agents use this new composition path; untyped prompt construction remains byte-for-byte identical. Current prompt construction is documented in `packages/kollabor-agent/src/kollabor_agent/agent_manager.py:751-808`; the default bundle's include pattern is `bundles/agents/default/system_prompt.md:1-2`.

Omitted or null agent sections use the type's `enabled_sections`; an array, including `[]`, selects exactly those IDs. Reject duplicates and IDs not in the type. Render selected IDs in `section_order`.

If an agent's type folder is missing (for example, removed by hand), render that agent as untyped and log one warning per session start. `GET /agents/bundles/{name}` reports the stored `type` and `type_missing: true`. Untyped agents retain existing prompt/default behavior.

### Routes

All routes use the engine's existing token authentication middleware (`packages/kollabor-engine/src/kollabor_engine/server.py:458-467`; middleware applies at server level). JSON errors use `{"detail": "..."}`. Workspace is optional and defaults to the engine's folder, matching existing bundle listing behavior (`packages/kollabor-engine/src/kollabor_engine/routes/agents.py:512-549`). Visible means the unique effective agent bundles resolved for the request workspace from bundled, `~/.kollab/agents/`, and that workspace's `.kollab/agents/`; project overrides global, and global overrides bundled for duplicate names, as in `packages/kollabor-agent/src/kollabor_agent/agent_manager.py:950-1015`. Count each successfully resolved effective bundle once, each live sidebar session once, and each seat in the workspace-visible teams once. A seat uses its agent override, then its roster persona agent, then the default role. A session uses its reported agent role. Map each role to its effective definition’s explicit `type`, or its role ID when `type` is absent or null. Each of these is a separate use, including a live session launched from a counted team seat; an unused type has zero uses. A missing `agent.json` is a readable empty definition. If any candidate effective `agent.json` is malformed or unreadable, fail the list request with `500`; do not silently omit it. Counts are computed at request time and are informational; team and definition visibility follows the request workspace, while live sessions are the sidebar sessions on this computer.

- `GET /agent-types?workspace=<absolute-folder>` — Request: optional workspace query. `200`: `{types: [{slug, name, description, version, updated_at, agents}], count}`; types sorted by slug, count is the number of types. `400`: invalid workspace. `401`: missing or invalid bearer token, as returned by engine auth middleware (`packages/kollabor-engine/src/kollabor_engine/server.py:354-393`). `500`: type store or visible-agent metadata cannot be read.
- `POST /agent-types` — Request JSON `{name, description, copy_from?, section_order?, enabled_sections?, tools?, skills?, sections?}` (field shapes as in `PUT`). Derive a slug from name and make it unique by appending a numeric suffix. Under `~/.kollab/agent-types/.lock`, choose the unique slug; then under `<slug>/.lock`, create version 1. With `copy_from`, omitted editable fields inherit from the source; without it, omitted fields use empty defaults, except `tools`, which defaults to `["*"]` (all tools). Supplied fields replace inherited values, validated as in `PUT`. It does not assign an agent: the client then assigns the new slug through `PUT /agents/bundles/{name}/definition`; if assignment fails, the created type stays unassigned and the UI reports its slug. `201`: complete version-1 type object, with sections in `section_order`. `400`: malformed body or invalid name. `404`: `copy_from` slug does not exist. `401`: missing or invalid bearer token, as returned by engine auth middleware. `500`: storage/serialization failure.
- `GET /agent-types/{slug}?workspace=<absolute-folder>` — Request: valid slug path and optional workspace. `200`: type object `{slug, name, description, version, updated_at, section_order, enabled_sections, tools, skills, sections}`; sections are `{id, title, text, provider_variants}`, and `provider_variants` lists provider names with variant text. Sections are returned in `section_order`. `400`: invalid slug or workspace. `404`: type missing. `401`: missing or invalid bearer token, as returned by engine auth middleware. `500`: read or parse failure.
- `PUT /agent-types/{slug}` — Request: complete editable type object `{name, description, base_version, section_order, enabled_sections, tools, skills, sections}`. Each section is `{id, title, text, provider_variants}`; each provider variant is `{provider, text}`. The section IDs must exactly match `section_order`, each once. This single save creates, edits, and orders sections. `200`: saved type object with incremented version and `updated_at`. `400`: invalid slug, malformed data, invalid IDs/provider, too many sections, oversized text, invalid references, or invalid tool/skill list shape. `404`: type missing. `409`: `base_version` differs from current version. `401`: missing or invalid bearer token, as returned by engine auth middleware. `500`: storage/serialization failure.
- `GET /agent-types/{slug}/versions` — Request: valid slug. `200`: `{versions: [{version, updated_at}], count}` from retained `versions/` directories, newest first. `400`: invalid slug. `404`: type missing. `401`: missing or invalid bearer token, as returned by engine auth middleware. `500`: history read failure.
- `POST /agent-types/{slug}/versions/{n}/restore` — Request JSON `{base_version}`. Under the type lock, return `409` unless `base_version` equals the current version; otherwise restore the requested snapshot as a new latest version. `200`: restored type object. `400`: invalid slug, version number, or body. `404`: type or historical version missing. `401`: missing or invalid bearer token, as returned by engine auth middleware. `500`: restore failure.

Agent assignment extends `PUT /agents/bundles/{name}/definition` with `type` (slug or null) and optional `sections`, retaining `scope` and `workspace`. For this extension, omitted or null `sections` clear the stored per-agent override and use the assigned type's `enabled_sections`; an array, including `[]`, stores an exact override. This rule takes precedence over #1677's omitted-properties-remain-unchanged rule for `sections` only. Validate the effective override against the assigned type before writing; reject duplicates and IDs not in the type (this also covers a type change whose new type lacks a stored ID). Unknown type returns `400` (a bundled role slug is a known type); sections referencing missing sections return `400`. Response includes stored `type`, stored `sections` (null when no override), `effective_sections`, `type_missing` when applicable, existing editable fields, and `layer`. `200` on success; existing invalid payload/name or workspace errors remain `400`; missing agent `404`; filesystem or serialization failure `500`; auth rejection `401` (missing or invalid bearer token). The current route validates names, editable fields and scopes, copies bundled definitions into the selected writable tier, and preserves unknown metadata keys (`packages/kollabor-engine/src/kollabor_engine/routes/agents.py:552-655`, bundle read and prompt/definition write routes; #1677 contract, `docs/specs/agent-definition-api.md:33-67`). Assignment validation/write and session type resolution use the same type lock as type writes so a removed or changed snapshot cannot race resolution.

### Versions and safety

Every successful create, save, or restore is a write serialized by cross-process `kollabor_config.file_lock` on `<slug>/.lock`. Create also holds `~/.kollab/agent-types/.lock` while choosing a unique slug. Fully write and fsync the immutable version directory before atomically publishing its version number through the temp-fsync-rename `current` pointer. Readers resolve the pointer once and read only that version. If publish fails, the old pointer and version remain usable; clean up unreferenced temporary/new version data where possible. Prune versions older than the latest 20 only after successful publish. History is read from `versions/`; there is no separate `.history` tree.

Assignment validation/write and session type resolution coordinate with the same per-type lock. Lock ordering is type lock before per-agent definition lock; slug allocation's root lock is acquired before the new type lock. Code acquiring multiple locks must follow this order. Never acquire a type lock while holding a per-agent lock.

Slugs, section IDs, and provider names must match `^[a-z0-9][a-z0-9-]{0,63}$`; reject invalid values with `400`. Limit a type to 100 sections and each section text/provider variant to 64 KiB UTF-8. Validate all references and types before writing. Never build a path from unchecked input; resolve and contain paths under the expected type root. These follow the safety boundary and atomic-write approach already used for #1677 agent files (`docs/specs/agent-definition-api.md:57-78`, `packages/kollabor-engine/src/kollabor_engine/routes/agents.py:84-118`).

Apart from the definition-save exception below, running chats retain the prompt/config built at launch until restart or the existing `POST /sessions/{id}/system-prompt/rebuild`, which composes an agent session again from the agent's current files and installs the rendered prompt on the session daemon. The daemon keeps that text as the base and adds its own plugin, tool-reference, and MCP prompt additions once. The engine resolves the agent prompt before constructing an `EngineSession` and stores it on the session (`packages/kollabor-engine/src/kollabor_engine/routes/sessions.py:323-340, 473-487`; `packages/kollabor-engine/src/kollabor_engine/session.py:157-190`). #1677 already specifies the explicit rebuild/restart boundary for other prompt changes (`docs/specs/agent-definition-api.md`).

Definition saves through `PUT /agents/bundles/{name}/definition` recompose matching local running chats from their next turn, using the same agent resolution and prompt composition as `POST /sessions/{id}/system-prompt/rebuild`. Matching chats with `session.device` set are skipped and counted in `reload_skipped`. Other prompt changes keep the explicit rebuild/restart boundary.

## Scenarios

- If an agent has no `type`, its rendered prompt and defaults remain as they are today.
- If a type enables sections A then B and the provider has a B variant, the agent's rendered role prompt is followed by A and that provider's B.
- If an agent's `sections` is omitted or null, it uses type enabled sections; if it is `[]`, it selects none; otherwise it selects exactly those IDs in type order.
- If an agent metadata field sets tools or skills, it takes precedence over the assigned type default; if absent, the type default applies.
- If the caller assigns an unknown type or section, the definition write returns `400` and publishes no partial metadata.
- If a type save uses a stale `base_version`, it returns `409` and does not overwrite the newer type.
- If a type is saved or restored, the prior state remains in versions and the new state has a higher version.
- If a type folder referenced by an agent is missing, the agent renders untyped, a warning is logged once for that session start, and the bundle route exposes `type_missing: true` with the stored type value.
- If a type is saved directly while a chat is running, that chat keeps its current prompt until restart or explicit prompt rebuild; saving the agent definition recomposes matching local chats as specified above.

## Failure modes

- Invalid slug, section ID, provider, or workspace: `400`; no filesystem mutation.
- Unknown type, copy source, agent, or restore version: `404` as applicable.
- Stale save/restore version: `409`; current data stays intact.
- Section count or text size limit exceeded: `400`; no partial type save.
- Corrupt type JSON or section front matter: read/write fails with `500`; do not silently reset or replace the corrupt source.
- Malformed or unreadable candidate effective `agent.json`: list/count fails with `500`; missing `agent.json` is a readable empty definition.
- Path traversal or symlink escape: reject the request; never read or write outside the type root.
- Temporary write or rename failure: return `500`, clean temporary files when possible, and leave the prior type/version usable.
- Concurrent saves: one base version wins; the stale writer receives `409`.
- Type default references an unknown skill/tool: preserve the configured value; runtime resolution follows existing tool/skill behavior and does not broaden access.

## Decisions

- **All-project named types:** store under `~/.kollab/agent-types/<slug>/`; types are global only, and no bundled types are seeded as files.
- **Bundled roles as built-in types (#2972):** `bundles/agents/` roles are read as built-in types the user store overlays, so a fresh install lists and resolves them without `type_missing` and later bundled updates are never shadowed; editing a built-in materializes version 1 and writes version 2, and new types skip built-in slugs.
- **Per-agent assignment:** `agent.json.type`; absent/null is untyped. Use #1677's definition route, copy-on-write, and scope. Omitted/null agent `sections` uses type enabled sections; an array including `[]` selects exactly those IDs, with duplicates and unknown IDs rejected.
- **Composition:** typed agent prompt first, then selected shared sections in type order before the hub protocol, active skills, catalog, and cache sentinel; provider variants replace only section body for a matching provider. Never template-render section bodies. Untyped prompt construction remains byte-for-byte identical.
- **Defaults:** agent fields override type `tools`/`skills`; type values apply only when the agent omits the field. Validate list shape and string entries only, preserve unknown names, and let existing runtime resolution apply. `default_skills` is not a type field. A type's `tools` list applies as is: `[]` allows no tools and `["*"]` all tools, the same as an agent's own field; a new type defaults to `["*"]`. With no `tools` on the agent or a type, all tools stay available.
- **Section serialization:** each section requires a base Markdown file with exactly one string title frontmatter field; parse the body verbatim after the closing delimiter. Provider variants require a base and replace only body. Order lists each section exactly once; enabled IDs must refer to sections.
- **Creation:** POST takes name, description, optional `copy_from`, and optional editable fields; omitted fields inherit from `copy_from` (or are empty), supplied fields replace them, and version 1 is written. POST does not assign; the client assigns through the definition route, and a failed assignment leaves the new type unassigned. This is decisions.md item 10's "Create A New Agent Type" (`copy_from` plus the edits, then assign).
- **Versions and safety:** immutable `versions/<n>` snapshots and a `current` pointer; every write uses a cross-process per-type lock, create also locks the root during slug allocation, and assignment/session resolution share the per-type lock. Publish the pointer only after writing and fsyncing the snapshot; keep the latest 20 version directories. Restore writes a new version. The root lock precedes a type lock; the type lock precedes a per-agent definition lock.
- **Running chats:** definition saves recompose matching local chats as specified above; other prompt changes keep #1677's explicit rebuild/restart boundary.
- **Missing type folder:** treat the agent as untyped for rendering, warn once per session start, and return stored `type` plus `type_missing: true` from the bundle route.
- **Delete:** out of scope because the prototype has no delete affordance; adding a control and its copy requires approval. No delete route or control is specified.
- **MCP and plugins:** per-agent MCP servers and plugin defaults are deferred to a later phase, tracked in #2129 with its own spec.

## Test plan

### Phase A — engine storage, composition, routes, assignment

- Files: `packages/kollabor-engine/src/kollabor_engine/routes/agent_types.py` (new), `packages/kollabor-engine/src/kollabor_engine/server.py`, `packages/kollabor-engine/src/kollabor_engine/routes/agents.py`, `packages/kollabor-agent/src/kollabor_agent/agent_manager.py`, and focused storage/composition helpers in the owning engine/agent package.
- Red first: `tests/unit/test_issue_2050_agent_type_storage.py`, `tests/unit/test_issue_2050_agent_type_composition.py`, and, beside the #1677 route tests, `packages/kollabor-engine/tests/test_issue_2050_agent_type_routes.py` and `packages/kollabor-engine/tests/test_issue_2050_agent_type_assignment.py`.
- Done when routes, snapshots, defaults, workspace counts, assignment validation, atomicity, stale writes, traversal, limits, corrupt data, empty selections, provider fallback, prompt ordering, concurrent saves, and render during save are covered; untyped prompts remain unchanged. Include the literal `<trender type="include" ...>` non-resolution assertion.
- Bundled role bridge (#2972): `tests/unit/test_issue_2972_agent_type_bridge.py` covers fresh-install listing and resolution, user overlay, materialize-on-edit, create slug collision, restore, and assignment/read routes without `type_missing`.
- Include delete/assignment/session-start race coverage only if a delete capability is later approved and specified.
- Live proof: on a scratch engine with a scratch `HOME`, create a type, assign it, launch a session and verify section composition, edit the type, and restore a prior version through the routes. Sweep CLI and engine session launches plus untyped agents.
- Tmux proof: start the app with `--no-daemon` and a typed agent in a scratch `HOME`; assert the session starts and the type section text reaches `/agent` or appears in prompt debug output. If no TUI surface can show it, record that limitation and name `tests/unit/test_issue_2050_agent_type_composition.py` as the unit test covering the CLI composition path.

### Phase B — Settings Agent Types area and Agent Type tab

- Settings Agent Types area (#1676): `packages/kollabor-webui/frontend/src/components/panels/AgentTypes.tsx` provides the Settings list, create flow, editor, and version restore. It edits name, description, ordered sections and provider variants, tools, and skills; saves the complete type with `base_version`; and preserves edits on a `409` until reload. The area is first in app Settings and is also available in sessionless Settings. `packages/kollabor-webui/frontend/tests/agent-types-2050.test.tsx` covers these flows and their loading, error, and conflict states. This area does not assign a type to an agent.
- Agent Settings > Agent Type tab (#2050): `packages/kollabor-webui/frontend/src/components/panels/AgentTypeAssignment.tsx`, opened from `AgentSettings.tsx`, lists the shared types with how many agents use each and opens the agent's type (or the first type) in the shared editor from `AgentTypes.tsx`. Opening a type never assigns it; Use For {agent} assigns it through the agent definition route and offers Undo. Create Agent Type makes a blank type and assigns it. Save Agent Type either creates a copy for this agent or applies the edit to every agent using the type, with `base_version` and Undo. After every assignment change the tab re-reads the type list, so the counts come from the engine. A stored type that no longer exists shows a message above the list. There is no unassign control; the API client still accepts `type: null`. Tests: `packages/kollabor-webui/frontend/tests/agent-type-assignment-2050.test.tsx`.
- Phase B is complete when both the Settings area and Agent Settings type tab are implemented with their route-backed behavior and focused tests.

### Phase C — agent System Prompt tab

- Files: `packages/kollabor-webui/frontend/src/components/panels/AgentSettings.tsx`, `AgentSystemPrompt.tsx`, `PanelHost.tsx`, and `AgentTypes.tsx`, plus `packages/kollabor-webui/frontend/tests/agent-system-prompt-2139.test.tsx`.
- Red first: that named web test.
- Built: Agent Settings now shows the System Prompt tab between Session and Agent Type. It loads and saves the Role Prompt and per-agent section selection through the existing routes, shows ordered shared sections with effective provider variants, supports editing shared section text with stale-version recovery, and links back to the Agent Type tab. Phase B builds against landed Phase A routes; Phase C builds against landed Phase A and #1677 routes.

## Docs and changelog fragment

- This specification is the engine/API contract for #2050.
- Add engine and UI behavior docs in their owning package docs as each phase lands.
- Add `changes/2050.added.md` for the shipped feature.
- Per-agent MCP servers and plugins: follow-up issue #2129 (filed), with its own spec.

## Open questions

Three choices with defaults. None changes what the approved design shows.

1. Delete a type? Default: no delete route or control in this spec. The design has no delete control, so the screen matches the design. Adding one later needs new wording and its own approval.
2. What does an agent's empty `sections` list mean? Default: `[]` selects no shared sections; omitted or null uses the type's enabled sections. On screen this is the design's per-agent Add/Remove: removing every section leaves none, as the toggles show.
3. When do the MCP Servers and Plugins tabs (with the type's MCP Servers and Plugin Defaults groups) ship? Default: the Agent Type editor in Phase B exposes only engine-backed fields. MCP Servers and Plugin Defaults stay deferred to #2129 and its own spec, because the engine has no per-agent MCP servers or plugin settings yet; they ship when #2129 lands, as the design shows them.
