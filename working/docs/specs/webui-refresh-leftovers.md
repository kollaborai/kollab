# Web UI refresh leftovers

Issue: #2140  
Status: Implemented  
Owner: Web UI

## Problem

Three pieces from the approved #1681 design are missing or incomplete on main: Learn topic glyphs, the context row's hover card, and the working view shortcut hint.

## Goal and non-goals

Show one filled icon for every Learn topic in its menu and heading, expose the context menu card on hover without changing context click or drag behavior, and show only shortcuts that main binds. Do not add shortcuts or change Learn navigation, context controls, or view behavior.

## What people see

Each Learn topic has its matching filled icon in the topic list and heading. Hovering Context shows the existing Context card. Hovering Terminal shows `⌃``; other view cards have no shortcut hint.

## Contract

- `LearnPage.tsx` maps every stable `LearnTopicId` to the approved filled icon and reuses that icon in both locations.
- `SessionPanel.tsx` wraps the context meter in `MenuHoverCard` with `MENU_CARDS.context`; existing meter click and pointer drag remain active.
- View hints are sourced from the keys handled by `App.tsx`; currently only Terminal is bound to Ctrl+`.

## Scenarios

| If | Then |
|---|---|
| A topic is selected or listed | Its matching icon is shown. |
| Context is hovered | Its hover card appears. |
| Context is clicked | Its meter card opens or closes. |
| The threshold bar is dragged | Its threshold changes. |
| A view with a bound shortcut is hovered | Its hint appears. |
| A view has no bound shortcut | No hint is shown. |

## Failure modes

- Missing topic mapping: TypeScript rejects an incomplete `Record<LearnTopicId, ...>`.
- Missing icon in the menu: the Learn icon test fails.
- Missing icon in the heading: the Learn icon test fails.
- Hover card obscures context click: the panel interaction test fails.
- Hover wrapper breaks pointer capture or drag: the threshold interaction test fails.
- Stale shortcut hint: the view hover test checks the currently bound key.

## Decisions

Marco approved the `proto/mockups-1681` design at `02c627a26`. This port keeps main's session backed context meter and only shows its currently working Ctrl+` shortcut; no key bindings are added.

## Test plan

`tests/refresh-leftovers-2140.test.tsx` covers list and heading icons, context hover/click/drag, and the working view hint. Run this focused test once red before implementation, then 20 times after all commits, alongside the frontend checks in the writer brief.

## Docs and changelog fragment

This spec and `changes/2140.added.md` document the implementation.

## Open questions

None.
