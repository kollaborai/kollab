---
title: "Agents and Skills"
created: 2026-02-24
modified: 2026-08-06
status: active
---
# Agents and Skills

Agents define how the LLM behaves by providing custom system prompts and optional skill modules. Each agent has a personality, expertise area, and specific capabilities.

## Agent Structure

```
.kollab/agents/
├── default/
│   └── system_prompt.md
├── my-agent/
│   ├── agent.json          # Include "skills": ["debugging", "readme-writing"]
│   ├── system_prompt.md
│   └── sections/           # Fragments pulled in via <trender> from system_prompt.md
└── coder/
    └── ...

bundles/skills/             # Bundled Agent Skills (agentskills.io layout)
├── debugging/
│   └── SKILL.md
└── readme-writing/
    └── SKILL.md
```

## Agent Resolution

Agents are resolved from:
1. **Local project** - `.kollab/agents/` (highest priority)
2. **Global** - `~/.kollab/agents/` (fallback)
3. **Bundled defaults** - `bundles/agents/`

The Kollab repository keeps its maintainer roles, OSS crew, open-source team,
and their dedicated skills in its project-local `.kollab` directory. They are
available when working in this repository and are not bundled for other projects.

When the same agent name exists at multiple tiers, the higher-priority definition
wins. The bundled copy remains the install-safe fallback.

On app startup Kollab synchronizes bundled files with the global agents
directory. A global file is updated or retired only when its contents match a
version recorded in `bundles/data/agent-seed-hashes.json`. Replaced and retired
files move to `~/.kollab/agents/.seed-backup/` without overwriting earlier
backups. User-edited or unrecognized files are preserved; if one shadows a
bundled file, startup logs its path. Missing files are copied without replacing
a destination created at the same time. If the hash list is missing or unreadable,
existing files are left alone and only missing files are copied.

Linked agent or section directories, junctions, reparse points and file links
are preserved instead of being seeded through or retired. If the global config
directory or its agents directory is linked, startup skips seeding there;
existing global agents in that directory still resolve normally. An agent with
no local or global `system_prompt.md` resolves from the bundle.

New seed files are staged in their target directory and published without
overwriting a file created at the same time. If hard links are unavailable,
Windows uses a no-overwrite rename and POSIX uses its native exclusive rename
when the filesystem supports it. If neither safe operation is available,
startup logs an error and leaves the target absent; use the bundled agent when
no higher-priority copy shadows it, or use a filesystem that supports one of
the safe operations. On POSIX, directory descriptors prevent link traversal,
but another process can relocate an already-open directory during startup; a
seed file may then be published in the moved directory instead of at its
original path. If a global `system_prompt.md` already exists, it still shadows
the bundle unless a project-local agent wins; the log identifies that override
for review because missing fragments may leave it incomplete. If a process
exits abruptly during staging, a
hidden `.<filename>.seed-...` file can remain beside the target. Once no seeding
process is using it and the target has been checked, that exact temporary file
can be removed. Kollab does not use it as an agent file or remove it silently.

Old global skill copies that match the historical seed hashes can be moved into
`skills/.seed-backup`. Kollab checks a moved copy again and restores it if it
changed and a safe no-replace rename is available. If the original path is
occupied or restoration cannot be done safely, the backup and any other copy
are preserved and the log identifies the conflict for review. If a safe move
is unavailable initially, the global skill stays in place.
A writer that keeps a file descriptor open can still change a moved file after
the last check; avoid editing a skill while startup is retiring it and inspect
the backup if this occurs.

The local tier is the folder the agent runs in. A chat the engine starts for the web
UI or a team launch uses that chat's own folder, not the engine's
(`AgentManager(project_path=...)`). The hub protocol docs (`system/hub-*.md`) and the
session-context template (`_base/sections/01-session-context.md`) resolve through the
same three tiers (`kollabor_config.get_agent_tier_dirs`).

## Koordinator repository intake

Before dispatching a new implementation lane for a GitHub issue, Koordinator
checks the repository's open pull requests for an existing PR linked to that
issue. It also checks for shared head branches, stacked branches, and substantial
changed-file or hunk overlap. When it finds a likely duplicate, it holds the
dispatch and prompts consolidation or closure with a reason. If the comparison
cannot be completed, intake reports that uncertainty instead of dispatching as
though the issue were clear.

The PR overlap workflow runs when pull requests open, reopen, change, or close.
It maintains one summary on the newer PR and prompts Koordinator to review the
listed candidates. It flags candidates for a person to resolve and never closes
or merges a PR automatically.

## Agent Configuration

In the TUI, `/agent` can edit project-local agents. Global and bundled agents
open in a read-only view because those files are not writable from the project
editor. Use the Web UI's System Prompts page to edit their prompt sections, or
create a project-local agent to change an agent's settings.

Startup prompts list agent names and descriptions without repeating each role's
skills. The current agent still receives its active skill instructions and the
catalog of its inactive skills. To inspect another role, use Agent Settings or
the authenticated engine API: `GET /agents/bundles/{name}` returns its declared
skills and `GET /skills` lists the available library (including skills matched
by `*`). These discovery operations do not grant additional permissions.

The engine exposes the effective agent definition and skills catalog for Web UI
Agent Settings through `GET /agents/bundles/{name}` and `GET /skills`. Prompt and
metadata writes use `PUT /agents/bundles/{name}/prompt` and
`PUT /agents/bundles/{name}/definition`; choose global scope or project scope
with a workspace. Editing a bundled agent creates a copy in that scope, and
running sessions use the edited prompt after rebuilding through
`POST /sessions/{id}/system-prompt`.

When the Agent Type tab has no shared types, it explains that the store is
empty. For a bundled agent, it also shows the bundle name as a read-only role;
copy the role prompt from Session into a shared type when you want to reuse it.

### agent.json (Optional)

```json
{
  "description": "Brief description of this agent",
  "display_name": "Dispute Resolution Specialist",
  "division": "Operations",
  "profile": "default",
  "tools": ["*"],
  "skills": ["debugging", "readme-writing"],
  "default_skills": ["debugging"]
}
```

fields:
  - description: human-readable description (optional)
  - display_name: role title shown in the web UI (optional; defaults to the title-cased bundle ID)
  - division: role's division (optional; defaults to an empty string)
  - profile: default llm profile to use (optional, overrides via --llm)
  - tools: registry tool names allowed for the agent; omit the field or use `["*"]` to allow all tools, and use `[]` to allow none. An unreadable or invalid `agent.json` prevents the agent from loading.
  - skills: names of Agent Skills from the library (optional); use `["*"]` to attach every discovered skill
  - default_skills: subset of skills to load into context automatically (optional)

The bundle directory name remains the ID used by `--agent` and saved settings;
changing its display name does not rename the bundle.

`tools` controls the agent's tool registry view. `"*"` grants every registered
tool; a list grants only the named tools. This is independent of the runtime
permission mode: an allowed tool can still require approval, and a tool absent
from the bundle cannot be called by that agent. The exceptions are the tags
Kollab itself asks an agent to answer with, such as `goal_report` and
`task_reject`.

## Identity, Bundle, and Provider Profile

These names describe different layers and should not be substituted for one
another:

- **Hub identity** — a stable project-scoped name or mailbox such as `lapis`.
  It is used by `/hub status`, `/hub msg`, `/hub capture`, vaults, and durable
  inboxes.
- **Agent bundle** — the behavior definition selected by `--agent`, such as
  `coder`, `research`, or `technical-writer`. It combines `system_prompt.md`,
  optional `sections/`, the `tools` allowlist, and declared skills.
- **Provider profile** — the provider/model connection selected by `--llm`.
  A profile owns endpoint and credential settings. A loadout can layer a model
  and parameters such as effort or output budget on top of that connection.

When a hub agent comes online, its announcement includes the active model,
provider, profile, and configured reasoning effort. The effort is shown as
`default` when no explicit effort is configured.
When the hub selects a bundle for an agent's role, its presence record also
reflects that bundle's display name and division.

For example:

```bash
kollab --agent coder --as lapis --llm openai-oauth
```

This means: run the `coder` bundle, use `lapis` as the hub identity, and use
the `openai-oauth` provider profile. `lapis` is not an agent bundle, and
`research` is not automatically a live hub identity just because a `research`
bundle exists.

## Sidebar Agent Details

Pause over a sidebar agent to see its type, current model when available,
recent activity and workspace. **Model Names** controls the rows and pins.
Move directly between pins to switch cards without waiting again.
Keyboard focus shows the card immediately.
The provider logo beside the name identifies the connection. **App Settings → Sidebar Settings**
controls which details appear. You can also search by agent type with **Find Agent**.

Drag between pins to preview their new order. Release in the space that opens
to place the agent, or press Escape to cancel. The first pin gets the star.
Drop beside a pin to join that row, or just below the names to start a new row.
You can mix rows of up to four agents. **Pins per row** resets the arrangement
to Auto or a preset of two, three or four columns. **Hidden Agents** lets you
show a pin again in its saved position without reloading.
Drop on the center of another agent’s portrait to name a room.

Connect your phone to the same computer with PhoneLink to see your pins,
primary agent, custom rows and rooms. After updating, open each desktop
browser with a saved sidebar once. Missing pins and rooms join the shared
lists. Unpinning an agent stops further imports of old pins. Removing a room
does the same for old rooms. Each device keeps its own display settings, column preset
and folded folders. A custom drop saves the row breaks for the shared sidebar.

Choose two running agents you trust to share answers. Each message goes to both
existing sessions. They retain their own histories, tools and permissions.
Joining adds the room name and partner to the agent’s private HUD on its next
input. It sends no message. If you ask Jade and Ruby to review a plan, both
see your request as yours. When Ruby posts a concern, Jade gets a separate
update naming the room and Ruby. Jade can answer Ruby in the room, reply to
you privately or stay quiet. You can ask Jade about Ruby’s concern in solo chat.

Use the same up arrow or Enter as in a direct chat. When both agents support
images, the paperclip attaches an image for both. On the right, pick a member
to view their trajectory, workspace, gallery or settings. On a phone, tap
**Session** first. **Chat** returns to the room with your draft intact.
Changing the selected member never changes the recipients. **Open Direct Chat**
leaves the room and opens the selected agent’s existing conversation.

Keep the room open for the discussion. Agents with the `room_reply` tool
can share up to 8,000 characters per post. Ordinary answers stay in each
agent’s own chat. A private answer cancels a room post prepared in the
same turn. Room traffic stays off the Hub. Existing Hub settings
for ordinary direct-chat inputs still apply.

Agents can vote or confirm a choice when asked. They’re encouraged to skip
empty agreement, praise and repeated conclusions. A bare “Agreed” in response
to a statement normally stays silent, so it won’t wake the other agent.
The agents decide when to stop. There is no turn count. The composer’s stop button,
leaving the room, reloading, a lost connection, repeated contributions or
five minutes of elapsed time stop new invitations. Work already submitted
can finish. Reopening the room
never starts work. A new message can include the partner’s last shared answer
as context. Send slash commands in a direct chat.
If delivery fails, **Retry** contacts only the missing recipient with the same
message ID. Update and restart older agents before using rooms.

The three-dot menu in the room header matches the one beside its sidebar
row. The close icon returns to your chat and keeps the room in the sidebar.
You can also right-click a room in the sidebar. Choose **Rename Room**
to change its name without opening it. Choose **Remove Room** and then **Confirm Removal**
to remove it from every sidebar connected to this computer. Both agents and their chat histories stay intact.

The sidebar uses the bundle running in that workspace and its assigned type.
For remote agents it uses only the type reported by the remote device. When no
type is available, the card omits it.

Remote directory rows ignore fields a peer does not recognize and skip a malformed
row without hiding the other agents reported by that device.

## Hub Rosters and Teams

Hub names and team charts are JSON libraries (see
[rosters-and-teams.md](rosters-and-teams.md) and
[the spec](../specs/rosters-and-teams.md)):

- A roster is a set of personas. The bundled ones are `bundles/rosters/gems.json`
  (each persona has a `name` and an `agent` bundle) and `marketing-crew.json`.
- Teams are reporting chains of personas: `bundles/teams/*.json`.
- Both resolve bundled, then `~/.kollab/{rosters,teams}`, then the project's
  `.kollab/{rosters,teams}`; a later file of the same name replaces an earlier one.
- A persona's `agent` selects the bundle and its `name` the hub name. Its `prompt`
  and a team seat's instructions are added to the launched agent's hub context.
  ACP programs receive these identity details in the first prompt of each fresh
  session; a successfully resumed session keeps its existing context.

Minimal role example:

```json
{
  "identity": "qa-eng",
  "role": "QA Engineer",
  "agent_bundle": "research",
  "prompt": "Test the requested change and report reproducible failures.",
  "reports_to": "apps-lead"
}
```

Launch a bundled chart with `/hub org engineering` or `kollab --org
engineering`. The launcher passes the role identity as `--as` and the role's
`agent_bundle` as `--agent`.

In the interactive TUI, `/hub orgs` lists teams and their reporting outlines.
`/hub org engineering` opens a picker where you can select members, choose a
lead, review the effective reporting tree, and enter an optional mission.

For noninteractive launches, use `--dir` to choose the workspace and either
`--only` or `--without` to select members:

```bash
kollab --hub org engineering --dir ./project --only backend-eng,qa-eng
kollab --hub org engineering --dir ./project --without designer
```

These options accept comma-separated names and cannot be combined. The CLI uses
the team's authored lead. If your selection omits that lead, use the TUI picker
to select a replacement.

In the Web UI, choose a team in Agents > Teams and open Configure & Launch to
set the workspace, profile, members, lead, and mission. The sheet previews the
effective reporting tree, showing the lead marker once when the lead's role is
also `Lead`, and saves choices per team and workspace folder. New
Session > Launch a Team opens the same sheet with the current workspace and
profile prefilled. In the effective reporting tree, long member names and roles
wrap to remain readable on phone-sized screens.
Each member can also start in a different folder while staying on the team's Hub.

Choose Launch beside a roster agent to open its single-agent sheet. On larger
screens, this sheet stays close to its contents; on phones, it uses the full
available height.

### system_prompt.md

The main prompt file can include other files:

```markdown
<!-- Include sections -->
<trender type="include" path="sections/00-header.md" />
<trender type="include" path="sections/01-session-context.md" />

<!-- Direct content -->
You are a coding assistant specializing in Python...
```

## Skills (Agent Skills standard)

Skills are **directories** shipped or installed beside Kollab, each containing a required `SKILL.md` with YAML frontmatter and Markdown instructions. Same contract as [agentskills.io](https://agentskills.io/specification): `name` must match the parent folder, `description` is required (1–1024 chars), optional `scripts/`, `references/`, and `assets/`.

Resolution order for the skill library (later tiers override earlier ones on name collision):

1. `bundles/skills/` (bundled)
2. `~/.kollab/skills/` (global)
3. `.kollab/skills/` (local project)

When a global skill shares a name with a bundled skill but its `SKILL.md` differs,
Kollab logs a startup warning with both paths and marks the active global copy in
the skill pickers. The global copy is preserved so intentional edits are not lost.

Assign skills to an agent via `agent.json`'s `"skills"` array.

### Minimal SKILL.md example

```markdown
---
name: my-skill
description: When the user mentions X or needs Y, use this skill.
---

# Instructions

Step-by-step guidance for the model...
```

### Loading Skills at runtime

```bash
# Load specific library skills onto the agent (CLI)
kollab --agent coder --skill debugging --skill readme-writing

# Short form
kollab -a coder -s debugging -s readme-writing
```

Activated skills are appended to the assembled system prompt (see `Agent.get_full_system_prompt()`).

## Upgrading custom skills

Kollab only loads skills that match the [Agent Skills](https://agentskills.io/specification) layout. If your `~/.kollab/skills/` or `.kollab/skills/` entries disappear from `/skills browse` or spew loader errors:

1. Use one directory per skill: `<skill-name>/SKILL.md`.
2. `SKILL.md` must begin with YAML frontmatter; `name` must equal the parent folder (`a-z`, digits, hyphen; max 64 characters).
3. `description` is required (non-empty, at most 1024 characters).
4. `allowed-tools`, if present, may be a space-separated string or a YAML list of
   strings. Malformed values are ignored with a warning, and the skill still loads.
5. `metadata` values must all be strings.
6. After upgrading Kollab, clear stale agent caches if prompts look wrong: remove `~/.kollab/agent_metadata.cache`.

## Project directory lifecycle

Each project gets a session directory under `~/.kollab/projects/`, named with
an identifier derived from the resolved project path. On macOS and Linux that
name is unique for each path, and a private marker inside says which project the
directory belongs to. Directories from older versions had names that two projects
could share. The first project that opens such a directory keeps it, with its
saved sessions; a second one gets a new directory of its own. Nothing is moved,
merged or deleted, and there is nothing to do after an update.
Processes of an older version find the others again after a restart. Kollab
keeps project directories safe:

- **Reserved names** (`default`, `hub`, `logs`, `voice`, `_trash`) and
  identity-addressed `project-` directories are never swept.
- **Activity guard**: directories written recently (configurable via
  `kollabor.projects.active_window_hours`, default 24) are left alone.
- **Provenance**: an entry is kept when its slug decodes back to an existing
  project, its owner marker names a live project, it matches a tmp-path
  workspace, or a pruned prefix search finds a live project. Entries whose
  provenance cannot be resolved (lossy encodings make look-alike slugs
  possible) are only reported, never moved.
- **Quarantine, not delete**: at boot, confirmed orphans move to
  `~/.kollab/projects/_trash` and empty orphan directories are removed
  (gated by `kollabor.projects.sweep_boot_enabled`, on by default; set it to
  `false` to turn the boot sweep off). Boot never purges the trash: a
  `kollab --cleanup-projects --execute` run purges quarantined content older
  than `kollabor.projects.retention_days` (default 14), after rechecking that no
  project with that path has reappeared since the plan was built.
- **Manual sweep**: `kollab --cleanup-projects` prints the plan and changes
  nothing. Add `--execute` to apply it; `--retention-days N` overrides
  retention for that run and must be a non-negative integer within the
  floating-point range. Zero allows immediate purging of eligible archives.

## Built-in Agents

### default

General-purpose coding assistant with standard capabilities. Other bundled personas live under `bundles/agents/`; each combines `system_prompt.md`, optional `sections/`, and skill names declared in `agent.json` pointing at `bundles/skills/`.

## Creating Custom Agents

### 1. Create Agent Directory

Agent names are single directory names. Do not include `/`, `\`, `.` or `..` as
names; agent creation rejects path separators and the special `.` and `..` names
so files stay inside `.kollab/agents/`.

```bash
mkdir -p .kollab/agents/my-agent
```

### 2. Write System Prompt

`.kollab/agents/my-agent/system_prompt.md`:

```markdown
# My Custom Agent

You are an expert in [your domain].

## Guidelines
- Be concise
- Provide examples
- Explain reasoning
```

### 3. Declare Agent Skills (Optional)

Either add folders under `.kollab/skills/<name>/SKILL.md`, or reuse bundled skill names.

Reference them from `.kollab/agents/my-agent/agent.json`:

```json
{
  "description": "Brief description",
  "profile": "default",
  "skills": ["debugging", "readme-writing"]
}
```

## Web UI Agent Persistence

Starting a Web UI agent allows up to 45 seconds for it to publish its socket
and answer the initial attach. If it does not answer in time, startup fails
with a timeout reason and the engine stops the agent. Attaching to an already
running agent still allows 10 seconds for its reply.

Agents created from the Web UI are owned by the Web UI session and survive a Web
UI or engine restart. The next engine on the same port reattaches to the same
local daemon and restores its sidebar entry and conversation history. The engine
stores a small, per-port manifest under `~/.kollab/engine/`; it contains process
identity and session metadata only, is written atomically with restrictive file permissions (user-only on
POSIX), and does not contain credentials or conversation contents.

To stop a persistent Web UI agent, use Delete in the Web UI or send `/quit` to
the agent. Closing or restarting the Web UI or engine detaches the connection
but does not stop that daemon. This persistence applies only to sessions created
through the Web UI; terminal/CLI-launched agents keep their existing lifecycle.
The Web UI restart handover request flushes current metadata when available, but
crash recovery does not depend on the request.
If a live assistant stream disconnects while an event is being delivered, its
handover keeps that event in order so the stream can resume after reconnecting.

After a short-lived socket connection, the engine retries with bounded backoff
and jitter; a connection that stays healthy for five seconds resets the delay.
Each attach attempt owns its socket until setup succeeds. Failed attempts and
terminal reader exits close and await that socket; teardown also releases it if
detach fails or is cancelled. Launcher waits have a deadline, with termination
and kill escalation for a launcher that does not exit.

If Delete stops the agent but cannot update its saved record, the agent stays in
the sidebar with a warning (also shown in its session panel) and a retried
Delete clears it without stopping the agent again.

## Restart After Upgrade

A detached agent keeps the code it started with, so it can run an older Kollab
than the engine after an upgrade. Each agent publishes the version and build it
runs in its presence record; `GET /agents` (its `live` rows) and the agent
network rows carry them. When the open chat's agent runs a version other than
the engine's (`GET /version`), the web UI shows one line above the chat. An
agent that publishes no version started before agents did and counts as older.

| `kollabor.updates.restart_agents` | The line says | You do |
|---|---|---|
| on or off (default) | "This agent runs an older version of Kollab." with a **Restart Agent** button | Click it |
| either, when the agent publishes no version | "This agent runs an older version of Kollab." with a **Restart Agent** button | Click it |

The `POST /sessions/{id}/restart-agent` route accepts a user-requested restart
when the setting is off, so the notice offers the same in-page action either way.
Both versions are in the line's hover text, never in the line. The setting is in
`/config` under Updates as "Restart Agent Button".

`/restart` (the button calls the same code through `POST /sessions/{id}/restart-agent`,
the state RPC `state.restart_agent`) restarts the agent in place:

1. The agent answers at once. If a turn is running it waits for the turn to end,
   so a running tool is never cut.
2. It saves the conversation and runs its normal graceful shutdown.
3. It replaces its own process image with `kollab --detached ...` (same pid,
   folder and identity; the command comes from `kollabor.binary.kollab_argv()`,
   so a binary install starts the file on disk, which holds the upgrade). The
   active provider profile, model and effort replace any launch-time `--llm`,
   `--model` and `--effort` values. When no active profile can be read, the
   launch-time values are kept.
4. After the new image starts its provider harness, it resumes the conversation
   it was told to pick back up. Transient ACP startup errors are retried; if
   resuming still fails, attached chats show a restart failure message. The hub
   socket path is named by the identity, so the web UI reattaches to the same
   path on its own and the open chat needs no reload.

If an older agent does not implement `state.restart_agent`, the engine asks it
to shut down through the hub and starts the same web session through the normal
agent launcher. The page keeps the existing session open while the agent
reconnects.

`/restart` no longer clears the conversation. `/new` (alias `/clear`) does that.
Starting a new chat also removes tools granted during the previous chat, while
keeping the tools allowed by the active agent type.
A window started with `--no-daemon` has no daemon to replace: `/restart` there
says so and changes nothing; quit and start Kollab again. An agent started
before `/restart` existed answers that it is too old to restart itself. The web
chat's Restart Agent button asks the engine to stop that agent through the hub
and start the same session with the normal launcher. A failed restart shows the
error in the notice with a Try Again button.

When a detached agent predates the Web UI's queued-input RPC, plain-text messages
and slash commands still reach it through the older `state.send_message` RPC.
Inputs with attachments or private goal-reply metadata still require restarting
the agent before they can be sent.

A terminal window attached to the agent stays open through the restart. Just
before it shuts down, the agent publishes `daemon_restarting` to its attached
terminal windows; the engine drops that event, so a web chat never receives it.
The window prints "Restarting <agent>...", keeps its scrollback and tries to
attach to the same socket again every half second while the agent's pid is alive
or the restart was announced. When the new image answers, the window prints
"Restarted on <version>" (the attach reply names the image's `version` and a new
`agent_id`) and goes on. It shows an event once per image: the new image numbers
its events from 1 again, so the window starts counting over. A connection that
closes with no announcement while the pid is alive prints "lost connection to
<agent>, reconnecting..." and tries the same way. After 30 seconds
(`kollabor.daemon.REATTACH_WAIT`) without an answer it prints "Restarted. Run
kollab again to attach." (or "lost connection to <agent>. Run kollab again to
attach." when nothing announced a restart). A pid that is gone prints
"<agent> disconnected — daemon exited", and Ctrl+Z (detach) or quitting never
attaches again. `tests/tmux/specs/restart_window_reattaches.json` drives this
end to end.


## Using Agents

### CLI

```bash
kollab --agent my-agent
kollab -a my-agent --skill debugging
```

### Slash Command

```
/input>
  /agent my-agent
```

## Agent Manager

The `AgentManager` (`packages/kollabor-agent/src/kollabor_agent/agent_manager.py`) handles:

- Agent discovery from the local, global and bundled directories (`find_agent_dir` is the one resolver)
- Skill loading and prompt assembly
- Metadata caching (24-hour TTL)
- Profile resolution

### Caching

Agent metadata is cached at:
```
~/.kollab/agent_metadata.cache
```

Cache invalidation: Change `CACHE_VERSION` or delete the file.

## Dynamic Prompt Rendering

System prompts support `<trender>` tags:

```markdown
<trender type="include" path="sections/header.md" />
<trender type="project_tree" max_depth="2" />
<trender type="timestamp" format="%Y-%m-%d" />
```

See `docs/features/dynamic-system-prompts.md` for details.

## Implementation

### Key Files

- `packages/kollabor-agent/src/kollabor_agent/agent_manager.py` - Agent discovery and loading
- `bundles/agents/` - Built-in agent definitions
- `kollabor_config/config_utils.py` - Directory resolution

### Data Classes

```python
@dataclass
class Skill:
    name: str
    content: str
    file_path: Path

@dataclass
class Agent:
    name: str
    system_prompt: str
    skills: List[Skill]
    metadata: dict
```

## Profile Association

Agents can specify a default LLM profile in `agent.json`:

```json
{
  "profile": "claude"
}
```

This profile is used unless overridden via `--llm`.

In the web and phone chat, a message waiting while an agent works has an Edit
button beside Remove. Edit removes it from the queue and puts its text in the
message box, below any existing draft. Messages with images cannot be edited
this way. If the message has already started, the draft stays unchanged and the
queue shows an error.

When a saved conversation is resumed or branched, Kollab rebuilds the agent's
system instructions from its current configuration. The restored instructions
remain part of the model context through compaction and stay hidden from chat.
