# Keep agents running when Kollab quits

Issue: #2674
Status: Implemented
Owner: Desktop and engine lifecycle
Priority score: 3 | Blocks go-live: no

These are retrospective estimates. Issue #2674 describes a concrete loss of
control but gives no usage count or frequency data.

## Problem

A person using Kollab's desktop app may leave an agent working and then quit
the app. Before this change, quitting stopped the agents started by Kollab's
engine, so the person could not close the app while leaving those agents to
finish. Issue #2674 reports this behavior; no frequency measurement was
provided.

## Goal and non-goals

Let a person choose whether agents continue after Kollab quits. With the
`ask` setting, ask only when the app can see running agents and make keeping
them the default choice. Let the person set a persistent preference to ask,
keep agents, or stop agents.

This change does not add agent start/stop controls, change agent execution or
ownership, or add a new web UI page, CLI option, slash command, or engine API.
The quit dialog is for the desktop app. The setting can also affect engine
shutdown behavior when `keep` is selected; it does not add a confirmation
dialog to the TUI.

## Value and priority

Retrospective ranking estimates: no usage or effort measurement was included
in the issue.

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Gives a person control over work that would otherwise stop when the app closes. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 1 | The issue reports the need, but how many people encounter it is unknown. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | The issue has a concrete request; no usage study is available. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | The delivered change spans the desktop quit flow, engine shutdown behavior, configuration, and focused tests. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 0 | No ongoing service or data maintenance is introduced. |

Priority score = 3 x 1 x 2 / (2 + 0) = 3.

## User experience

In Application Settings, `When Kollab Quits` offers `Ask`, `Keep Agents
Running`, and `Stop Agents`. The setting is `application.quit_agents`; its
default is `ask`.

When a desktop quit begins, Kollab asks its engine for the running session
IDs. If none are returned, it exits without showing a dialog. With `ask` and
one or more sessions, the `Quit Kollab` dialog shows the count and the message
`N agent is/agents are running. Keep them running after Kollab quits?`. The
choices are `Keep Agents Running`, `Stop Agents`, and `Cancel`; keeping agents
is the default. Cancel leaves the app open. Choosing Keep or Stop exits the
app after applying that choice.

With `keep`, the desktop app skips the dialog and leaves the engine's agents
running. With `stop`, it skips the dialog, asks the engine to stop the
sessions it reported, then exits. The engine shuts down in a mode that does
not stop those sessions a second time. Agents run in their own session, so the
app's process-group stop does not reach them.

The dialog is native to the desktop app and adds no network load to the web
UI or PhoneLink. The setting appears in the existing TUI Application Settings
configuration modal. Existing responsive web UI and mobile layouts do not
change. No new accessibility controls are introduced; the desktop dialog uses
its native button and keyboard behavior.

## Surfaces

- Web UI at 1280, 820, and 390 px, and phone over PhoneLink: N/A; no web page,
  responsive control, PhoneLink request, or polling is added.
- TUI: adds the `When Kollab Quits` dropdown to Application Settings. It does
  not add a TUI quit dialog.
- CLI flags, slash commands, and pipe mode: N/A; none are added.
- Desktop app: changes the existing Quit flow for the tray/menu bar, Cmd+Q,
  and Dock quit paths. iOS and Android wrappers gain no wrapper-specific
  control.
- Agents and hub: changes only how the desktop app's engine sessions are
  stopped on quit. There is no hub or remote-computer behavior change.
- Engine routes and hook events: no new route or hook event. Desktop quit uses
  the existing session listing and session stop operations.

## What people see

The setting label is `When Kollab Quits`; its labels are `Ask`, `Keep Agents
Running`, and `Stop Agents`. The native dialog title is `Quit Kollab`. Its
message names the number of running agents, and its buttons are `Keep Agents
Running`, `Stop Agents`, and `Cancel`.

## Contract

The global application setting is `application.quit_agents`, with values
`ask`, `keep`, and `stop`; missing, malformed, or unrecognized values behave
as `ask`. The default configuration sets it to `ask`.

On desktop quit, the app reads the setting and requests the existing engine
session list. It uses the returned session IDs to count agents and, for Stop,
to issue the existing stop operation for each listed session. If the engine
cannot be reached or the session response cannot be read, the app treats the
list as empty and quits without asking. The engine's desktop shutdown path
leaves agents running because the app already applied the user's choice.

Owning code is in `desktop/src-tauri/src/desktop.rs`,
`packages/kollabor-engine/src/kollabor_engine/server.py`,
`packages/kollabor-config/src/kollabor_config/loader.py`, and
`packages/kollabor-tui/src/kollabor_tui/config_widgets.py`. The change adds no
stored schema migration; it adds one configuration value with a default.

## Configuration

- Key: `application.quit_agents`.
- Default: `ask`.
- Values: `ask`, `keep`, `stop`.
- Scope: global application configuration.
- Change it in Application Settings using the `When Kollab Quits` dropdown.
  No environment variable or command-line override is added.
- The choice is fixed to three explicit modes so desktop quit has one
  predictable action; a custom prompt or per-agent policy is not configurable.

## Packaging

This is part of Kollab's existing desktop app and engine lifecycle. It is not
a plugin or separate app because the behavior is tied to the app's owned
engine process and native quit flow.

## Security and privacy

The desktop app reads its existing local configuration and uses its existing
authenticated loopback connection to inspect or stop sessions in its engine.
No new remote service, telemetry, secret, or data sharing is introduced.

## Scenarios

- If `application.quit_agents` is `ask` and the engine reports no running
  sessions, then the app quits without displaying a dialog.
- If `application.quit_agents` is `ask` and the engine reports running
  sessions, then the app shows their count and defaults to Keep Agents
  Running.
- If the person chooses Keep Agents Running, then the app exits and those
  engine sessions continue running.
- If the person chooses Stop Agents, then the app asks its engine to stop the
  listed sessions and exits.
- If the person chooses Cancel or closes the dialog, then the app remains
  open and the listed sessions continue running.
- If the setting is `keep`, then the app skips the dialog and leaves the
  engine's sessions running.
- If the setting is `stop`, then the app skips the dialog and stops the
  sessions it listed before exiting.
- If the setting is missing or invalid, then it behaves as `ask`.

## Failure modes

- Missing, malformed, or invalid configuration: use `ask`.
- No sessions are running: exit without showing a dialog.
- The engine cannot be reached or returns an unusable session list: treat it
  as empty and exit without asking; this is a known limitation.
- The dialog is canceled or closed: keep the app open and do not stop sessions.
- A listed session cannot be stopped: log the failure and continue the app
  exit; other listed sessions are still attempted.
- The engine shuts down after the desktop has applied Keep or Stop: leave
  session stopping to the selected action and avoid stopping them twice.

## Decisions

- Issue #2674 requests a way to keep working agents alive after quitting.
- The implemented default is `ask`, with Keep Agents Running as the dialog's
  default button, so a person can close the app without accidentally stopping
  the work.
- Stop is limited to session IDs returned by this app's engine. The feature
  does not stop agents owned by another engine or process.
- If the engine cannot be queried, the app currently exits without asking.
  This is the behavior described in the PR body and remains an unresolved UX
  question for a future decision.

## Build plan

Delivered implementation lanes:

- Desktop quit flow: `desktop/src-tauri/src/desktop.rs` reads the setting,
  queries the engine, presents the dialog, and applies Keep, Stop, or Cancel.
- Configuration and engine lifecycle: the config package supplies the
  default, the TUI settings definition exposes the dropdown, and the engine
  leaves sessions alive when desktop shutdown is in progress.
- Regression coverage: the Python issue test covers the default, setting
  widget, agent session creation, and engine shutdown policy; Rust tests cover
  parsing, decision planning, and dialog labels/count.

## Test plan

- Python regression tests: `tests/unit/test_issue_2674_quit_agents_setting.py`,
  including `test_quit_agents_defaults_to_ask`,
  `test_when_kollab_quits_is_a_dropdown_in_application_settings`, and the
  engine shutdown policy cases.
- Rust regression tests in `desktop/src-tauri/src/desktop.rs` cover parsing,
  the no-agent fast path, button mapping, and the count message.
- Manually verify on desktop that Ask shows the count and defaults to Keep,
  Keep leaves a running agent alive after app exit, Stop stops only the listed
  sessions, and Cancel leaves the app running. The PR body says the dialog was
  not manually run and calls out orchestrator agents using a stdout pipe for a
  separate survival check.
- Sweep other engine shutdown paths to confirm their existing behavior is
  unchanged unless `keep` is explicitly selected.

## Measuring success

The observable success case is a desktop user quitting Kollab while an agent
continues to run, without changing agent identity or ownership. Verify it with
a controlled live session; no telemetry or aggregate usage measure is added.

## Docs, site and changelog

- This file is the feature contract for issue #2674.
- The shipped user-visible change is recorded in `changes/2674.added.md`.
- No site or separate web UI documentation change is part of this desktop
  feature.

## Open questions

- The PR body says agents launched by the orchestrator that read from a stdout
  pipe still need a live check to confirm they survive Keep.
- When the desktop engine cannot be reached during quit, the current behavior
  is to exit without asking. Decide whether that case should retry or show a
  warning instead.
