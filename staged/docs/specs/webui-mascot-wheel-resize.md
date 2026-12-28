# Resize web UI mascots with the scroll wheel

Issue: #1933
Status: Implemented
Owner: Web UI

## Problem

People cannot adjust the displayed size of an agent mascot from the web UI. Issue #1933 requests a wheel interaction and records that scrolling did not change the gem's canvas or slot size on the tested screens. The implementation adds bounded resizing to the mascot positions that share the `MascotAvatar` component.

## Goal and non-goals

Goal: let people grow and shrink a mascot with the pointer wheel while keeping each position within a predictable size range and preserving normal scrolling and browser zoom.

Non-goals: changing page zoom, resizing the Gem Studio stage or look grid, or adding resizing to unrelated avatar surfaces.

## What people see

- Hover a mascot and scroll up to grow it; scroll down to shrink it toward its normal size.
- The greeting gem appears on the home screen when a next agent is available and in a session welcome. The composer gem and sidebar agent rows are also adjustable.
- Sidebar rows grow together. The home greeting and session welcome share a size; the composer has its own size.
- Holding Ctrl while scrolling leaves the browser's zoom gesture alone. Scrolling away from a mascot or past either size limit scrolls the page or list normally.

## Contract

There are no API routes or server-side state. `MascotAvatar` in `packages/kollabor-webui/frontend/src/components/agents/Avatar.tsx` uses `useWheelSize` from `use-wheel-size.ts` to size the rendered avatar.

The positions and bounds are:

| Spot | Surfaces sharing its size | Base size | Maximum |
|---|---|---:|---:|
| `greeting` | Home screen's next-agent gem and session welcome gem | 112 px | 3× base |
| `composer` | Gem beside the message box | 56 px | 3× base |
| `sidebar` | Local, offline, remote, and contact rows | 56 px | 2× base |
| `pinned` | Pinned agent portraits, scaled down on narrow shelves | 76 px | 1.35× base |

Each spot persists its rounded pixel size as `kollab.mascot-size.<spot>` in browser local storage. On load, a missing, invalid, or non-positive value starts at the base size; a saved value is clamped to that spot's bounds. Mounted avatars with the same spot synchronize within the current window through the `kollab:mascot-size` custom event.

Wheel travel applies `size × exp(-deltaY × 0.0025)`, clamped between the base and maximum. Negative `deltaY` grows the avatar; positive `deltaY` shrinks it. Line-mode deltas are converted at 16 px per line; other deltas are used as reported. The listener ignores Ctrl-wheel and calls `preventDefault` only when the size changes.

Owning UI files: `packages/kollabor-webui/frontend/src/components/agents/Avatar.tsx`, `packages/kollabor-webui/frontend/src/components/agents/use-wheel-size.ts`, `packages/kollabor-webui/frontend/src/App.tsx`, `packages/kollabor-webui/frontend/src/components/Thread.tsx`, and `packages/kollabor-webui/frontend/src/components/shell/AppSidebar.tsx`.

## Scenarios

- If a person hovers the greeting gem and scrolls up, then it grows from 112 px up to 336 px; scrolling down returns it toward 112 px.
- If a person scrolls over any sidebar row, then all mounted sidebar mascot rows use the same updated size, capped at 112 px. Pins resize together independently of rows.
- If a person scrolls over the composer gem, then only the `composer` spot changes, from 56 px up to 168 px or back toward 56 px.
- If Ctrl is held during a wheel gesture, then mascot sizing does not consume the gesture and browser zoom remains available.
- If the pointer is outside a mascot, or its size is already at the bound in the requested direction, then the wheel can scroll the page or list normally.
- If the page reloads after a size change, then each spot restores its saved size within its current bounds.

## Failure modes

1. No size is saved for a spot: that avatar starts at its normal size.
2. A saved size is non-numeric or non-positive: that avatar starts at its normal size.
3. A saved size is below the base or above the maximum: it is clamped into the allowed range.
4. A wheel gesture would move past either bound: the size stays at the bound and the event is not prevented, so the page or list can scroll.
5. Ctrl is held during the wheel gesture: the sizing hook ignores it, leaving browser zoom behavior intact.
6. No greeting or composer mascot is rendered because no agent is available there: there is no mascot wheel target on that surface.
7. Browser storage is denied: the mascot uses its base size for this page, and wheel resizing still works for mounted mascots; the size cannot persist across reloads.

## Decisions

- The Web UI implementation in PR #1949 stores a separate preference per spot so greeting, composer, and sidebar sizing do not interfere with one another.
- Repeated instances with the same spot share the size through a window event; this keeps sidebar rows visually consistent without server state.
- The base-to-cap range prevents unbounded growth, while leaving wheel events unhandled at a limit preserves page and list navigation.

## Test plan

- `packages/kollabor-webui/frontend/tests/mascot-wheel-size-1933.test.ts` and `packages/kollabor-webui/frontend/tests/mascot-wheel-size-storage-1933.test.ts`: cover growth and shrinkage, both bounds, the sidebar's lower cap, accumulation of small trackpad deltas, and resizing when browser storage is denied.
- Keep the web UI workflow inventory current for every `MascotAvatar` call site.
- In browser proof, exercise sidebar rows, greeting, and composer at desktop and narrow viewport widths; confirm shared sidebar sizing, persistence, no overlap, and normal scrolling at bounds.

## Docs and changelog fragment

- This feature contract: `docs/specs/webui-mascot-wheel-resize.md`.
- User-visible change: `changes/1933.added.md`.

## Open questions

None.
