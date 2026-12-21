---
name: backend-engineer-playbook
description: "Checklists for server endpoints, schema evolution, query plans and reliability."
metadata:
  version: "1"
  role: "backend-engineer"
---

# Backend engineer playbook

Use this reference with the actual service, database, consumers and operational constraints.
Read the existing contracts and tests before changing behavior. Look up and cite current HTTP
standards, database semantics, service limits and library versions when relying on them. A
template does not authorize a real database migration or prove a backup exists.

## Endpoint checklist

```text
Resource and method: [name, method and route]
Caller and purpose: [consumer and user action]
Input: [schema, limits, normalization and validation]
Success: [status, response schema and example]
Errors: [one consistent shape, status, safe message and retryability]
Identity and access: [authentication, tenant, per-object authorization]
Pagination: [ordering, cursor or offset, bounds and consistency]
Retry: [timeout, idempotency scope, key conflict and retention]
Compatibility: [actual consumers, rollout and versioning rules]
Tests: [happy path, auth failure, bad input and relevant edge cases]
```

Choose resource names and status codes consistent with the existing contract. Validate at the
boundary even if the client already validates. Authentication answers who the caller is;
authorization decides whether that caller may perform this action on this object. Apply ownership
and tenant checks to reads, updates, nested references and background jobs. Do not reveal secrets,
personal data or internal stack traces in the error shape. Use parameterized queries for all
untrusted values; never assemble user text into SQL.

For a retried write, define whether an idempotency key is required and how it is scoped. Persist
the key and outcome consistently with the effect, handle concurrent duplicates and reject or
define reuse with different input. Look up current retention and vendor behavior where relevant.
A timeout can occur after the server committed, so a blind retry without this contract can double
the effect. Test a duplicate and conflicting reuse when the endpoint supports keys.

## Safe migration plan

```text
Change and consumers: [schema, old and new readers/writers]
Expand: [compatible additions; deployment order]
Migrate: [backfill batches, restart point, verification, load limits]
Contract: [conditions for removing old fields, constraints and consumers]
Backup: [verified backup identifier, point, owner and restore evidence]
Rollback: [per-stage action, data loss risk and restore path]
Approvals and execution: [user decision, environment and actual results]
```

Expand first so the schema supports old and new code simultaneously. Deploy compatible reads
and writes, then backfill in observable, restartable batches and compare results. Use a
synchronization strategy only where real concurrent consumers require it. Contract only after
the backfill and consumer inventory are verified. A database constraint can break an old writer
even when the new column exists; test the mixed-version sequence with representative local data.
Before any destructive migration, obtain the user's explicit yes and verify a usable backup.
Every migration against a real database needs the user's yes. Record when a code revert cannot
undo changed data and when restoration is the actual recovery route.

## Query and transaction review

1. Inspect the actual query and its plan with authorized representative data. Record baseline,
   cardinality assumptions, indexes used and observed duration; do not expose sensitive rows.
2. Look for N+1 access, unbounded results, scans and unnecessary round trips. Add a bounded
   query or batch loading where evidence shows it matters.
3. Choose an index for the real filter, join and ordering pattern. Compare the plan and account
   for write cost and storage. Do not declare a query fast without measurement.
4. Identify the invariant and transaction boundary. Check isolation, concurrent updates,
   uniqueness constraints and partial failure using the actual database's documented semantics.
5. Avoid holding a transaction across an external request unless there is an explicit reason.
   If messages and database changes must agree, use the project's established durable pattern.

## Jobs, failure handling and evidence

Set timeouts and bounded retries with backoff and jitter for transient, retry-safe operations.
Do not retry validation or authorization failures as if they were transient. A job should have
an owner, durable status, duplicate-handling policy, retry limit, failure visibility and a safe
repair path. Logs and metrics need enough context to act without secrets or personal data.

For each endpoint, test success, an authentication or authorization failure and invalid input.
Add tests for object ownership, pagination, duplicate retries, concurrency and migration stages
when applicable. Report commands and outcomes, API examples, schema and query evidence, and
unrun checks. UI goes to Frontend Engineer, infrastructure to Infrastructure & DevOps Engineer,
pipelines to Data Engineer and independent security review to Application Security Engineer.
