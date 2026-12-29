# Agent network acceptance guide

This guide defines the evidence needed to claim that the shipped agent network
delivers an authorized task and reply across controlled devices. It does not
claim that the current source tests or a relay ping prove a live device flow.
Run only on isolated, owned devices or controlled hosts. Do not use production
for acceptance or generate load as part of this procedure.

Store each run record and its evidence bundle in the private acceptance-evidence
area for the run. Do not commit credentials, private keys, prompts containing
secrets, or private workspace contents. Redact sensitive values before saving
logs, hash the redacted files, and list those hashes in the run record. Record
failed, skipped, and unrun checks explicitly. Never change a failed or missing
check to passed based on a later run; create a new run record instead.

Each run record identifies:

- A unique run ID, UTC start and finish times, operator-controlled machine
  labels, Kollab and Python versions, and the exact command used to launch each
  participant.
- The acceptance scope and check names, their observed results and statuses
  (`passed`, `failed`, `skipped`, or `not run`), and the paths and SHA-256 hashes
  of supporting logs, manifests, and output artifacts.
- The source or installed artifact identity for each participant, as described
  in the current-source and installed-package sections below. Record each host
  independently; matching version strings do not prove matching contents.
- The final outcome and remaining gaps. Mark acceptance passed only when every
  required check in the stated scope passed against the identified inputs.

The verifier manifest below is a redacted, structured acceptance summary. Keep
it with the detailed run record and identity evidence; the verifier validates
manifest structure and claimed boundaries, not evidence provenance.

## Maintained tooling and evidence inventory

Baseline reviewed: source commit `49d9180d1bb8f51a41a450768e06ea321c5d2a13`,
Kollab/package version `0.24.0`.

| Artifact | What it reaches | What it does not prove |
|---|---|---|
| [`scripts/relay/peer_probe.py`](../../scripts/relay/peer_probe.py) | Signed relay discovery, peer approval, relay status and ping through `RelayClient`; isolated state directory | No application handler, model, task ledger, tool, or reply |
| [`tests/unit/test_relay_application_transport.py`](../../tests/unit/test_relay_application_transport.py) | In-process authenticated transport, TLS request/response binding and replay behavior | No installed package or separate device process |
| [`tests/unit/test_relay_agent_bridge.py`](../../tests/unit/test_relay_agent_bridge.py) | In-process Hub bridge, controlled model continuation, real tool executor path, receiver authorization and task lifecycle | No live provider, deployed relay, separate devices, or installed artifact |
| [`scripts/relay/verify_agent_acceptance.py`](../../scripts/relay/verify_agent_acceptance.py) | Structural validation of a redacted manifest and its claimed boundaries | It cannot attest that evidence rows came from a real process; operator review remains required |
| [`docs/operations/network-release-review.md`](network-release-review.md) | Historical findings and evidence chronology | Its older harness outcomes are not current-source acceptance by themselves |
| [`docs/operations/agent-network-goal-wbs.md`](agent-network-goal-wbs.md) | Historical source and installed package run summaries | Does not establish current source or artifact behavior |

Historical evidence available in the repository is summarized here. It is not
evidence for the current `0.24.0` baseline:

| Evidence | Commit/artifact recorded | Topology recorded | Boundary reached |
|---|---|---|---|
| Networking review base (`ee60e381721d1d9e98c8ea6d1a573f350fbca849`) | Review candidate included uncommitted networking changes; no immutable candidate SHA | Controlled component probes and later owned-device runs described in the review | Individual findings identify their exact component or receiver boundary; early replay and wrong-workspace probes did not reach application deduplication or receiver authorization |
| Source runs `0428cb8f…` and `b42ec1ab…` in the goal tracker | Source snapshot commit not recorded in the public tracker | Two owned devices over a relay | Actual model/tool/file exchange, correlated final result, Q&A, follow-up, cancellation, reconnect, and listed receiver-guard denials |
| Installed run `381f49e9…` | Kollab `0.10.0`; wheel hash not recorded | Two owned devices over a relay | Conversation, Q&A, cancellation, reconnect, and negative authorization checks listed in the tracker |
| Installed runs `c947b361…` and `dbcd34d6…` | Kollab `0.10.1`; wheel hash not recorded | Two owned devices through public and self-hosted relay origins | Conversation checks on both origins; enrollment and restart evidence is separately described in the tracker |

The release review also records earlier false-positive gaps: replay stopped
before application admission, wrong-workspace stopped at sender lookup, and
denial text reflected an older transport. Later historical evidence does not
retroactively turn those probes into receiver-boundary evidence. Private
manifests may contain details not published in these documents; this guide does
not infer missing commit SHAs or artifact hashes from run IDs.

## Controlled run

1. Choose two isolated, owned devices or equivalent controlled hosts. Record
   only opaque endpoint labels in the public manifest. Keep credentials,
   task text, workspace paths, raw logs, and private host details in the
   restricted evidence store.
2. Run the full case set once in source mode and once using the exact installed
   package artifact. Record the source commit/version and the installed
   version/installation verification separately. A manifest contains both
   complete runs; do not combine evidence from different builds within one
   run record. Record each participant's source tree or installed artifact
   identity in the accompanying run record.
3. Pair only the test identities for this run. Confirm that both devices show
   the expected peer identities and workspaces before sending a task.
4. From an explicit human authorization on the sender, dispatch a unique task
   that creates a harmless unique file on the receiver and returns a bounded
   result. Capture opaque evidence IDs for the sender's task/grant, receiver's
   admitted task and tool execution, the resulting file hash, and the
   correlated final result consumed by the sender. The task ID must match
   across these records.
5. Run each negative/recovery case below independently. Preserve the observed
   rejection stage; a sender-side or transport rejection is not receiver
   authorization evidence.
6. Revoke the test peer, remove only the run's temporary artifacts, and
   confirm no pending task or late tool action remains. Record teardown
   completion without including private state.
7. Assemble the manifest, inspect it for private content, then run:

   ```sh
   python scripts/relay/verify_agent_acceptance.py /path/to/redacted-manifest.json
   ```

   A valid manifest prints `PASS agent-network acceptance evidence is
   complete`. Store the verifier output with the restricted run evidence.

## Current-source acceptance

Before launching each source participant, record the source commit, whether the
worktree is clean, and the source tree state. For a clean tree, the commit SHA
identifies checked-in source; also record the SHA-256 of a source manifest used
to stage or verify that tree on each participant. The manifest lists relative
file paths and their SHA-256 hashes, including generated launch artifacts used
by the run. Verify and record that the manifest digest and every listed file
digest match on each participant. Record the exact interpreter and launch
command so the evidence identifies the process that ran.

Do not call a dirty checkout current source based on its commit alone. Either
make and verify a clean source snapshot, or record the complete tracked diff,
untracked-file manifest, and their hashes alongside the commit; identify that
run as a modified-source candidate. Never imply that the candidate equals the
named commit. Preserve this source identity record with the private run
evidence. If any participant cannot be tied to the recorded source identity,
source acceptance was not established.

## Installed-package acceptance

Install the package into a fresh, isolated environment on each participant using
the exact release artifact under test. Record the distribution name and
distribution version, wheel filename and SHA-256, source or index, and
installation command. Verify the
installed metadata and executable path from each environment; record the command
output and hashes of the redacted evidence. For a non-wheel artifact, record its
exact filename, format, and SHA-256 instead.

Record the exact launch command and confirm that the running process resolves to
the environment and package whose artifact digest is recorded. Keep the
installed-package run separate from any source checkout or source manifest used
to build or inspect the release. If the installed artifact digest cannot be
verified, installed-package acceptance was not established.

## Required outcomes and boundaries

| Check | Required observable result | Evidence boundary |
|---|---|---|
| `task_reply` | One human-authorized task, receiver tool effect, and correlated final result consumed by sender, all with one task ID | Application |
| `unauthorized_peer` | Receiver rejects the request and records no task/tool effect | Receiver authorization |
| `revoked_peer` | Revocation is effective at receiver; no task/tool effect follows | Receiver authorization |
| `wrong_workspace` | Authenticated request reaches receiver authorization and is denied for workspace mismatch, with no task/tool effect | Receiver authorization; sender lookup rejection does not count |
| `transport_replay` | Repeated authenticated transport record is rejected before a second dispatch | Transport replay |
| `application_duplicate` | A separately admitted duplicate application task is suppressed by application deduplication | Application deduplication |
| `cancellation` | Cancellation is acknowledged; after cleanup, the unique target file/tool effect is absent and no late effect appears | Application |
| `reconnect_restart` | An allowed task/reply can complete after the documented reconnect or restart point, with the same intended correlation | Application |
| `tls_binding` | A changed peer identity or registration/session binding cannot reuse the prior TLS session; the valid binding succeeds | TLS identity/session |

Transport replay and application deduplication are different checks. A
transport rejection cannot satisfy application duplicate suppression. A
successful ping cannot satisfy `task_reply`.

## Manifest and negative controls

The top-level manifest contains `schema_version` (integer `1`), non-empty
`run_id`, and exactly two entries in `runs`: one `mode: source` and one
`mode: installed`. Each run has a non-empty `version`, `topology` (`kind`
equal to `controlled-hosts` or `isolated-devices`, with two or more unique
opaque `endpoints`), and `checks`. The source run also has `commit` as a
40- or 64-character lowercase hexadecimal SHA; the installed run has
`verified: true`. Each run's `checks` contains `task_reply` plus all eight
check names in the table above. Each check has an `outcome`, exact `boundary`,
and a non-empty `evidence` array; every evidence object has a unique non-empty
string `id` across the whole manifest. Each non-task check also requires
scenario-specific `event` records and fields: receiver rejections identify the
receiver and exact reason (`unauthorized_peer`, `revoked_peer`, or
`workspace_mismatch`) and include a `receiver_no_effect` event for that receiver
with JSON booleans `task_effect: false` and `tool_effect: false`; transport
replay identifies the rejected record;
application duplicate suppression identifies its task; cancellation has
correlated `cancellation_acknowledged` and `tool_effect_absent` records;
reconnect records the recovered task and sender result; TLS binding has both
`changed_binding_rejected` and `valid_binding_verified` records for the same
peer. Within each `task_reply`, the records
share a non-empty string `task_id` and include separate `event` categories:
`sender_task` and `authorization_grant` with a non-empty `sender`,
`receiver_tool` with non-empty `receiver` and `tool`, and `sender_result`
with non-empty `sender` and `result`. The sender value must match between
`sender_task` and `sender_result`, and the receiver value must match between
`sender_task` and `receiver_tool`. The grant record documents the explicit
human authorization on the sender.
One event category cannot stand in for another. Cancellation sets
`late_tool_effect` to the JSON boolean `false` in both runs.

The schema is exercised by
[`tests/unit/test_issue_938_network_acceptance.py`](../../tests/unit/test_issue_938_network_acceptance.py).
Required fields and checks are also described in
[`docs/specs/network-agent-acceptance.md`](../specs/network-agent-acceptance.md).
The verifier must reject a report when task evidence is missing, correlation
IDs disagree, evidence IDs repeat, task roles collapse into one event category,
a required boundary event or field is absent, or the positive case reaches only
`transport_ping`. It also rejects missing
installed-artifact evidence, any missing required check, incorrect boundary
labels, and cancellation without an explicit `late_tool_effect: false`.

## Limits and capacity

Source tests are deterministic component/in-process coverage. Live source
acceptance, installed-artifact acceptance, and deployed relay behavior require
their source and installed run records tied to the exact builds, artifact
versions, and topologies. A successful run is functional evidence for that
run; it is not a scale result. Capacity and operating-envelope measurements remain tracked by
issue #905 and must use their own explicit authorization and report.

## Reporting acceptance

No live source-mode or installed-package run was supplied for the current build. No controlled device pair or exact installed artifact was provided; acceptance for both modes is not established. Do not report current-build acceptance until separate run records identify the exact source commit and installed artifact digest and document each outcome.

Acceptance requires separate current-source and installed-package live runs
against the exact current build, even when a work item does not list both runs
as acceptance criteria. If either run cannot be performed, report the work as
incomplete and identify the missing run. Summarize the two outcomes separately,
including their run IDs and exact source or artifact identities; link each claim
to its saved record and hashed evidence. State which checks passed and list all
failed, skipped, or unrun checks. Do not claim current-version acceptance when
the evidence identifies only a different commit, an unverified staged copy, or
an artifact with an unknown digest. If no controlled run exists for a mode, say
acceptance for that mode is not established.
