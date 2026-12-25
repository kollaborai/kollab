# Providers and Profiles

Issues: #1667 (design, web UI), #908 (terminal UI), #2393 (environment-backed API keys),
#2345 (OpenCode and Antigravity CLI harnesses), #3298 (copy ChatGPT sign-in code). Design:
the approved canvas v6 (Providers page, Add Provider in three steps, Profiles table with job
cells, launch with a Profile per member). This spec covers the whole app: data, engine, web UI,
terminal UI, launch flows and CLI flags.

## Problem

Model setup is split across three places that overlap. A "profile" today holds a connection
together with a model and settings; a "loadout" is a preset of model and effort on top of a
profile. The Settings dialog shows Loadouts, Model and Setup as separate areas, the terminal
has `/llm`, `/loadout` and `/setup`, and the default, fallback and voice models are three
unrelated settings in three places. People cannot tell which one decides the model a chat runs.

## Goal and non-goals

Goal: one model for the whole app.

- **Provider**: a connection Kollab runs models on. Either a harness (an agent app started over
  ACP: command, arguments, environment) or a direct connection on Kollab's own engine (Anthropic
  API, OpenAI API, ChatGPT sign-in, OpenRouter, Gemini, Azure OpenAI, or a custom endpoint in the
  OpenAI or Anthropic format).
- **Profile**: a named pick of one provider's model and an effort.
- **Jobs**: Default, Voice and Utility. Each job has one Profile in use and an optional fallback
  Profile. One Profile can do several jobs.

Non-goals: provider sign-in status, choosing which catalog models show, the "more providers"
search, and a folder per team member. The OpenCode and Antigravity CLI harnesses, originally
shown as "not built yet" on the canvas, are available through Add Provider (#2345).

## Value and priority

Every new user meets this screen first: first-time setup opens Add Provider. It decides whether
Kollab feels simple. Priority: next after the web UI refresh lanes.

## User experience

Settings > Providers (web) and `/providers` (terminal) show the provider list and the selected
provider's details. Profiles sit under it as a table with a Default, a Voice and a Utility
column; a cell reads Use, Fallback or a dash, and choosing it steps Use, then Fallback, then off.
Add Provider is three steps: Provider, Name, Connect. When a job's Profile hits a usage limit, a
rate limit or an expired sign-in, Kollab says so and offers that job's fallback; it never
switches on its own. In the Agents library, Launch opens a sheet for one agent with its name,
role and type, a Folder picker and a Profile picker. The Profile picker starts at Default and
lists each saved Profile with its provider connection, model and effort. Launch Agent starts
that agent in the chosen folder. Choosing a Profile starts its provider connection, then applies
its model and effort. Choosing Default explicitly uses the Profile assigned to the Default job,
even when the agent declares a Profile; if no Default job Profile is set, the active provider
connection supplies its own model. The New
Session model picker is unchanged. Team launch continues to choose a Profile per member.

For ChatGPT sign-in, the Connect step shows the one-time code with a copy icon beside it. The
icon copies exactly the code, then shows a check mark for three seconds. If the browser blocks
clipboard access, the dialog explains that copying failed and leaves the code selectable. The
icon has an accessible name and a phone-sized touch target. The setup guide's sign-in step keeps
its existing Copy button.

In the web Add Provider step 1, **More API providers** searches OpenAI-format hosted APIs by
provider name and displays each match's API host. The initial list is Cerebras, DeepInfra,
DeepSeek, Fireworks AI, Groq, Hugging Face, Mistral, Moonshot (Kimi), Nebius Token Factory,
Perplexity, Together AI, xAI, and Z.ai. Selecting a match chooses Custom Endpoint in OpenAI
format and fills its provider name and documented base URL. The Connect step labels the key
**API Key** without marking it optional. Any OpenAI-format API not listed can be configured
through Custom Endpoint.

The harness tiles include OpenCode and Antigravity CLI. Selecting OpenCode fills `opencode` with
the `acp` argument; selecting Antigravity CLI fills `agy acp`. Each app runs its own ACP server
and uses its own tools and sign-in (`opencode auth login` or `agy login`). When OpenCode is
missing on macOS or Linux, Check Connection suggests `npm install -g @opencode/cli`. Windows
package managers are unsupported, so Check Connection gives no npm suggestion there; use
OpenCode's standalone CLI binary. Antigravity CLI has no install suggestion.

For a direct API-key Provider, Connect lets the person paste a key or read it from an environment
variable. The web dialog derives `KOLLAB_<NAME>_API_KEY` from the Name step, replacing each
non-alphanumeric character with `_` and uppercasing the result; the terminal wizard offers the
same choice as a Space-toggle. The key field is disabled while this choice is selected. Editing
preserves the saved variable name, and turning the choice off requires a pasted key. If the
variable is missing on the engine computer, connection checks and the terminal wizard say
`<VARIABLE> is not set on this computer. Set it and restart Kollab, or paste the key instead.`

## Design images

The approved canvas (v6), one image per board state, in `docs/specs/1667-providers-and-profiles/`.
Each lane builds to these; "Not built yet" labels mark the non-goals above.

Choosing which catalog models show is built (#2343). Each model in Add Provider's Connect step
and in a Provider's details has an on and off switch; All On and All Off act on the models the
search shows. The Provider saves the switched-off names as `hidden_models`, every model picker
(web and terminal) leaves them out, and the Provider's own default model always shows.

| Image | What it shows |
|---|---|
| [providers-page-harness-dark](1667-providers-and-profiles/1667-providers-page-harness-dark.png) | Settings > Providers, a harness selected, Profiles table with job cells |
| [providers-page-harness-light](1667-providers-and-profiles/1667-providers-page-harness-light.png) | The same in the light theme |
| [providers-page-direct-dark](1667-providers-and-profiles/1667-providers-page-direct-dark.png) | A direct connection selected |
| [providers-page-custom-dark](1667-providers-and-profiles/1667-providers-page-custom-dark.png) | A custom endpoint selected |
| [providers-page-empty-dark](1667-providers-and-profiles/1667-providers-page-empty-dark.png) | No providers yet |
| [add-provider-1-provider](1667-providers-and-profiles/1667-add-provider-1-provider.png) | Add Provider step 1: pick a harness or a direct connection |
| [add-provider-2-name](1667-providers-and-profiles/1667-add-provider-2-name.png) | Step 2: name it |
| [add-provider-3-connect-harness](1667-providers-and-profiles/1667-add-provider-3-connect-harness.png) | Step 3 for a harness: ACP command, arguments, environment |
| [add-provider-3-connect-direct](1667-providers-and-profiles/1667-add-provider-3-connect-direct.png) | Step 3 for an API key connection |
| [add-provider-3-connect-sign-in](1667-providers-and-profiles/1667-add-provider-3-connect-sign-in.png) | Step 3 for a sign-in connection |
| [add-provider-3-connect-custom](1667-providers-and-profiles/1667-add-provider-3-connect-custom.png) | Step 3 for a custom endpoint |
| [launch-team](1667-providers-and-profiles/1667-launch-team.png) | Launching a team with a Profile per member |
| [launch-agent](1667-providers-and-profiles/1667-launch-agent.png) | Launching one agent with a Profile |
| [phone-providers-dark](1667-providers-and-profiles/1667-phone-providers-dark.png) | Phone width: provider list and Profiles |
| [phone-providers-light](1667-providers-and-profiles/1667-phone-providers-light.png) | The same in the light theme |
| [phone-provider-custom](1667-providers-and-profiles/1667-phone-provider-custom.png) | Phone width: a custom endpoint's details |
| [phone-provider-harness](1667-providers-and-profiles/1667-phone-provider-harness.png) | Phone width: a harness's details |

The team launch sheet's folder per member control is built (#2346). Members can start in a different folder while remaining on the team's Hub, so their sessions still connect to the team.

## Surfaces

| Surface | Today | After |
|---|---|---|
| Data (`kollabor_ai`) | `LLMProfile` (connection + model), `Loadout` (preset), three job keys | Same records; UI words Provider and Profile; one `kollabor.llm.jobs` block |
| Engine routes | `/profiles` (connections) | plus `/loadouts` CRUD and `/jobs` |
| Web Settings | Loadouts, Model, Setup areas | one Providers area (custom component), Add Provider dialog |
| Terminal | `/llm`, `/model`, `/setup` panels | `/providers`, `/profiles` (alias `/llm`), `/setup` opens Add Provider; `/loadout` and `/ld` removed; no "loadout" in any label |
| Launch | one Profile for the whole launch | one agent: a Profile or Default in the launch sheet; team: a Profile per member (web and terminal) |
| CLI | `--profile` resolves profiles then loadouts | unchanged flag; help text says Profile |
| Fallback plugin | suggests `plugins.model_fallback.loadout` | suggests the failing job's fallback |
| Voice | `kollabor.voice.responder_model` | Voice job (Use and Fallback) |

Internal names (`LoadoutManager`, `LLMProfile`, route paths) stay in this work; a later cleanup
may rename them. No user-visible text says "loadout".

## Contract

Config, one block, values are Profile (loadout) names or empty:

```json
{"kollabor": {"llm": {"jobs": {
  "default": {"use": "Sonnet High", "fallback": "Local Medium"},
  "voice":   {"use": "Haiku Fast",  "fallback": "Voice Fast"},
  "utility": {"use": "Haiku Fast",  "fallback": "Local Medium"}
}}}}
```

`kollabor_ai.jobs` is the only reader and writer: `get_jobs(config) -> Jobs`,
`set_job(config, job, use=..., fallback=..., level="global")`, `resolve(job) -> Loadout | None`
(falls back to the Default job, then the provider's own model, when a job is unset). A Profile
that is deleted is cleared from every job that named it in the same write.

Engine routes (same auth as `/profiles`):

- `GET /loadouts`, `POST /loadouts`, `PUT /loadouts/{name}`, `DELETE /loadouts/{name}`
- `GET /jobs` -> `{"default": {"use", "fallback"}, "voice": {...}, "utility": {...}}`
- `PUT /jobs` with any subset; 400 names the field when a Profile does not exist
- `POST /sessions` accepts a provider connection name or a Profile name. A provider connection
  name takes precedence if both have the same name. A Profile name starts the session on its
  provider connection and then applies that Profile's model and effort; an unknown name returns
  404. With no profile named by the caller or agent, the Default job Profile is applied, or the
  active provider connection is used when no Default job Profile resolves. The explicit
  `use_default_profile` flag selects the Default job even when the agent declares a Profile.

Web provider management (#2330, #2347) uses the existing `/profiles` routes.
ACP `command` and `env` are write-only launch inputs. All profile responses
return `acp_command: ["••••••••"]` when a command is configured, or `[]` otherwise;
they never serialize any executable, option name, or argument value. The adapter
label is a fixed known adapter label or "ACP adapter configured". Only environment
variable names are returned. No argument parser decides which saved input is safe.
OpenCode (`opencode acp`) and Antigravity CLI (`agy acp`) use their executable names as fixed
adapter labels, so saved profiles reopen with the matching harness tile. Other argument forms
remain the generic "ACP adapter configured" label. A missing `opencode` executable on macOS or
Linux reports `npm install -g @opencode/cli`; Windows receives no npm suggestion because package
managers are unsupported there. No install command is suggested for `agy`.

An unchanged whole-command marker on update preserves the stored command exactly.
To change it, supply the complete executable and argument list; partial masked
edits are refused with 422. Creation requires a real command. Connection checks
can resolve the marker using `profile_name` only for a saved ACP profile, merging
saved environment values with explicit overrides without returning either.
The web editor disables Arguments while the saved command marker is present and
explains how to replace it. Reading and partially editing saved commands is cut
from this lane because arbitrary launch syntax cannot identify private values.

Direct-provider checks reuse a resolved saved key only for the same provider kind
and endpoint. A changed kind or endpoint requires an explicitly supplied key.
The Profiles table serializes rapid job-cell transitions against the latest state.

A Profile's optional `api_key_env` stores a valid environment variable name. `/profiles` create
and update accept the name, and Profile responses return the name only. When it is set, the
named variable is the Profile's only API-key source; resolution does not fall back to a saved
key, keyring value, or `KOLLAB_API_KEY`. Saving an environment-backed Profile removes any saved
key, while supplying a pasted key clears `api_key_env`. `POST /profiles/check` reads the named
variable in the engine process and returns a clear missing-variable error when it is unset.

Migration, once, at config load: when `kollabor.llm.jobs` is missing, build it from
`kollabor.llm.default_loadout`, `plugins.model_fallback.loadout` and
`kollabor.voice.responder_model`, write it, and delete those three keys. The file is backed up
first as `config.json.bak-1667`. Kollab has no users to keep old builds working for, so the old
keys are not read again.

## Configuration

`kollabor.llm.jobs` and the Profile `api_key_env` field are new. The three old keys above are
removed by the migration.

## Security and privacy

Pasted API keys stay in the secure key path they use today. An environment-backed Profile stores
only the variable name, never its value; Profile responses may return the name but not the value.
The engine reads the value from its own environment. `/loadouts` and `/jobs` never return
secrets. Harness environment values show masked, as today.

## Scenarios

1. New user: Settings opens Providers with "No Providers Yet" and Add Provider; after Connect,
   the first Profile is created from the provider's first model and set as Default.
2. Pick Sonnet High as Default and Haiku Fast as Voice and Utility; restart; the picks hold.
3. Default hits a rate limit: the chat shows the notice with the Default fallback's name and a
   switch action; nothing switches until it is chosen.
4. Delete a Profile used as Voice fallback: the cell clears; Voice keeps its Use.
5. Launch a team in the web UI or terminal: choose one Profile for the lead and another for
   the members; each session uses that Profile's provider connection, model and effort.
6. In the Agents library, launch one agent with a named Profile: its session uses that Profile's
   connection, model and effort. Launch with Default: its session uses the Default job Profile,
   or the active connection's own model if the Default job is unset.
7. Terminal: `/profiles` lists the same table with job marks; the same picks change both UIs.
8. Add a direct API-key Provider with an environment-backed key: only the variable name is saved;
   using that Profile reads the key from the engine environment.
9. ChatGPT sign-in: copying the one-time code puts exactly that code on the clipboard and shows
   a check mark for three seconds.

## Failure modes

- Migration finds a key naming a Profile that no longer exists: that job stays empty and the
  log says which key was dropped.
- Two windows write jobs at once: last write wins per job; the panel re-reads after each action.
- A harness Profile picked for Voice: refused with "Voice needs a direct connection" (harnesses
  have no quick reply path).
- A provider removed while Profiles use it: Remove lists those Profiles and asks to remove them
  too, in one confirmation.
- An environment-backed Profile's variable is unset: Check Connection and the terminal wizard
  show which variable is missing and let the person set it or paste a key.
- The browser blocks copying a ChatGPT sign-in code: the dialog says copying failed and leaves
  the code selectable.

## Decisions

- Keep today's records and rename only the words people see; a code rename is a separate
  cleanup.
- One jobs block with a one-time migration instead of reading three old keys forever.
- The web Providers area is its own component on engine routes (like Agent Types), because
  the two-column layout and job cells do not fit the form, picker and wizard panel kinds. The
  terminal keeps panels: Providers and Profiles are picker panels, Add Provider is a wizard.
- Utility's first real uses are conversation compaction summaries and session titles. Both use
  the Utility Profile, fall back to its fallback Profile and then Default if a configured
  Utility Profile cannot load or its call fails, and use Default directly when Utility is
  unset. If no job Profile can serve a title, the resume view keeps its deterministic local
  title.

## Build plan

Each lane is one worktree under `~/dev/kollab-wt/` off fresh `origin/main`, one branch, one
draft PR, its own issue, tests red first.

1. **Core** (`kollabor_ai.jobs`, migration, engine `/loadouts` and `/jobs`, readers of the three
   old keys, fallback plugin per job). Python only. Lands first; everything else needs it.
2. **Web Providers and ACP profile API** (Settings area, Add Provider dialog, Profiles table;
   Loadouts, Model and Setup areas removed from the menu). The engine `/profiles` routes accept
   ACP commands and environment values on create/update, and return only a whole-command
   marker and environment variable names. Stored launch inputs remain private.
3. **Terminal** (`/providers`, `/profiles`, `/setup` as Add Provider, labels, `/loadout` and
   `/ld` removed). `kollabor/panels`, `kollabor/commands`, `plugins/altview`.
4. **Launch per member** (team and agent launch, web and terminal, hub).
5. **Utility and Voice fallback** (first Utility use, Voice fallback offer).

Lanes 2 to 5 run at once after lane 1 merges; they share no files except the web control
inventory, which each regenerates.

## Test plan

Lane 1: unit tests for `jobs` (get, set, resolve, delete cascade), migration (each old key, a
missing Profile, an existing jobs block left alone), the four routes, and the fallback plugin
choosing the failing job's fallback. Lanes 2 and 4: vitest for each table and dialog state,
screenshots at 1280, 820 and 390 in both themes. Lane 4 also tests that a team's chosen Profile
activates its provider connection, model and effort in that member's session; single-agent launch
tests Profile selection, Default job resolution and fallback to the active connection. Lane 3: a
tmux spec per panel. Issue #2393: test that an explicitly named environment key round-trips without
saving its value, that a missing variable reports a clear error without falling back, and that
web and terminal Add Provider preserve, clear and validate the selection. Issue #3298: test that
copying places the exact ChatGPT sign-in code on the clipboard and that clipboard refusal shows
the failure message while leaving the code selectable.

## Measuring success

First-run setup to first chat without opening any other settings area; no "loadout" string in
any rendered screen (a test greps the built web bundle and the terminal panel output).

## Docs, site and changelog

`docs/features/providers.md` replaces the loadout and setup pages; each lane adds its own
`changes/<issue>.<section>.md`.

## Open questions

None blocking lane 1.
