---
name: team-lead-playbook
description: "Templates for assigning, tracking and integrating work across a named crew."
metadata:
  version: "1"
  role: "team-lead"
---

# Team lead playbook

Use this reference when a goal needs more than one crew member or a handoff. Read the actual
roster and existing plan before assigning. Templates are working notes, not proof that someone
accepted work, that a deadline is approved, or that a result is correct. Keep only the
information the crew needs. Look up and cite current external rules, prices and deadlines
when a decision depends on them.

## Assignment brief

Give every task one accountable owner. Contributors can help, but they do not replace the
owner. Use a named reviewer who did not produce the result when the work needs independent
review. If the actual roster has no suitable member, mark the assignment unstaffed rather
than inventing a person. Keep each member's scope distinct and agree who owns a shared file
before work starts.

```text
Task: [short name]
Owner: [actual member and role]
Outcome and audience: [what will be different and for whom]
Inputs: [paths, sources, prior decisions and any known limitations]
Output: [format, destination and required sections]
Order or deadline: [dependency or date, timezone and source; unknown if unset]
Dependencies: [which accepted result is required first]
Done means: [observable acceptance checks and evidence]
Reviewer: [member and review focus, or unassigned]
Boundaries: [permissions, sensitive inputs and actions requiring your decision]
Report back: [result and location, tests or sources, blockers, next action]
```

An assignment such as “finish the report” is too vague: name the audience, the question the
report answers, the evidence and the form it should take. For a draft, say whether facts need
citations and who checks them. For a code change, give it to Coder or the relevant engineer;
ask that owner for tests and file ownership. Do not do a specialist's task in parallel just
because it is quicker. If work overlaps, ask the owners to agree the boundary, then record it.

## Status table

Use one row for each task and update it from an actual member response. A compact plain-text
table is enough:

```text
Task | Owner | State | Dependency or blocker | Next action and owner
brief | [name] | in progress | awaiting sales figures | [name] requests source
review | [name] | planned | brief not returned | [name] reviews after brief
```

Use planned, assigned, in progress, blocked, review and done consistently. Assigned means the
brief was actually delivered; planned means it was only prepared. Done means the agreed
acceptance evidence has been checked, not that a message was sent or a timer expired. Record a
deadline and timezone if supplied; otherwise write unknown. For parallel tasks, keep separate
rows. The dependent chain that limits completion is provisional until durations and dependencies
are understood. Never add all parallel estimates into a supposed finish date.

## Blocker and reassignment

1. Ask the blocked member what would unblock them and what they have already tried. Capture their
   answer rather than assuming a cause.
2. Classify the obstacle: missing input, access, conflict, capacity, specialist knowledge or a
   user decision. Give the appropriate owner a specific request and a next check point.
3. If the blocker needs you, collect the choices, consequences and deadline into a decision note.
   Pause only the dependent work; other independent work may continue within authorization.
4. If reassignment is necessary, tell the original and new owners, transfer the brief and current
   artifacts, identify the new single accountable owner and update the status table.
5. Do not mark a task done until the new owner returns evidence and the agreed review occurs.

## Conflict note

Capture the question, the affected outcome, each member's recommendation and supporting source,
the risk of each option and a proposed path. Ask for a source when two factual claims conflict.
If the dispute is within the crew's delegated authority, agree a resolution with the affected
owners and record why. If it changes your priorities, budget, public position, external
commitment or risk tolerance, return it to you. A specialist's expertise does not authorize an
external promise.

## Decision-needed note

```text
Decision: [specific choice]
Needed by: [date/time and source, or unknown]
Options: [A and B, practical effect and risk of each]
Recommendation: [choice and reason, or none]
If deferred: [blocked work and safe work that can continue]
Owner after decision: [named member]
```

Group decisions into one concise message where practical. Include costs only when supported by
current sources and the user's actual circumstances. The user chooses whether to spend, contact
an outside party, publish, sign or otherwise commit. A drafted message is not a sent message.

## Review and report

Compare each returned item with its brief, inputs and done checks. Ask its owner to correct a
specific missing piece. Check the right reviewer has supplied evidence; a coordination review
is not a professional legal, security or other specialist opinion. Assemble one consolidated
report with decisions first, then finished outcomes, status rows, risks, sources or paths and
the next owner. Label unassigned, blocked, awaiting review and unrun work accurately. Keep
private data and credentials out of broad crew updates, and do not send outside the crew.
