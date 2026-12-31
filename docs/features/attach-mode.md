---
title: "Attach Mode"
created: 2026-04-10
modified: 2026-08-06
status: active
---
# Attach Mode

## Overview

Attach mode enables a daemon-first architecture: run a single kollab daemon in the background, then attach multiple TUI clients to it. The daemon owns all state (conversation history, profile, agent, active skills). Clients are thin -- they render UI, forward input, and display responses.

This solves two problems:
- Resource sharing: multiple terminals attach to the same conversation without re-syncing
- Background execution: long-running agents stay alive without an active TUI session

The state_service abstraction makes commands work identically in local mode and attach mode. Code depends on the StateService protocol, never on a specific implementation.

## Quick Start

Three-command happy path:

```bash
# 1. Start a detached daemon
kollab --detached --agent tech-dude --llm openai-oauth

# 2. Check daemon status from any terminal
kollab --hub status

# 3. Attach with a TUI (the daemon picked a gem name like koordinator)
kollab --attach koordinator
```

Detach with Ctrl+Z (daemon keeps running). Reattach anytime with --attach.
The `--attach` option requires a non-empty agent identity; an empty value is
rejected, including when using `kollab acp --attach`.

## Launch Flags

These flags cross the attach-client -> daemon boundary via RPC (kollabor/application.py:173-209):

```
--llm <name>      Switch profile or loadout on daemon
--agent <bundle>      Switch active agent bundle on daemon
--skill <name>        Load a skill onto active agent
--system-prompt <path> Install custom system prompt
--context <name>      Attach to named conversation context
--save                Persist profile choice to config
--local               With --save, persist to project config not global
```

In attach mode, these flags are stashed in _attach_pending_flags during init, then drained as RPC calls after RemoteStateService is wired up (kollabor/application.py:1436-1442). This prevents the bug where the client's shadow state diverges from the daemon.

Example:

```bash
kollab --attach koordinator --llm openai-oauth --skill code-review
# daemon switches profile + loads skill, client reflects the change
```

## The State Service

StateService is the unified abstraction for reading/writing daemon state (kollabor/state/interface.py).

Two implementations:
- LocalStateService: in-process direct access (local mode)
- RemoteStateService: RPC wrapper around daemon's LocalStateService (attach mode)

Commands and widgets use the protocol, never the implementation. This is why /llm, /agent set, /skills load, /permissions, /mcp, /resume, /restart all work in both modes without code changes.

### StateService Methods

Read methods (phase 2-4.5):
- get_conversation, save_conversation
- get_session_stats, get_active_profile, list_profiles
- get_permission_state, get_mcp_state, get_hub_state
- get_processing_state, get_system_info, is_provider_available
- get_active_agent, list_agents, list_skills
- get_system_prompt, list_contexts, get_active_context

`get_conversation(since, anchor)` sends only what a caller's copy lacks. Each
reply carries `anchor`, a rolling digest of the whole history. A caller that
passes back how many messages it holds (`since`) and that anchor gets only the
messages after them, with `since` set, while its copy is still exactly the
daemon's first `since` messages. Any change in that part (compaction, /clear,
/resume, a tool output packed in place) sends the whole history. The engine's
mirror (`EngineSession.refresh_history`) works this way, so an agent opened on
another computer does not send its whole history over the network every turn.
A daemon too old to know the parameters ignores them and sends everything.

Write methods (phase 4.5):
- set_active_profile, set_agent, clear_agent
- activate_skill, deactivate_skill, set_system_prompt
- set_approval_mode, restart_session
- enable_mcp_server, disable_mcp_server
- reload_mcp_servers
- hub_send_msg, hub_broadcast
- clear_session_approvals, clear_project_approvals
- create_context, attach_to_context, archive_context
- resume_conversation

RPC handlers are registered on the daemon at kollabor/state/handlers.py:24-77.

## Multi-Context Support

The --context flag enables conversation switching on a single daemon.

ConversationContext (kollabor/state/context.py) holds:
- name: context identifier
- profile_name, agent_name, system_prompt: LLM configuration
- conversation_history: full message list

ContextRegistry uses snapshot-and-swap: when switching contexts, it snapshots the live conversation_history back to the registry, then loads the target context's history via list.clear() + list.extend(). This preserves the list identity so cached references in QueueProcessor, SessionManager, and hub plugin stay valid. See the [daemon transparency implementation record](../architecture/records/implementation/IMPLEMENTATION-2026-04-10-daemon-transparency-refactor-phase-4-5.md) for historical context.

Contexts persist at ~/.kollab/hub/contexts/<name>.json.

```bash
# Create a context for debugging work
kollab --attach my-daemon --context debug-session

# Switch contexts mid-conversation
/context backend-api
# all state (profile, agent, history) swaps instantly
```

Context RPCs: list_contexts, get_active_context, create_context, attach_to_context, archive_context (interface.py:300-363).

## Hub CLI

The --hub flag enables daemon management without attaching a TUI. Read commands use the daemon's hub state; attach-mode hub writes use StateService RPC where supported.

Subcommands (kollabor/cli.py:386-395, verify with _print_hub_help at line 1256):

```
kollab --hub status       show agent count, per-agent line, work queue
kollab --hub whoami       show this agent's identity, role, pid
kollab --hub work         show pending work queue
kollab --hub agents       list all discovered agents
kollab --hub stop <name>  stop a specific agent
kollab --hub stop all     stop this folder's agents (names agents in other folders)
kollab --hub stop all --everywhere  stop every agent on this machine
kollab --hub capture <name> [lines] [--raw]  read a recent transcript
kollab --hub capture <name> [lines] --raw    preserve terminal rendering
kollab --hub msg <name> <text>      send direct message to an agent
kollab --hub broadcast <text>       send message to all agents
kollab --hub user [name]            set/show hub username
kollab --hub on                    enable hub plugin
kollab --hub off                   disable hub plugin
kollab --hub org <name> [mission]  launch an organization from JSON chart
kollab --hub where <name>          print a local agent's live socket path (read-only)
```

On POSIX, new or restarted agents publish presence in the shared runtime
directory immediately (project-scoped when enabled). Agents already running
during the upgrade keep heartbeating under their original HOME-scoped
presence path and remain undiscoverable from a different HOME until
restarted. Windows presence remains HOME-scoped.

## Attach Over SSH

`kollab --attach <identity>@<host>` attaches to an agent on another computer. `<host>` is anything `ssh` accepts: a `~/.ssh/config` alias or `user@host`.

```
kollab --attach lapis@devbox
```

- `ssh devbox kollab --hub where lapis` prints the socket of the newest live `lapis` on devbox, in any project there.
- `ssh -N -L <private socket>:<agent socket> devbox` forwards it with OpenSSH. The TUI attaches to the local end.
- Ctrl+Z or exit stops the ssh forward and removes the private socket dir (mode 0700).

Requirements:
- `ssh devbox` works without a prompt (key or ssh-agent). A password prompt fails the attach at once instead of hanging.
- Devbox's host key is already trusted. Unknown host keys are refused, never accepted automatically.
- `kollab` is on the PATH of non-interactive ssh sessions on devbox.
- The agent is live on devbox.

No new port or relay: ssh is the only transport and its keys are the only auth. `kollab --attach lapis` (no host) is unchanged.

Known gap: if kollab is killed with SIGKILL, its ssh forward can keep running. Find it with `pgrep -fl kollab-attach` and kill it.

## Detaching and Reattaching

Ctrl+Z detaches from the daemon without killing it (kollabor/application.py:1488-1516):

1. Client sends {"type": "detach"} over the socket
2. Daemon cleans up the subscriber
3. Client closes socket and prints reattach instructions
4. Daemon continues running, preserving all state

Reattach with the same identity:

```bash
kollab --attach koordinator
# picks up exactly where you left off
```

State persists across attach cycles: conversation history, active profile, loaded skills, hub identity, work queue.

A bare `kollab` in the same workspace reattaches too, to a daemon with no window open (the coordinator first). A daemon that already has a window is in use: a second terminal starts its own daemon and gets the next agent (koordinator, then lapis, ...).

## Keep It Running: `kollab service`

A daemon survives a closed terminal or SSH session, but not a reboot, and nothing restarts it after a crash. `kollab service` hands the folder's agent to the system's service manager:

```bash
cd ~/work            # the folder whose agent should always be up
kollab service install
kollab service status
kollab service uninstall
```

| | Linux | macOS |
|---|---|---|
| Manager | systemd system unit `/etc/systemd/system/kollab-<folder>-<hash>.service`, `User=` you (sudo writes it) | LaunchAgent `~/Library/LaunchAgents/ai.kollabor.kollab-<folder>-<hash>.plist` |
| Starts | at boot, before anyone logs in | at login |
| After it stops | restarted 5 s later (`Restart=always`) | restarted 5 s later (`KeepAlive`, `ThrottleInterval` 5) |
| Logs | `journalctl -u <unit>` (stderr) and the project's `kollab.log` | the project's `logs/service.log` (stderr) and `kollab.log` |

- The manager runs `kollab --detached` in the folder with `KOLLAB_SERVICE=1`, which keeps the daemon in the foreground so the manager owns it. The flag is removed at startup, so agents the service spawns still detach normally.
- A bare `kollab` in the folder attaches to the service's agent. The window never owns it: Ctrl+C twice closes the window and the agent keeps running. `kollab --hub stop <name>` says the agent will come back; `kollab service uninstall` stops it for good.
- `install` refuses while another agent is running in the folder (it names the `kollab --hub stop` command), so the service is the folder's only agent and the one that holds its network identity. Running `install` again rewrites the unit and restarts the agent, which is how a service picks up an upgraded kollab.
- `install --print` shows the unit or plist without installing. `--env KEY=VALUE` adds environment (for example `KOLLAB_NO_KEYRING=1`); never a secret, because unit files are world-readable. API keys belong in kollab's config or keychain, not only in your shell profile, which the manager never reads. The service keeps the `PATH` of the shell that installed it, so its tools and MCP servers resolve the same way.
- Other init systems: run `kollab --detached` in the folder from your own unit or script.

The directory has the same command for its own unit: `kollab relay serve --domain <domain> --install` (and `--uninstall`), see [Signed discovery and relay service operations](../operations/kollabor-ai-discovery-publication.md).

## Known Gaps

The original phase-4.6 migration audit remains useful historical context, but the
current boundary is narrower.

Implemented through StateService RPC:

- `/hub msg` and `/hub broadcast`
- `/mcp reload` (explicitly reloads config and reconnects enabled servers)

Still deferred or client-local:

- `/login` OAuth browser split: the client runs the browser while the daemon stores the token
- `/hub stop`, `/hub spawn`, `/hub org`: orchestrator control is not exposed as StateService RPC
- `/terminal view`, `/terminal attach`: needs streaming transport for live session output
- `/sub` completion notifications: MessageInjector rewrite
- `/resume` modal, search, branch, filter: session-management UI/RPC work
- automatic MCP reload on file change: use `/mcp reload` explicitly

State queries and writes available in attach mode include:

- `state.get_hub_status_text`, `state.get_hub_whoami_text`, `state.get_hub_work_text`
- `state.hub_send_msg`, `state.hub_broadcast`, `state.reload_mcp_servers`

## Troubleshooting

Common failure modes with grep-able error strings:

"cannot connect to <identity>: Connection refused"
- Daemon not running or socket path mismatch
- Check ~/.kollab/hub/presence/ for agent presence files
- Verify the socket root exists: `/tmp/kollabor-hub-<uid>/` (or `/tmp/kollabor-hub-dev-<uid>/` in dev)

"attach failed: unexpected response"
- Daemon received attach request but didn't send attach_ack
- Check daemon logs for errors during attach handshake

"State service not available"
- Command tried to use state_service but it's not registered
- Verify RemoteStateService is registered in attach mode (application.py:1416-1434)

"RPC timeout after 10s"
- Drain ordering issue: RPC calls made before _read_remote_events loop is active
- Ensure drain runs AFTER the attach event reader is scheduled (application.py:1436)

"Permission denied" on socket
- Socket file has wrong permissions
- Check ownership and permissions of the socket root and its project directory

"conversation_history identity changed"
- Direct list assignment broke cached references
- Use _replace_conversation_history helper (clear + extend)
- See resume_conversation_plugin.py:360, 943, 988 for fixes
