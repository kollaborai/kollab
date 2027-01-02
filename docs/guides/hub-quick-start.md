---
title: "Hub Quick Start"
created: 2026-04-05
modified: 2026-08-06
status: active
---
# Hub Quick Start

The hub is a zero-config peer-to-peer mesh that lets multiple kollab
agents discover each other, exchange messages, persist memory across
sessions, and coordinate work -- all automatically. Launch agents in
separate terminals and they find each other through presence files and
unix sockets. No server, no broker, no setup. On POSIX, presence files share
the project-hashed socket directory under `/tmp/kollabor-hub-<uid>` (or `/tmp/kollabor-hub-dev-<uid>` for the dev runtime), independent of
`$HOME`, so a different HOME in a tmux or SSH shell does not hide same-project
agents.

## Launch Your First Agent Mesh

Open three terminal windows and launch one agent in each:

```bash
# Terminal 1
kollab --agent coder

# Terminal 2
kollab --agent research

# Terminal 3
kollab --agent technical-writer
```

Each process gets a hub identity (lapis, peridot, ruby, etc.) assigned
automatically. The identity is the name used for messages, capture, vaults, and
offline inbox delivery. The `--agent` value is a separate agent bundle that
defines behavior. The first process to start becomes the coordinator (marked
with `*` in status).

On restart, an elected coordinator waits briefly for its previous presence
record to clear before reclaiming `koordinator`. If another live agent still
holds that identity, hub startup reports the conflict instead of choosing a
different name; stop the holder and restart the hub.

For a stable identity and an explicit bundle, use both flags:

```bash
kollab --agent coder --as lapis --llm openai-oauth
```

Here `coder` is the bundle, `lapis` is the hub identity, and `openai-oauth` is
the provider profile. See [Agents and Skills](../features/agents.md) for the
full mapping and organization-role format.

Check who's online from any agent:

```
/hub status
```

Or from the command line without entering the TUI:

```bash
kollab --hub status
```

## Send Messages Between Agents

From any agent, send a direct message:

```
/hub msg lapis fix the auth bug in login.py
```

All agents see all messages (open channel model). The target agent
gets the message injected into its conversation context so the LLM
can act on it.

Broadcast to everyone:

```
/hub broadcast we're switching to the v2 API, update your imports
```

## Notify the Operator from an Agent

The human operator is not a Hub agent. Messages addressed to the configured hub
user name (falling back to OS `USER`) or default aliases `operator`, `boss`, and
`human` go directly to ntfy instead of reporting an offline agent. Configure
additional local aliases with `plugins.hub.notify.ntfy.aliases`. For example:

```text
kollab --hub msg "$USER" "test"
```

Configure ntfy in the hub settings:

```text
/config plugins.hub.notify.ntfy.server https://ntfy.sh
/config plugins.hub.notify.ntfy.topic <private-topic>
/config plugins.hub.notify.ntfy.token <access-token>
/hub notify channel ntfy
/hub notify test
/hub notify status
```

The optional token is used for authenticated ntfy servers. The fallback file
`~/.config/marco-notify/config.json` may provide `ntfy_server` and `ntfy_topic`;
non-empty Hub values override those two fallback values. Store tokens only in
local configuration. `/hub notify status` reports whether the operator route is
configured but never prints the ntfy server, topic, or token. The channel setting
selects idle notifications; direct operator aliases use ntfy whenever it is
configured.

No agent deep link is inferred. To add an ntfy Click link, set
`plugins.hub.notify.ntfy.webui_agent_url_template` only when a supported agent
route exists; `{identity}` or `{agent}` is replaced with the URL-encoded agent
identity. Without that explicit template, no click URL is sent.

For an agent message that should also alert the operator, add the separate
`notify_kind` attribute:

```text
<hub_msg to="lapis" notify_kind="decision">The rollout choice is ready.</hub_msg>
<hub_msg to="lapis" notify_kind="blocker">I need approval to continue.</hub_msg>
<hub_msg to="lapis" notify_kind="done">The requested change is complete.</hub_msg>
```

Supported classifications are `decision`, `blocker`, and `done`. Defaults are
priority 4, 5, and 2 respectively; ordinary messages use priority 3. Identical
text from the same agent is deduplicated for 10 minutes, and transient HTTP
failures are retried with bounded exponential backoff. The relay `kind` remains
reserved for `message`, `question`, and `answer`; do not encode notifications as
`kind="decision"` as an alternate syntax. If both attributes are present,
`kind` must remain a relay value and `notify_kind` carries the notification
classification. Active manual-trust relay turns cannot send operator notifications.

## Choose Who Wakes When an Agent Joins

When an agent comes online, every other agent in the folder gets a "just came
online" notice and, by default, wakes for a model call to react to it. Set
`plugins.hub.arrival_wake` to change that for a project (`/config` > Hub >
Wake on Agent Arrival, saved Local, or `.kollab/config.json`):

```json
{ "plugins": { "hub": { "arrival_wake": "koordinator" } } }
```

| Value | Who wakes |
|-------|-----------|
| `all` (default) | Every agent in the folder |
| `koordinator` | Only the folder's coordinator (the first agent started, normally named koordinator) |
| `none` | Nobody |

Agents that stay asleep still see the notice and read it on their next turn.

## Hub CLI (No TUI Needed)

Manage agents from the command line without starting an interactive
session:

```bash
# See who's online
kollab --hub status

# Send a message to an agent
kollab --hub msg lapis "refactor the database layer"

# View a readable transcript from an agent
kollab --hub capture lapis 100

# Keep the previous terminal rendering for debugging
kollab --hub capture lapis 100 --raw

# Attach interactively to a live agent
kollab --attach lapis

# Shut down an agent remotely
kollab --hub stop lapis
```

`capture` targets a live hub peer or live orchestrator session. It does not
target an agent bundle and it cannot read an offline inbox. If status shows
`offline inboxes: lapis(1)` but not a live `lapis` peer, the message is queued
for later delivery and `capture lapis` correctly reports that no capturable
agent exists yet. Send with `--hub msg lapis ...` and capture the identity shown
under the online roster after it reconnects.

## Assign Tasks

The task ledger persists tasks to disk as JSON files. Tasks survive
context compaction -- they're injected into the system prompt on
every LLM turn, so agents never forget active assignments.

```
/hub tasks assign peridot "refactor the config loader to use dataclasses"
```

Check task status:

```
/hub tasks list
/hub tasks mine
/hub tasks status <task-id>
```

Tasks follow a lifecycle: `active -> done -> QA review -> closed`.
When an agent completes a task, the assigner can approve or reject
it through QA review.

## Schedule Recurring Messages

Hub cron lets you send messages to agents on a schedule:

```
/hub cron add lapis 5m "status update: what are you working on?"
/hub cron add all 1h "run the test suite and report results"
/hub cron add infra@home-server 1h "check the wireguard tunnel and report"
```

An `agent@device` target sends to an agent on another machine of your
network, the same way `hub_msg` does. An offline device is retried on every
interval, a failed send is logged and shown by `/hub cron list`, and a job
for a device that is not on the network is dropped.

Intervals support `s` (seconds), `m` (minutes), `h` (hours), or
combinations like `2h30m`.

Manage cron jobs:

```
/hub cron list
/hub cron delete <id>
/hub cron clear
```

## Persistent Memory (Vaults)

Each agent identity gets a vault at `~/.kollab/hub/vaults/<identity>/`
with three tiers:

- **stream.jsonl** -- raw append-only log of everything (ground truth)
- **working_memory.md** -- rolling context injected into the system prompt
- **crystallized.md** -- distilled long-term knowledge, stored as UTF-8 text

When an agent is launched with the same identity, it gets its
vault hydrated back. It remembers previous sessions.

Inspect vaults:

```
/hub vault lapis
/hub vaults
```

## Dreaming

When an agent has been idle for 5+ minutes (configurable), it
automatically enters a dreaming cycle:

1. Reads recent entries from its vault stream
2. Sends them to the LLM for distillation
3. Appends extracted insights to `crystallized.md`

This happens in the background without interrupting active
conversations. Agents get smarter over time by reviewing their
own history.

To use a cheaper model for dreaming, open `/config` and set **Dream Model**
under **Hub** to a model ID supported by the active provider (for example,
`your-provider-fast-model-id`). Leave it blank to use `kollabor.llm.fast_model`
when configured, then the active session model. The override reuses the active
profile's credentials and endpoint; the model ID must be available from that
provider.

For a shared fallback, add this to `~/.kollab/config.json`:

```json
{"kollabor":{"llm":{"fast_model":"your-provider-fast-model-id"}}}
```

A task-specific **Dream Model** value takes precedence over that shared value.
This setting affects dreaming only. The fast voice-responder call path is not
wired yet, so this change does not alter voice replies.

For existing voice controls, open the Web UI Learn page and choose **Voice**
(topic ID `voice`; route `/learn?topic=voice`). This is general voice guidance;
it does not mean the Dream Model option affects voice replies.

## Set Up Telegram Bridge

Talk to your agents from your phone:

```bash
export KOLLAB_HUB_BRIDGE_TOKEN=your-bot-token    # from @BotFather
export KOLLAB_HUB_BRIDGE_CHAT_ID=your-chat-id    # from @userinfobot
kollab --agent coder --as lapis
/hub bridge setup
/hub bridge enable
```

Send text or voice messages. Telegram voice notes and audio attachments are
transcribed locally when Whisper is installed. On Linux, each run also needs
`python3` and a mounted `/proc`, and owns its private files and every transcription
descendant through completion or cancellation. Other platforms keep the private
files once Whisper starts, because a detached writer cannot be tracked there; on
timeout or cancellation they stop Whisper and the descendants still attached to it.
See [Telegram Bridge Setup](telegram-bridge-setup.md) for the
full walkthrough.

## Launch Organizations

Define a team in a JSON org chart and launch them all at once:

```
/hub org my-team "build the authentication system"
```

Bundled teams live in `bundles/teams/`; add your own to `~/.kollab/teams/` or a
project's `.kollab/teams/`. Each member is a persona (the hub name comes from the
persona) with an optional `agent` (the behavior package), `role` and `prompt`.
See [rosters and teams](../features/rosters-and-teams.md).

```json
{
  "persona": {"name": "qa-eng", "display_name": "QA Engineer"},
  "role": "QA Engineer",
  "agent": "research",
  "prompt": "Test the change and report reproducible failures.",
  "reports_to": "apps-lead"
}
```

The launcher turns that member into `kollab --agent research --as qa-eng` and
gives it the role prompt and its reporting chain. Copy a bundled team to the user
directory when you want to customize it without editing the installation.

```
/hub orgs
```

## Common Commands Reference

| Command | What it does |
|---|---|
| `/hub status` | Who's online, coordinator, states |
| `/hub whoami` | Your hub identity and display name |
| `/hub msg <agent or operator alias> <text>` | Send to peer or operator via ntfy |
| `/hub broadcast <text>` | Message all agents |
| `/hub stop <agent\|all>` | Remote shutdown (`kill` is an alias) |
| `/hub spawn <name> <task>` | Spawn a sub-agent |
| `/hub capture <name> [lines] [--raw]` | Read transcript; `--raw` keeps terminal output |
| `/hub stop <name\|all>` | Stop agent(s) |
| `/hub agents` | List all active agents |
| `/hub cron add <target> <interval> <msg>` | Schedule recurring message |
| `/hub cron list` | Show active cron jobs |
| `/hub tasks assign <agent> <directive>` | Assign a task |
| `/hub tasks mine` | Show your active tasks |
| `/hub tasks list` | All tasks across the mesh |
| `/hub bridge setup` | Configure Telegram bridge |
| `/hub bridge enable` | Start bridge loop |
| `/hub notify channel ntfy` | Select ntfy for idle notifications |
| `/hub notify test` | Test the selected notification channel |
| `/hub vault [name]` | Inspect agent vault |
| `/hub feed` | Live activity dashboard |
| `/hub console` | Agent management UI |
| `/hub org <name>` | Launch an organization |
| `/hub dns resolve [name]` | Resolve agent / list the DNS roster |
| `/hub dns endpoint` | Show off-box A2A endpoint status |
| `/hub dns connect <authority>` | Import a remote mesh's published keys |

| CLI Flag | What it does |
|---|---|
| `kollab --hub status` | List online agents (no TUI) |
| `kollab --hub msg <agent-or-operator-alias> <text>` | Send (no TUI) |
| `kollab --hub capture <agent> [n] [--raw]` | Read transcript; `--raw` keeps terminal output (no TUI) |
| `kollab --hub kill <agent>` | Remote shutdown (no TUI) |
| `kollab --attach <identity>` | Interactive TUI proxy to a live agent |
| `kollab --agent <bundle>` | Launch with a behavior bundle |
| `kollab --as <identity>` | Choose a stable hub identity |
