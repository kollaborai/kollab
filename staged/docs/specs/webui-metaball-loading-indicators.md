# Web UI metaball loading indicators

Issue: #1941
Status: Implemented
Owner: Web UI

## Problem
Loading states use independently styled spinning refresh icons across the frontend, making busy indicators inconsistent. Rendering each metaball in its own WebGL context would exhaust browser limits on pages with many loaders.

## Goal and non-goals
Use one metaball loader for every frontend busy state. Every size uses the morphing goo with one shared WebGL context across all loaders. The SVG ring is only the fallback when WebGL is unavailable or its context is lost. This does not change when existing busy states appear or how their requests work.

## What people see
Full-view loads use a 56 px metaball. Buttons, rows, tools and other compact states use 12–32 px loaders. Every size morphs; all loaders share one WebGL context and respect reduced-motion preference.

## Contract
`src/components/ui/metaball-loader.tsx` exports `MetaballLoader({ size, speed })`. It preserves the Louis Studios attribution. Every size renders to a 2D canvas copied from the shared WebGL renderer, the root does not shrink in flex layouts, and unavailable or lost WebGL falls back to the SVG ring.

## Scenarios
- If a full view is opening, then a 56 px metaball loader is shown.
- If a compact busy state is active, then the morphing metaball goo is shown at its selected size using the shared WebGL context.
- If WebGL is unavailable or lost, then the SVG ring remains visible.
- If reduced motion is preferred, then neither renderer animates.
- If a loader unmounts, then it unregisters from the shared renderer; the animation loop stops when no visible animated loaders remain.

## Failure modes
- All loader instances share one WebGL context, regardless of size or count.
- WebGL initialization or linking failure switches to SVG.
- A lost WebGL context switches to SVG.
- `flex-shrink: 0` preserves the requested dimensions in rows.
- Effect cleanup unregisters loaders and stops the shared animation loop when it has no remaining work.

## Decisions
The existing prototype loader is the visual source; its reduced-motion and context-loss behavior is tightened to meet the explicit issue contract.

## Test plan
`tests/metaball-loader-1941.test.tsx` guards all frontend source against `animate-spin`, verifies that size 16 renders to canvas, checks that 20 mixed-size loaders create one WebGL context, and checks SVG fallback when WebGL is unavailable. `tests/metaball-loader-1941-browser-proof.mjs` stages both full and compact busy states, verifies that compact pixels change over time, and saves a screenshot.

## Docs and changelog fragment
- `docs/features/webui-loading-indicators.md`
- `changes/1941.changed.md`

## Open questions
None.
