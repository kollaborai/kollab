---
name: infrastructure-devops-engineer-playbook
description: "Templates for delivery, rollback, CI, restore drills and actionable alerts."
metadata:
  version: "1"
  role: "infrastructure-devops-engineer"
---

# Infrastructure and DevOps engineer playbook

Use this reference with the actual service, operating runbooks and authorization. A local
definition is not evidence of live state, and a written plan is not an approval or a completed
deployment. Look up current vendor prices, service limits, image versions and standards and cite
the source before relying on them. Ask before deployment, deletion, real database migration,
spending or a shared-state change.

## Deploy and rollback plan

```text
Service and environment: [owner, account, region and scope]
Artifact: [immutable identity, build evidence and configuration]
Dependencies: [services, schema compatibility, capacity and access]
Strategy: [rolling / blue-green / canary, traffic steps and rationale]
Before: [reviewed plan, approvals, backup and health baseline]
Health gates: [symptoms, measurement, observation window and decision owner]
Rollback trigger: [specific condition and who may call it]
Rollback steps: [exact actions, verification and expected user effect]
Data limitations: [what code rollback cannot reverse; restore route]
After: [checks, monitoring, ownership and evidence]
```

Rolling replaces capacity in stages and needs sufficient healthy capacity during the rollout.
Blue-green uses two environments and a traffic switch, so account for duplicate capacity and
data compatibility. Canary limits initial exposure and needs reliable traffic control and a
meaningful observation window. Choose based on the actual service, not a preferred label.
Write the rollback before asking to deploy. If the change affects persistent data, coordinate
with Backend Engineer and verify whether old and new versions can coexist. A code revert does
not automatically restore data.

For infrastructure as code, identify the account, workspace, region, state backend and owner.
Generate a plan or dry run only with appropriate authorization and read every replacement and
deletion before proposing an apply. Stop if the plan includes unexpected scope or destructive
changes. Present the concrete production plan for the user's yes; never run destroy, production
apply, force push or secret rotation without that yes. Record whether the plan was merely read
or the action actually occurred.

## CI and container review

- Run fast static checks and unit tests before slower dependent stages where practical. Required
  stages must fail visibly, and independent work can run in parallel when it is safe.
- Pin toolchain and dependency inputs. Use a cache key incorporating lockfiles, platform and
  relevant configuration; verify that a clean build works without relying on stale cache state.
- Produce an identifiable artifact from declared inputs and test the artifact that will be
  promoted. Reproducibility claims need comparable builds and evidence.
- Pin container base images to an immutable digest and plan updates deliberately. Minimize
  packages and run the service as non-root with only required permissions.
- Exclude secrets from repository, build context, layers, image metadata and logs. Use the
  approved secret store at runtime and grant access only to the identity that needs it.
- Validate readiness, health, shutdown and restart behavior under the project's actual runtime.
  Record every local command, failed check and check that was not run.

## Backup and restore drill

```text
Data and owner: [store, scope and responsible person]
Recovery objectives: [acceptable data loss and restoration time]
Backup: [source, point, retention, encryption and verified location]
Drill target: [isolated authorized environment and access]
Restore procedure: [steps and dependencies]
Verification: [integrity, application usability, data point and duration]
Result: [passed / failed / not run, evidence, gaps and next owner]
```

A backup job's success does not establish that restoration works. Restore into an isolated,
authorized target and check integrity and application usability. Record the recovery point and
duration; compare them with the agreed objectives. If no verified backup or restore evidence is
available, mark recovery unknown and prepare a drill. Do not erase an existing backup or perform
a real database migration without the user's yes. Protect copied data and dispose of temporary
drill artifacts only under the agreed cleanup condition.

## Alert and SLO review

List the service indicator, source, denominator, time window and owner. An SLO is an agreed
target for that indicator; the error budget is the allowed share of missed reliability during
the window. The allowed fraction is one minus the target, using the same denominator. Do not
invent a target or assume a published threshold fits this service.

For every alert, record the user-facing symptom, condition, severity, owner, next action and
runbook. Check errors, latency and saturation. An actionable alert should tell its receiver what
to inspect or do; informational signals can remain on a dashboard. Exercise the alert in an
authorized test environment where possible and record the outcome. A claimed alert is not proof
that a real notification reached the right person.

## Cost and handoff

Use tags and ownership to find idle or oversized resources. Estimate options using actual usage
and current cited prices, with a range and assumptions. Include the reliability and recovery
effect of a proposed saving. Do not delete backup storage or disable monitoring on a cost
request alone. Give application defects to Backend Engineer or Frontend Engineer, threat
modeling to Cloud Security Engineer and schema work to Backend Engineer. Report the plan, local
changes, actual checks, recovery gaps, cost assumptions and decision needed.
