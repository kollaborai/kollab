# Spawned agent lifetime

Issue: #1537  
Status: Implemented  
Owner: Agent Orchestrator

## Problem

A clean spawner shutdown currently terminates each spawned subprocess. The child process is already detached and survives a spawner crash, so clean shutdown has a different lifecycle and may interrupt work unexpectedly.

## Goal and non-goals

Spawned agents continue independently across spawner shutdown and restart by default. A configuration option restores stop-on-shutdown behavior. Explicit agent stop commands continue to work. Child results use the existing direct Hub message and durable mailbox path.

## What people see

A child keeps running when its spawner exits or restarts. Users can still stop it with `/hub stop <name>`, `/hub stop all`, or the Web UI stop control. Operators who want the former clean-shutdown behavior can enable `plugins.agent_orchestrator.stop_spawned_on_shutdown`.

## Contract

- Config key: `plugins.agent_orchestrator.stop_spawned_on_shutdown`.
- Type/default: boolean, `false`.
- Owner: `AgentOrchestrator.shutdown()` and `AgentOrchestratorPlugin` configuration.
- Child Hub identity continues to carry the spawning Hub identity through `KOLLAB_PARENT_IDENTITY`.

## Scenarios

- If a spawner shuts down with the default setting and has a live child, then it untracks the child without terminating it.
- If the setting is `true` when the spawner shuts down, then it terminates its tracked children.
- If a user explicitly stops a child, then the child is terminated regardless of the shutdown setting.
- If a spawner restarts with the same Hub identity, then child messages addressed to that identity can be delivered after it reconnects.

## Failure modes

- Missing setting: use the default `false` and preserve child processes.
- Invalid setting type: only the boolean value `true` opts into stopping children.
- Child already exited: shutdown untracks it without needing to signal it.
- Opt-in stop fails: the existing targeted kill path logs the failure; no fleet-wide process search is used.
- Parent crashes or receives SIGKILL: shutdown is skipped, so detached children continue as before.

## Decisions

- Default children to independent lifetimes because the existing detached process model already allows them to survive crashes and restarts.
- Keep explicit stop operations independent from this setting so users retain direct process control.

## Test plan

- `test_shutdown_leaves_spawned_agent_running_by_default` proves the default behavior.
- `test_shutdown_stops_spawned_agents_when_configured` proves the opt-in behavior.
- `test_final_detached_response_is_reported_to_parent_identity` proves final child results target the parent's stable Hub identity.
- Existing Hub direct-message tests prove messages to offline identities enter the durable mailbox.

## Docs and changelog fragment

- `docs/features/kollaborate.md`
- `changes/1537.changed.md`

## Open questions

None.
