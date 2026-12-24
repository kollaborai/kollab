# Character preview activities

- Issue: #2779
- Status: Implemented
- Owner: Web UI
- Priority score: 3 | Blocks go-live: no

## Problem
In Agent Settings > Appearance, an installed character preview plays its idle
pose but does not expose the other animations in its manifest. People cannot
inspect those animations before saving an appearance. Issue #2779 reports this
gap and identifies Clay Walker and Puddle (2D) as concrete examples. No usage
frequency measurement is available.

## Goal and non-goals
People can preview every supported activity mapped by an installed character
before saving their appearance. The preview row follows the manifest and resets
to Idle when a newly selected character does not support the current activity.

This does not add animation authoring or upload, persist preview selection, add
Random Look to characters, or change the gem activity row or gem Random Look.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Lets people inspect a character's existing animations before saving. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 1 | Applies to people previewing installed characters; no broader usage data is available. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | The issue gives concrete examples, but no frequency measurement. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | Adds manifest-driven controls and regression coverage to the existing Appearance UI. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | Uses the existing character manifest and preview lifecycle. |

Priority score = 3 x 1 x 2 / (2 + 0) = 3. Blocks go-live: no.

## User experience
- In Agent Settings > Appearance, choose an installed character. If its manifest
  maps more than one activity, a Preview activity row appears below the preview.
- Select a button to play that activity. When switching to a character that
  does not map the selected activity, the preview returns to Idle.
- The row uses the already-loaded character manifest. It adds no sequential
  requests, response bytes, or polling for the web UI or a phone using PhoneLink.
- While the existing character catalog loads or fails, its current loading or
  error behavior remains in effect. A character with no usable activity map, or
  only an Idle mapping, has no activity row.
- The row has the accessible name “Preview activity”, uses the existing radio
  group keyboard behavior, and keeps coarse-pointer targets at least 44 px high.
  On a narrow screen, the row scrolls horizontally.

## Surfaces
- Web UI at 1280, 820 and 390 px: the Appearance preview shows the row when
  applicable; narrow screens scroll the row horizontally. PhoneLink uses the
  same web UI and existing character catalog data.
- TUI: N/A; the feature is only in the web Appearance UI.
- CLI flags, slash commands and pipe mode: N/A; no command or CLI behavior changes.
- Desktop app and iOS / Android wrappers: N/A; no wrapper-specific behavior
  changes.
- Agents and the hub: N/A; this does not change agent behavior or remote tools.
- Engine routes and hook events: N/A; the existing preview path is used.

## What people see
The row is labelled “Preview activity”. It presents manifest-supported
activities in a fixed order: Idle, Thinking, Working, any directly mapped
working aliases, Speaking, Dance, Error, Dreaming, Waiting, Booting and Offline.
Working uses a preview activity that resolves to the character's `working`
animation. A character that maps all five working aliases gets no Working
choice, because no agent state reaches that animation in the app either.
Unmapped activities are omitted. Characters with only Idle show no
row. Flat avatars continue to show none.

## Contract
The Appearance UI reads `visual.activities` from the selected installed
character manifest and creates one preview choice for each supported activity,
in the fixed order above. The “Working” choice sends an existing working alias
so the character activity resolver selects the `working` animation. Preview
selection is UI state only. If a character change makes the selected activity
unavailable, the selected value and rendered preview return to `idle`.

The feature uses the existing Web UI component, character catalog and preview
activity resolver. It adds no route, request shape, persisted field, package or
hook event.

## Configuration
N/A: there are no new settings. Activity availability comes from each character
manifest, and its order is fixed in the UI.

## Packaging
N/A: this is part of the existing Web UI and is not a plugin or separate app.

## Security and privacy
The feature reads animation mappings already present in the selected character
manifest and plays them in the local preview. It adds no secrets, identity data,
network request or persisted state.

## Scenarios
- If an installed character maps Idle and other activities, then its preview
  shows controls for the mapped activities and each control plays its animation.
- If a character maps only Idle, then no activity row appears.
- If the selected character changes and the new character lacks the current
  activity, then the preview returns to Idle.
- If a gem is selected, then the existing gem activity row and Random Look
  behavior remain unchanged.
- If a flat avatar is selected, then no character activity row appears.

## Failure modes
- If the character has no `visual.activities` object, then no activity row appears.
- If the character maps only Idle, then no activity row appears.
- If the selected activity is missing on a newly selected character, then the
  selection resets to Idle.
- If the existing character catalog is loading, then its existing loading UI
  remains visible and no new request is started for this feature.
- If the existing character catalog fails, then its existing error behavior
  remains visible; this feature adds no retry or fallback service.

## Decisions
- Issue #2779 defines the user outcome and character examples; the PR implements
  that contract in the existing Appearance UI.
- Keep activity order fixed so the same mapped activities appear predictably.
- Use the existing working activity resolver and keep preview selection
  transient rather than adding persisted state.
- Preserve gem controls and Random Look behavior.
- Leave out Working when typing, reading, searching, messaging and tasking are
  all mapped. `resolveActivity` reaches `working` only as their fallback, so the
  app never plays it; a preview button for it would show something an agent
  cannot do.

## Build plan
- Web UI lane: use the existing Appearance preview, read activities from the
  selected manifest, render the controls and reset unsupported selections. The
  regression test covers mapped activities, empty cases and selection changes.

## Test plan
- `character-preview-activities-2779.test.tsx`: verify mapped activities and
  order, the no-row cases, playback selection and reset to Idle on character
  change. The test is written before the implementation and fails without it.
- Verify the existing Appearance and gem preview tests, TypeScript check,
  workflow inventory, browser acceptance proof, responsive layouts and build.
- Review the spec text against the implementation and acceptance criteria; no
  runtime test exercises the documentation itself.

## Measuring success
Acceptance is met when Clay Walker exposes six controls and Puddle (2D) exposes
four, each control plays its mapped animation, a character change resets an
unsupported choice to Idle, and the layouts at 1280, 820 and 390 px have no
horizontal page overflow.

## Docs, site and changelog
- Repository spec: this file.
- Site, Learn topics and in-app help: N/A; the feature needs no new instructions.
- Changelog: the PR includes `changes/2779.added.md`.

## Open questions
None.
