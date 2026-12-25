# Gem routines, expressions, hats and seasons

Issue: #2326
Status: Implemented
Owner: Web UI
Priority score: 6 | Blocks go-live: no

## Problem

Issue #2326 reports that gems in the web UI used one fixed animation for each
activity, so agents in the same state moved in lockstep. It also reports a
single error look, flat hat drawings, and only Halloween and Christmas seasonal
looks. These are reports in the issue; it contains no usage measurement or
frequency data.

## Goal and non-goals

Give each gem activity with a routine mode a varied, readable performance, add
an expressive error state, improve hat shading, and provide seasonal costumes
and ambient effects for six additional holidays. Keep the gem's appearance tied
to the existing agent activity and appearance settings.

This feature does not change agent execution, status meanings, provider
behavior, network APIs, appearance persistence formats, or the terminal UI. It
does not add controls for choosing a routine or changing its rotation period.

## Value and priority

These are retrospective estimates for ranking because the issue did not include
measured usage or an effort estimate.

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Reduces repetitive, synchronized movement and makes errors and seasons more expressive. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | People using the web UI see gem states in agent rosters; actual frequency was not measured. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | The issue has a concrete problem statement and proposal, but no usage study. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | The delivered change spans the web gem renderer, appearance engine alignment, and focused tests. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Routine art and calendar windows may need occasional maintenance. |

Priority score = 3 x 3 x 2 / (2 + 1) = 6.

## User experience

The user is anyone viewing agents in the web UI. When an agent changes activity,
the gem uses that activity's routine mode. A routine starts with that mode and
then changes on a randomized interval; it does not immediately repeat the
previous routine when another choice exists. Transitions blend between
routines. The `done` mode plays one routine for each celebration rather than
rotating continuously. Reduced motion (`still`) keeps the Classic routine.

The gem's existing appearance supplies its color, face and hat. An automatic
season uses the current calendar window; a chosen season uses that costume.
Seasonal hats cover birth hats while that season is active. Holiday hats are
excluded from the Everyday birth-hat pool.

This feature adds no async data load, network request, or polling. There is no
feature-specific empty state. Activity values without a routine mapping keep
their existing single look. Gem Lab provides inspection views for routines,
hats and seasons; it is a developer inspection surface, not a required user
step.

Accessibility follows the existing avatar contract: a gem with an accessible
label is exposed as an image with that label; an unlabeled decorative gem is
hidden from assistive technology. Reduced motion stays on the Classic routine.
No separate keyboard controls are added.

## Surfaces

- Web UI at 1280, 820 and 390 px, including the agent roster and other existing
  gem placements. The animation stays within the existing gem layout box; props
  may use the renderer's existing overhang.
- Phone over PhoneLink: the same web UI rendering; this feature adds no requests
  or polling.
- TUI, CLI flags, slash commands and pipe mode: N/A; they do not render these
  web gem animations.
- Desktop app and mobile wrappers: use the web UI surface where they display
  the web UI; no wrapper-specific controls are added.
- Agents and hub: N/A; the feature reads the existing agent activity and does
  not add tools, prompt content, remote execution or hub behavior.
- Engine routes and hook events: N/A; there is no route or event contract
  change.

## What people see

Gems have multiple short routines for resting, thinking, busy, reading, talking,
done, dreaming, stuck and error. Each mode has Classic at routine index zero.
The error mode includes routines such as Pound It, Facepalm, Pillow Scream and
Duck Blame. Busy includes Super Mode, which uses two laptops and completes its
full routine span. Routines may move the body, change eyes, mouth or gaze, hide
or show existing props, and draw effects or held props.
Temple Tap draws its thinking label beside the gem, clear of its hat.
The first laptop stays solid while Super Mode's second one fades in or out, also
when the gem turns. The wall of Wall Push is not drawn.

All 25 hats use shaded drawings. The seasonal set includes New Year,
Valentine's Day, St. Patrick's Day, Easter, Fourth of July and Thanksgiving in
addition to Halloween and Christmas. Each added holiday has two hats and an
ambient effect. Gem Lab can show each routine mode, hats and seasons.
The stuck mode's Hand Raised routine shows a larger palm with a thumb, including
at sidebar size.

## Contract

The browser gem renderer maps existing activities to nine routine modes:
resting, thinking, busy, reading, talking, done, dreaming, stuck and error.
Other activities retain their existing single look. Every mode's first routine
is Classic. The renderer selects a weighted routine, avoids an immediate repeat
when there is another eligible choice, and honors a routine's minimum span when
it exceeds the mode's rotation interval. A routine that needs hands is not
selected while the gem's hands are already occupied.

Routines are implemented in `packages/kollabor-webui/frontend/src/components/gems/`
with shared behavior in `gem-routines.ts`, `gem-engine.ts`, `gem-props.ts` and
`gem-face.ts`, and per-mode lists under `routines/`. Hat drawings live in
`gem-hats.ts`; seasonal appearance is defined alongside the existing gem face
and appearance behavior. The engine's birth-hat pool in
`packages/kollabor-engine/src/kollabor_engine/gem_appearance.py` remains aligned
with the web UI's Everyday hat group. No API or stored schema is added.

Gem Lab exposes `view=routines&mode=<mode>`, `view=hats` and `view=seasons` for
inspection. The avatar continues to use its existing activity, appearance,
season and accessible-label inputs.

## Configuration

There is no new setting. Existing appearance controls continue to select an
automatic or explicit season and the gem's saved appearance. Routine selection,
weights and timing remain fixed in code so the same activity drives animation
without another per-user setting.

## Packaging

This is part of the existing web UI gem renderer, with the engine birth-hat
pool kept consistent. It is not a plugin or separate app because gem rendering
is an existing web UI surface.

## Security and privacy

The feature draws locally from existing gem and activity data. It adds no
network request, secret access, telemetry or information shared with a relay.

## Scenarios

- If an agent enters a mapped activity and motion is enabled, then its gem picks
  a routine for that mode and may rotate to another without an immediate repeat.
- An initially idle gem starts with Classic so a short visit can save a plain
  portrait before its resting routines begin rotating.
- If an agent remains in one mapped mode, then routines change within that
  mode's configured interval, with longer minimum spans honored.
- If a turn completes, then `done` plays one routine for that celebration.
- If an agent errors, then its gem uses the error routine list and can show the
  laptop and error props.
- If reduced motion is active, then the gem keeps the Classic look.
- If an automatic season is active, then the seasonal costume replaces the
  birth hat; outside a holiday window, the Everyday appearance applies.
- If a caller supplies an activity without a routine mapping, then the existing
  single-look rendering remains in use.

## Failure modes

- If the browser cannot mount the canvas renderer, the avatar falls back to its
  existing saved headshot when available, or to its static gradient fallback.
- If a routine selection has no positive eligible weight, the picker falls back
  to routine zero (Classic).
- If a mode has no prior routine to avoid, any weighted eligible routine may be
  selected; no prior state is required to render the first frame.
- If an activity has no routine mapping, its existing single-look animation is
  retained rather than inventing a routine mode.
- If the browser is offline, gem rendering still works from local code and
  current in-memory agent data; this feature makes no network call.
- If motion is reduced, the renderer uses Classic rather than shuffling.

## Decisions

- Classic remains routine zero in every mode so reduced-motion users and
  existing visual expectations have a stable baseline. This follows issue
  #2326's acceptance criteria and the implemented routine contract.
- A routine cannot immediately repeat when another eligible routine exists;
  this meets issue #2326's explicit acceptance criterion.
- Holiday hats remain outside the Everyday birth-hat pool so adding a seasonal
  group cannot change default gem identities. This matches the issue proposal
  and the implemented engine/web UI alignment.
- Routine timing is code-owned, with per-routine weights and spans, rather than
  user-configurable. The issue proposes these as animation behavior, not as a
  new preference.

## Build plan

- Web renderer and per-mode routines: implemented in the gem component and its
  routine modules; owns the visual behavior and rotation contract.
- Appearance and season alignment: implemented in the web appearance code and
  the engine birth-hat pool; owns Everyday versus seasonal hat selection.
- Gem Lab and regression coverage: implemented with routines, hats and season
  inspection views and focused web UI and engine tests.

## Test plan

- `packages/kollabor-webui/frontend/tests/gem-routines-2326.test.ts`: routine
  no-repeat selection, weight/span behavior and error mode.
- `packages/kollabor-webui/frontend/tests/gem-seasons-2326.test.ts`: holiday
  calendar windows.
- `packages/kollabor-webui/frontend/tests/gem-hands-2326.test.ts`: hands-full
  routine selection behavior.
- `packages/kollabor-engine/tests/test_gem_appearance.py`: birth hats remain in
  the Everyday group.
- Inspect every routine mode, hat and holiday in Gem Lab; verify reduced motion
  uses Classic and confirm gems in a mixed roster do not move in lockstep.
- TUI tmux spec and live phone proof: N/A because no TUI or phone-specific
  behavior is introduced. Check the web roster at 1280, 820 and 390 px.

## Measuring success

The feature is successful when all nine routine modes expose Classic and their
routines in Gem Lab, weighted selection never repeats back-to-back when an
alternative exists, configured spans are honored, every holiday window maps to
its intended season, and birth hats stay within the Everyday group. These are
verified by the focused tests and Gem Lab inspection; no telemetry is added.

## Docs, site and changelog

- Repository docs: this spec records the feature contract. No README or agent
guide change is needed for a visual web UI feature.
- In the app: Gem Lab is the inspection tool; there are no new user commands or
  Learn topics.
- kollabor.ai: no site, screenshot or demo change is part of this PR.
- Changelog: the PR already carries its issue-specific entry in
  `changes/2326.added.md`.

## Open questions

None.
