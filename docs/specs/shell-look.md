# Shell look refresh

Issue: #1942
Status: Implemented
Owner: Web UI

## Problem
The shell differs from the approved design: dark chat has its own gray fill, controls use plain tooltips where a short explanation helps, and Learn topic names have inconsistent casing.

## Goal and non-goals
Match the approved shell slice, including hover cards on wide screens, transparent dark chat surfaces, title-cased Learn topics, and correct first-render mobile layout. Keep the existing component system, tokens, and Filled icon set.

## What people see
The Agent/Agents header switch and green selected sidebar row sit on a black lattice sidebar. Dark chat surfaces are transparent; light chat remains light. Menu controls and the microphone show explanatory hover cards on screens at least 1024 px wide. Learn topic titles use Title Case.

## Contract
The shell remains in the existing Web UI owners: `App.tsx`, `components/shell/AppSidebar.tsx`, `components/ui/sidebar.tsx`, `styles.css`, `components/assistant-ui/thread.tsx`, `components/shell/MenuHoverCard.tsx`, the listed UI primitives, `hooks/use-mobile.ts`, and `learn/topics/*.json`. `useIsMobile` derives its initial value from `matchMedia`. The moved #1940 details use `onOffIcon` in `src/lib/utils.ts` and provider marks in Setup via `components/shell/CliBadge.tsx`.

## Scenarios
- If the pointer rests on the microphone button on a wide screen, then the card with what a press does opens; when the pointer leaves, it closes.
- If the screen is narrower than 1024 px, then hover cards do not open.
- If the theme is light, then chat keeps its light background.
- If the first render is below the mobile breakpoint, then mobile layout is used immediately.

## Failure modes
- A click leaves a hover card open: pointer press closes it and suppresses focus reopening.
- A narrow touch layout shows a hover card: cards are disabled below 1024 px.
- The sidebar lattice appears under chat text: the lattice is scoped to the sidebar.
- A phone first renders desktop layout: initial state reads `matchMedia`.
- Learn sibling titles drift in casing: all topic JSON titles are checked together.

## Decisions
- Approved prototype at `02c627a26` is the visual reference; the current branch remains the source of truth. Decision: issue author, as recorded by the issue's accepted status and reference.
- Keep `@aliimam/icons` Filled icons and existing UI primitives. Decision: issue contract.

## Test plan
`tests/shell-look-1942.test.tsx` pins the hover-card registry and captures the first render of `useIsMobile`. Run the Web UI type check, test discovery, Vitest, Node tests, browser runner, and Vite build from the issue brief. Review screenshots at 1280, 820, and 390 px in dark and light.

## Docs and changelog fragment
`changes/1942.changed.md`.

## Open questions
None.
