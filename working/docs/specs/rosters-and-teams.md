# Rosters and Teams

Status: implemented: backend, CLI and web UI.

An agent's name is not tied to gems. A **persona** is one launchable identity; a
**roster** is a themed set of personas (the 24 gems, a marketing crew, your own
cast); a **team** wires personas into a reporting chain. All three are plain JSON.

Code: `plugins/hub/rosters.py` (loader and lookup), `plugins/hub/org_launcher.py`
(CLI/TUI team launch), `packages/kollabor-engine/src/kollabor_engine/routes/rosters.py`
and `routes/teams.py` (API). Bundled data: `bundles/rosters/`, `bundles/teams/`.

## Persona

| field | type | meaning |
|---|---|---|
| `name` | slug `[a-z][a-z0-9-]*` | required. The hub designation: what `--as <name>` and `hub_msg to=` use |
| `display_name` | string | what a UI shows; default: `name` in Title Case |
| `avatar` | object | see Avatars; default: the roster's, else `{"kind": "initials"}` |
| `color` | `[r, g, b]` 0-255 | message tag and avatar tint; default: a palette color picked by the name (stable) |
| `agent` | string | agent bundle it runs (`coder`, `research`, ...); empty = the default bundle |
| `role` | string | job title; shown, and told to the agent |
| `personality` | string | one-line description (shown in lists; not added to the prompt) |
| `prompt` | string | added to the agent's hub context when it runs under this name |
| `skills` | list of strings | skills attached on top of the bundle when the agent starts |
| `profile` | string | LLM profile it prefers; used when the launch request names none |
| `caste`, `role_aliases` | string, list | optional; the gems use them |

An unknown field is ignored. A persona with an invalid field is skipped and
reported in `problems`; the rest of its roster loads.

## Roster file

```json
{
  "name": "marketing-crew",
  "display_name": "Marketing Crew",
  "description": "A small marketing team",
  "avatar": {"kind": "initials"},
  "personas": [
    {"name": "brand-strategist", "display_name": "Brand Strategist", "avatar": {"kind": "gem"},
     "color": [92, 138, 214], "agent": "research", "role": "Brand Strategist", "prompt": "..."}
  ]
}
```

`name` defaults to the file name. `avatar` is the default for personas that set none.
A roster with no valid persona is dropped (reported). Bundled: `gems` (avatar kind
`gem`, all `agent: coder`) and `marketing-crew` (one of the bundled crews: personas named by role, drawn as gems).

## Team file

```json
{
  "name": "marketing",
  "description": "...",
  "roster": "marketing-crew",
  "lead": "campaign-lead",
  "members": [
    {"persona": "campaign-lead", "reports_to": null},
    {"persona": "brand-strategist", "reports_to": "campaign-lead"},
    {"persona": "content-editor", "reports_to": "copywriter", "prompt": "Review the Copywriter's drafts first."},
    {"persona": {"name": "bot-1", "display_name": "Bot One"}, "role": "Helper", "agent": "coder", "reports_to": "campaign-lead"}
  ]
}
```

- `roster`: where bare `persona` names are looked up first (then every roster).
  A member may also write `"roster/name"`.
- `persona` is a name, or an **inline persona** (an object with at least `name`) for a
  seat that is in no roster. Inline personas are found by name afterwards too.
- `role`, `agent`, `profile` default to the persona's; `prompt` is the team's
  instructions for that seat.
- `lead` must be a member. `reports_to` names another member (or null). A member twice,
  a missing reference or a reporting loop drops the whole team (reported).
- Launch order: the lead, then each member after the one they report to; listing
  order within a level.

`engineering` and `startup` (the former org charts) and `marketing` ship bundled.

## Locations and resolution

Like agents and skills; a later file replaces an earlier one **of the same `name`**
(a whole roster or team, no merging):

1. bundled `bundles/rosters/*.json`, `bundles/teams/*.json`
2. user `~/.kollab/rosters/`, `~/.kollab/teams/`
3. project `.kollab/rosters/`, `.kollab/teams/` (of the folder the agent runs in)

Files are re-read when they change; a running agent needs no restart. The old
`~/.kollab/hub/pool.json` and `~/.kollab/hub/organizations/` lookups are gone (none
existed on the maintainer's machines).

## A folder's roster and names

`plugins.hub.roster` (config, project `.kollab/config.json` over global; default
`gems`) names the roster a folder draws from. The hub hands out the next free name
from it in file order; once all are live it numbers them (`campaign-lead-2`).
Pick it in `/config` (Hub, Roster; Ctrl+S then L keeps it in the folder's `.kollab/config.json`).

`kollab --as <name>` takes a persona from **any** roster. A bare name prefers the
folder's roster, then the others in load order; `--as roster/name` picks one. The
hub designation is the part after the slash. A numbered name (`lapis-2`) wears its
base persona. Every folder has its own hub, so a name only has to be free in its folder.

## What a persona does when it runs

- `agent` is the bundle (`desired_bundle_for_identity`): a plain `kollab --as brand-strategist`
  becomes `research`; an explicit `--agent` wins. The web `POST /sessions {"identity"}`
  fills `agent` and `profile` from the persona when the request leaves them out; a
  request that names no profile anywhere starts on the active profile.
- `role`, `display_name` and `prompt` are added to the hub context (the first system
  message), next to "you are <name> on the kollabor hub". A persona with neither role
  nor prompt (the gems) adds nothing.
- `skills` attach once the bundle is settled, whichever way the agent was launched:
  `--as`, `POST /sessions`, a team launch and `hub_spawn` all end in a `kollab --as`
  process, and the hub applies them there (`attach_persona_skills`). A skill the bundle
  declares activates as is; any other comes from the skill library (bundled, `~/.kollab/skills`,
  `.kollab/skills`), as the `/skills` picker does. One that is in neither is named in a
  warning line in the agent's window and the rest still attach. A skill already loaded by
  `--skill` is left alone, and an ACP harness agent gets none.

**Launch brief.** A launcher can give an agent extra instructions in the
`KOLLAB_LAUNCH_BRIEF` environment variable (a team seat's instructions and its
reporting chain); the hub adds the text to the same context. `POST /sessions`
takes it as `launch_brief`. (`--system-prompt` cannot carry this: an active agent
bundle's own prompt always wins over it.)

## Avatars

`{"kind": "gem"}` (the 3D gem), `{"kind": "initials"}`, `{"kind": "emoji", "value": "..."}`,
`{"kind": "image", "src": "<path inside the roster file's folder, or https URL>"}`.
A path may not be absolute or contain `..` (the file is rejected at load).

## Engine API

All take an optional `?workspace=<abs folder>` (project rosters/teams and the folder's
roster setting apply; default: the engine's folder; 400 if it is not a folder).

`GET /rosters`

```json
{
  "workspace": "/home/user/work", "default": "gems",
  "rosters": [{
    "name": "marketing-crew", "display_name": "Marketing Crew", "description": "...",
    "avatar": {"kind": "initials"}, "source": "bundled", "path": "/.../marketing-crew.json",
    "personas": [{
      "name": "brand-strategist", "roster": "marketing-crew", "display_name": "Brand Strategist",
      "avatar": {"kind": "gem"}, "color": [92, 138, 214],
      "agent": "research", "role": "Brand Strategist", "personality": "...",
      "skills": [], "profile": "", "prompt": "...", "caste": "", "role_aliases": []
    }]
  }],
  "problems": [{"file": "/.../broken.json", "message": "..."}]
}
```

An image avatar is described as `{"kind": "image", "url": "/rosters/<roster>/avatars/<src>"}`
(or the https URL). `GET /rosters/{name}/avatars/{file}` serves it from the roster
file's folder: only png, jpg, gif, webp and svg; anything outside that folder or of
another type is a 404; the response carries a sandboxing Content-Security-Policy.
Browsers cannot attach the bearer token to an `<img>`, so a client fetches it with the
token and uses a blob URL.

`GET /teams`: `{"teams": [{"name", "description", "roster", "lead", "source", "path",
"members": [{"persona": {...as above...}, "role", "agent", "profile", "prompt",
"reports_to"}]}], "problems": [...]}`.

`POST /teams/{name}/launch` accepts a workspace, an optional profile, and an optional
selection:

```json
{"workspace": "/abs/folder", "profile": "optional",
 "members": ["campaign-lead", "brand-strategist"], "lead": "brand-strategist", "mission": "Review the launch plan"}
```

`members` is an allowlist; alternatively, `exclude` is a denylist. They are mutually
exclusive. Names must be unique members of the team. With neither selector, the full
authored team launches as before. The lead defaults to the authored lead; a replacement
must be selected. A 400 explains unknown or duplicate names and reports when an omitted
authored lead needs a replacement. Selection is non-mutating: retained members whose
manager was omitted are re-parented to their nearest retained authored ancestor. Launch
order and each `KOLLAB_LAUNCH_BRIEF` use that effective reporting tree.

Each effective member not already live **in that folder** starts in launch order through
`POST /sessions` (same code and registry, so sessions appear in the sidebar). The request
profile overrides each member's profile; without it, the member's profile is used, then
the normal default. `mission`, when non-empty, goes only to the effective lead after it
starts. If the lead is already live or fails to start, the mission is not sent and a
`notes` entry explains why.

```json
{"team": "marketing", "workspace": "/abs/folder",
 "started": ["campaign-lead", "brand-strategist"], "skipped": [{"persona": "copywriter", "reason": "live"}],
 "excluded": ["growth-analyst"], "failed": [],
 "sessions": [{"session_id": "...", "identity": "marketing-crew/campaign-lead", "...": "..."}]}
```

`excluded` lists members omitted by selection; `skipped` lists selected members already
live in this folder. A second call starts nothing new. A failing member is reported and
the others still start. 404 for an unknown team.

`GET /agents` rows (the launch list) gain `roster`, `display_name`, `avatar` and `agent`
(`agent_type` stays); with `?workspace=` the list is that folder's roster.

`GET /sessions` `offline[]` rows (agents that ran in the engine's folder and are not
running) carry `display_name`, `avatar`, `color` and `caste` of the persona their name
resolves to in any roster (a bare name prefers the folder's roster), so a persona
launched from another roster's folder keeps its look when it stops. A name that is no
persona (the koordinator) carries none of them; the client falls back to its pool entry.

## CLI and TUI

`kollab --as roster/name`; `/hub orgs` lists teams with their source, member count and
reporting outline. `/hub org <team>` opens the interactive picker: select members, choose
a replacement lead if needed, review the effective reporting tree, and optionally enter a
mission. The picker launches off the event loop. `/hub orgs` and the picker display the
team tree under each member's `reports_to` manager.

`kollab --hub org <team> [mission] [--dir FOLDER] [--only a,b | --without a,b]` and
`--org <team>` launch one (detached processes, each with its brief). `--dir` selects the
workspace; repeatable `--only` allowlists members and repeatable `--without` excludes
them. Names may be comma-separated within each option. `--only` and `--without` cannot
be combined. CLI has no replacement-lead option, so excluding the authored lead without
including it in `--only` is an error with guidance to select a replacement in the picker.
Help text says "team".

A launch starts the effective members one at a time, lead first, and waits for each to
be online (its presence is live in the folder's hub) before starting the next. An already
online member is left alone and reported separately from excluded members. The mission
goes only to a newly started effective lead; if it is already online, use
`kollab --hub msg <lead> <mission>`. A member that does not come online within 30 s is
named and the rest still launch. `kollab --hub org` exits 1 when a member fails.

## Web UI

Code: `packages/kollabor-webui/frontend/src/components/agents/` (`Avatar`, `AgentPicker`,
`AgentLibrary`, `TeamLaunchSheet`, `launch-choices.ts`, `team-model.ts`,
`team-preferences.ts`), `hooks/use-rosters.ts`.

- **Names.** A persona is called by its `display_name` in rows (live, offline, remote),
  the Session Controls panel, Who Is Online and the Session settings tab, and
  falls back to its identity in Title Case (`agentName` in `utils/session-display.ts`).
  Gem Studio dresses gems only. Talking gems using the megaphone routine draw sound
  rings with light centers and dark edges so they remain visible on light and dark pages.
  A persona with no gem look has nothing to dress: its
  Properties (row menu, double-click on its picture, or the greeting's picture) show its
  picture and name with the chat's own Hub switch and session facts, and no Eyes or Hat
  (`isGemAvatar` in `avatar-model.ts` tells the two apart).
- **Gem Studio preview.** Activity is a single-choice control for the preview, not a set
  of content panels. Keyboard navigation selects the focused activity and keeps the
  focused choice visible inside its scrollable row. Look tabs retain their labelled
  content panels and use the same visible focus treatment. On devices with any coarse
  pointer, including a secondary touchscreen, these touch targets measure at least
  44 by 44 CSS pixels. Footer actions wrap in order when needed, keeping their
  labels and controls accessible; Save persists the look rather than the preview activity.
  Long Reset names may be visually shortened, but retain the full accessible name
  and tooltip. When the introduction or action area overflows, it scrolls and
  becomes keyboard focusable. Save errors are announced and their beginning is
  revealed, including when a long error must scroll.
- **Avatar.** One component draws every agent picture: kind `gem` (or none) is the 3D
  gem; `image`, `emoji` and `initials` are a flat tile on the persona's color. Image
  files are fetched with the bearer token into blob URLs; a file that fails keeps the
  initials.
- **Crew gems.** A persona of any roster but `gems` is a crew gem: born furry, with
  hair on top in a shade at least 80 luma away from the fur, and no hat. The engine
  sends the crew names as `crew` on `GET /agents/appearance` and records the coat in
  `born` (`gem_appearance.crew_coat`); the web UI draws the same fixed draw from the
  name (`gem-look.ts` `crewCoat`) until then, so the look never changes once born.
  A crew gem recorded before the rule takes the crew coat once and keeps its eyes.
  The user's Gem Studio picks still go over it. The bundled crews name personas by
  role (`chief-of-staff`, `support-lead`), not a person's name.
- **New Session.** *Agent* is one select grouped by roster: the chosen Workspace's roster
  first (from `GET /agents?workspace=`, koordinator first), then each other roster's
  personas from `GET /rosters`, which start as `roster/name`. Each row shows picture,
  name and job title. "In Use" is per folder and by bare name: a name running in the
  Workspace is disabled in every group, one running only in another folder is free.
  Picking a persona preselects its *Type* (the agent bundle; `agent` in the request,
  which the user can override). With no answer from the folder nobody is offered. The
  New Session popover's **Launch a Team** opens the shared team launch sheet with its
  selected folder and profile prefilled.
- **Agents view.** Rosters tab (personas with Handle, the `@name` people type to
  message it, Type, Model Profile, Skills, Personality, Prompt) and Teams tab (outline
  by `reports_to`, lead marked). Selecting a team opens the shared launch sheet rather
  than launching immediately. The sheet chooses folder, profile, members, lead and
  mission; it previews the effective tree, re-parenting retained members past omitted
  managers. Launch results distinguish Started, Already Running, Not Selected and Failed.
  Member and lead choices persist in browser storage per team and folder; Reset restores
  the full team and authored lead. A storage error is shown and does not block launch.
  The folder picker applies project rosters and teams; `problems` are grouped by file.

## Not built yet

- A `GET /rosters` entry for personas that exist only inside a team.
