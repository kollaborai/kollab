# Web Settings Shell

Issue: #1676
Status: Implemented
Owner: Web UI

## Problem
The Settings dialog presents its areas as a row of tabs, which makes the settings surface crowded and difficult to navigate, especially on small screens. Setup's provider choice and the session profile also require opening dropdowns for short, known choice lists.

## Goal and non-goals
Give Settings a compact left menu with one filled icon per real area and a visible App Settings / Agent Settings scope switch. On phones, show the area menu first and the selected content as a second screen with a back action. Show provider choices in Setup and session profile choices as direct actions.

Do not add areas without implemented content. Agent Settings remains limited to its existing Appearance and Session areas. Agent type editing, context meter, model picker, AppSidebar, and SessionPanel are outside this change.

## What people see
Desktop Settings places the title and scope switch above a vertical area menu, with the selected area's title and content beside it. A shortcut from the session model picker opens Providers directly, including on a phone. On a phone, Settings otherwise opens to the area list; choosing an item opens its content, and Back returns to the list. Setup step one presents providers as a selectable list with provider marks. Session presents profiles as one-tap choices.

## Contract
The shared `SettingsShell` owns the area menu and the phone menu/content transition. `panel-model.ts` owns the area ids, labels, icons, and existing panel mappings. `PanelHost.tsx` maps selected areas to the existing daemon panels and local surfaces; it does not introduce another save or state path. Long provider option labels render as direct choices in `FieldRenderer.tsx`; session profile choices remain controlled by `SessionSettings.tsx` and apply through the existing session API.

The compact, borderless Settings dialog uses the mesh backdrop. Existing routes, panel actions, scope state, settings persistence, and slash-command mappings remain intact.

## Scenarios
- If Settings opens on desktop, then the real areas appear in a left menu and no top tab row is shown.
- If Settings opens on a phone, then the menu appears first; choosing an area shows its content, and Back returns to the menu.
- If the Setup wizard is on provider selection, then each provider is directly selectable and no select dropdown is used.
- If a session has profiles, then each profile is a one-tap choice; applying still uses the existing session profile action.
- If an area has no implemented content, then it is absent from the menu.
- If a slash command targets an existing area, then it still opens that area.

## Failure modes
1. A requested area id is unknown: existing tab-state handling falls back to the first real area.
2. A provider list has no options: the current daemon-provided wizard content and its validation remain visible.
3. A profile list is empty: the current session profile remains represented as a choice.
4. The selected profile fails to apply: existing error reporting remains visible and the session is not reported as updated.
5. A panel action fails: existing panel error and draft-retention behavior remains in force.
6. The viewport changes between phone and desktop widths: the shell resets to the appropriate menu or content view.

## Decisions
- Use `@aliimam/icons` Filled glyphs already used by the frontend, to match the existing icon system.
- Reuse existing panel ids, daemon actions, and current Agent Settings behavior to preserve current settings contracts.
- Add only settings areas backed by real content in this lane; areas owned by other work remain out of scope.

## Test plan
- `tests/settings-shell-1676.test.tsx`: first verify it fails against the tab-row/dropdown implementation; then verify the area menu, provider choices, and one-tap session profiles.
- Run the frontend typecheck, discovery check, Vitest suite, Node tests, E2E runner, and Vite build from the frontend directory.
- Regenerate and validate the Web UI workflow control inventory after the Settings navigation changes.

## Docs and changelog fragment
- Update `docs/features/web-settings-panels.md` to describe the menu layout and current real areas.
- Add `changes/1676.changed.md`.

## Open questions
None.
