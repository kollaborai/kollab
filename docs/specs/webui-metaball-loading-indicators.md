# Web UI metaball loading indicators

Issue: #1941
Status: Implemented
Owner: Web UI

## Problem
Loading states use independently styled spinning refresh icons across the frontend, making busy indicators inconsistent and creating unnecessary WebGL contexts if the same effect is used at icon scale.

## Goal and non-goals
Use one metaball loader for every frontend busy state. Sizes below 32 px must use SVG and avoid canvas/WebGL. This does not change when existing busy states appear or how their requests work.

## What people see
Full-view loads use a 56 px metaball. Buttons, rows, tools and other compact states use 12–32 px loaders. Small loaders use an SVG bead ring; all sizes respect reduced-motion preference.

## Contract
`src/components/ui/metaball-loader.tsx` exports `MetaballLoader({ size, speed })`. It preserves the Louis Studios attribution. Small sizes render SVG only, the root does not shrink in flex layouts, and failed or lost WebGL contexts fall back to SVG.

## Scenarios
- If a full view is opening, then a 56 px metaball loader is shown.
- If a compact busy state is active, then the metaball SVG ring is shown at its selected size without creating a WebGL context.
- If WebGL is unavailable or lost, then the SVG ring remains visible.
- If reduced motion is preferred, then neither renderer animates.
- If a loader unmounts, then its animation frame and WebGL context are released.

## Failure modes
- Small sizes never allocate a canvas, limiting live WebGL contexts.
- WebGL initialization or linking failure switches to SVG.
- A lost WebGL context switches to SVG.
- `flex-shrink: 0` preserves the requested dimensions in rows.
- Effect cleanup cancels animation and releases GPU resources.

## Decisions
The existing prototype loader is the visual source; its reduced-motion and context-loss behavior is tightened to meet the explicit issue contract.

## Test plan
`tests/metaball-loader-1941.test.tsx` guards all frontend source against `animate-spin` and asserts that size 16 renders SVG without canvas. `tests/metaball-loader-1941-browser-proof.mjs` stages both full and compact busy states and saves a screenshot.

## Docs and changelog fragment
- `docs/features/webui-loading-indicators.md`
- `changes/1941.changed.md`

## Open questions
None.
