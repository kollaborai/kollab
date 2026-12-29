# Catch delivery errors before the expensive jobs

**Run the hook and tmux checks before dependency setup. Keep the four delivery contracts in the normal unit shards.** Run the targeted mutation panel when those contracts change. It found nine gaps in the selected suites. Repeating the entire panel on every PR would spend 40 Python processes on just 16 faults.

The changes are in `abefe53030`, measured from `fb1e4c91cf` on macOS arm64, Python 3.14.7, pytest 9.2.0. [Run the checks](reproduce.md) · [Experiment log](decision.tsv) · [Sources](sources.md) · [Next experiments](roadmap.md)

## Bugs on main

The [bug ledger](ledger.md) maps eight escaped failures to their earliest prevention layer. Four were reproduced. The hook guard fails on the parent of #1164 and passes at the merge. The same HTTP request that returned 200 and started a local session for a malformed remote name now returns 400 without a start. A symlink explained the role-eval failure. An empty process reproduced the terminal false pass.

## Fault detection

Four [hand-selected source mutations](faults.tsv) per area, one at a time. The baseline uses the existing directly related cases named in [mutations.py](../../../scripts/verification/mutations.py). The second arm adds the seven new cases. Clean controls passed in all eight runs.

- Hub delivery policy went from 1/4 to 4/4. Auto-approval, wake and cross-folder handling escaped.
- Relay room membership went from 2/4 to 4/4. Stale departure and false removal acknowledgement escaped. The model checks 256 four-action schedules against the real in-memory backend.
- Permission broadcasts went from 1/4 to 4/4. Generation zero, thread identity and one-time scope escaped.
- Engine sessions went from 3/4 to 4/4. Dropping the requested ID at the caller escaped.

**7/16 to 16/16** on this panel. The cases and faults were designed together. This is neither a whole-suite score nor a blind estimate of future detection. Replacing the new routing test body with `pass` left `omit-auto` alive and failed the panel.

## Feedback time

Five alternating before/after pairs per local command, one fresh pytest process per observation including collection. [Raw observations](timings.tsv). Other jobs ran concurrently on this machine.

- All changed Python test files for this PR, 23 → 30 cases. Median **33.47 s → 13.99 s**, ranges 33.20–34.93 and 13.53–14.42 s. Two deadline sleeps dominated before. Role-eval subprocesses dominate after.
- Readiness file plus new contracts, 10 → 17 cases. Median **22.97 s → 3.42 s**, ranges 22.89–23.01 and 3.29–3.46 s. Two 10 s waits became direct budget and event-order checks. The real listener and dead endpoint tests remain.
- Five successful hosted PR runs had a median elapsed time of **674 s**, range 583–746 s. Web UI core was longest in all five, with browser acceptance taking 261–373 s. No paired hosted speedup established. The existing required jobs and 20 repeats stay in place.

## Suite and limits

The baseline yielded 15,900 cases in 1,354 files, 320.09 s wall and 1,022.775 s summed JUnit duration including setup and teardown. That sum is elapsed test time, not CPU time. 12,704 cases took under 10 ms. The 219 at ≥1 s took 59.12% of summed time. The 1,196 over 100 ms took 89.45%. The top 100 files took 84.83%. Network membership led at 74.16 s.

Seven cases failed. Six needed process inspection or nested macOS sandboxing blocked by the extra offline sandbox. They passed independently. The seventh reproduced with a symlink alone. The second four-worker run had 15,625 passes, 276 skips and six cases run separately, 342.36 s wall. Joined case IDs cover the baseline and seven additions. The full runs were single observations with different loads and isolation. No full-suite speedup claim. All three changed files passed 20 fresh runs each.

The filename rule required a separate issue file. A blinded local path-only probe scored 6/6 with the clause and 0/6 without. That measures naming, not merge conflicts or code quality. Keep the rule and the repeat gate. Neither prevented the changes. No policy prose removed. No tests deleted based on mock counts. No new import selector. The existing graph returned 1,574 test paths for each target.

Unmeasured here are full-suite per-test line coverage, unique kills across all suites, long-run flake rate, full engine, RPC, voice, integration and visual suites, all 214 tmux executions, Redis parity, device behavior, full-session model replay and unbounded protocol safety. No hosted post-change distribution or cross-platform ranking.
