# Workspace folder picker

Issue: #1945  
Status: Implemented  
Owner: Web UI

## Problem
Code and Git use a folder select plus a separate browser, while New Session already has a unified workspace picker. The browser must list the agent's filesystem, which can be on a different computer from the engine.

## Goal and non-goals
Use one picker for Code, Git, and New Session. Keep New Session's default value empty; Code and Git use the agent's absolute default path. Do not change the folder browsing API.

## What people see
Code and Git show Default, Folders, Browse, and a typed path in the workspace picker. The agent folder appears first, marked Default, with its branch when available. Browse errors remain in the popover.

## Contract
`WorkspacePicker.tsx` accepts either the engine `api` or a `FolderSource` (`list`, `browse`, optional `recentLabel`, `help`, and `absolute`). `CodeEditorView.tsx` memoizes a source backed by `/code/folders` data and `/code/folders/browse`; its default selection remains absolute. The picker keeps the popover within the viewport. `folder-browser.tsx` is removed.

## Scenarios
- If Code or Git opens for a remote agent, then the source lists that agent's computer.
- If the agent's default folder is selected, then Code and Git use its full path; New Session still stores an empty value for its engine default.
- If a typed path cannot be browsed, then the error appears in the picker and the current folder does not change.

## Failure modes
- Engine listing for a remote agent: agent source owns both listing and browsing.
- Source recreated during render: memoize it to avoid repeated requests.
- Narrow viewport: cap popover width at viewport width minus 2rem.
- Browse failure: show an error inside the picker and preserve selection.
- Large folder: show the first browse page returned by the endpoint.

## Decisions
The issue author approved the prototype at `proto/mockups-1681` (`02c627a26`); implementation is reapplied to the current base and preserves its Filled icon set.

## Test plan
Red-first: `tests/workspace-picker-source-1945.test.ts`. Verify the source contract, agent endpoint ownership, memoization, absolute default, popover bound, and removal of the standalone browser. Live proof: switch folders in Code and Git and confirm both follow the selected workspace.

## Docs and changelog fragment
`changes/1945.changed.md`.

## Open questions
None.
