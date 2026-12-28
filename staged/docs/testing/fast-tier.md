# Fast test tiers

Issue: #2814

The selector is an offline developer tool. It reuses Python import-resolution
helpers from `scripts/pr_blast_radius.py`, but owns test selection, issue-history
ranking, optional pytest execution, and timing. The existing blast-radius command
answers PR/base-branch staleness; it does not select or run a changed-file test set.

## Run a tier

```bash
python scripts/fast_test_tier.py --base origin/main --tier local --run
python scripts/fast_test_tier.py --base origin/main --tier pre-push --run
python scripts/fast_test_tier.py --tier full --run
```

For an offline explicit-file selection, replace `--base origin/main` with
`--files path/to/changed.py`. Add `--json` for machine-readable evidence.
Selection uses the checked-in `docs/testing/fast-tier-history.json`; only the
explicit `--refresh-history` option reaches GitHub through `gh`. The pre-push
tier uses `-n4` and requires the project dev environment with `pytest-xdist`.

## History signal

The checked-in schema-1 snapshot queried 1,000 issues and indexes 228 issues
that have both production-source and unit-test paths: 223 bug/regression issues
carry weight +1 and five flake issues carry weight -1. Related issue weights are
summed for each source/test pair. Local selection sorts by history score, then
changed-source name/token overlap, then path; recent issue time is retained as
index metadata but does not add score. The snapshot currently maps 207 source
paths. This is a ranking heuristic, not evidence that a test currently fails or
catches every regression.

## Tier contract

- **Local:** direct changed unit tests, the best graph/history candidate per
  changed production source, and the top `--local-limit` overall candidate
  files. The default limit is one. Historical score sorts first; changed-source
  name/token specificity breaks ties. The default end-to-end tier budget is
  27 seconds shared across selection and pytest; only the remaining budget is
  given to pytest. Bounded
  termination/drain cleanup adds at most 1.75 seconds, leaving margin under
  the 30-second target. A timeout is incomplete and nonzero, never a pass.
- **Pre-push:** every graph-reachable and history-related unit test. It runs with
  four pytest workers and has no local-tier deadline. When graph uncertainty is
  found, it runs the full unit suite instead.
- **Full:** every `tests/unit` test file. This CLI tier is not the whole GitHub CI
  workflow; it does not run engine/RPC/voice package tests, Web UI tests, or the
  platform-specific sandbox and other required gates.

Every runner starts with a curated child environment: process-launch and
locale essentials only, a scratch `HOME`/XDG/temp space, stable runtime
channel, explicit worktree project scope, and null keyring. It does not
inherit ambient `KOLLAB_*`, `MCP_*`, `PYTEST_ADDOPTS`, or `PYTHONPATH`
controls. The runner disables pytest's cache provider, excludes the
`quarantine` marker, and mirrors CI's two explicit unit-test deselections.
POSIX runs in a fresh process session; Windows runs in a new process group
and uses bounded graceful/tree termination plus a bounded output drain. A
timeout is still reported as incomplete, never as a pass.

## Conservative fallback

All tiers select the full unit suite when the selector cannot establish a safe
partial set: graph parse errors; unsupported/non-Python changes; unmapped Python
sources; unresolved imports that may name changed modules; dynamic import or
execution uncertainty in the changed module's reverse dependency closure; an
unexpanded filesystem scan in a changed source or affected unit test; or no
static/history test edge for a changed source. Changes to shared unit `conftest`
files, or production changes in their reverse dependency closure, also fall back
because fixtures can influence every unit test without appearing in test-module
imports. A filesystem scan in an unrelated runtime caller alone is not enough;
unresolved code loaders and scans in changed/affected code remain fail-closed.

This is intentionally conservative and currently expensive in practice. A
current-history audit found a full-suite fallback for **696 of 705 (98.72%)**
issue-referenced commits that changed both production Python and unit tests.
The mutually exclusive first-reason counts are 618 affected shared conftests,
21 other dynamic-loader closures, 28 changed/affected filesystem scans, 28
unmapped sources, and one source with no unit-test coverage. The total fallback
rate is unchanged; 618 cases previously classified with dynamic-loader
uncertainty now report the shared conftest as the more specific first reason.
Only nine cases avoided fallback; all nine included at least one co-committed
unit test in the selection. This audit uses the current
graph and current test tree, not historical checkouts, and is not a random
sample. Most code changes should therefore expect fallback until the static
uncertainty is narrowed with evidence. A local fallback is likely to hit the
27-second deadline and report incomplete; use pre-push or full CI next.

## Measurements

### Ten recent source-only commits

The selector was run on source paths only, so co-committed tests were not handed
to it as changed tests. The ten records are recent real commits that had a unit
test path and no full-suite fallback; nine have issue references and one does
not. This is a favorable, non-random sample, not representative of the 98.72%
fallback audit. Six of the ten records touch `scripts/pr_gates_dod.py`, including
multiple revisions/reverts of that same surface; treat them as repeated
observations rather than independent features.

Every benchmark row selected one local test file and passed. End-to-end wall
includes graph construction/cache access, selection, pytest collection/import,
and execution. The ten-row local and pre-push samples used a warm graph cache.
A separate cold-cache local run on #938 selected one file/10 tests; the CLI
reported 18.480s end-to-end (18.506s outer process wall), including a 16.954s
graph build and 1.449s pytest collection/import/execution.

- `c9f0e2305a3b` (#1920), `scripts/desktop_agent_shell_smoke.py` →
  `tests/unit/test_issue_1920_desktop_agent_shell_smoke.py`: local 1 file / 1
  item / 1.635s; pre-push 8 files / 147 items / 13.892s. The selected local
  test directly runs the changed script, though it was not co-committed.
- `1ea80ed0d407` (#1867), `scripts/check_desktop_package.py` →
  `tests/unit/test_issue_1867_desktop_smoke_identity.py`: local 1 file / 3
  items / 2.170s; pre-push 2 files / 4 items / 5.533s. Co-committed test.
- `c11b0bdef240` (#938), `scripts/relay/verify_agent_acceptance.py` →
  `tests/unit/test_issue_938_network_acceptance.py`: local 1 file / 10 items /
  1.501s; pre-push 4 files / 22 items / 4.059s. Co-committed test.
- `2b4e4bbe0c8a` (#1705), `scripts/pr_gates_dod.py` →
  `tests/unit/test_pr_gates_dod.py`: local 1 file / 128 items / 1.772s;
  pre-push 4 files / 173 items / 4.330s. Co-committed test.
- `b591952450a6` (#1407), `scripts/pr_gates_dod.py` →
  `tests/unit/test_pr_gates_dod.py`: local 1 file / 128 items / 1.933s;
  pre-push 4 files / 173 items / 4.449s. Co-committed test.
- `eb9c31a50b40` (#1407), `scripts/pr_gates_dod.py` →
  `tests/unit/test_pr_gates_dod.py`: local 1 file / 128 items / 1.933s;
  pre-push 4 files / 173 items / 4.229s. Co-committed test.
- `db959f4f1c18` (#1024), `scripts/pr_gates_dod.py` →
  `tests/unit/test_pr_gates_dod.py`: local 1 file / 128 items / 1.897s;
  pre-push 4 files / 173 items / 4.320s. Co-committed test.
- `9414efef212b` (#9414), `scripts/update_model_directory.py` →
  `tests/unit/test_update_model_directory.py`: local 1 file / 20 items / 1.593s;
  pre-push 3 files / 48 items / 3.972s. Local selected one of three co-committed
  tests; pre-push included all three.
- `fad7d679f003` (#984), `scripts/pr_gates_dod.py` →
  `tests/unit/test_pr_gates_dod.py`: local 1 file / 128 items / 1.884s;
  pre-push 4 files / 173 items / 4.308s. Co-committed test.
- `0edf98d1caaf` (no issue reference), `scripts/pr_gates_dod.py` →
  `tests/unit/test_pr_gates_dod.py`: local 1 file / 128 items / 1.911s;
  pre-push 4 files / 173 items / 4.471s. Co-committed test.

All ten selected local tests directly imported or ran the changed source.
The source/test co-change path was also selected in nine of the ten records;
#1920 used a pre-existing test that directly runs the script, and the #9414
local case selected one of its three co-committed tests (pre-push selected all
three). All ten local and all ten pre-push runs passed. Local end-to-end median
was **1.891 seconds**, P90 1.933 seconds, and maximum 2.170 seconds; the ten
runs passed 802 tests in aggregate. The separate cold-cache run also remained
below the default 27-second cap.

With the same ten inputs, pre-push end-to-end median was **4.325 seconds**, P90
5.533 seconds, and maximum 13.892 seconds. These used the warm graph cache and
selected 2–8 files / 4–173 tests (the #1920 sample selected 8 files / 147 items).
The ten pre-push runs passed 1,259 tests in aggregate.

The task brief supplied a full-unit baseline of about **317 seconds** at
`-n4` for about 15,900 tests. The warm local median is about **168x faster** than
that supplied reference (317 / 1.891); this is an illustrative comparison, not
a same-revision paired benchmark. Separately, an authorized full-unit run on
measurement commit `fb1e4c91c` recorded **401.95 seconds wall**, with 15,635
passed, 265 skipped, and 429 subtests passed. It ran
`pytest tests/unit -q -n4 --durations=0 -p no:cacheprovider` in a separate
measurement worktree and did not record a separate collection-only time. The
new issue-specific selector test file also passed 20 consecutive isolated runs
(35 passed and one Windows-only integration skipped per run on macOS); pytest
emitted one existing AnyIO deprecation warning per run.

### Full CI reference and limits

The current `.github/workflows/ci.yml` runs three unit shards and separately
covers the heavy and isolation-sensitive tests, Linux/macOS shell sandboxes,
engine/RPC and voice packages, Web UI tests, changed-test repeats, and other
required checks. The workflow's unit/sandbox jobs have 15-minute per-job
limits; heavy/supporting jobs have 20-minute limits, voice 30, Web UI 45, and
changed-test repeats 60. The six most recent successful `ci.yml` runs observed
on 2026-12-13 had a create-to-finish median of **31m20s**, ranging from 25m15s
to 37m23s (run IDs `49069929242`, `49069690993`, `49069090936`, `49067896499`,
`49067118308`, `49066822181`). This includes GitHub queue time and is not a
fixed execution-only SLA. CI remains the correctness gate; the fast-tier
medians do not claim to replace any required job.

## Known risks and omissions

- The history snapshot is a ranking signal, not proof that a test covers a
  change. Refresh it explicitly and review its source before relying on it.
- A high fallback rate currently limits usefulness: most audited source/test
  commits require the full suite, and the local cap can yield an incomplete
  result rather than a pass.
- A non-fallback local run samples only a very small portion of relevant tests;
  it can miss a regression that neither static reachability nor history ranks.
- The local tests here do not establish frontend, engine, RPC, voice, OS-specific
  sandbox, or complete integration behavior.
- Commit-cochange coverage is only a proxy. For the #1920 case, direct source
  invocation in the selected test was inspected; the other cases include the
  co-committed test path, but this does not prove absence of hidden regressions.
- A cold graph build is a major part of the first-run budget. The measured cold
  #938 case completed under 27 seconds, but leaves little spare time.
- The Windows parent/child inherited-pipe integration case is skipped on this
  macOS validation host. If Windows tree termination is denied or unavailable,
  the bounded direct-process fallback may leave a detached descendant running.
