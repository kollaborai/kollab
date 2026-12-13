# Mutation-testing pilot (#2814)

## Decision on prior art

**Extend the existing `scripts/verification/mutation_gate.py`; do not duplicate or replace
PR #2805's `scripts/verification/mutations.py`.** I fetched `origin/codex/verification-replay`
and inspected that file. PR #2805 is a fixed-fault replay runner around selected edits; this
pilot needs generated AST operators, per-module scores, survivor reports, and changed-line
filtering. The untracked `mutation_gate.py` already had a useful temporary Git snapshot,
pytest isolation, and module/test mapping, so I kept and hardened that approach. The first
smoke run exposed an `ast.Module` without source positions; the runner now ignores unpositioned
nodes, rejects test-collection and skip-state drift, checks pytest exit failures, excludes no-op
`return None -> return None`, and supports deterministic samples, focused source lines, and
`--changed-since`. Changed-line filtering intersects the mutant's full AST span, so wrapped
conditions are not missed.

## Scope and method

The pilot selects five dense, high-risk modules with their existing covering suites:

- config loading: `packages/kollabor-config/src/kollabor_config/loader.py`
- hook execution: `packages/kollabor-events/src/kollabor_events/executor.py`
- hook registry: `packages/kollabor-events/src/kollabor_events/registry.py`
- hub delivery policy: `plugins/hub/delivery.py`
- permission RPC bridge: `kollabor/llm/permissions/attach_bridge.py`

The generator considers comparison and boolean flips, condition negation, boolean constant,
return-value and `+`/`-` changes, and removal of calls. The current candidate catalog contains **861
mutants** across these modules (374, 91, 75, 37, and 284 respectively). Each test run uses an
exported temporary snapshot, an isolated `HOME`/`KOLLAB_PROJECT_ROOT`, and
`KOLLAB_NO_KEYRING=1`. No unit test makes a network call or accesses the real `~/.kollab`.

The broad deterministic pilot scored six mutants per module. The config score is a focused six
mutants from lines 723 and 1121; the other four scores are evenly sampled across the candidate
catalog. Separate focus-line runs re-tested newly added assertions against the specific
survivors. These are **pilot samples, not exhaustive module scores**.

## Measured scores

| module | tested | killed by assertions | killed by error | survived | score |
|---|---:|---:|---:|---:|---:|
| config loader (focused lines 723, 1121) | 6 | 5 | 0 | 1 | 5/6 (83.3%) |
| hook executor | 6 | 4 | 1 | 1 | 5/6 (83.3%) |
| hook registry | 6 | 5 | 0 | 1 | 5/6 (83.3%) |
| hub delivery | 6 | 5 | 0 | 1 | 5/6 (83.3%) |
| permission bridge | 6 | 5 | 1 | 0 | 6/6 (100%) |
| **total** | **30** | **24** | **2** | **4** | **26/30 (86.7%)** |

A test failure counts as a killed mutant, including two that fail through an exception rather
than an assertion. The 24 assertion kills are the stronger evidence. Invalid mutants and
collection/skip-state changes are not scored as kills. The suite also found and removed an
equivalent candidate (`loader.py:204`, `return None` changed to the same `return None`) from the
current catalog.

## Gate contract

- `--min-score` defaults to **100% per measured module**. Any surviving or invalid mutant makes
  the command exit nonzero; a healthy module cannot offset a weak one.
- `--changed-since` requires `--cap 0` and cannot be combined with `--focus-lines`, so the
  changed-line gate cannot silently score a sample or filter away eligible changes.
- No eligible mutant sites are an accepted no-op only when `--changed-since` is supplied; a
  focused or whole-module sweep that scores nothing fails closed.
- For exploratory score collection where survivors are expected, pass `--min-score 0`. Invalid
  setup or collection outcomes still fail.

This was verified against a real surviving hub mutant: the runner printed 0/1 and exited 1 at
the default threshold. An empty changed-line set exits 0. Changed-line runs with a nonzero cap
or focused-line filter are rejected before testing.

## Survivors and disposition

The four survivors from the measured sample are:

- `packages/kollabor-events/src/kollabor_events/executor.py:261` — `call:remove` deletes the
  cancellation `logger.info(...)`; this is a diagnostic-only behavior and has no assertion yet.
- `packages/kollabor-events/src/kollabor_events/registry.py:25` — `call:remove` deletes the
  registry-initialization info log; diagnostic-only, no assertion yet.
- `plugins/hub/delivery.py:11` — `const:True->False` changes `SenderContext` from frozen to
  mutable. The new immutability assertion covers `DeliveryDecision`, not this separate input
  context; this remains a real, visible survivor.
- `packages/kollabor-config/src/kollabor_config/loader.py:1121` — `bool:And->Or` changes the
  guard that removes a rendered base prompt before saving. The config-focused run killed the
  `if:negate` variant but this `And->Or` variant survived. It may be equivalent under the
  surrounding caught `KeyError`/`TypeError` paths; retain it as a survivor until that is proven.

The new behavioral tests also targeted high-impact survivors from the first pilot. Replays with
the final regression-test file observed:

- `loader.py:723`: `const:False->True` for both `allow_outside_workspace` and `read_only` was
  killed by assertions that the defaults keep Git access workspace-scoped.
- `loader.py:1121`: the previously surviving `if:negate` variant was killed by a temporary-file
  save test asserting the rendered `base_prompt` is not persisted while a user prompt remains.
- `executor.py:133`: removing the invalid-retry warning was killed by a `caplog` assertion.
- `registry.py:155`: the unknown-status false-return and its `return:none` variant were both
  killed by the assertion that an unknown hook status is rejected.
- `delivery.py:46`, `:50`, and `:72`: coordinator wake, force-override wake, and strict-local
  rejection changes were killed by outcome assertions.
- `attach_bridge.py:362`: all five focused operators were killed after adding tests for malformed
  and explicit negative RPC replies; these assert the failure callback receives a rejection.

The focused runs were: config line 723, 2/2 killed; config line 1121, 3/4 killed; executor line
133, 1/1 killed; registry line 155, 2/2 killed; hub lines 11/46/50/72, 5/6 killed; and
permission line 362, 5/5 killed. The remaining focused survivors are the `And->Or` config guard
and the mutable `SenderContext` variant noted above.

## Cost model and CI recommendation

The current cap-six module samples took **22.98–50.13 seconds per sweep**. Across the 30
mutants, measured wall time was **194.91 seconds**, or **0.154 mutants/second including test
startup** and **0.218 mutants/second excluding baseline runs**. Average mutation execution was
4.59 seconds; baseline suites ranged from 2.75 to 34.03 seconds in the focused config runs. The
config suite is the expensive outlier, so per-module baseline timing matters.

The five modules contain 2,534 source lines and 861 candidates, about **0.34 mutation sites per
source line**. At that average, a five-line change in one covered module selects roughly two
mutants: about 9 seconds for the two mutations plus one suite baseline (typically 3–6 seconds
outside config; config measured 8–34 seconds). This is an estimate; the runner computes the
actual changed-line set and mutation count for each PR.

Running all 861 mutants serially is projected at about **80 minutes**, using the observed
per-module mutant times. That is too slow for a per-PR required check. Recommendation:

1. Run `--changed-since origin/main --cap 0` in CI for changed lines in these five modules.
2. Skip modules with no changed mutant sites (the runner returns immediately).
3. Run full module sweeps as a scheduled/nightly or on-demand job, sharded by module.
4. Keep the concise slop scan as a separate check; it does not substitute for mutation testing.

Example PR command:

```bash
python scripts/verification/mutation_gate.py all \
  --changed-since origin/main --cap 0 --json-out /tmp/mutations.json
```

For a targeted regression replay, pass `sweep --module <name> --focus-lines <comma,separated,lines>`.
`--cap 0` means score every eligible mutation; the default cap is a bounded deterministic sample.

## Validation and limitations

- `tests/unit/test_issue_2814_mutation_regressions.py` and
  `tests/unit/test_issue_2814_mutation_gate.py`: 17 tests passed, repeated 20 times together.
- Config, hook, registry, hub, and permission focused mutation replays completed with no invalid
  mutants. The full five-module rescore was attempted but stopped at `ENOSPC` while writing a
  temporary config-loader snapshot. The data-volume scan showed 7.7 GiB available but 100%
  reported capacity and found no automatically stageable cache/worktree candidates; I left
  unrelated user caches, active UV MCP environments, and worktrees untouched.
- The 26/30 figures are the successfully completed module samples plus the focused config
  sample, not a claim that all 861 mutations were run. Exploratory score runs use `--min-score 0`;
  the CI invocation uses the default 100% threshold. Full catalog execution is explicitly
  projected, not measured end-to-end.
