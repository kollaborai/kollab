# Web UI Help footer and Gem Studio access

Issue: #2301  
Status: Implemented  
Owner: Web UI maintainers  
Priority score: 12 | Blocks go-live: no

## Problem

Issue #2301 reports that six sidebar footer icons wrap onto two rows on touch
layouts. Learn and What's New are separate destinations, while Gem Studio's
all-gems list and season picker also need to remain reachable after its footer
icon is removed. The issue records the wrap as the motivating report; it does
not include a usage measurement.

## Goal and non-goals

- Show four footer icons: Hidden Agents, Apps, Help, and Settings.
- Put Learn and What's New in the Help menu, and keep the full Gem Studio
  reachable from Agent Settings > Appearance.
- Keep Learn, What's New, per-agent Appearance, and Gem Studio behavior intact.
- Do not change the pages' content, settings, saved appearance data, or engine
  routes.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | The reported two-row footer takes space on touch layouts. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 2 | It affects people using the Web UI at narrow widths; usage frequency is not measured. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | Issue #2301 reports the layout problem and states the desired paths. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 1 | The change reuses the existing menu and settings surfaces. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | No new service or stored state is introduced. |

Priority score = 3 x 2 x 2 / (1 + 0) = 12.

## User experience

- In the sidebar, select Help to open a menu with Learn and What's New. The
  Help icon remains active while either destination is open. Selecting a row
  opens that destination and closes the narrow-screen sidebar sheet.
- The Help menu is non-modal so the layer does not intercept the next click
  after navigation.
- To open the full Gem Studio, open Settings, choose Agent Settings, select
  Appearance, and choose Open Gem Studio. This opens the all-gems view with its
  season picker; the embedded Appearance editor remains focused on the selected
  agent. The embedded Appearance options panel has rounded outer corners and
  retains its scrollable options. The sessionless home screen offers Start
  Session and Guided Setup.
  If a selected local session's agent is stopped,
  Agent Settings > Session also offers Open Gem Studio because Appearance is
  unavailable for that session.
- In the Hat tab, Hat selection groups Born and Auto. Born uses the gem's
  original hat; Auto chooses a hat for its kind. Seasonal costumes cover it.
- The Help menu has no loading, empty, or error state because it uses static
  labels and does not fetch data. Destination pages and Gem Studio retain their
  existing loading, empty, and error behavior.
- PhoneLink budget for the new navigation surfaces: zero serial requests and
  zero KiB of added responses before the menu or Open Gem Studio control shows;
  no polling is added. Existing destination and appearance requests remain
  unchanged.
- Keyboard and screen-reader users reach the Help button by its accessible
  name, Help, and choose the Learn or What's New menu item. The Help button and
  active menu item expose the current page. Touch footer buttons remain 44 px;
  desktop buttons use the existing compact size.

## Surfaces

- Web UI at 1280, 820, and 390 px, including the narrow-screen sidebar sheet
  and the Web UI over PhoneLink: four footer icons, the Help menu, and the
  Appearance-to-Gem-Studio path.
- TUI: N/A; this is a Web UI navigation change.
- CLI flags, slash commands, and pipe mode: N/A.
- Desktop app and iOS / Android wrappers: N/A; no wrapper surface changes.
- Agents and the hub: N/A; no agent prompt, skill, or hub behavior changes.
- Engine routes and hook events: no contract changes. Gem Studio continues to
  use the existing appearance API.

## What people see

The sidebar footer shows Hidden Agents, Apps, Help, and Settings. Help opens
Learn and What's New. The Help button is named "Help" and is highlighted while
either destination is active. Agent Settings > Appearance shows an "Open Gem
Studio" button that opens the full Gem Studio.

## Contract

- `AppSidebar.tsx` owns the four footer controls, Help dropdown, active state,
  and closing the mobile sheet on selection. The dropdown is non-modal.
- `MenuHoverCard.tsx` supplies the Help accessible name and description.
- `App.tsx` routes Help selections to Learn and What's New and opens the full
  Gem Studio from Appearance, with a Session settings fallback when a local
  agent is stopped.
- `PanelHost.tsx` renders the embedded per-agent Appearance editor;
  `GemStudio.tsx` owns its Open Gem Studio control and full studio view.
- No URL, API shape, setting key, or stored state is added. Gem Studio keeps
  the existing `GET` and `PUT /agents/appearance` contract.

## Configuration

N/A: there is no new setting. The footer order, destinations, and entry point
are fixed by the product behavior in issue #2301.

## Packaging

Part of the existing Web UI frontend; no new package or optional plugin.

## Security and privacy

The navigation change adds no data collection, secret access, or external
service. Appearance data continues through the existing engine API and saved
state.

## Scenarios

- If the Web UI is shown at a narrow viewport, then the footer presents four
  controls in one row.
- If a user opens Help, then Learn and What's New are available as menu items.
- If a user opens either Help destination, then the Help icon indicates the
  active page and the next page interaction is not blocked by the menu layer.
- If a user selects Open Gem Studio from Agent Settings > Appearance, then the
  full all-gems studio and season picker open.
- If no session is active, the home screen has no Open Gem Studio button.
  Gem Studio remains available through Agent Settings.
- If a user edits one agent in Appearance, then the embedded editor remains
  scoped to that agent.
- If appearance data cannot be loaded or saved, then the existing Gem Studio
  error behavior applies; the new entry point does not hide the failure.

## Failure modes

1. The footer wraps at a supported narrow width: the sidebar viewport checks
   catch the extra row.
2. Help omits one destination: the menu acceptance check fails to find it.
3. The Help active state is missing on a destination: the active-page check
   fails.
4. A modal layer remains after selecting a destination: the follow-up click is
   swallowed; keep the dropdown non-modal.
5. The mobile sheet remains open after selection: the next destination is
   obscured; close the sheet on selection.
6. Open Gem Studio is missing from Appearance: the focused-entry test fails.
7. The new control opens only the focused editor: the all-gems view or season
   picker is inaccessible; route to the full studio.
8. The existing appearance save fails: preserve the existing visible error
   behavior and do not report a successful save.

## Decisions

- Issue #2301 records the decision to combine Learn and What's New under Help
  and move the full Gem Studio entry to Agent Settings > Appearance. It does
  not identify an individual decision-maker.
- The PR records that the Help menu is non-modal because the modal layer stayed
  above the destination and swallowed the next click. The PR body does not name
  the decision-maker.
- Keep the full studio separate from the per-agent embedded editor so the
  all-gems list and season picker remain available without changing the
  selected-agent editing flow.

## Build plan

- Sidebar: replace the two Help-related footer icons with one non-modal menu
  and keep its active state synchronized with both destinations.
- Gem Studio access: expose the full studio from the embedded Appearance
  settings surface while preserving the focused editor.
- Acceptance: update browser checks to use Help and Appearance and regenerate
  the workflow control inventory.

## Test plan

- Check the four footer controls and Help navigation in `sidebar-footer` and
  `learn-browser-acceptance.mjs` at the supported desktop and narrow widths.
- Check menu navigation and notice handling in
  `learn-notices-browser-acceptance.mjs`,
  `version-identity-browser-acceptance.mjs`, and the gallery and desktop-update
  browser suites.
- Check opening the full studio from Appearance in
  `issue-2301-gem-studio-from-appearance.test.tsx` and
  `gem-studio-shots.mjs`. Check the Appearance gallery corners and overflow
  in `gem-studio-preview-2326.browser.mjs`.
- Regenerate and review `tests/webui-workflow-inventory.json` after changing
  footer controls.
- Review screenshots at 390, 820, and 1280 px for footer wrapping and menu
  visibility.

## Measuring success

The browser checks show exactly four footer controls at 390, 820, and 1280 px;
both Help rows open their pages and leave the Help icon active; the follow-up
page interaction works; and Open Gem Studio opens the all-gems view with the
season picker from Agent Settings > Appearance.

## Docs, site and changelog

- Repository contract: this file.
- In-app help content: unchanged; Learn and What's New remain their existing
  destinations.
- Site: N/A; there is no website content change.
- Changelog fragment: `changes/2301.changed.md`.

## Open questions

None.
