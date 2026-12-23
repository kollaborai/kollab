# Agent dock and two-agent rooms

Status: Draft
Owner: Web UI and Engine
Priority score: 15 | Blocks go-live: no

## Problem
The supplied sidebar captures show long model identifiers cutting off in narrow rows,
full-height chrome and, after extended use, hats without bodies. The last symptom's
original trigger is unknown. Finding one agent requires scanning multiple folders.

## Goal and non-goals
Keep chosen agents close, find the rest by identity or folder, and speak to two
running sessions together. Preserve their looks, prompts, permissions, and order.
The primary star is a navigation preference. It grants no coordinator powers.

## Value and priority
Value 5 for two recipients, reach 4 for frequent switching, confidence 3 from
direct user reports, effort 3 for UI and persistence, upkeep 1 for stream changes.

## User experience
Pin from the row menu or drag to the top. Move a pin to the first position to
make it primary. Slide neighboring agents aside to preview an insertion between pins.
Expand folders or search across them. The device and folder counts include pins.
Show the full identity and agent type after 450 ms of hover or immediately on keyboard
focus. Close the previous card on leaving a pin and skip the delay on direct
switches between pins. Drop on the center of a second mascot to name a room
or choose New Room from the menu. Creating a room
sends nothing. Each send targets both selected sessions. Failures identify the
recipient. Keep private chat rows out of the room. On each send, the engine
supplies the peer's last completed room reply as prompt context only. After both
answer, each gets one turn to respond directly to the other's first answer.
Stop exchange in round one skips these turns. Already submitted work can finish.
Only the open sending view waits for answers, up to five minutes. Closing,
reloading or losing either connection disarms it. Never
broadcast the room input or inject unrelated pending Hub notes into that turn.
Each room has the same three-dot and context menus as an agent. Keep the
room button visible even before hover. Rename Room and Remove Room act on
that specific room without switching the active chat.
Require confirmation for removal and preserve both agents and their chats.
Show the normal sidebar as soon as the sessions arrive. Reuse the bundle list
per folder. No history polling or stream per sidebar row. An open room uses
two concurrent chat streams with the existing snapshot and paging bounds.

## Surfaces
Web, desktop and phone shells use the same sidebar, drawer and settings. Retain
wheel sizing and a keyboard and touch alternative for drag actions. No TUI, CLI,
pipe, Hub protocol or agent launch changes. Remote attachment rules still apply.

## What people see
Pinned, Make Primary, New Room and Sidebar Settings. Keep the provider logo
beside the identity. Show the role as text in the hover card and expose it to
screen readers. The card opens beyond the pins when the window has room.
Hide model names by default. Display task or tool activity and approval status
when available. Preserve real error messages and empty states.
Wait for the first chat snapshot before aiming the hop. Empty conversations
land on the greeting and conversations with history land beside the composer.

## Contract
Reuse scoped sidebar order keys, Agent Types and workspace bundle metadata.
Keep room membership bound to session IDs. Use the existing authenticated
session streams, dedicated room admission, unique room input IDs and turn linkage. Do not infer
membership from similar names. Agent replies never trigger automatic reply loops.

## Configuration
Per-browser pins, folds, rooms and display switches. Show names, activity and provider
icons by default. Motion respects the system preference. The settings gear
and agent row shortcut share App Settings → Sidebar Settings. Preview all
five switches and reset defaults locally. Only Save changes display preferences.
Incomplete Prompts and Schedules responses leave the settings menu available.

## Packaging
Core shell, existing renderer, drag library and bundled provider marks.

## Security and privacy
No credentials, conversation text or tool arguments in dock settings. Only
explicit Send dispatches user text. No new relay grants. A room uses the existing
chats and their context. Explain this before creation. Keep the browser
out of peer reply selection. Authenticate both existing queue scopes,
check for daemon changes during lookup and require a prior common input.
Only take completed assistant text from a single-input turn, up to 8,000
characters. Treat it as untrusted context. The only automatic input has the
shared question ID followed by one `-reply` suffix. Require both daemons to
recognize the same latest question ID and text, with completed answers.
Retry with the same ID. Replayed history and second-round replies cannot
start another exchange. Never fall back to plain chat for an outdated daemon.
Room turns skip Hub broadcasts, pending Hub notes and Hub messaging tools.
Agents retain their existing tools and history outside these Hub controls.

## Scenarios
If a folder closes, pins remain usable. If a row is hidden, its pin disappears.
If a session goes away, a room cannot silently send to a replacement. If one
recipient fails, retry only that input. Missing type metadata leaves the role line out.

## Failure modes
Invalid preferences fall back to defaults. Missing marks are omitted. A cancelled
drag takes no action. Disconnected recipients stop new sends. Mixed private turns
are excluded. Unavailable graphics keep a fallback. Reduced motion skips travel.

## Decisions
The request sets the visual direction and the two-recipient behavior. Use
a separate naming step and target the mascot to preserve drag sorting.

## Build plan
Connect shared sidebar rows, pin controls, scoped rooms,
and motion. Test renderer recovery separately from the interaction flows.

## Test plan
Check hover and focus labels, provider visibility, room filtering, retry,
pin order, hidden agents, folder folds and browser interactions at 1440, 820
and 390 pixels in light and dark. Run an isolated tmux check.

## Measuring success
Two initial inputs and at most one follow-up per agent, zero unrelated rows, no clipped
controls or horizontal scroll, and a usable identity when rendering is interrupted.

## Docs, site and changelog
Update README, the agent and component guides and changes/agent-dock.added.md.
No site publication in this worktree.

## Interface checks

- [Desktop room after two sends](../screenshots/agent-dock-1440.png) uses the
  engine routes, queue and simulated assistant replies for two test sessions.
- [Tablet display preferences](../screenshots/agent-dock-820.png) shows the
  preview and five switches in App Settings.
- [Phone room menu](../screenshots/agent-dock-390.png) shows the two actions
  available from the sidebar. The tablet and phone use a fixture catalog.

## Open questions
A forced WebGL context restore reproduced the hats-only failure. Reapply
transparent clearing and scissor testing before repainting the shared atlas.
The trigger on the original device remains unknown.
