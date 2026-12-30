# Agent Definition API

Issue: #1677  
Status: Approved  
Owner: Engine

## Problem

The Web UI can list launchable agent bundles but cannot inspect or edit an
individual agent's prompt, tools, or skills. The approved Agent Settings design
needs one engine contract for those fields.

## Goal and non-goals

The engine reads the effective agent definition, edits its system prompt and
editable metadata, and lists skills available to the selected workspace. The
first edit of a bundled definition creates a user-owned copy; bundled files are
never changed. Agent definitions may also name a shared Agent Type and select
its prompt sections.

This API does not implement Agent Types CRUD, per-agent MCP servers, plugins, or
Web UI components.

## What people see

The Web UI can load an agent's raw `system_prompt.md`, description, tools,
skills, type assignment, selected sections, and the tier supplying the
definition. Edits select global scope or project scope. The response says
whether `project`, `global`, or `bundled` answered a read. After a definition
save, matching running chats reload the agent and use its updated skills from
their next turn; active skills that remain available stay active.

## Contract

Startup prompt agent directories contain names and descriptions, not each role's
skill catalog. Active instructions and inactive skill discovery for the current
agent remain in its prompt. The existing authenticated bundle and skill catalog
reads below provide on-demand discovery without changing authorization.

An `agent.json` may provide string `display_name` and `division` fields. The
agent manager carries them through its runtime objects and metadata cache; a
missing or empty display name falls back to the title-cased bundle ID and a
missing division to an empty string. These labels do not change bundle IDs,
resolution precedence, or saved settings.

`GET /prompts` and `GET /agents/bundles` include `display_name` and `division`
on each bundle, including the default role. The web UI uses the effective
display name wherever a bundle is named and falls back to its existing ID
label if metadata is unavailable. The opt-in agent network roster carries the
same optional fields so a remote agent row can use its role title without a
matching bundle installed locally; an older peer or presence record falls back
to the ID-derived label. Division grouping is outside this contract.

Routes are added to the engine agents router:

- `GET /agents/bundles/{name}?workspace=<absolute-folder>` returns
  `{name, system_prompt, description, tools, skills, type, sections,
  effective_sections, layer}`. `type` is the stored slug or `null`; `sections`
  is the stored selection override or `null`; `effective_sections` lists the
  selected IDs in the assigned type's `section_order`. When the stored type
  folder is gone, the response also returns `type_missing: true`. `workspace` is
  optional and defaults to the engine's folder. `system_prompt` is the raw
  UTF-8 text of `system_prompt.md`; absent metadata fields are `null` for
  `description` and `tools`, and `[]` for `skills`. A present `tools` value
  must be a list of strings. `layer` is `project`,
  `global`, or `bundled`.
- `PUT /agents/bundles/{name}/prompt` accepts
  `{text, scope, workspace?}` and returns the selected layer and saved prompt.
- `PUT /agents/bundles/{name}/definition` accepts
  `{description?, tools?, skills?, type?, sections?, scope, workspace?}` and
  returns the merged definition, type fields, and selected layer. Omitted
  `description`, `tools`, and `skills` remain unchanged; unknown `agent.json`
  keys are preserved. `type` is a type slug or `null` to clear it. Omitted or
  null `sections` clears the stored override and uses the type's
  `enabled_sections`; an array, including `[]`, stores an exact override.
  Validate the assigned type and every selected section before writing. An
  unknown type or section returns `400` without a partial write. After saving,
  matching local chats reload their definition and recompose their prompt.
  Project writes target chats in that workspace; global writes target chats
  not shadowed by a project agent. Matching chats with `session.device` set are
  skipped and counted in `reload_skipped`. Reload failures are reported with
  `reload_warning`; a new chat always reads the saved definition.
- `GET /skills?workspace=<absolute-folder>` returns
  `{skills: [{name, description, layer}], count}`. Skills are resolved by name
  across bundled, global, and project skill roots, with project taking
  precedence over global and global over bundled. Descriptions come from the
  `SKILL.md` frontmatter.
- `GET /tools` returns `{tools: [{name, description, category}], count}` for
  every registered built-in tool definition, sorted by canonical name. The
  catalog does not vary by workspace or native-schema exposure settings.

For both write routes, `scope` is `global` or `project`. Global writes target
`~/.kollab/agents/<name>/`; project writes target
`<workspace>/.kollab/agents/<name>/` and require a workspace. If the effective
definition is bundled, the first write copies its agent directory into the
chosen target before applying the edit. An existing target definition is used
as the copy source when present; otherwise the effective resolved definition
is copied. The agent directory contents are copied without following links
outside their source root, and existing target files are preserved before the
requested file is changed. Python package artifacts (`__init__.py` and
`__pycache__/`) are not part of the copied agent definition. The bundled source
is never a write target.

When a copied prompt includes a missing relative `../_base/...` file, runtime
include resolution checks the local, global, then bundled agent tier for that
shared base file. A file already present at the prompt's direct tier-relative
path wins, so an existing tier `_base` directory continues to replace matching
base sections. Bundled fallback files remain in the installed bundle and
receive updates with new releases; they are not copied into user agent folders.

Names must be non-empty single path components and may not be `.` or `..`,
contain `..`, `/`, `\\`, or NUL. Workspace paths pass the engine's
`folder_or_400` validation. Every resolved target and source is checked to stay
inside its expected root. Writes create parent directories as needed, acquire a
`kollabor_config.file_lock` lock for the target, write a temporary sibling, and
publish with atomic replace. Temporary files are removed on failure.

Malformed payloads or names return HTTP 400; an invalid workspace returns the
existing workspace validation error; unknown agents or skills return HTTP 404;
filesystem or serialization failures return HTTP 500. The API does not expose
arbitrary filesystem paths. Assignment validation and session type resolution
use the type's cross-process lock before any per-agent definition lock. A
missing type renders as untyped and logs one warning per session start.

## Scenarios

- If a role declares a display name, pickers and role details show it while
  continuing to send and save its unchanged bundle ID.
- If role metadata is missing, the ID-derived name and an empty division are
  returned on both fresh and cached reads.
- If an agent resolves from a project directory, then reads report `project`.
- If no project or global copy exists, then a bundled read reports `bundled`.
- If a bundled prompt is edited globally, then the bundle remains unchanged and
  the global copy answers subsequent reads.
- If a write selects project scope and a workspace, then the project copy
  answers reads for that workspace and other workspaces remain unaffected.
- If a definition update omits an unknown metadata key, then that key remains
  in `agent.json`.
- If a definition assigns a type and omits `sections`, then the type's enabled
  sections become effective; an explicit `[]` selects none.
- If a type has a provider variant matching the session's canonical provider
  ID, then that section body replaces the base body. Type section text is never
  template-rendered.
- If a copied bundled prompt includes `../_base/base_prompt.md`, then the copy
  renders the shared base prompt from the highest available agent tier without
  freezing bundled files in the user folder.
- If a tier already has the included `_base` file, then that file continues to
  take precedence over lower tiers.
- If a matching chat is running when its definition changes, then the daemon
  reloads the agent and uses the new available skill list on the next turn,
  keeping active skills that still exist in the definition.

## Failure modes

- Invalid agent names return HTTP 400 without touching the filesystem.
- A workspace rejected by `folder_or_400` is not used for a read or write.
- A path that resolves outside its root is rejected and never read or written.
- An unknown agent returns HTTP 404.
- An invalid JSON metadata file returns HTTP 500 without replacing it.
- An invalid write payload returns HTTP 400 without publishing a partial file.
- A failed temporary write or replace cleans up its temporary file when
  possible and leaves the prior target intact.
- An unknown or malformed skill is omitted from the catalog; failure to read a
  skill does not hide other readable skills.

## Decisions

- **Bundled files are immutable.** The Agent Settings design allows editing
  bundled agents, while shipped defaults must remain install-safe; edits use a
  global or project copy.
- **Writes are atomic and locked.** The engine may serve concurrent requests
  and other Kollab processes; target updates use the config package's lock and
  same-directory replacement.
- **Reads use AgentManager resolution.** This preserves the local, global,
  bundled precedence used by session creation.
- **Definition saves update matching running chats.** The engine uses the
  session daemon's agent reload path so its skill list reflects the saved
  definition while preserving active skills that remain.

Definition saves through `PUT /agents/bundles/{name}/definition` recompose
matching local running chats from their next turn, using the same agent
resolution and prompt composition as
`POST /sessions/{id}/system-prompt/rebuild`. Matching chats with
`session.device` set are skipped and counted in `reload_skipped`. Other prompt
changes keep the explicit rebuild/restart boundary.

## Test plan

Red-first engine route tests cover each read layer, bundled copy-on-write,
global and project scopes, path traversal refusal, unknown metadata retention,
and the merged skills catalog. Run the new test file 20 times, the engine
package suite, Ruff on changed Python files, and `npx tsc --noEmit` in the
Web UI frontend.

## Docs and changelog fragment

- This specification defines the API contract.
- The engine route tests verify reads, writes, scopes, path containment, and
  skills catalog behavior.
- `changes/1677.added.md` records the shipped feature.

## Open questions

None.
