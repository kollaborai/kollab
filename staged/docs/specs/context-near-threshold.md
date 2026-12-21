# Context card near-threshold state

Status: Implemented, spec check settled (check and re-check by Codex, 2026-12-05). Issue #2116, part of #1681. Design source: branch `proto/mockups-1681` at `02c627a26`, `packages/kollabor-webui/frontend/src/proto/ContextMeter.tsx`. Depends on #2106 (the meter refreshes after turns); without it the reading never changes during a conversation, so the near state could only appear on a reload or a session switch.

## Problem

Main's Context row and card (`SessionContextMeter.tsx`) always draw the usage fill in `bg-highlight`, keep Compact Now `secondary`, and never warn. The design marks the near-threshold state three ways (lines are in the design file):

- line 58: `nearThreshold = threshold - used <= threshold * 0.1`
- lines 134 (row) and 167 (card): the usage fill is `bg-amber-500` when near, else `bg-highlight`
- line 204: when `used >= threshold`, `<p role="status" className="text-amber-700 dark:text-amber-400 m-0 text-[11px]">Compacts before the next message</p>` above the button
- line 205: Compact Now is `variant="default"` when near, else `secondary`

## When the engine really compacts

From `plugins/context_compaction_plugin.py` on main `bbca52405`:

- The threshold check runs after a reply (`_on_llm_turn_complete`, LLM_REQUEST_POST). It uses the reported prompt count when there is one and an estimate otherwise (`_should_compact`), then needs no can't-shrink pause (`_shrink_floor`, status `paused`) and the turn gate (6 human turns, or a reported count with older messages to summarize). Then, by default (`ask_model_first`), it asks the model on the next request and the model normally compacts first; if the model does not, the idle fallback compacts after that turn. With `ask_model_first` off, or no channel to ask, a background compaction starts at once and status becomes `compacting`.
- `compacting` means a compaction is still running. Below the hard cap the next request does not wait for it (`_on_llm_request_pre` applies only a staged result; `_enforce_context_budget_at_boundary` waits only over the hard cap), so a message sent during the run goes out uncompacted.
- When the run finishes, the history is staged and the status becomes `ready_to_retry` with the engine's message "Compaction is ready and will be applied before the next model request." (`context_compaction_plugin.py:3842-3848`). The next request's `_apply_pending_compaction` applies it.
- Changing the threshold does not compact by itself. After a drag below the current usage (#2114), the next reply's check can start a compaction; below the hard cap the message before that check goes out uncompacted.

So `used >= threshold` alone does not mean "compacts before the next message". It is false right after a drag below usage, while paused, while the turn gate holds, while compaction is off, in the default ask-the-model path, and while a background run is still `compacting`.

## Decision

1. Usage fill (row and card): the design's rule and classes exactly. `nearThreshold = threshold - used <= threshold * 0.1`, with `used` and `threshold` the numbers the card shows (threshold clamped to the hard limit, as the thumb is). False when `used` or the window is unknown, and false when the engine reports no threshold (`threshold: null`, as for ACP sessions): the card's fallback marker there is not a threshold the engine acts on, so amber would claim a compaction nobody schedules (the spec check asked to style ACP by the fallback; declined for that reason).
2. Compact Now: `variant={nearThreshold ? "default" : "secondary"}`. Its labels, disabled rules and result line stay as main has them.
3. Warning line: the design's markup, classes and words, shown only when `used >= threshold` and the engine reports `status === "ready_to_retry"` (a staged compaction). That is the one state where the history really is replaced before the next request, and the engine's own message for it says so. One known limit: if applying the staged history throws, `_on_llm_request_pre` logs it and sends the request uncompacted below the hard cap, so the line was wrong for that one failed request; the engine's own `ready_to_retry` message has the same limit, and fixing that path belongs to the engine, not this card. In every other state the line is hidden; no other words are added.
4. No engine change, no new API field, no polling beyond #2106's refresh.

Difference from the design, to state in the PR body: the design shows the line whenever usage reaches the threshold; this shows it only while a compacted history is staged, because otherwise the words are false (see above).

## Scenarios

| State | Fill | Line | Compact Now |
|---|---|---|---|
| used 50k, threshold 96k | highlight | hidden | secondary |
| used 87k, threshold 96k (within 10%) | amber | hidden | default |
| used 96k, threshold 96k, status idle (gate held or model asked) | amber | hidden | default |
| used 100k, threshold 96k, status compacting (run in progress) | amber | hidden | default, reads `Compacting…`, disabled (main's rule) |
| used 100k, threshold 96k, status ready_to_retry (staged) | amber | shown | default |
| used 50k, threshold 96k, status ready_to_retry (overflow recovery or a manual run) | highlight | hidden | secondary |
| used 100k, threshold 96k, status paused | amber | hidden | default |
| thumb dragged to 85k with used 90k, before the next reply | amber | hidden | default |
| automatic compaction off (`enabled: false`) | amber or highlight by the rule | hidden unless `ready_to_retry` at or over the threshold | by the rule |
| used, window or status unavailable | main's unavailable row, its text unchanged | hidden | not shown |
| ACP session (threshold null) | highlight | hidden | secondary |

## Tests

New `packages/kollabor-webui/frontend/tests/context-near-threshold-2116.test.tsx`, red first: fill class on the row and the card at the 10% boundary (86,400 of 96k is near, 86,399 is not) and over it; button variant follows the rule; the line shows for `ready_to_retry` at or over the threshold and is hidden for `idle`, `paused`, `compacting`, and for `ready_to_retry` under the threshold; a threshold above the hard limit uses the clamped value; nothing near when `used`, the window or the engine's `threshold` is null (ACP).

## Proof

Screens of the built card beside the design at 1280, 820 and 390 in the near state, the staged state (`ready_to_retry`; from a stubbed context answer if no real run stages one) and the plain state; the near and over states from a scratch session on the real engine with a low threshold (session scope) so usage crosses it.
