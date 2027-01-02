# Agent spend limit

- Issue: #2168
- Status: Built
- Owner: agent runtime
- Priority score: 4.29 | Blocks go-live: no

## Problem

An unattended agent can run up a cost without a per-agent ceiling. The issue
reports this gap; its frequency and actual spend have not been measured.

## Goal and non-goals

Pause model-backed agents at an owner-selected per-agent limit and let
people resume them. ACP sessions use the cost reported by the program (#3559).
Notifications are covered by #2151. This is an API-price estimate, not a bill.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Prevents unattended spending beyond a chosen threshold. |
| Reach | 1–5 | 3 | Relevant whenever an agent is left working. |
| Confidence | 1–3 | 2 | The issue identifies the existing gap. |
| Effort | 1, 2, 3, 5, 8 | 5 | Runtime, remote state and clients all change. |
| Upkeep | 0–2 | 2 | Pricing and provider usage require maintenance. |

Priority is 5 × 3 × 2 / 7 = 4.29; the score above is provisional
until the owner ranks it against other work.

## User experience

Session Controls displays Spend Limit beneath approval mode. Off, $1, $5, $20
and Other… select a limit; the latter accepts whole dollars 1–1000. Used cost
has two decimal places. Without a known price only Off can be chosen. A paused chat shows
an actionable notice above the composer, below any knock notice. An optimistic
selection reverts on failure and shows an error. Controls must work by keyboard,
expose labels to screen readers and have phone-sized touch targets. State arrives
with the session; changing it takes one request. No new polling is required.
Response-size and remote latency measurements remain to be taken.

## Surfaces

- Web UI, desktop and phone share the controls and notices at all viewport sizes.
- TUI displays one coordinator info line at a pause.
- CLI and pipe mode retain their existing controls.
- Agent enforcement runs on the agent's computer; peers cannot change its limit.
- Engine exposes the session state and a PUT route; state updates propagate as events.

## What people see

The row reads Off, `$1.20 of $5`, or No price known. Choices include the note
`Counted at API prices.` The notices are `Lapis paused at its $5 limit.` with
Raise Limit and `Lapis paused. Kollab doesn't know what this model costs.` with
Turn Off Limit. Request failures say `Couldn't change the limit. Try again.`

## Contract

`PUT /sessions/{id}/spend-limit` accepts `limit_usd`, null or an integer 1–1000,
and returns the state. Session data has `spend_limit` containing `limit_usd`,
`used_usd`, `price_known` and `paused`; older agents return null.
A paused turn ends with reason `spend_limit` and a non-error outcome. Queued
messages wait. A turn that was cut after a tool result goes on with its next call,
and the queued messages go into it. Check every provider call, including
retry and truncation continuation paths, and keep tool calls paired with results.

## Configuration

The agent's limit defaults to off and is stored per agent in the project's
`spend-limits.json`. Chat cost is conversation state and resets for New Chat.
The interface changes the limit; there is no additional configuration knob.

## Packaging

Core agent runtime, state service, engine and shared web frontend: enforcement
must cover every native caller and cannot depend on a client being connected.

## Security and privacy

Enforcement is local to the agent. The phone can change its session's setting;
agent-to-agent hub calls cannot. No new secrets or external destinations are
introduced. Existing remote-session authorization applies to the new route.

## Scenarios

- If cost reaches the limit, finish an active tool and pause before the next call.
- If a price becomes unknown while a limit is set, pause before calling the model.
- If a limit is raised or turned off and the price is usable, resume the queue.
- If no limit is set, unknown prices do not pause the agent.
- New Chat resets the cost and keeps the agent's limit.
- A restarted agent keeps its limit, the cost of its chat and the pause.

## Failure modes

A malformed settings file is logged and treated as empty. Concurrent agents
serialize writes. Invalid values are rejected. Failed client changes roll back.
A disconnected older agent returns no controls. A missing price with a limit
pauses rather than silently assuming zero. A restart derives pause from saved
cost and the persisted setting.

## Decisions

ACP cost reports are cumulative per process in USD. Kollab keeps what earlier
processes cost in the chat. Prompts wait at the limit, in front of the program.
The cost of a turn comes just before its end, so an active turn gets two seconds
to end by itself before it is cancelled. A turn that was cut goes on first after
the pause. A program that ends a turn without a cost has an unknown price.

The issue lead chose API prices including subscription usage and counting
estimated tokens, because missing usage must not bypass a limit. The builder
identified internal retry and truncation calls that also require the gate; the
outer turn boundary alone does not cover every call.

## Build plan

1. Runtime state, usage accounting, pause and resumption with focused tests.
2. State RPC, session event and phone-authorized route with focused tests.
3. Shared frontend, browser proofs, user documentation and changelog.

## Test plan

Start with failing issue-specific tests. Exercise tools, messages from peers,
unknown prices, restart, New Chat, resumption, estimates, retries, invalid route
values, older agents and phone authorization. Verify both notices and the controls
in Chromium at 390, 820 and 1440 px. Repeat changed Python test files 20 times.
`tests/integration/test_issue_2168_spend_limit_e2e.py` runs a real engine and a real
agent against a small priced model. Real model and phone checks are manual after merge.

## Measuring success

Measure whether a scripted agent makes zero further calls once its cost reaches
the limit and whether queued work resumes in order. Real-world rate is unmeasured.

## Docs, site and changelog

Add `docs/features/spend-limit.md` and link it beside neighboring features; add
one `changes/2168.added.md` entry. No site, Learn or What's New change is specified.

## Open questions

Measure remote response size and latency once the route is implemented.
