# Web UI browser workflow inventory

Issue: #910
Status: Implemented
Owner: Web UI maintainers

## Problem

The browser acceptance suite registry and CI lane assignments can drift from the
coverage documentation. A source scan finds candidate JSX controls but cannot
prove that they are reachable or exercised. The coverage page also listed
several workflows as missing after their browser suites had been added.

## Goal and non-goals

Maintain a versioned, machine-checked map from major Web UI workflows, controls,
and important states to browser acceptance suites or explicit limitations. Keep
all registered deterministic browser suites selected by CI. This inventory does
not claim exhaustive runtime discovery of every conditional control and does not
turn live services into CI dependencies.

## What people see

Maintainers can inspect `tests/webui-workflow-inventory.json` and find the
controls/routes, actions and states associated with each current browser suite,
plus workflows that still have manual or live-service gaps.

## Contract

The JSON manifest uses version 1. Each workflow has a name, controls, states,
status, coverage references and suite names when automated. A manual workflow
must state its limitation. The Node test verifies every registered parallel
suite is named and that listed suites exist. It also compares the complete set of
static JSX controls and event-driven components with the manifest's manual
candidate audit. A new, removed or moved candidate therefore requires an explicit
inventory update.
The scanner includes native controls, every uppercase or member-expression JSX
component, lowercase custom-element tags containing a hyphen, JSX elements with
event props, interactive roles or `tabIndex`, and elements with prop spreads
because a spread can supply those attributes indirectly. Treating every custom
component and custom element as a candidate intentionally permits false
positives; the inventory keeps them as manual candidates until maintainers
confirm reachability and map them to a workflow. This avoids silently skipping
custom action primitives based on their names or tag casing.
Candidates remain marked manual until maintainers verify reachability and map
them to a workflow; the source scan does not prove runtime reachability. CI
already runs every registered suite through its bounded isolated runner and
uploads logs/screenshots on failure.
When source changes make the candidate audit stale, maintainers can run
`npm run inventory:workflow` from `packages/kollabor-webui/frontend`. The
command replaces only `staticControlCandidates.candidates` from the current
TSX scan, leaving the rest of the inventory available for review in the diff.

## Scenarios

- If a suite is added to the parallel registry, then the workflow inventory test
  fails until the suite is mapped.
- If an inventory entry references an unknown suite, then the inventory test
  fails.
- If a workflow is not automated, then the inventory names the missing proof
  and the relevant limitation.
- If a test uses a real remote service, physical device or third-party account,
  then it remains outside deterministic CI unless an explicit isolated target
  and authorization exist.
- If a static candidate is added, removed or moved: the inventory assertion
  names `npm run inventory:workflow`, whose output updates only the candidate
  list and leaves the other manifest data unchanged.

## Failure modes

1. Missing manifest: the inventory test fails.
2. New suite omitted from inventory: the inventory test fails.
3. Typo in suite identifier: the inventory test fails.
4. Workflow omits control or route names: the inventory test fails.
5. Workflow omits meaningful states/actions: the inventory test fails.
6. Manual status lacks a limitation: the inventory test fails.
7. External service is unavailable: deterministic suites remain isolated; live
   service coverage is documented as a limitation.
8. A reachable chat attachment control has no browser proof: the inventory
   records its add, preview, upload, error and removal states as a manual gap.
9. A static JSX candidate is added, removed or moved without updating the audit:
   the inventory test fails; every listed candidate remains an explicit manual
   gap until it is mapped to verified workflow coverage.
10. A reachable dialog close, cancel or action primitive is added without a
    workflow disposition: the scanner candidate audit or control workflow test
    fails.

## Decisions

- Store the machine-checked list beside browser tests so suite and inventory
  changes can be reviewed together.
- Keep the human-readable overview in `docs/quality/webui-browser-coverage.md`.
- Classify static JSX candidates as candidates only; do not claim scanner output
  proves runtime reachability or coverage.

## Test plan

- `tests/webui-workflow-inventory.test.mjs` validates required fields, status,
  known suites, complete registered-suite mapping, static candidate audit and
  explicit live limitations.
- `tests/workflow-inventory-regen-2205.test.mjs` runs the CLI against a stale
  candidate list and checks scanner parity, unchanged non-candidate data, and
  actionable mismatch guidance.
- `tests/recovered-chat-row-inventory-910.test.mjs` requires the recovered chat row
  controls (paging, retry and single-part expansion) to have an inventory entry.
- Existing runner tests verify the suite list, CI lane assignment, worker bound,
  isolation, timeout and cleanup behavior.
- Browser acceptance scripts exercise mocked or synthetic flows; no live service
  is contacted by this inventory change.

## Docs and changelog fragment

- `docs/quality/webui-browser-coverage.md`
- `changes/910.added.md`

## Open questions

None.
