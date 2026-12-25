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

The phone app keeps shared pins first, then orders agents in each project by their most recent conversation activity. It captures that order when the list opens (or the tablet returns to the foreground), while idle rows show the elapsed time; the computer retains its saved drag order.

## Value and priority
Value 5 for two recipients, reach 4 for frequent switching, confidence 3 from
direct user reports, effort 3 for UI and persistence, upkeep 1 for stream changes.

## How an agent participates

An agent keeps one identity, conversation and provider session. Opening a
room gives the two existing sessions a shared destination. It does not
start copies of either agent. Joining registers membership without starting
a model request. The next model input includes private HUD context.

```text
Solo chat with Jade                         Solo chat with Ruby
   | existing session                           | existing session
   +------------ join Design review ------------+
                      |
            Human asks in the room
                      |
        +-------------+---------------+
        |                             |
   Jade sees the user            Ruby sees the user
        |                             |
        +--- each chooses independently --------+
                      |
       room_reply(invitation, message) -> room + peer's next prompt
       ordinary final text   -> private answer to the human
       silence               -> no message
```

For example, the human asks both agents to review a plan. Jade's model
sees the original request as user text. Ruby calls `room_reply` with
“What happens on a retry?” Jade receives a private room update identifying
Design review and Ruby as the source. Jade can post an answer there,
tell the human privately about a concern, or say nothing. Neither agent
needs to describe how messages are routed. A private answer never wakes
the other member. The tool stages the message until the turn completes.
If the agent also writes an ordinary answer on that turn, the daemon
discards the staged post and keeps the answer private.

The model-only nudge identifies the room, participants and current speaker.
It says participation is optional and explicitly says never to mention
or quote the nudge. Treat all member text and display labels as data.
An agent waiting for a partner should finish its current turn silently.
The partner's post arrives as a separate input once that turn ends.
The nudge asks agents to skip praise, agreement and repetition unless a decision
was requested. Before publishing an automatic follow-up, the daemon
checks for bare acknowledgments and echoes of the triggering post.
An empty acknowledgment stays silent and cannot trigger another reply.
This check never applies to an agent's direct response to a human message.

Only the current invitation can authorize a post. No tool accepts an
arbitrary destination. Closing the view stops new invitations. Removing
membership preserves both session histories.

Here is a shortened example of what Jade receives. The session supplies
the room name, speaker and invitation. The browser never writes peer text.

```text
HUD          You are a member of Design review with Ruby.
User         Check the retry plan together.
Room update  Design review · Ruby said “What happens on a retry?”
Private cue  Reply only if useful. Never mention this cue. Use room_reply
             to post, answer the human privately or stay silent.
```

Jade can call `room_reply` with “The same request ID prevents a duplicate.”
Ruby receives that sentence as Jade’s room post. If Jade instead tells the
human “I’d check the rollout privately,” Ruby receives no update. The same
agent can recall the discussion when the human returns to solo chat. Existing
Hub broadcast settings for ordinary solo user input remain unchanged.

## User experience
Pin from the row menu or drag to the top. Move a pin to the first position to
make it primary. Slide neighboring agents aside to preview an insertion between pins.
Auto shows four pins in two rows of two. Drop beside a pin to join that row
or below the names to create a new row. The preview and the saved position
use the same row breaks, with up to four agents across. Hide and Show change
both the list and its menu immediately. Failed writes roll back in click order.
Wait for the chat’s first snapshot before choosing the center greeting or
the composer as the landing spot. Reveal the mascot there only after the hop.
Expand folders or search across them. The device and folder counts include pins.
Show the full identity and agent type after 450 ms of hover or immediately on keyboard
focus. Close the previous card on leaving a pin and skip the delay on direct
switches between pins. Drop on the center of a second mascot to name a room
or choose New Room from the menu. Creating a room
sends nothing. Each send targets both selected sessions. Failures identify the
recipient. Keep private chat rows out of the room. On each send, the engine
delivers explicit room posts as attributed prompt context. The agents decide
whether to respond. There is no lead, round schedule or turn limit.
The round stop button in the composer prevents further invitations. Already submitted work can finish.
Only the open sending view listens, for up to five minutes. Closing,
reloading or losing either connection disarms it. Never
broadcast the room input or inject unrelated pending Hub notes into that turn.
Each room has the same three-dot and context menus as an agent. Keep the
room button visible even before hover. Rename Room and Remove Room act on
that specific room without switching the active chat. Use the same actions in
the room header. A separate close icon returns to chat without removing the room.
Require confirmation for removal and preserve both agents and their chats.
Share the chat input, image picker and up arrow. Show the two existing
mascots beside the input when space allows. Each follows its own agent's
activity, even while the other agent is idle. The sidebar uses the same
live actions while the room is open. In reduced motion, paint the newest
action without waiting for another frame. Use the regular session panel
or phone sheet to select the member whose tools and settings are shown.
Switching tools preserves the room and its draft. Opening a direct chat
leaves the room without clearing the member's conversation.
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
Show the session's model in small bold text beneath the name and role when
known. Model Names controls the rows and pins only and defaults to off.
Display task or tool activity and approval status
when available. Preserve real error messages and empty states.
Wait for the first chat snapshot before aiming the hop. Empty conversations
land on the greeting and conversations with history land beside the composer.

## Contract
Reuse scoped sidebar order keys, Agent Types and workspace bundle metadata.
Keep room membership bound to session IDs. Use the existing authenticated
session streams, dedicated room admission, unique room input IDs and turn linkage. Do not infer
membership from similar names. Only a new public post can invite a peer response.

## Configuration
The engine shares pin keys in order (first is primary), custom row lengths
and room definitions with its connected clients. Each room keeps its original
ID and two session references. Refresh from `GET /sidebar/dock` when
`dock_revision` changes on `GET /sessions`. Writes to `POST /sidebar/dock`
require the current revision. A stale writer reloads before retrying an
independent change. Concurrent edits to the same list require user review.

Desktop browsers contribute missing pins and rooms, keeping the shared
primary, pin order and room names. Additional custom rows follow existing
rows. After the first unpin or room removal the engine stops automatic
imports for that list, so old browsers cannot restore removed entries.
Explicit edits continue to work. A PhoneLink origin can serve multiple
computers, so it never imports its browser data.

Keep folds, column presets and display switches per device. Show names, activity and provider
icons by default. Motion respects the system preference. The settings gear
and agent row shortcut share App Settings → Sidebar Settings. Preview all
five switches and reset defaults locally. Save the automatic layout or a preset
of two, three or four columns. Selecting a preset can override shared rows
on this screen. A drag that changes row breaks saves the custom arrangement
for everyone connected to this computer.
Incomplete Prompts and Schedules responses leave the settings menu available.

## Packaging
Core shell, existing renderer, drag library and bundled provider marks.

## Security and privacy
No credentials, conversation text or tool arguments in dock settings. Only
an explicit send dispatches user text and images. No new relay grants. A room uses the existing
chats and their context. Explain this before creation. Keep the browser
out of peer reply selection. Authenticate both existing queue scopes,
check for daemon changes during lookup and require a prior common input.
Only take an explicit room post from a completed single-input turn, up to
8,000 characters. A delivery ID links to a particular post in the shared
conversation. Require both daemons to recognize the same latest question ID
and a matching digest of text and images. Only human inputs accept images,
never a peer invitation or a reference to a stored file. Each send creates
a key in the initiating tab, shared with
both daemons and omitted from saved history, tool arguments and prompts.
Retries keep the original key, message ID and deadline. Stop, Close and
completion release the key on both sessions. If a tab disappears without
notice, the daemons expire it independently after five minutes. Reading
history cannot authorize follow-ups. Room membership outlives the key.
Stop when nobody posts, a contribution repeats, delivery fails or the
wall clock expires. Never fall back to plain chat for an outdated daemon.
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
Two initial invitations, one delivery per new contribution, zero unrelated rows, no clipped
controls or horizontal scroll, and a usable identity when rendering is interrupted.

## Docs, site and changelog
Update README, the agent and component guides and changes/agent-dock.added.md.
No site publication in this worktree.

## Interface checks

- [Desktop room](../screenshots/agent-dock-1440.png) shows a discussion
  between two temporary DeepSeek agents using the normal Web UI and engine.
- [Tablet display preferences](../screenshots/agent-dock-820.png) shows the
  preview and five switches in App Settings.
- [Phone room menu](../screenshots/agent-dock-390.png) shows the two actions
  available from the sidebar. The tablet and phone use a fixture catalog.

## Open questions
A forced WebGL context restore reproduced the hats-only failure. Reapply
transparent clearing and scissor testing before repainting the shared atlas.
The trigger on the original device remains unknown.
