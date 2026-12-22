# Fast test tier

- **Issue:** #2814
- **Status:** Draft
- **Owner:** Kollab engineering
- **Priority score:** 19 | **Blocks go-live:** no

## Problem

The #2814 brief reports about 15,900 unit tests and a 317-second run at four
workers, with 210 tests above one second accounting for about 56% of runtime.
A separate full-unit measurement recorded 401.95 seconds on commit
`fb1e4c91c` (15,635 passed, 265 skipped); because this was not a paired run on
the same commit, the brief's 317-second figure remains a comparison reference.
A change-specific test selection can return useful feedback in seconds, but only
if selection, Python imports, and pytest collection are counted in the budget.

## Goal and non-goals

Give developers a fail-closed local tier under 30 seconds, a broader pre-push
tier, and preserve full CI as the correctness gate. Use static Python import
reachability and a separately reported rank learned from regression/flaky issue
history. If a relevant dependency cannot be established, select the full unit
suite and explain the reason.

Non-goals: change the existing PR stale-test guard, replace CI, infer frontend
coverage from Python tests, or claim a selected test proves the absence of
regressions.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1-5 | 5 | Removes a several-minute feedback wait |
| Reach | 1-5 | 5 | Applies to every Kollab code change |
| Confidence | 1-3 | 3 | Requested with concrete suite/time data |
| Effort | 1-8 | 3 | One selector, evidence, and tests |
| Upkeep | 0-2 | 1 | Issue-history index needs refresh |

Priority score = 5 x 5 x 3 / (3 + 1) = 18.75 (rounded to 19).

## User experience

1. Run `python scripts/fast_test_tier.py --base origin/main --tier local --run`.
2. See the changed paths, graph-selected paths, issue-history-ranked paths, the
   selected count, and whether the conservative full-suite fallback was used.
3. The local run includes selector, collection/import, and execution time. Its
   default 27-second end-to-end budget is shared across selection and pytest,
   plus at most 1.75 seconds of bounded timeout cleanup. A timeout reports
   incomplete and exits nonzero instead of passing a partial run.
4. Run `--tier pre-push --run` for the full static impact set. CI remains the
   authoritative full test gate.

No web, TUI, mobile, or accessibility surfaces change. If an empty set is
proven documentation-only, say no tests were selected rather than printing a
false pass.

## Surfaces

- Web UI / phone, TUI, desktop, mobile, agents, engine routes, and hooks: N/A;
  this is a developer CLI/test-tool change only.
- CLI: `scripts/fast_test_tier.py` with `local`, `pre-push`, and `full` tiers,
  explicit `--files` or `--base`, explanation output, and optional `--run`.
- GitHub: `--refresh-history` is the only operation that calls `gh`.

## What people see

A plain-text or JSON report identifying direct changed tests, graph reachability,
historical rank, test-file count, fallback reason, and timing. Full fallback is
explicitly labeled; an interrupted local tier is not described as passing.

## Contract

The new sibling `scripts/fast_test_tier.py` reuses the import parsing and module
resolution helpers in `scripts/pr_blast_radius.py`, but does not change that
script's PR/base stale-test behavior. It scans Python source and unit-test
modules, builds reverse import reachability, ranks related tests from a local
JSON index created from `gh issue list` plus issue-linked `git log` history,
and outputs file paths for pytest. Unit paths are `tests/unit/**/*.py`.

- `local`: direct changed unit tests, the best graph/history test per changed
  source, plus the top `--local-limit` candidates overall (default one). Rank by
  history score, then source-name/token specificity. The default end-to-end
  budget is 27 seconds shared across selection and pytest, plus at most 1.75
  seconds of bounded timeout cleanup.
- `pre-push`: all graph-reachable unit tests plus relevant history-ranked tests;
  run with four workers and no local deadline.
- `full`: all unit test files.
- Parse errors, unsupported changes, unresolved imports that may refer to changed
  code, dynamic import/execution uncertainty in the changed module's reverse
  dependency closure, filesystem scans in changed sources/affected unit tests,
  or an uncovered changed source select all unit tests. A scan in an unrelated
  runtime caller alone is not sufficient; uncertain code loaders remain
  fail-closed.
- History signal and import reachability remain separately visible, even when
  their union is the actual selection.

## Configuration

No persistent application configuration. CLI flags choose tier, base/files,
optional execution, and history refresh. The history snapshot currently indexes
228 source/test issue records from the first 1,000 GitHub issues, with regression
weight +1 and flake weight -1; the default local end-to-end budget is 27
seconds shared across selection and pytest.

## Packaging

Repository developer tooling only; no runtime dependency or install behavior.
Reuse Python standard library, pytest, and the existing blast-radius helpers.

## Security and privacy

Selection and test execution make no network request. History refresh is explicit
and read-only against GitHub. Pytest receives a curated environment that sets a
scratch `HOME`/XDG/temp space, stable runtime channel, explicit worktree project
scope, and `KOLLAB_NO_KEYRING=1`; ambient Kollab/MCP/pytest/Python-path controls
are scrubbed. POSIX uses a new process session; Windows uses a process group and
bounded process-tree termination/output draining. Never use the real `~/.kollab`
or OS keyring. Atomic cache/history writes use random exclusive sibling files.

## Scenarios

- If a changed module imports statically into unit tests, then the graph reports
  those tests and the pre-push tier includes them.
- If a historical regression issue associates the changed source with a test,
  then that test receives a reproducible score and is shown separately.
- If a changed module or its reverse dependency closure contains unresolved
  dynamic import/execution behavior, then select the full unit suite with a
  plain-language reason.
- If a changed source or affected unit test performs an unexpanded filesystem
  scan, then select the full unit suite; scans in unrelated runtime callers do
  not alone force fallback.
- If changed production code affects a shared unit `conftest.py`, then select
  the full unit suite because fixtures can influence tests without import edges.
- If a local run reaches its default 27-second deadline, then terminate the
  process tree with bounded cleanup and report incomplete.
- If only docs/change notes changed, then no Python tests are selected.

## Failure modes

1. GitHub history is unreachable: preserve the old index and make refresh fail
   visibly; do not silently write an empty ranking.
2. Index file is absent or malformed: show that the ranking signal is missing and
   fall back to the full unit suite.
3. Python source cannot be parsed: report the path and use the full suite.
4. Import graph has relevant dynamic uncertainty: report it and use the full suite.
5. No unit test can be tied to changed Python code: use the full suite.
6. Selected pytest run times out: terminate that run, report incomplete, exit
   nonzero, and leave full/pre-push as next step.
7. No tests are relevant to known documentation-only changes: report no tests,
   not a green test result.

## Decisions

- Keep this a sibling script because the existing blast-radius tool answers a
  separate PR/base-staleness question and its full graph pass has extra path
  discovery work not needed by local selection.
- Reuse its Python import resolver so Python package and relative-import rules do
  not fork.
- Use a checked-in history snapshot; refresh only on explicit command so local
  test selection stays offline and fast.
- Never turn uncertainty into a guessed partial selection.

## Build plan

1. Implement selector and history-index refresh in `scripts/fast_test_tier.py`.
2. Add offline issue-specific unit tests in `tests/unit/test_issue_2814_fast_test_tier.py`.
3. Measure ten real source-only commit inputs, selected test files/items, test
   coverage proxies, and local/pre-push elapsed times including collection.
   Report the broader fallback rate separately so the benchmark sample is not
   mistaken for a representative distribution.
4. Publish tier budgets, evidence, and known risk in `docs/testing/fast-tier.md`.
5. Add `changes/2814.added.md`; run targeted checks and open a draft PR.

## Test plan

Test module import edges and reverse reachability, direct test changes, issue
history scoring and ordering, dynamic-import and eval/glob fallbacks, affected
shared conftests, unsupported paths, doc-only diffs, missing/malformed history,
environment isolation, symlink-safe atomic cache writes, bounded POSIX/Windows
process-tree timeouts, and CLI JSON/text output. New unit tests are offline and
repeated 20 times. Measure at least ten historical commits, including
collection/import and execution time.

## Measuring success

The local command returns a complete result or an explicit incomplete status
within the sub-30-second target: a 27-second end-to-end budget shared by
selection and pytest, plus at most 1.75 seconds of bounded termination/drain
cleanup, including pytest collection/import/execution. The issue-specific test file passed 20 repeated
isolated runs (35 passed, one Windows-only integration skipped on macOS).
The measured ten-commit warm-cache local median is 1.891s (P90 1.933s; max
2.170s); a separate cold-cache local run completed in
18.480s (18.506s outer process wall). Pre-push median is 4.325s (P90 5.533s; max 13.892s) on the same
non-fallback sample. A current history audit found full-unit fallback on
696/705 issue-referenced production-source + unit-test commits (98.72%), so the
sample is explicitly favorable rather than representative. The supplied full
unit reference is 317s; a separate run measured 401.95s on a distinct commit.
Six recent successful `ci.yml` runs had a create-to-finish median of 31m20s
(range 25m15s–37m23s including queue time); CI remains authoritative for
complete package/platform coverage, and the observed wall time is not a fixed
execution-only SLA.

## Docs, site and changelog

Update `docs/testing/fast-tier.md`, keep this contract in sync, and add
`changes/2814.added.md`. No README, website, Learn topic, or in-app help change.

## Open questions

None. The task specifies the signals, fallback, tiers, and acceptance evidence.
