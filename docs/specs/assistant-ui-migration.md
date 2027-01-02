# Historical handoff: replace the kollab web UI with assistant-ui

> This handoff records the original migration plan. The migration is complete;
> the checked-in assistant-ui source is under `packages/kollabor-webui/frontend/`,
> and the obsolete static client was removed in #3884. The pending-work steps and
> implementation status below describe the historical handoff, not current tasks.

> The runtime choice below (`useAssistantTransportRuntime`, no `ExternalStoreRuntime`) has a draft
> replacement in `docs/specs/webui-chat-single-stream.md` (#1451). Read it before changing the chat runtime.

You are taking over a migration. Read this whole document before touching code.

## The job

Delete the hand-rolled web UI in `packages/kollabor-webui/src/kollabor_webui/static/`
(`app.js` ~1900 lines + `index.html` ~1400 lines) and replace it with
[assistant-ui](https://github.com/assistant-ui/assistant-ui), wiring it to the existing
kollab engine backend.

The reference checkout is already at `~/dev/assistant-ui` (HEAD `ece5a5422`). Read it
rather than guessing at its API — it moves fast and the docs lag.

**Do not touch the daemon architecture.** The backend below took a full session to get
right and is verified working. Your job is the presentation layer plus one new endpoint.

## Why assistant-transport is the integration path

assistant-ui has several runtimes. For this backend the right one is
**assistant-transport**, because:

- our backend is Python/FastAPI, and assistant-ui ships an official Python library
  (`assistant-stream`, on PyPI, v0.0.34 — source at `~/dev/assistant-ui/python/assistant-stream`)
- it is designed for a custom backend that owns conversation state, which ours does
  (the daemon owns history; the engine is a proxy)
- its `add-tool-result` command gives us a native home for permission prompts
  (see "Permission prompts" below) — this is the piece that has no analog in the
  other runtimes

Reference implementations to copy from:
- backend: `~/dev/assistant-ui/python/assistant-transport-backend/main.py`
- frontend: `~/dev/assistant-ui/examples/with-assistant-transport/app/MyRuntimeProvider.tsx`

Do not use `react-data-stream`, `ExternalStoreRuntime`, or the AI-SDK runtimes. They
either assume an AI-SDK-shaped backend or make you reimplement state sync by hand.

## What the backend already is

Read `docs/` and the code, but the short version:

Every engine session owns a real headless `kollab --detached` daemon — the same process
the terminal client forks. The engine is a thin proxy over it:

```
browser → kollabor-engine (FastAPI, :7433) → unix socket → kollab daemon (full TUI stack)
```

Key files:

| file | role |
|---|---|
| `packages/kollabor-engine/src/kollabor_engine/daemon_pool.py` | spawns/tracks/reaps one daemon per session; fans out its events |
| `packages/kollabor-engine/src/kollabor_engine/session.py` | `EngineSession` — proxy; `state` property is the daemon's 41 `state.*` RPC methods |
| `packages/kollabor-engine/src/kollabor_engine/routes/messages.py` | `POST /sessions/{id}/message` (SSE), `GET /sessions/{id}/events` (SSE), `POST .../cancel` |
| `packages/kollabor-engine/src/kollabor_engine/routes/permissions.py` | `POST .../permission`, `GET .../permissions` |
| `packages/kollabor-engine/src/kollabor_engine/routes/sessions.py` | session CRUD, history, system prompt, per-session MCP |
| `packages/kollabor-engine/src/kollabor_engine/sse.py` | the event vocabulary (single source of truth) |
| `packages/kollabor-tui/src/kollabor_tui/display_tap.py` | `publish_semantic()` — where daemon events originate |

The daemon publishes structured events alongside its ANSI output. Event types you will
receive, defined in `sse.py`:

`token`, `thinking`, `tool_start`, `tool_result`, `permission_request`,
`permission_granted`, `permission_denied`, `turn_complete`, `error`

## The mapping

Add **one new endpoint**: `POST /sessions/{session_id}/assistant`, alongside (not
replacing) the existing SSE routes. Keep the old ones until the new UI is proven — they
are what the current UI and any scripts use.

```python
from assistant_stream import RunController, create_run
from assistant_stream.serialization import DataStreamResponse
```

Subscribe to the session's event queue exactly like `routes/messages.py` does
(`session.subscribe()` / `session.unsubscribe(queue)`), then translate:

| daemon event | RunController call |
|---|---|
| `token` | `controller.append_text(event["text"])` |
| `thinking` | `controller.append_reasoning(event["text"])` |
| `tool_start` | `tc = await controller.add_tool_call(event["tool_name"], event["tool_id"])` then `tc.append_args_text(json.dumps(event["input"]))` |
| `tool_result` | `tc.set_result({...})` on the controller you kept for that `tool_id` |
| `error` | `controller.add_error(event["message"])` |
| `turn_complete` | stop consuming; put usage into `controller.state` |

`RunController` API (verified in `create_run.py`): `append_text`, `append_reasoning`,
`append_state_text`, `add_tool_call` (async → `ToolCallController`), `add_tool_result`,
`add_stream`, `add_data`, `add_error`, `add_source`, `add_file`, `add_annotations`,
`add_step_start`, `add_step_finish`, `state` (a synced proxy — assignments stream to the
client as patches), `cancelled_event`, `is_cancelled`.

`ToolCallController`: `append_args_text`, `set_result`.

At `turn_complete`, replace provisional streamed row IDs with `history-<index>` only
when the complete ordered role/content alignment to refreshed history is unique.
If no full match exists or duplicate history content makes the mapping ambiguous,
keep the provisional IDs and set `state.synced` to `null`; never claim a snapshot
watermark based on a guessed duplicate.

**Keep a `dict[tool_id, ToolCallController]` for the duration of a run** — `tool_start`
and `tool_result` arrive as separate events and you need the same controller for both.

### Commands from the client

The request body is `{commands: [...], state, tools, system}`. Handle two:

- `add-message` → `await session.send_message(text)`; it returns
  `{"accepted": bool, "reason": str}` and returns *on acceptance, not completion*.
  If `accepted` is false, surface `reason` (`"turn already in flight"` is a real case).
- `add-tool-result` → this is a **permission answer**. See below.

### Cancellation

`controller.is_cancelled` / `await controller.cancelled_event.wait()` → call
`await session.state.cancel_current_request()`. Do not just drop the stream; the daemon
keeps running.

## Permission prompts — read this twice

This is the part with no obvious analog, and getting it wrong wedges the daemon.

When the daemon wants to run a risky tool it **blocks** and emits `permission_request`.
Nothing proceeds until an answer arrives. If your UI drops the prompt, that session is
dead: every subsequent message returns `"turn already in flight"` forever.

Map it onto assistant-ui's human-in-the-loop:

1. On `permission_request`, emit a tool call named something like
   `request_permission`, with the prompt payload as its args (`tool_id`, `permission_id`,
   `tool_name`, `risk_level`, `risk_reason`, `input`).
2. Render it with a custom tool UI (`makeAssistantToolUI`) showing approve/deny.
3. For a live tool call, the user's choice comes back as an `add-tool-result` command and
   carries the same `permission_id`. A pending row rebuilt from `pending_prompts` has no
   live tool-result transport to consume it; send its explicit choice directly to the
   authenticated permission endpoint so it can unblock while a later request stays open.
4. Resolve with both `tool_id` and `permission_id`. The engine checks that exact pair with
   the daemon; tool IDs alone are not an owner, because they can be reused.

`decision` is `"approve"` or `"deny"`. `scope` is one of `once | session | project |
always_edits | trust_tool`. The mapping onto the daemon's `ConfirmationResponse` names
lives in `session.py::_confirmation_response_name`. The permission HTTP body requires
`tool_id` and `permission_id`; a stale owner receives HTTP 409. The daemon's
`permission.respond_owned` RPC settles only that exact pair. Missing or mismatched owner
identity fails closed and never auto-approves. The scope mapping fails closed — anything
unrecognized denies, an unknown scope narrows to `APPROVE_ONCE`. Keep that property; there
is a test on it (`tests/unit/test_permission_tool_metadata.py`).

### Reload recovery is mandatory

`GET /sessions/{id}/permissions` returns `pending_prompts` — full prompt payloads for
anything still blocking. On mount, if a session has pending prompts you must re-render
them and follow `GET /sessions/{id}/events` to pick the turn back up. The daemon will
**not** re-send the request. Each prompt includes its `permission_id`, and pending rows
are distinct by `(tool_id, permission_id)` so a reused tool ID cannot replace or answer a
different prompt. Repeated refreshes must not duplicate a row; resolved or stale rows must
be removed and must not remain answerable after changing sessions.

This is already implemented in the old UI (`restorePendingPermissions` in `app.js`) —
read it before you delete it, then port the behaviour.

## Everything else the UI has to keep

The current UI is ugly but it does real work. Do not lose:

- **session list + create** — `GET/POST/DELETE /sessions`. Creating a session **spawns a
  process and takes ~10 seconds** (plugin discovery + hub join). Show a real pending
  state; do not let it look like a hang. A warm daemon pool is the eventual fix and is
  out of scope here.
- **profiles** — `GET /profiles`. The create-session form picks one.
- **approval mode** — `POST /sessions/{id}/permissions/mode`, values `confirm_all |
  default | auto_approve_edits | trust_all`.
- **MCP per session** — `GET /sessions/{id}/mcp`, connect/disconnect, tools.
- **hub** — `GET /hub/agents`, `POST /hub/messages`. Web sessions are real mesh agents
  with pool identities; they show up in `kollab --hub status`. A session whose agent
  bundle sets `"hub": false` (an embedded product assistant) runs **solo**: the engine
  spawns its daemon with `KOLLAB_HUB_SOLO=1`, so it keeps presence and its socket for the
  engine but never discovers, messages, broadcasts to, or is reachable by peers, never
  runs for coordinator or joins the network, and gets no hub prompt docs.
- **session env** — the engine exports `MENTIKO_SESSION_ID` (the engine session id) and,
  when the caller sent `user_token`, `MENTIKO_SESSION_TOKEN` into the daemon env; the
  daemon's MCP layer forwards both to MCP subprocesses.
- **history** — `GET /sessions/{id}/history`, `DELETE` to clear.
- **cancel** — `POST /sessions/{id}/cancel`.

### Shared sidebar presentation and resizing

The local sidebar, chat header and settings identify a session by its agent/gem
identity first. Generated conversation codenames stay in tooltips. Harness badges
use the shared local SVG marks for Codex, Claude and Gemini; Antigravity uses the
Google mark and other CLI profiles use the generic CLI badge. The device heading
keeps `This Computer` together while the adjacent device name may truncate.

One local daemon has one session row, even when its saved owner record contains
multiple session IDs. The engine retains the oldest equivalent record on restart,
without deleting conversation history or stopping the daemon. Records with
conflicting conversation metadata remain saved, but never create another owner
for the same live PID. Distinct processes, including agents with the same name in
different workspaces, remain distinct rows.

The desktop divider uses the shared `SidebarProvider` width variable and
`SidebarRail` separator. Pointer dragging captures the pointer, supports either
sidebar side, and clamps the width to 220–480px while leaving at least 320px for
chat. It disables width transitions and text selection during the drag, restoring
selection/cursor styles and releasing capture on completion, cancellation, window
blur, collapse or unmount. Arrow keys move the divider 8px, Shift uses 32px, and
Home/End choose its current minimum/maximum. The focusable vertical separator
announces its width and bounds. The existing trigger still collapses/expands; a
collapsed rail restores the sidebar with click or Enter instead of starting a drag.

The width is device-local (`localStorage`, key `kollab.sidebar.width`) and survives
reload. Invalid or blocked storage does not prevent resizing. An explicit provider
`--sidebar-width` style remains the initial width ahead of the saved default, and a
user resize may change it within the same bounds. The mobile sheet retains its
existing 18rem width and toggle behavior; it has no resize rail.

The active and empty chat headers share `ShellHeader`. It publishes its complete
border-box height to the sidebar wrapper's `--shell-header-height`; a resize
observer updates it when the toolbar wraps or the sidebar width changes. The
desktop logo header consumes that height with no added vertical padding, so both
bottom borders meet at the divider. The mobile sheet uses its independent 3rem
header. Unmount disconnects the observer and clears the measured height.

Each local, offline or remote agent row offers **Hide Agent** in its action menu
and right-click menu. Hiding changes visibility only: it does not select another
chat, stop an agent, remove history or change Hub presence. The engine keeps the
list (`~/.kollab/hub/hidden-agents.json`, `kollabor_engine/hidden_agents.py`) and
sends it with every `GET /sessions` as `hidden`, so Kollab.app, every browser and
the phone hide the same rows within one session refresh. `POST /sidebar/hide` and
`POST /sidebar/unhide` (a `key`, or `all`) change it and answer with the list;
`GET /sidebar/hidden` reads it. A running agent is hidden as the process it is:
every session row carries an `instance` (the hub presence agent id of its daemon,
new for every process), so an agent launched later under the same name in the same
folder shows, and an entry is dropped from the list once its process is gone.
Offline rows are hidden by folder and name, remote rows by network, device,
workspace and name, so hiding one agent does not hide an agent with the same name
elsewhere. The footer's **Hidden Agents** list can show one agent or **Show All**.
Group counts reflect visible rows. The browser keeps no list of its own: the old
`kollab.sidebar.hidden-agents` local storage key could not tell two agents of one
name apart, so it is removed on load and never imported.

## Chat presentation

A chat has no header bar on a computer. **Session Controls** is a panel docked at
the chat's right edge, open by default (`SessionPanel.tsx`): the session's name,
its CLI harness, context usage and full status/errors, the **Chat** and
**Trajectory** views, model/profile, approval mode, MCP servers, the online
roster, settings and clear-history actions. Hiding it leaves a slim rail with
Show, Chat and Trajectory; the browser remembers which (`kollab.session-panel`).
Closing a dialog returns focus to the row that opened it. The sidebar has no
hide button on a computer. On a phone a one-row header keeps the sidebar button,
the session's name and a **Session** button that opens the panel as a sheet.

A **Todo** card sits under the panel while the agent has a task list
(`TodoCard.tsx`). Agents write the list as plain text, a `todo:` label with `[x]`
and `[ ]` lines (`bundles/agents/_base/sections/meta/terminal-formatting.md`), and
the card shows the latest one (`latestTodoBlock` in `utils/todo-list.ts`): a count
("3 of 5") and the items, done ones dimmed and struck through, the next open one
at full strength. Only the agent's own messages count; a hub note, another agent's
text, never does. The header opens and closes the card and the browser remembers
the choice (`kollab.session-panel.todo`); a list with every item done starts
closed. A chat with no list has no card. Text the thread draws as code is never read
as a list: a fenced block, also one that a list item or a quote holds, or an indented
block. `codeLines` asks the same CommonMark parser the thread renders through
(`mdast-util-from-markdown`), so no container rule is written twice, and skips it
for a text with no fence mark and no line indented by four columns. The lookup runs on
every update of the thread, so it keeps what the last lookup read, by whole text, and
reads again only a text that is new or edited; it holds no more than the thread's own
texts that say `todo:`, however many a lookup visits. The card's list
stops at 18rem or half the window's height and scrolls
inside the card; in a short window the docked column, panel and card together,
scrolls as a whole, so no row of the panel is squeezed out of reach. On a phone
the card is the last part of the Session sheet. The thread keeps showing the
agent's text as written.

Once a chat has messages, its agent's live gem docks immediately beside the input
bar and stays visible while the conversation scrolls. It shares the selected
session's real activity with the sidebar (thinking, tools, speaking and errors),
uses the same saved appearance, and opens Properties on click. The empty chat
keeps its large welcome gem without a second composer gem. The input remains
shrinkable beside the gem at narrow widths, including with a wide sidebar. On
phone-width screens its placeholder shortens to “Message…” so it fits beside
the gem; wider screens keep the agent's name in the placeholder.

All gem surfaces (sidebar, toolbar, welcome, composer, thread and Gem Studio)
use the same renderer and saved looks. A gem with no explicit season follows the
saved one, so an agent wears the same costume everywhere. One WebGL context
renders every gem due in a frame into one atlas and copies it to the 2D layer in
a single transfer: a per-gem copy stalls the GPU once per gem (96 gems fell to 13 to
15fps). Two shared body meshes serve the page: sizes up to 64px use 812
vertices, larger previews use 2892. Their per-shape tables live in a float
texture the vertex shader reads only for weighted shapes, since one attribute
per shape exceeds some GPUs' attribute limit.

Each gem keeps its own rhythm: a breath (slow inhale, longer exhale, short rest)
whose tempo and depth follow its activity, a blink every few seconds with an
occasional double, glances, and one blink when its state changes. Every work
state has its own pose, shape pull and prop (thought bubble, laptop, magnifier,
communicator, clipboard, a "?" badge while waiting, a "!" badge and flush on
errors), so it reads at 28px. Transitions ease through springs; a turn that
ends after 2.5 seconds of work earns a 1.8-second dance (four bounces, a sway, one
spin and a jigging hat), the Dance state loops it, booting gems whirl and wind
round to face front, and errors shake once.
Hats are fitted to each cut's silhouette (band width, tilt, headroom), and hats
that cover the crown clip pointed tips. Dark gems get light faces.

Large lively gems draw at 60fps and small ones at 30; idle gems draw at 20 to
30fps by size, and a strained page halves every rate. Fractional frame deadlines
carry across display refresh rates, only avatars due to draw advance their
springs, and the drawing budget rotates through visible avatars. Offscreen
avatars and hidden tabs do no animation work. Offline and reduced-motion gems
render a settled pose on changes, without a continuous loop or finish dance.
The shared face canvas must fit both dimensions, including the browser's
initial 300-by-150 canvas and changes between sidebar and hero sizes.
Pointer attention fades with distance and time and never changes an agent's
activity or saved appearance.

Initialization records carry `metadata.system_initialization: true` and are omitted
from Chat, while original context remains available to the model and Trajectory.
Resume preserves explicit initialization provenance rather than classifying user
messages by their headings. Existing resumed bases can recover that display flag
through a bounded read-only match of their original initialization UUID and exact
content; missing proof leaves the message visible. Every producer of that message
keeps the mark: the daemon's prompt rebuild and the engine's disk seed (the log
read an adopted agent is first opened from), so an agent started in a terminal
and one started by the engine show the same chat. A live agent's sidebar row
reads `<model> · <folder>` however it started (`utils/session-subtitle.ts`); the
model comes from presence (`tags.model`) until the engine has opened the agent.
The raw history mirror and
its incremental-sync anchor remain unchanged. Old ACP `Reply from … [thread:…]` batches are projected
as individual peer messages only when persisted source is `observation`; human
examples remain user text. Routing ids and raw prompt text stay in history without
being printed in chat bubbles, and distinct replies are not deduplicated.

Opening a chat answers from the engine's mirror at once (`GET
/sessions/{id}/history`); a background refresh then asks the daemon. A caller
that must confirm current history (opening the agent or the synced claim) gives the daemon
`HISTORY_REFRESH_TIMEOUT_SECONDS` (0.75 s) for the history lock and again for
the answer, and otherwise keeps the cached mirror; a notifying refresh that got
no answer in that time is handed to the background refresh, so the finished
turn is still announced. The background refresh has no
caller waiting, so it lets the daemon answer (`HISTORY_BACKGROUND_REFRESH_TIMEOUT_SECONDS`,
30 s, normally ended first by the state client's own RPC timeout): an agent on
another computer answers over the relay in seconds. Until the daemon has answered
once, an empty mirror is unknown, not an empty chat: the history answer says
`stale`, the page shows that history is still syncing instead of "No conversation
messages yet", and the first answer is announced with `history_updated` (#927).
Turn completion schedules that notifying refresh instead of holding up daemon
event tracking, so disconnects can be processed promptly and clear stale pending
permission prompts.
The page replaces what it built from the seed by rebuilding the thread (the runtime
reads its initial state only on mount), which would empty the message box, so
`ComposerKeeper` (`components/assistant-ui/composer-keeper.tsx`) keeps each chat's
typed text in memory and puts it back when that chat's runtime mounts again (#976).
The page polls the session list, not history, so while the daemon has never
answered a failed background answer is tried again after
`HISTORY_UNCONFIRMED_RETRY_DELAYS_SECONDS` (1, 2 and 4 s); after those the next
history request starts a new refresh.

Online notices are quiet, transparent activity rows with optional details, without
a background or border. Markdown list-item containers use normal whitespace so
the renderer's structural newlines do not put a marker on an empty first line;
paragraph and fenced-code formatting remain intact.

## Auth

Every engine route except `/health`, `/version`, `/status`, `/ready`, `/` needs
`Authorization: Bearer <token>`. The browser gets it from the webui server's
`/api/config`, which reads `~/.kollab/engine.token`.

**Restarting the engine rotates that token.** On a 401, re-fetch `/api/config` and retry
once — a cached token otherwise shadows the live one permanently. The old client does
this in `EngineAPI.refreshTokenFromServer`; keep the behaviour.

Use `useAssistantTransportRuntime`'s async `headers` callback for the bearer token.

## Packaging decision — flag this, do not silently pick

`kollab` ships as a Python package (`pip install kollab`) and FastAPI currently serves
two static files. A Next.js app is a different shape. Two options:

1. **Static export served by FastAPI** *(recommended)* — `next build` with static export,
   output committed/built into `kollabor_webui/static/`, FastAPI serves it as today.
   assistant-transport needs no server-side Next features, so this should work. Keeps
   `pip install kollab` self-contained with no node runtime.
2. **Separate Next server** — nicer DX, but now shipping kollab means shipping node.

Confirm with Marco before committing to either. If (1), the frontend source lives at
`packages/kollabor-webui/frontend/` and the build output is what ships.

Versions in the reference checkout: `@assistant-ui/react` 0.15.2, `assistant-ui` CLI
0.0.108, `create-assistant-ui` 0.0.71, `assistant-stream` (python) 0.0.34.

## Traps that cost me real time

Every one of these is a bug I hit and fixed. Do not re-introduce them.

1. **`kollab --detached` double-forks.** The process you spawn is a launcher that exits
   `0` as soon as the real daemon detaches. A zero exit is *success*. The real pid comes
   from hub presence. (`daemon_pool.py`)
2. **Hub presence is cached.** `HubBridge.get_agents()` caches; polling for a daemon that
   starts *after* the snapshot will never see it. Pass `use_cache=False`. This one
   silently broke every session create.
3. **`turn_complete` must fire after tools run**, not in the stats block mid-turn. It
   gates end-of-run; emitting early truncates the stream before the first tool.
   (`queue_processor.py`)
4. **A failed spawn must still reap the daemon.** Record the pid the moment presence
   reports it, or a failed create leaves an orphan process holding a hub identity.
5. **Never run `ruff check --fix` or `black` across a directory in this repo.** It is a
   shared checkout — hub agents hold uncommitted work in the same tree at all times.
   Scope every autofix to the exact files you edited.
6. **Permission answers block a live daemon.** Test deny as well as approve; I only ever
   verified approve.
7. **The daemon owns its stdio.** `--detached` does `setsid` + `dup2` on fds 0/1/2. That
   is process-wide, which is why one process cannot host two sessions.

## Definition of done

Do not report done without live evidence for each of these. Drive a real browser; tests
passing is not sufficient.

- [ ] create a session from the UI (expect ~10s), send a message, see tokens stream
- [ ] a turn with a tool: `tool_start` → args → `tool_result` → assistant text →
      run ends, with a correct tool count
- [ ] permission prompt renders, **approve** completes the turn
- [ ] permission prompt renders, **deny** is handled and does not wedge the session
- [ ] reload mid-prompt: prompt is restored, answering it completes the turn
- [ ] two concurrent sessions in two tabs, no cross-talk (never tested — I only ever ran one)
- [ ] cancel mid-turn stops the daemon's turn
- [ ] deleting a session reaps its daemon (`ps` shows no `--as web-` orphan)
- [ ] `python -m pytest tests/unit/ -q` green (2716 passed / 60 skipped at handoff)
- [ ] `ruff check` clean on files you touched

## Current state at handoff

- backend: done and verified live, including tool turns and the full permission round trip
- old UI: works, is ugly, and is what you are replacing
- test engine on `:7435`, webui on `:8082` (`8080` is taken by docker on this machine)
- `2716 passed, 60 skipped`
- known-unverified: deny path, concurrent sessions, long multi-tool chains
