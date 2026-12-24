# Mutation-testing gate pilot

Issue: #2814

Status: Implemented

Owner: Kollab maintainers

Priority score: 4.5 | Blocks go-live: no

## Problem
Unit tests show that current behavior passes, but do not show whether assertions detect a behavior change. The pilot measured 30 selected mutants in five high-risk modules: 26 were killed and four survived. This is a sample, not an exhaustive score of the 861-candidate catalog.

## Goal and non-goals
Give maintainers a repeatable way to measure whether focused tests detect representative logic changes, and a changed-lines mode that can gate all eligible mutants in a PR diff. This does not claim exhaustive mutation coverage in the sampled default run, replace ordinary tests, or mutate production files.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | Measures a gap ordinary green tests do not reveal. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 2 | Used by maintainers during selected code changes. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | A measured pilot killed 26 of 30 sampled mutants. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 3 | Runner, focused tests, and report span several days of work. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Module and test mappings need maintenance as code moves. |

Priority score = 3 x 2 x 3 / (3 + 1) = 4.5.

## User experience
- Maintainers run `discover`, `sweep`, or `all` from the repository root. A sweep prints each mutant's site and result, followed by per-module scores and any gate failures.
- Empty changed-line selections succeed with a clear no-sites message. Whole-module selections that produce no eligible mutants fail closed.
- Invalid mutants, failed baselines, collection drift, and pytest timeouts are reported as invalid and fail the gate. A survivor fails when the measured score is below the configured minimum.
- Remote budget: N/A; this is a local developer command with no screens or network requests.
- Accessibility: N/A; command output is text and follows the terminal's existing accessibility behavior.

## Surfaces
- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: N/A; no UI changes.
- TUI: N/A; no TUI changes.
- CLI flags, slash commands and pipe mode: adds the repository development script `scripts/verification/mutation_gate.py` with `discover`, `sweep`, and `all`; no installed Kollab command or pipe-mode change.
- Desktop app (Kollab.app) and iOS / Android wrappers: N/A.
- Agents and the hub: no agent tool or remote-computer execution; the hub delivery module is one of the measured code targets.
- Engine routes and hook events: N/A; no routes or events are added.

## What people see
- `python scripts/verification/mutation_gate.py discover` lists each module, candidate count, and operator counts.
- A sweep reports each mutation as killed, survived, or invalid and prints a per-module score.
- The default minimum is 100 percent per measured module. `--min-score` sets another percentage threshold. `--changed-since REF` requires `--cap 0` and cannot be combined with `--focus-lines`.
- `--json-out PATH` writes the report as JSON.

## Contract
The runner is `scripts/verification/mutation_gate.py`. Its five named cases map config loading, hook execution, hook registry, hub delivery, and permission bridge modules to their focused test targets. It exports the requested revision to a temporary snapshot, applies one AST mutant at a time, and runs the target tests with an isolated home directory. It never edits the source worktree. Mutant reports include module, source span, operator label, verdict, and duration. No persistent application data or network protocol is involved.

## Configuration
- `--cap` defaults to 40 mutants per module; 0 selects all eligible mutants.
- `--min-score` defaults to 100 percent.
- `--changed-since` and `--focus-lines` select source locations subject to the CLI constraints above.
- `--json-out` is an optional report destination.
- No Kollab user or project configuration is read or changed; environment isolation is internal to each test run.

## Packaging
Repository developer tooling. It is not shipped in an installed plugin or separate app because maintainers use it to validate repository tests and changes.

## Security and privacy
The runner creates disposable source snapshots and temporary homes, sets `KOLLAB_NO_KEYRING=1`, and does not intentionally access the real user configuration or make network calls. The JSON report can include repository-relative source locations and test names; the caller chooses its output path.

## Scenarios
- If a maintainer runs `discover`, then the five pilot modules and their candidate counts are listed without running tests.
- If a maintainer runs a sweep and a previously passing test fails under a mutant, then that mutant is counted as killed.
- If mutation causes collection drift, a test error, or a timeout, then the mutant is invalid and blocks the gate.
- If a PR changes no eligible mutant site in the five mapped modules and uses `--changed-since` with `--cap 0`, then the command succeeds as a no-op.
- If a changed-line invocation requests a sample cap or focused lines, then the command exits with an argument error before running tests.

## Failure modes
1. A clean baseline has failures: the sweep stops and reports the red baseline.
2. A mutation breaks collection or changes test collection: the mutant is invalid and blocks the gate.
3. A mutation times out: it is invalid and blocks the gate.
4. A mutant survives: its module score falls and the command exits nonzero below threshold.
5. The selected module has no mutants in a whole-module run: the gate fails closed.
6. A requested revision cannot be exported or diffed: the command reports the subprocess failure rather than a passing score.

## Decisions
- Use AST operators instead of fixed-fault replay because the pilot needs generated mutations and per-module scoring.
- Run every mutant in a disposable snapshot to keep source and test state isolated.
- Count test errors as kills only when a previously passing test fails; report assertion and error kills separately.
- Require a full, uncapped changed-line selection so the PR gate cannot pass on a sample.
- Sample up to 40 mutants by default for a practical exploratory sweep; full catalog runs remain explicit.

## Build plan
- Runner and policy: `scripts/verification/mutation_gate.py`; generate operators, isolate runs, and implement selection and scoring.
- Regressions: `tests/unit/test_issue_2814_mutation_regressions.py` and `tests/unit/test_issue_2814_mutation_gate.py`; prove high-risk behavior and CLI policy.
- Measurement and developer guidance: `docs/testing/mutation-report.md` and this spec; disclose sample limits, survivors, cost, and CI scope.

## Test plan
- Run both issue test files and the nearest tests for config, event hooks, hub delivery, and permission bridge.
- Run Ruff, `py_compile`, and the changelog checker on the relevant changes.
- Exercise `discover`, a changed-lines no-op, survivor threshold failure, invalid argument combinations, and changed-line filtering.
- UI, tmux, live network, and phone proofs: N/A; this feature has no UI or service behavior.

## Measuring success
For each run, record candidates selected, killed by assertion, killed by error, survived, invalid, and elapsed time per module. Success for a gate run means every measured module meets its threshold and no invalid mutants exist. Full catalog completeness is measured separately; the pilot's 26/30 result is sample evidence only.

## Docs, site and changelog
- Repository docs: add `docs/testing/mutation-report.md` and this spec.
- In the app and kollabor.ai: N/A; no app or site changes.
- Changelog: `changes/2814.added.md`.

## Open questions
None.
