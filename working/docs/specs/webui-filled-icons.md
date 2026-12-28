# Filled icons in the Web UI

Issue: #1940  
Status: Implemented  
Owner: Web UI maintainers

## Problem

The Web UI used outline icons from `lucide-react` across its source tree. The
design direction recorded in #1940 calls for one filled icon set without a tile
or box behind the glyphs; the outline set looked like a different product.
Issue #1940 reported 69 source files importing `lucide-react` on `main`.

## Goal and non-goals

- Render Web UI icons with filled glyphs from `@aliimam/icons`, preserving their
  existing sizes and positions.
- Bundle only the icons the Web UI uses.
- Keep icon color and on/off-state changes and provider logos out of this
  change; #1942 owns those visual changes.
- Keep the existing spinner behavior for now; #1941 owns the loader replacement.

## What people see

Every Web UI icon appears as a filled glyph, without a backing tile. Icon size,
position, surrounding layout, labels, and accessibility attributes stay as they
were.

## Contract

- `packages/kollabor-webui/frontend/package.json` adds `@aliimam/icons` and
  removes `lucide-react`.
- `packages/kollabor-webui/frontend/vite.config.ts` resolves the icon package
  to its ESM build because its package metadata names a CJS entry that is not
  shipped. Its transform marks icon factories as pure so unused icons are
  removed from both the main and phone-app builds.
- Web UI source uses the corresponding `Filled` exports. If an icon has no
  `Filled` variant, use the closest filled glyph and list each substitution in
  the PR.
- Keep aliases, `className`, labels, strings, property names, and existing
  accessibility attributes intact when replacing imports. Icon component types
  use `ComponentType<{ className?: string }>`.
- `packages/kollabor-webui/frontend/tests/icons-no-lucide-1940.test.ts` fails
  when a source file imports `lucide-react` or the package is restored as a
  dependency, and identifies the offending source file.
- The built JavaScript bundle must not grow by more than 5% against `main`.

## Scenarios

- If a later change imports `lucide-react` in Web UI source or restores the
  dependency, then the guard test fails and reports the source file or
  dependency.
- If a used icon has no `Filled` variant, then the closest filled glyph is
  selected and that substitution is listed in the PR.
- If the built JavaScript grows by more than 5% against `main`, then the
  tree-shaking transform is corrected before merge.
- If a test selects an icon through a `lucide-*` class, then the selector is
  changed to a role or test ID so the test describes the behavior rather than
  the removed library.
- If a filled glyph changes the visual bounds of a control at a supported
  viewport, then the screenshot comparison detects the layout shift before
  merge.

## Failure modes

1. A named `Filled` export does not exist: `tsc -b` fails before runtime.
2. A filled glyph is wider or taller and shifts a row: screenshot checks at
   1280, 820, and 390 pixels expose the change.
3. A test still queries a `lucide-*` class: the test fails and its selector is
   updated to a role or test ID.
4. An existing `aria-hidden` or other accessibility attribute is lost during
   import replacement: the affected icon no longer has its prior accessibility
   behavior and must be corrected.
5. A future source file imports `lucide-react`: the guard test names the file
   and fails.
6. The icon package resolves to its unavailable CJS entry: the Vite alias must
   route it to the ESM build for the frontend build to succeed.
7. Icon factories are not tree-shaken: the bundle comparison exceeds the 5%
   limit and blocks merge until the transform is fixed.

## Decisions

- Issue #1940 records the decision to use one filled icon set with no tile,
  because outline icons read as a different product. The issue snapshot does
  not name an individual decision-maker.
- Keep size and position stable, and move on/off colors, provider logos, and
  spinner replacement to #1942 and #1941 respectively, as recorded by #1940
  and PR #1948.
- The icon mapping follows the reference branch named in #1940 where available;
  otherwise, use the checked name map and preserve each import's local alias.

## Test plan

- Red first: `packages/kollabor-webui/frontend/tests/icons-no-lucide-1940.test.ts`
  fails on `main`, identifying the existing imports, and passes after the
  migration.
- Run `npx tsc -b --noEmit`, the full Vitest suite, and `npm run build`.
- Compare the built JavaScript size with `main`; keep growth at or below 5%.
- Compare dark-mode screenshots at 1280, 820, and 390 pixels against the same
  test engine. Check visible icon counts, missing glyphs, page errors, and
  layout.

## Docs and changelog fragment

- This contract: `docs/specs/webui-filled-icons.md`.
- Changelog: `changes/1940.changed.md`.

## Open questions

None.
