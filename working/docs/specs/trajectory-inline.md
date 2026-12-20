# Inline trajectory record details

Issue: #1944
Status: Implemented
Owner: Web UI

## Problem
Selecting a trajectory record puts its detail in a separate inspector, away from the row.

## Goal and non-goals
Open one record's detail below its row in either layout, with the same selection shared across layouts. Remove the inspector and sheet. History loading and filtering stay unchanged.

## What people see
Click, Enter, or Space toggles a row. Its chevron opens and its title, time, duration, token counts, error state, and Input, Output, and Thinking tabs appear beneath it. Escape closes the open row; detail content is bounded and scrollable.

## Contract
`TrajectoryView` owns the selected record ID. `TrajectoryTable` and `TrajectoryWaterfall` render the shared selection and expose `aria-expanded`. `TrajectoryRecordDetail` renders content inline. `TrajectoryInspector` is removed.

## Scenarios
- If a record opens in either layout, then switching layouts shows that record open.
- If opened detail is below the viewport, then its region scrolls into view.
- If Escape is pressed, then the open row closes.
- If Enter or Space is pressed on a row, then it toggles.

## Failure modes
- A scroll effect returning a Promise must not be treated as a React cleanup.
- Long output stays within a maximum height and scrolls inside the detail.
- Narrow screens wrap long content, including unbroken strings, without horizontal overflow.
- Selection remains a single shared record across both layouts.
- Keyboard activation and Escape work without pointer input.

## Decisions
Use the existing selected ID in `TrajectoryView` so both layouts remain synchronized; accepted in issue #1944. Keep content formatting and metadata from the existing inspector.

## Test plan
`tests/trajectory-inline-1944.test.tsx` covers detail rendering, both layouts, shared selection, keyboard controls, scroll behavior, bounded content, and removal of the inspector. Live proof: open and close rows in both layouts, use arrows and Escape, and check console and page errors while closing.

## Docs and changelog fragment
This spec and `changes/1944.changed.md`.

## Open questions
None.
