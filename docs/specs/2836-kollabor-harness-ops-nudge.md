# Contextual skill nudges for Kollab help

Issue: #2836

Status: In progress

Owner: Agents and Hub

Priority score: 6 | Blocks go-live: no

## Problem

Agents need to point users to the right Kollab guide when they ask how the
harness works, where its global and project state lives, how agent work is
scheduled, how to connect a network, or how to run a self-hosted relay without
kollabor.ai. Creation requests need separate guidance: `kollabor-harness`
covers Kollab plugins, while `mascot-creation` covers agent mascots and hats.
The Crystal nudge recalls prior-session memories and requires a Crystal store;
it does not select an available skill for the current request.

## Goal and non-goals

Goal: classify matching Kollab operations and creation requests, check the
active agent's skill catalog, and tell the model to read only the relevant
available skill files before answering.

Non-goals: auto-activating a skill, changing profile assignments, replacing
`kollab-development`, changing user-facing help, or adding a skill discovery
service.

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

1. The user asks how Kollab works, where its state lives, how to schedule an
   agent, connect or self-host a network, or create a Kollab plugin.
2. A mascot, character, avatar, or agent-hat request selects
   `mascot-creation`. A compound request may select both skills.
3. Before the model answers, the Hub hook checks the active agent's skill
   catalog for each exact skill name, then adds a static system-context nudge
   naming only those skills that are present.
4. The model is told to read each available skill's listed `SKILL.md` path.
   The nudge does not activate a skill or claim that a missing skill exists.
5. Unrelated requests, slash commands, system messages, and requests whose
   relevant skill is absent receive no nudge.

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

- `HubPlugin.register_hooks()` registers `hub_contextual_skill_nudge` for
  `EventType.USER_INPUT_POST` at `HookPriority.DISPLAY`, including in solo mode.
- The callback reads input via `content_to_text`, selects
  `kollabor-harness` and/or `mascot-creation`, and checks the current
  `state_service.list_skills()` snapshot for each exact name. It injects one
  static system message with subtype `kollabor_skill_nudge` under
  `_history_lock`.
- The callback skips missing services, failed catalog reads, and unavailable
  skills. It rejects slash commands, system messages, and unrelated requests.
  It does not log user text or exception details.
- `kollabor-harness` is extended in place and `mascot-creation` remains the
  mascot workflow source; no skill assignments change.

## Configuration

N/A: no setting is introduced. Availability follows the current agent's skill
catalog and existing profile assignments.

## Packaging

Operations and plugin guidance belongs in `kollabor-harness`; mascot
instructions stay in `mascot-creation`. The small contextual nudge belongs in
the Hub plugin because it owns the user-input hooks and state-service
integration.

## Security and privacy

The hook checks an in-process skill catalog and adds only a static system
message. It does not send user input over the network, persist it, or log it.
Failure logs contain no exception details. It does not activate a skill or
change permissions.

## Scenarios

- If a user asks how to create a custom Kollab plugin and the active profile
  has `kollabor-harness`, then the model is told to read that skill's catalog
  path.
- If a user asks to create an agent mascot or hat and the active profile has
  `mascot-creation`, then the model is told to read that skill's catalog path.
- If a user asks where Kollab keeps global state and the active profile has
  `kollabor-harness`, then the model is told to read that skill's catalog path.
- If a user asks how to schedule a persistent agent job, then the model is
  directed to the guide that distinguishes Kollab Schedules, in-memory hub
  cron, and OS crontab.
- If a user asks how to join or trust a network, then the model is directed to
  the guide and its canonical network documentation.
- If a user asks about an unrelated app or a source-code implementation task,
  then the matcher does not inject the operations pointer.
- If the active agent lacks one or both skills, then the callback names only
  relevant available skill(s), or injects nothing when neither is present.
- If Crystal stores are missing, then this independent hook can still inject.
- If the agent is solo, then the general Hub hook registration still installs
  the callback.

## Failure modes

1. State or LLM service missing: skip without interrupting the user's turn.
2. Skill listing raises or is unavailable: skip; do not guess availability or
   log exception details.
3. A skill is absent from the current catalog: omit it; skip if none remain.
4. Injection fails: log a generic debug message without user text or exception
   details; preserve the original input.
5. Matcher false negative: the agent answers without the relevant guide;
   refine the narrow matcher from observed examples.
6. Matcher false positive: an unrelated request receives a pointer; review
   trigger examples and exclusions.

## Decisions

- Keep separate workflows: `kollabor-harness` covers operations and plugin
  creation, while `mascot-creation` owns mascot instructions.
- Keep existing profile assignments: availability is checked at runtime, so
  profiles without a relevant skill are not told they have it.
- Do not auto-activate: the system prompt already exposes each available
  skill's file path and tells the agent to read relevant skills.
- Register outside mesh-only hooks: solo agents also receive matching help.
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

Focused cases in
`tests/unit/test_issue_2836_kollabor_harness_help_nudge.py`: plugin, mascot,
network, and schedule routing; unrelated and negative requests; slash and
system-message exclusions; skill present/absent; missing services; catalog and
injection failures; privacy-safe logging; compound requests; and solo hook
registration.

## Measuring success

Success means each matching request names only relevant skills present in the
active catalog, while negative cases and failures inject nothing. Focused tests
are the behavioral evidence; the hook emits no user-content telemetry.

## Docs, site and changelog

- Repository docs: extend the existing skill and link to
  `docs/guides/connect.md` and `docs/specs/webui-hub-cron-jobs.md`.
- In-app help, Learn pages, website, screenshots, and demo: N/A, this is an
  agent-context feature without a new user-facing surface.
- Changelog: `changes/2836.added.md`.

## Open questions

None.
