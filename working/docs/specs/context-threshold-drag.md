# Context Card: Drag the Compaction Threshold

Issue: #2114 (part of #1681)  
Status: Implemented  
Owner: Web UI and Engine

## Problem
The right panel's Context card (#2015, `SessionContextMeter.tsx`) shows where the agent will compact but cannot move it. #1681 asks for a marker that can be dragged to move compaction earlier or later for one agent, and asks whether the threshold can be set per agent today. It cannot. `plugins/context_compaction_plugin.py` `_resolve_threshold` uses the active loadout's `compaction_threshold_k`, else the global `plugins.context_compaction.token_threshold_k`; either one reports source `manual`. With neither, it is automatic (75% of the window via `compaction_ratio`, capped at 272k), or `fallback` (100k) when the window is unknown. The active loadout counts only while its provider profile is the active one (`LoadoutManager.active_compaction_threshold_k`).

## Goal and non-goals
The design's draggable marker (`proto/mockups-1681` at `02c627a26`, `src/proto/ContextMeter.tsx`) with its "This Agent" / "Loadout" scope and "Reset To Automatic", backed by the engine.

Non-goals: persisting a per-session threshold across a daemon restart (it lives as long as the Session page's model and effort overrides, which are live only); per-bundle thresholds in `agent.json`; changing `compaction_ratio`, the 272k cap, the minimum-turn gate or the can't-shrink gate; the context bar in the panel menu (it already shows the marker); ACP sessions (their harness compacts on its own).

## What people see
Inside the existing Context card, copied from the design:
- The bar becomes a `role="slider"` marker (`aria-label="Compaction threshold"`, `aria-valuemin` = floor, `aria-valuemax` = hard limit, `aria-valuenow` = threshold, `aria-valuetext` = `Compacts at {t} of {window}`), draggable by pointer anywhere on the bar and by keys: Left/Down and Right/Up move 5k (25k with Shift), PageDown/PageUp 25k, Home = floor, End = hard limit. Values snap to 5k.
- Hard limit = the engine's `hard_cap` (`min(window, 272k)`). When the outgoing prompt reaches it, the hard-cap guard compacts before the next model request or tool call (`_enforce_context_budget_at_boundary`), so a threshold above it never fires first. Floor = `min(40k, hard limit)`. The bar past the hard limit keeps the hatch main already draws. A stored value above the hard limit (set by hand in config) shows at the hard limit.
- After a move, the design's segmented `This Agent` / `Loadout` switch and `Reset To Automatic` button appear under the source line. They also show when the engine reports source `session` or `loadout`, so an override set earlier can be reset after a reload (see Differences).
- Labels already on main stay: `Compacts at {t}`, `{limit} hard limit`, the source line, Compact Now.
- The source line stays as main has it: `Automatic: 75% of the window` or `Automatic: held at the {limit} limit` when automatic, otherwise `Threshold source: {source}`, which now shows `session`, `loadout` or `config` instead of `manual`. No new sentences.
- The slider is disabled (marker drawn, no drag, no keys, `aria-disabled`) when the window is unknown, when `threshold_source` is null (ACP), or when automatic compaction is off (`enabled: false`, below).

## Contract
- `GET /sessions/{id}/context` gains `enabled` (the snapshot's `automatic_compaction_enabled`). It is `null` for ACP and when the daemon has no compaction snapshot (`available: false`: the plugin is missing or its snapshot failed); that response keeps today's `status: unavailable`, and the card does not open, as today.
- New `PUT /sessions/{id}/context/threshold`, body `{tokens: int | null, scope: "session" | "loadout"}`. On success it returns what `GET /sessions/{id}/context` returns for that session right after the write.
  - `scope: "session"`, `tokens: n`: the session daemon's compaction plugin holds `n` as a live override that wins over every other source. `tokens: null` drops it. The override belongs to the running session: it survives a profile or loadout switch in that session and ends when its daemon stops.
  - `scope: "loadout"`, `tokens: n`: in the session's daemon, `LoadoutManager.update(<active loadout>, compaction_threshold_k=round(n / 1000))` (the save the Loadouts page uses), then drop the session override so the loadout value shows. `tokens: null` saves `compaction_threshold_k=0`, which `_build_loadout_dict` already drops from the stored loadout; passing `None` would keep the old value, so the route never passes `None`.
  - 400 when `tokens` is not null and not an integer from the floor to the hard limit (the slider's range, both from the session's current window); 400 on another scope. 404 for an unknown session. 409 when the daemon is not running, the session is ACP, the daemon has no compaction snapshot (`available: false`), the window is unknown, or (`scope: "loadout"`) the session has no active loadout or its loadout's provider profile is not the active one. 500 when the loadout save fails; the session override is dropped only after the save succeeds.
- The request reaches the daemon the way `PUT /sessions/{id}/profile` does: a new state method on `kollabor/state/interface.py` with local, remote and handler parts (`local.py`, `remote.py`, `handlers.py`), named like its neighbours.
- `threshold_source` becomes one of `session`, `loadout`, `config`, `automatic`, `fallback`; `manual` is gone. Order: session > loadout > config > automatic (`fallback` when the window is unknown and nothing explicit is set). Readers to update in the same PR: `docs/specs/webui-session-runtime-status.md` (the enum at line 173 and the `manual` rule at line 304) and `tests/unit/test_context_compaction_runtime_status.py` (the two `manual` assertions, changed in that file, in the test commit). The web UI prints the value as is; no TUI reader exists.
- Web UI: `api.ts` gets `setContextThreshold(sessionId, tokens, scope)` and `SessionContext.enabled`; `SessionContextMeter.tsx` takes the design's slider, switch and reset. A drag saves once, on pointer release; keys save 400 ms after the last key. The switch re-saves the shown value with the other scope. Reset sends `tokens: null` for the selected scope. Saves run one at a time in order; the card shows the response of the last one.

## Scenarios
- Source automatic, the user drags to 150k under This Agent: the session override is 150k, the source line reads `Threshold source: session`. Other sessions are unchanged.
- The user then picks Loadout: the loadout's `compaction_threshold_k` becomes 150, the session override is dropped, the source line reads `Threshold source: loadout`. The config file changes; every running session whose active loadout is that one, on the same provider profile, reads it within about a second (each daemon polls config once a second) and uses it at its next check. Sessions on another loadout are unchanged.
- Both a loadout value and the global `token_threshold_k` are set: the loadout wins; clearing the loadout shows `Threshold source: config`.
- Reset under This Agent drops the session override; the card shows what the engine reports next (`loadout`, `config` or automatic). Reset under Loadout clears the loadout value and the session override. When the global config value is set, Reset ends at `config`, not automatic; the button keeps the design's label (see Differences).
- The user switches the session to another loadout after setting This Agent: the override stays.
- The threshold moves below what is already used: the card shows the new marker left of the usage bar. Compaction does not run at once: the plugin checks after the next model reply, and its minimum-turn gate (6 user turns by default) and can't-shrink gate still apply.
- Window unknown, ACP session, or automatic compaction off in config: slider disabled; the PUT returns 409 if called anyway.
- The save fails: the marker returns to the engine's value and the card shows the error the way Compact Now shows its result.
- The daemon restarts: a session override is gone; a loadout value stays.
- Two saves overlap (fast keys): they run in order and the last one wins.

## Failure modes
- 404, 400, 409, 500 and a daemon timeout: the marker returns to the last value the engine reported and the error text shows under Compact Now.
- No active loadout and scope Loadout (409): the switch returns to This Agent and the error text shows.
- Loadout save fails on disk (500): the session override is kept, so the card does not move to a value nobody stored.

## Decisions
- This Agent = this running session, live only (lead): matches the Session page's live overrides; per-bundle persistence is a different feature. The design's label stays.
- `manual` split into `session`, `loadout`, `config` (lead): the card must say where the value came from, or Reset is a guess.
- One range rule for the route and the slider, floor to hard limit (lead): the hard-cap guard compacts at the hard limit first anyway, and the floor is the design's.
- `Reset To Automatic` keeps the design's label and clears only what this card can set: the session override, or the loadout value and the session override. A global config value stays and the source line says `config` (lead): changing the label is new copy.
- Clearing a loadout value saves 0 (lead): reuses `LoadoutManager.update` as it is.
- Save on release, not per pointer move (lead): one write per gesture.
- No new copy (lead): the source line keeps main's `Threshold source: {source}` form; errors reuse the engine's text.

## Differences from the design
- The design keeps the scope switch and Reset hidden until a move in that page view; here they also show when the engine reports `session` or `loadout`, because the value outlives the page.
- The design's Reset always ends at automatic; here a global config value survives it and the source line says `config`.
- The design's marker moves in local state only; here every gesture saves to the engine and rolls back on failure.

## Test plan
Red first, each committed alone:
- `tests/unit/test_issue_2114_threshold_override.py`: resolve order session > loadout > config > automatic, new source names, clamp to window, override survives a profile switch, loadout clear with 0.
- `packages/kollabor-engine/tests/test_issue_2114_context_threshold_route.py`: success for both scopes and response shape, 400 (range, scope), 404, every 409 case, 500 keeps the override, `enabled` in GET.
- `packages/kollabor-webui/frontend/tests/context-threshold-2114.test.tsx`: slider ARIA values, pointer and key moves with 5k snap, floor and hard limit, save on release, keys after 400 ms, scope switch, reset, error rollback, disabled for unknown window, ACP and `enabled: false`, switch and reset shown for source `session`.
Checks: unit and engine suites, ruff, frontend tsc, full vitest, node, e2e runner, build. Live: on a scratch engine running a real model with at least 6 user turns, drag to a value below current use, send one message, and see compaction run after that reply. Screens at 1280, 820 and 390 beside the design (`?ctx=near` and default).

## Docs and changelog fragment
`changes/2114.added.md`; this spec at `docs/specs/context-threshold-drag.md`; the runtime-status spec update above.

## Open questions
None.
