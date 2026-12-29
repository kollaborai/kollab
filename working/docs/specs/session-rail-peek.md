# Folded session rail peek

Issue: #1943  
Status: Implemented  
Owner: Web UI

## Problem
The folded session panel hides controls behind small icons; opening it manually pins it open.

## Goal and non-goals
Reveal the panel on nearby pointer movement or keyboard focus while preserving the folded rail controls. Touch input continues to use the rail.

## What people see
The rail expands from 2.5rem to 15rem over 300 ms. It opens after 60 ms near the rail and folds after 250 ms away. “Keep Session Panel Open” pins it.

## Contract
`components/shell/SessionPanel.tsx` owns `FoldedRail`. It measures the rail and mounted panel with `ResizeObserver`, caps panel height to the viewport, mounts the panel only while open and for 300 ms after closing, and removes pointer listeners on unmount.

## Scenarios
- If a pointer comes within 32 px of the rail, then it opens after 60 ms.
- If the pointer leaves, then it closes after 250 ms.
- If a panel popover has the pointer, then the panel remains open.
- If keyboard focus enters the rail, then it opens; leaving focus closes it.
- If the pointer is touch input, then hover does not open the panel.
- If the user pins the panel open, then hover does not control it.

## Failure modes
- Closed panel controls are unmounted, avoiding duplicate test IDs while folded.
- Opening and closing use 60 ms and 250 ms timers, reducing flicker at the threshold.
- Panel height is capped to the viewport and remains scrollable when its contents are taller.
- Touch pointer movement does not trigger hover; rail controls remain available.
- Pointer listeners and pending timers are removed when the rail unmounts.

## Decisions
Use the approved #1943 prototype behavior, ported into the current component without its unrelated changes.

## Test plan
`tests/session-rail-peek-1943.test.tsx` covers near/away timing, measured sizes, delayed unmount, popovers, touch, focus, and listener cleanup. Browser live verification covers pointer paths and page errors.

## Docs and changelog fragment
`changes/1943.added.md`.

## Open questions
None.
