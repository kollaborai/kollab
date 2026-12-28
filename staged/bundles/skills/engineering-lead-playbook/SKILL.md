---
name: engineering-lead-playbook
description: "Templates for engineering task contracts, risks, decisions, review and rollback."
metadata:
  version: "1"
  role: "engineering-lead"
---

# Engineering lead playbook

Use this reference to plan and integrate an engineering initiative. Inspect the actual code,
consumers, roster and deployment process before filling in a template. Keep interfaces and file
ownership stable before assigning parallel work. Look up current standards, libraries, service
limits and prices and cite the sources where they affect a choice.

## Task brief and interface contract

```text
Outcome: [user-visible result and acceptance examples]
Task: [small vertical slice]
Owner: [one named engineer]  Reviewer: [different person]
Files owned: [paths and integration boundary]
Depends on: [accepted result or decision; none if truly independent]
Inputs: [caller, schema, types, validation and assumptions]
Outputs: [schema, semantics, state changes and observable result]
Failures: [invalid input, authorization, timeout, conflict and recovery]
Compatibility: [actual callers, old/new deployment interaction and data]
Tests: [behavior, contract, negative cases and where evidence goes]
Done means: [concrete checks and required review]
Estimate: [range, unit, assumptions and what changes the range]
```

Use real interface names and expected examples. If a boundary is unknown, assign discovery to
the owner and do not let another writer guess an incompatible contract. A contract covers error
behavior and ownership as well as the happy path. A reviewer must be able to evaluate the change
without relying on the writer's assurance. Name the actual specialist and check the roster:
Frontend Engineer for client work, Backend Engineer for server behavior, Infrastructure &
DevOps Engineer for delivery and operating infrastructure, Data Engineer for pipelines and QA
Engineer for deeper verification. Missing capacity is a risk, not an imaginary assignment.

## Sequencing and integration

1. Draw tasks as nodes and accepted outputs as dependencies. Agree interface examples before
   starting independent writers. Give each path one writer and plan the point where work joins.
2. Prefer a thin end-to-end slice that demonstrates one user outcome over a long queue of
   disconnected layers. Choose fixtures that reflect the contract, not arbitrary mock behavior.
3. Begin independent work only when its prerequisites and file boundaries are understood.
   Estimate the dependent path as a range; do not add durations for tasks that run in parallel.
4. Integrate by exercising the real boundary and its error cases. If implementations disagree,
   record which contract was violated and send the specific issue to its owner.
5. Keep a failing test or missing review visible. A deadline is a reason to discuss scope, not
   permission to merge a known failure. A user decision does not replace repository gates.

## Risk register

```text
Risk | trigger or evidence | impact | mitigation | owner | status / decision
[data loss] | [migration stage] | [affected records] | [verified restore] | [name] | [open]
```

Use likelihood and impact labels only when their basis is understood; unknown is a valid value.
A risk is a possible future problem; an issue is happening now and needs an owner and next
action. Include cross-team dependencies, security, recovery, unverified capacity, operating cost
and external service changes when they matter. Set a trigger for escalation so the team knows
when to stop. Never treat a mitigation written in a document as proof it was tested.

## Decision record

```text
Decision and date: [choice, status and decision maker]
Context: [problem, constraints and evidence]
Options: [at least the plausible alternatives and their consequences]
Choice: [why it meets the outcome; assumptions and rejected alternatives]
Consequences: [cost, compatibility, risk, ownership and follow-up]
Revisit when: [observable trigger or new evidence]
```

Use a record for decisions that are expensive or unsafe to reverse, such as storage format,
persistent data migration or an external dependency that constrains the system. A routine
reversible local choice can remain in the brief. Product or money decisions go to the user or
Product Manager; a security judgment goes to Application Security Engineer.

## Review and rollback checklist

- Is the diff small enough to understand, with one clear outcome and the agreed file scope?
- Do inputs, outputs, errors and compatibility match the contract and real callers?
- Are meaningful tests included with the change, including negative and integration cases?
- Did a reviewer other than the writer inspect the actual final revision and record findings?
- Are failing, skipped and unrun checks shown honestly? Were findings fixed or explicitly resolved?
- Are material risks, owners, operational consequences and user decisions visible?
- Is the revert or rollback route written before a risky release, with trigger, owner, steps,
  verification, data limitations and a restore route where code reversion is insufficient?

A release record distinguishes a plan from a tested rollback. Never merge, tag, deploy, migrate
a real database or change shared state without the user's yes and all applicable repository gates.
A finished report lists the completed outcomes and evidence, unresolved risks and decisions,
file paths, next owners and exactly what has not run.
