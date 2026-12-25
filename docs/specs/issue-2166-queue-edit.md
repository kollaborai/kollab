# Edit a queued message

Issue: #2166
Status: Implemented
Owner: Web UI
Priority score: 6 | Blocks go-live: no

## Problem
Phone users cannot correct a waiting message without removing and retyping it. The issue reports this friction; frequency is not measured.

## Goal and non-goals
Move a waiting text message into the composer for correction. Long press on Send is out of scope.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 3 | Avoids retyping |
| Reach | 1–5 | 2 | Applies during active turns |
| Confidence | 1–3 | 2 | Reported need |
| Effort | 1–8 | 1 | Existing cancellation path |
| Upkeep | 0–2 | 1 | Shared UI behavior |

Priority = 3 × 2 × 2 / (1 + 1) = 6.

## User experience
Select Edit on a queued text row. Once cancellation succeeds, its text is appended to the current draft with a blank line, and focus and cursor move to the end. Image or incomplete rows cannot be edited. A cancellation failure shows the existing queue error and leaves the draft intact. Empty and loading queue behavior remains unchanged. No additional request is made beyond the existing cancellation; there is no new polling. The existing cancellation response is a small JSON object. Edit has an accessible row-specific label and uses the existing queue button styling.

## Surfaces
- Web UI at 1280, 820, 390 px and PhoneLink: shared queue list and composer.
- TUI, CLI and pipe mode: no change.
- Desktop and mobile wrappers: shared web UI.
- Agents and hub: no new tools or prompts; existing remote session transport applies.
- Engine routes and hooks: existing cancellation route and lifecycle events only.

## What people see
Edit appears immediately before Remove for complete text rows. Cancellation errors use the existing queue error.

## Contract
The web UI queue projection records whether a row is safe to edit. The queue panel calls the existing cancellation route before transferring text to the assistant-ui composer. Images and incomplete projections are excluded.

## Configuration
No new setting; the behavior is fixed for all shared queue views.

## Packaging
Core web UI: this modifies the existing shared queue and composer.

## Security and privacy
The existing authenticated cancellation request crosses the same boundary as Remove. No new data or secrets leave the computer; existing transport rules apply.

## Scenarios
If cancellation succeeds, append the full queued text to the current draft. If it fails, leave the draft untouched. If a row has an image or cannot be fully represented, do not offer Edit.

## Failure modes
- Agent takes input first: cancellation fails and the draft stays unchanged.
- Connection fails: the existing queue error is shown.
- Row has not arrived: editing is unavailable until content is known.
- Row is truncated: editing is unavailable to avoid losing content.
- Multiple actions overlap: existing pending-action guard permits only one.

## Decisions
The issue specifies cancellation before editing, blank-line separation, image exclusion, and no long-press gesture.

## Build plan
One web UI lane owns the queue projection, panel, composer integration, tests, and documentation; it relies on the existing cancellation contract.

## Test plan
Red-first rendered queue tests cover an empty composer, draft, image and cancellation race. Verify the shared view at phone and desktop widths with a deterministic staged queue. Phone device trial follows after merge.

## Measuring success
A person can correct a waiting text message without retyping; no usage telemetry is added.

## Docs, site and changelog
Update the queue user documentation and changelog fragment. No landing page, demo or in-app help change is needed.

## Open questions
None.
