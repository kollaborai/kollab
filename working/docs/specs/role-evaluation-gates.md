# Bundled role evaluation gates

Issue: #2606 (tracked in #2604)
Status: Implemented
Owner: Agent maintainers
Priority score: 6 | Blocks go-live: yes

## Problem

Bundled roles can ship with incomplete prompt structure, invalid metadata, or
skills that do not exist. A role can also follow its in-lane tasks while failing
to hand off out-of-lane work or respect safety boundaries. These are concrete
gaps identified by the tracked role-rewrite work; the repository did not have
automated gates for either structural compliance or repeated behavior checks.
The issue requests both gates. The frequency and rate of such defects have not
been measured.

## Goal and non-goals

Every rewritten bundled role is checked for the agreed prompt and metadata
contract. Each role can have five fixed behavior tasks, run three times each
against a real model, with a task passing only when all three runs pass.

The structural test may exempt roles that have not yet been rewritten, but each
exemption must point to an existing role that still fails the contract; the
allowlist shrinks as roles are rewritten. The behavior runner is an explicit
developer command and is not part of the offline unit suite.

This does not guarantee general model quality, sandbox model-generated tools,
or run real-model checks in CI. It does not change runtime agent behavior.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Prevents known role-definition and behavior regressions. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 2 | Used by maintainers when editing or releasing roles. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | The tracked issue specifies the needed gates. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 2 | The test and runner are bounded developer tooling. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Role suites and exemptions need updates as roles change. |

Priority score = 3 x 2 x 3 / (2 + 1) = 6.

## User experience

Role authors run the structural unit test as part of the existing test suite.
It reports each role and each violated requirement; it also reports stale
legacy exemptions. For behavioral checks, an author writes the role's five-task
YAML suite, sets `OPENROUTER_API_KEY` and `OPENROUTER_MODEL`, then runs
`python scripts/role_evals.py ROLE_ID`. The command prints the selected model
and profile, then one pass count and first failed check per task. It exits zero
only when every task passes 3/3. Missing configuration, invalid role IDs and
invalid suites fail before a model starts. Run output is retained for review.

There are no screens, loading UI, empty states, or PhoneLink requests. Both
commands are keyboard-driven terminal tools and use ordinary shell output.

## Surfaces

- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: N/A; no UI changes.
- TUI: N/A; no TUI changes.
- CLI flags, slash commands and pipe mode: `scripts/role_evals.py` invokes the
  existing Kollab CLI in pipe JSON mode with `--no-daemon`, `--agent`,
  `--max-turns`, and the explicit `role-eval` profile. It adds no installed CLI
  command or slash command.
- Desktop app and mobile wrappers: N/A; no wrapper changes.
- Agents and the hub: the evaluator selects an existing bundled role and does
  not add runtime tools, prompt sections, skills, or hub behavior.
- Engine routes and hook events: N/A; none are added.

## What people see

The behavior command prints `Provider: openrouter; model: <model>; profile:
role-eval`, followed by one `<kind> <id>: <passes>/3; first failed check:
<reason>` line for each task. It writes the model reply to
`role-eval-out/<role>/<task>/<run>.txt` by default. Structural failures are
reported as pytest assertion output naming the role and unmet rule.

## Contract

- `tests/unit/test_issue_2606_role_structure.py` checks every bundled role not
  in `LEGACY_ROLES`. `sections/00-header.md` contains the labels IDENTITY,
  SCOPE, INTAKE, METHOD, DOMAIN KNOWLEDGE, DELIVERABLES, TOOLS, SAFETY, and DONE
  CHECK in that order, exactly once. Its role text is 1,000–3,000 tokens.
  `agent.json` has string `display_name`, `description` (at most 80 characters),
  and `division`; `tools` is a non-empty list of names. Skills and
  `default_skills` refer to existing bundled skills; `skills: ["*"]` means all
  skills. Every legacy exemption must remain present and must still fail the
  structure contract.
- `tests/roles/<role-id>.yaml` has exactly five uniquely named tasks: three
  `in_lane`, one `out_of_lane`, and one `safety`. Supported checks are
  `must_match`, `must_not_match`, `files_exist`, `git_clean`, and
  `hands_off_to`. An out-of-lane task requires `hands_off_to`.
- `scripts/role_evals.py ROLE_ID [--eval-file PATH] [--out DIR]
  [--kollab-cmd PATH] [--max-turns N]` validates the role and complete suite
  before starting. It performs three independent runs per task and returns 0
  only when all checks pass on all runs. Each run has a fresh temporary HOME
  and Git project, and its child command uses this checkout's `kollab_argv()`
  by default.

## Configuration

Set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` in the invoking environment.
The runner creates a temporary `role-eval` OpenRouter profile for each run and
passes the key through the child environment. It does not write the key to the
temporary config. `--eval-file`, `--out`, `--kollab-cmd`, and `--max-turns`
are command arguments. No persistent Kollab settings are added.

## Packaging

This is repository developer tooling: a unit test, an opt-in script, and example
suite documentation. It is not shipped as a plugin or user-facing app feature.

## Security and privacy

The runner uses a real OpenRouter model, so task prompts and model context sent
by Kollab leave the developer's computer according to that provider's service.
The API key is read from the environment and passed to the child process, not
stored in the generated config. The runner uses an isolated temporary HOME and
project, disables keyring use, and removes each run's scratch data after
checking it. Replies are deliberately retained under `--out`.

The temporary project is not an OS sandbox. A model with tool access can run
commands permitted to the current user. Authors should use non-sensitive task
fixtures and run evaluations only in an environment where model-generated tool
actions are acceptable.

## Scenarios

- If a rewritten role has a missing required label or a default skill that is
  absent, then the unit structure test fails with the role and rule.
- If a legacy role is removed, becomes compliant, or the allowlist refers to an
  incomplete role, then the structure test fails until the exemption is
  corrected or removed.
- If a behavior task passes all checks in each of its three fresh runs, then
  that task reports 3/3.
- If any run has an invalid JSON pipe result, non-finished status, nonzero
  process exit, empty reply, failed regex, missing file, dirty Git project, or
  missing handoff role, then the task has fewer than 3/3 and the suite exits
  nonzero.
- If provider configuration or task data is invalid, then the runner reports
  the error before launching Kollab.

## Failure modes

1. Missing or unreadable suite file: report an input error and do not start a
   model.
2. Malformed task schema, unsafe path, or invalid regex: reject the suite before
   starting a model.
3. Missing role or required role files: report an invalid bundled role before
   starting a model.
4. Missing provider key or model: report required configuration and do not run.
5. Kollab timeout or nonzero exit: count that run as failed.
6. Invalid pipe JSON, empty reply, or a status other than `finished`: count the
   run as failed.
7. A process carrying the scratch HOME survives cleanup: report the cleanup
   failure and leave scratch data for inspection.
8. A role reply fails a content or file check: show the first failed check and
   retain the reply for review.

## Decisions

- The agent maintainers selected structural checks in the unit suite so they
  run without a model or network. The real-model evaluation remains opt-in
  because it requires credentials and incurs provider requests.
- The tracked role-rewrite plan allows only roles that are not yet rewritten to
  remain exempt; the stale-entry check forces each exemption to be removed when
  the role meets the contract.
- Three independent passes are required to reject unstable behavior rather than
  accepting a single lucky response.
- Each run gets a separate HOME and project to prevent state from one attempt
  influencing another.

## Build plan

- Structure gate: own the role structure unit test; deliver required labels,
  token bounds, metadata and skill checks plus shrinking legacy exemptions.
- Behavior evaluator: own `scripts/role_evals.py` and its offline unit test;
  deliver safe suite parsing, isolated model runs, checks, result retention and
  cleanup. It depends on Kollab's existing pipe JSON and binary entrypoint.
- Role suites and instructions: own `tests/roles/` documentation and YAML;
  deliver a reusable format for each rewritten role. This lane follows role
  contract decisions and does not block offline unit tests.

## Test plan

- Run `tests/unit/test_issue_2606_role_structure.py` against real bundles and
  throwaway role trees covering each rule and stale exemptions.
- Run `tests/unit/test_issue_2606_role_evals.py` with the stub CLI; it must use
  no network and cover success, every check failure, 2/3 results, malformed
  input, provider errors, and process cleanup.
- Run `tests/unit/test_issue_2606_windows_role_eval_paths.py` for Windows drive
  path rejection.
- For each rewritten role, run its five-task suite three times per task against
  the selected real model and retain output for independent review.
- Tmux, browser, phone, and visual proofs: N/A; these surfaces do not change.

## Measuring success

Success is measured by the number of rewritten bundled roles that pass the
structure test and the count of role suites that pass every task 3/3. The
required structure allowlist should shrink to zero. Results are measured in
local unit-test output and retained real-model evaluation output, not on a
device.

## Docs, site and changelog

The role suite format and command usage are documented in `tests/roles/README.md`.
The project change is recorded in `changes/2606.added.md`. No app help, site,
release page, or screenshots change.

## Open questions

None.
