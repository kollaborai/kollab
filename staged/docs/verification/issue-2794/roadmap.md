# Independent follow-ups

Estimates are engineering time for one contributor. Each experiment can ship or stop independently.

1. **Web UI browser acceptance, 1–2 days.** Capture per-spec times and replay five matched PR heads with the existing core lane and a balanced split. Keep only if the same test IDs and failures are seen, median critical path falls at least 15%, and billed minutes rise no more than 5%.
2. **Typed hook results, 1–2 days.** Distinguish hook results from the message context in the event package. Accept when the old #1151 caller fails type checking, all active emitters compile and real-bus injection still handles cancellation and modified content. Retire the lint only after equivalent coverage.
3. **Relay parity, 2–3 days.** Add second-room moves and lost acknowledgements, compare the same traces with a disposable Redis backend, then check a finite model including retries and expiry. Fail on divergent ownership, stale cleanup or double delivery. Publish the shortest counterexample and replay it on both implementations.
4. **Network membership cost, 1–2 days.** Profile the slowest membership cases with injectable time and deterministic schedules. Retain only if all old revocation counterexamples still fail and five alternating pairs save at least 20% without looser assertions.
5. **Test selection, 2–4 days.** Collect per-test coverage contexts on ten historical PRs and replay their red commits plus matched mutants. Reject any selection that misses an existing kill or historic failure. Keep the full gate until a shadow run demonstrates zero misses.
6. **Tool and long-session replay, 2–3 days.** Record synthetic, provider-free turn events for interrupted tool calls and resume. Require one ordered reply per accepted call, no duplicate side effect and a failing control for every scenario. Keep real-model evaluation separately authorized.
