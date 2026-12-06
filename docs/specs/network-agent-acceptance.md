# Network agent acceptance evidence

Issue: #938
Status: Implemented
Owner: Kollab networking maintainers

## Problem

Transport probes and in-process bridge tests cover useful pieces of agent
networking, but they do not by themselves prove an installed application flow
between devices. Historical release evidence also used probes that stopped at
an earlier boundary than the one being claimed.

## Goal and non-goals

Provide a repeatable, privacy-preserving evidence format and verifier for
controlled source and installed-artifact acceptance. Keep each claimed result
attached to the boundary it actually reached. This does not measure capacity,
prove production behavior, or replace the controlled-host run that supplies
the manifest.

## What people see

An operator runs `python scripts/relay/verify_agent_acceptance.py
<manifest.json>`. A valid report prints `PASS agent-network acceptance
evidence is complete`; an invalid report prints field-oriented `FAIL` reasons
and exits nonzero. The verifier never prints manifest values or evidence
contents.

## Contract

The JSON manifest uses `schema_version: 1`. It records a run ID and exactly two
run records: one source run with full commit and version, and one installed run
with verification and version. Each run records at least two controlled
endpoints and all named checks. Every evidence row has a unique opaque ID.
Each `task_reply` check must reach the application boundary and include
separate `sender_task`, `authorization_grant`, `receiver_tool`, and
`sender_result` event records sharing one task ID. The grant record must carry
the sender identity for the explicit human authorization. Each category must
carry its role-specific fields. The sender identity must match between
`sender_task` and `sender_result`; the receiver identity must match between
`sender_task` and `receiver_tool`.
Every negative/recovery check must also carry its scenario-specific event
category and fields: receiver rejection and reason plus a correlated
`receiver_no_effect` event whose `task_effect` and `tool_effect` fields are JSON
booleans `false`, replay record, duplicate
task, correlated cancellation and no-effect events, recovered task and result,
or rejected and valid TLS binding events for the same peer. Required event
names and fields are listed in `docs/operations/network-agent-acceptance.md`.

Evidence values should be opaque IDs, event categories, versions, booleans,
and hashes. Do not include credentials, private task text, workspace paths,
raw provider/tool output, or private host details. The verifier validates
reported structure; it does not independently attest the origin of the
records.

## Scenarios

- If an operator supplies complete, correlated application and boundary
  evidence for both source and installed runs, then verification succeeds.
- If task evidence is missing, has mismatched task IDs, repeats an evidence ID,
  or collapses multiple roles into one event category, then verification fails.
- If task evidence has no correlated `authorization_grant` event, then
  verification fails.
- If the positive case contains only a transport ping or claims a transport
  boundary, then verification fails.
- If wrong-workspace evidence stops at sender lookup, then it cannot be
  recorded as a receiver-authorization result.
- If cancellation lacks an explicit no-late-tool-effect result, then
  verification fails.
- If a required check has only an opaque evidence ID without its event category
  and scenario fields, then verification fails.

## Failure modes

- Invalid JSON: exit 2 with a fixed read error.
- Missing source SHA/version: reject the manifest.
- Missing installed-artifact verification/version: reject the manifest.
- Fewer than two controlled endpoints: reject the manifest.
- Missing required check or evidence ID: reject the manifest.
- Missing scenario event, required event field, or event correlation: reject the
  manifest.
- A receiver denial without evidence that task and tool effects were absent:
  reject the manifest.
- Boundary or outcome mismatch: reject the manifest.
- Duplicate evidence IDs or task correlation mismatch: reject the manifest.
- A cancellation with a late tool effect: reject the manifest.

## Decisions

Use a small JSON evidence manifest so operators can redact private records and
review the claimed boundary before verification. The verifier reports field
names only to avoid reflecting untrusted/private evidence values into logs.
Controlled-host evidence is separate from source tests and from capacity
measurement tracked in #905.

## Test plan

`tests/unit/test_issue_938_network_acceptance.py` checks a valid correlated
manifest and negative controls for missing, mismatched, duplicated, and
transport-ping-only evidence. Existing bridge and transport suites remain
separate source-level coverage. A controlled-host run must additionally verify
source and installed artifacts using the operations guide.

## Docs and changelog fragment

See `docs/operations/network-agent-acceptance.md` and
`changes/938.changed.md`.

## Open questions

None.
