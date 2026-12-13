# Kollab operations guidance nudge

Issue: #2836

Status: Implemented

Owner: Agents and Hub

Priority score: 6 | Blocks go-live: no

## Problem

The request is for an agent-facing harness operations guide: how Kollab runs,
where its global and project state lives, how agent work is scheduled, and how
machines join and operate a network. The bundled `kollabor-harness` skill
already covers extensibility and internals, but its current description does
not explicitly cover these operator questions. The existing Crystal nudge
retrieves prior-session memories and requires a Crystal store; it does not
point to the installed skill. These facts were confirmed in the current
`kollabor-harness` skill and `HubPlugin` hook registration.

## Goal and non-goals

Goal: when a user asks a Kollab operations or harness how-to question, the
agent notices that its available skill catalog contains `kollabor-harness`
and reads its listed file before answering.

Non-goals: auto-activating the skill, assigning it to additional profiles,
replacing `kollab-development`, changing user-facing help, or building a new
skill library or discovery service.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1-5 | 3 | Reduces wrong or stale operational answers. |
| Reach | 1-5 | 2 | Relevant to users operating Kollab agents and networks. |
| Confidence | 1-3 | 3 | The user explicitly described the required topics and agent perspective. |
| Effort | 1, 2, 3, 5, 8 | 2 | Extend one bundled skill and add one guarded input hook. |
| Upkeep | 0-2 | 1 | Operational details need source checks as the harness changes. |

Priority score = 3 x 2 x 3 / (2 + 1) = 6. Does not block go-live.

## User experience

1. The user asks a Kollab operations question, such as how the app routes a
   turn, where global state lives, how to schedule an agent, or how to join a
   network.
2. Before the model answers, the Hub plugin checks that the current input is
   not a slash command or system message, matches the operations-help scope,
   and the active agent's skill catalog includes `kollabor-harness`.
3. The model receives a short system-context nudge to read the catalog's
   listed `SKILL.md` path and verify live state.
4. Unrelated requests, code implementation/debugging questions, and agents
   without the skill receive no nudge.

Loading/empty/failure: the hook injects nothing when its catalog or LLM service
is unavailable, when the skill is absent, or when the input does not match.
Remote budget: N/A, no screen or route is added. Accessibility: N/A, no new
interactive controls.

## Surfaces

- Web UI: uses the same input event only where it enters the Hub agent's
  `USER_INPUT_POST` pipeline; browser-path parity is not verified in this
  change.
- TUI: the hook runs at display priority for normal user input; no new command,
  widget, or modal.
- CLI and pipe mode: no flag or command is added; behavior applies only when
  those inputs emit the same event in a Hub-enabled runtime.
- Desktop and mobile wrappers: no native UI changes. This nudge is scoped to
  the running agent's event pipeline.
- Agents and hub: the existing skill stays assigned to its current profiles;
  the hook checks the active profile's catalog. No network message is sent.
- Engine routes and hook events: adds a Hub-owned `USER_INPUT_POST` hook at
  display priority; does not add an event or route.

## What people see

No visible label or command. The model receives a system-context pointer to
the existing skill file when the gate matches.

## Contract

- `HubPlugin.register_hooks()` registers
  `hub_kollabor_harness_help_nudge` for `EventType.USER_INPUT_POST` at
  `HookPriority.DISPLAY` so solo agents also receive it.
- The callback reads the input via `content_to_text`, checks the current
  `state_service.list_skills()` snapshot for the exact skill name, then uses
  `llm_service.inject_system_message(...,
  subtype="kollabor_harness_help_nudge")` under `_history_lock`.
- The matcher rejects slash/system messages, unrelated requests, and explicit
  source-code implementation/debugging terms. It does not log user text.
- The existing `kollabor-harness` skill is extended in place; no profile
  assignments change.

## Configuration

N/A: no setting is introduced. Availability follows the current agent's skill
catalog and existing profile assignments.

## Packaging

The operations content belongs in the bundled `kollabor-harness` skill. The
small contextual nudge belongs in the Hub plugin because it already owns the
user-input hooks and state-service integration.

## Security and privacy

The hook checks a parsed in-process skill catalog and adds only a static
system message. It does not send user input over the network, persist it, or
log its contents. It does not activate a skill or change permissions.

## Scenarios

- If a user asks where Kollab keeps global state and the active profile has
  the skill, then the model is told to read its catalog path.
- If a user asks how to schedule a persistent agent job, then the model is
  directed to the guide that distinguishes Kollab Schedules, in-memory hub
  cron, and OS crontab.
- If a user asks how to join or trust a network, then the model is directed to
  the guide and its canonical network documentation.
- If a user asks about an unrelated app or a source-code implementation task,
  then the matcher does not inject the operations pointer.
- If the active agent lacks `kollabor-harness`, then the callback injects
  nothing and makes no availability claim.
- If Crystal stores are missing, then this independent hook can still inject.
- If the agent is solo, then the general Hub hook registration still installs
  the callback.

## Failure modes

1. State service missing: skip without interrupting the user's turn.
2. Skill listing raises or is unavailable: skip; do not guess availability.
3. Skill absent from the current catalog: skip.
4. LLM service missing: skip.
5. Injection fails: log a generic debug message without user text; preserve the
   original input.
6. Matcher false negative: the agent answers without the operations guide;
   refine the narrow matcher from observed examples.
7. Matcher false positive: unrelated requests receive a pointer; keep source
   request exclusions and review trigger examples.

## Decisions

- Extend `kollabor-harness` rather than create a duplicate skill: current
  profiles already expose it and its scope already covers the running harness.
- Keep existing profile assignments: availability is checked at runtime, so
  profiles without the skill are not told they have it.
- Do not auto-activate: the system prompt already exposes each available
  skill's file path and tells the agent to read relevant skills.
- Register outside mesh-only hooks: solo agents also receive operational help.
- Distinguish the three scheduler types because they have different
  persistence and execution ownership.

## Build plan

- Skill and docs lane: extend `bundles/skills/kollabor-harness/SKILL.md`,
  point to current network/schedule docs, add this spec and
  `changes/2836.added.md`.
- Hub lane: add the guarded matcher and `USER_INPUT_POST` callback in
  `plugins/hub/plugin.py`; preserve input on every skip or error.
- Dependency: none; the existing skill catalog and system-message API supply
  the required contract.

## Test plan

Planned focused cases in
`tests/unit/test_issue_2836_kollabor_harness_help_nudge.py`: matching Kollab
operations questions; excluding unrelated questions, slash commands, system
messages, and source-code implementation/debugging; skill present/absent;
missing state/LLM services; Crystal stores absent; and solo registration.
No test file was added or run for this issue in this pass.

## Measuring success

Success means one nudge for each matching case with the skill present and zero
for negative cases or missing skills. Validate with focused tests and an
observed injection. The implementation emits no user-content telemetry.

## Docs, site and changelog

- Repository docs: extend the existing skill and link to
  `docs/guides/connect.md` and `docs/specs/webui-hub-cron-jobs.md`.
- In-app help, Learn pages, website, screenshots, and demo: N/A, this is an
  agent-context feature without a new user-facing surface.
- Changelog: `changes/2836.added.md`.

## Open questions

None.
