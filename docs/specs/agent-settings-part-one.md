# Agent Settings: Appearance, Session and Hub

Issue: #1946  
Status: Implemented  
Owner: Web UI

## Problem
An agent's appearance and live session controls are split between Gem Studio, Properties and the session panel's Hub switch.

## Goal and non-goals
Give each agent one settings dialog for Appearance, Session and Hub. Appearance is available only while the agent is online. Prompt, type, skills, MCP and plugin settings are outside this part.

## What people see
The Agent Settings dialog opens from the agent row menu, Settings, or by double-clicking its gem. A gem double-click selects Appearance; row menu opens Session. The Hub switch reflects confirmed engine state and reports failures.

## Contract
`App.tsx` owns the target session id and dialog state. `PanelHost.tsx` renders agent areas; `SessionSettings.tsx` renders session data and Hub. `GemStudio.tsx` exposes embeddable `AgentAppearance`. `AgentSidebarRow.tsx` labels the row action Agent Settings. Panel fields may include optional `group`; Voice uses named groups, and `FormPanel.tsx` renders them as subareas. The settings target is a session id, with active-session data filling missing remote fields.

## Scenarios
- If the agent is offline, then Appearance is hidden and Session opens.
- If the agent is online, then its gem opens Agent Settings on Appearance.
- If agent A is selected while B is active, then all edits target A.
- If Hub is switched off, then it leaves the hub after engine confirmation and reads off.
- If the Hub request fails, then the switch returns to its prior state and shows the error.
- If a panel has no `group`, then it renders as before.

## Failure modes
- Missing identity prevents opening agent settings.
- An offline or missing live agent hides Appearance.
- A failed Hub request restores the prior switch value and reports the error.
- A stale target session falls back to the active session's data.
- Ungrouped fields remain visible in existing panels.
- Embedded Appearance does not open a nested dialog.

## Decisions
The accepted issue and prototype `02c627a26` define the UI scope. Use the session id as the target so the active chat does not redirect edits.

## Test plan
`packages/kollabor-webui/frontend/tests/agent-settings-part-one-1946.test.ts` covers agent dialog entry, targeting, embedded Appearance, Hub rollback and optional groups. `tests/unit/test_issue_1946_panel_field_group.py` covers omitted and present field groups. Live proof: open from the row menu, gem double-click and Settings, then switch Hub.

## Docs and changelog fragment
`changes/1946.added.md`.

## Open questions
None.
