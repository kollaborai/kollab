---
name: verify-kollab
description: Find an existing Kollab tmux scenario, replay a session creation regression, or check Hub routing, relay reconnects and permission broadcasts offline in a Kollab checkout.
---

# Verify Kollab

Read `bundles/skills/kollab-development/SKILL.md`. From the owning worktree with the Python 3.14 development environment active, generate the feature map and narrow it by observable result.

```sh
map_file=$(mktemp)
python scripts/verification/tmux_map.py > "$map_file"
grep -Ei 'attach|permission|reconnect' "$map_file"
```

Inspect the selected JSON including setup, teardown, shell actions, model paths and any HOME opt-out. A pattern count measures assertions and waits. A shell exit may be the entire check. Confirm the scenario exercises the requested behavior before running it. Use the runner's isolated HOME and project, no keyring and a local fake provider if needed. Avoid live credentials and real-home opt-outs.

```sh
bash tests/tmux/lib/test_runner.sh tests/tmux/specs/mypy_hub_optional_types.json
```

That example requires visible session counters. It proves startup only. For a workflow, verify the interaction and its result. Check the assertion against a missing result in an isolated copy first.

For the delivery contracts run `python -m pytest -q tests/unit/test_issue_2794_delivery_contracts.py` in a scratch HOME. The relay case compares one room and two sessions of a single identity after each transition of every four-step join/leave schedule. A stale leave must preserve the new owner. A failing prefix identifies the first divergent response or lookup. Check real backend behavior against that contract before changing the model. The schedules do not cover Redis or network timing.

Use `python scripts/verification/run.py replay` with full Git history for #2311. Use `python scripts/verification/mutations.py` on a committed head for the four selected areas. Report the revision, actual command, failing control, observed result and untested surfaces. See `docs/verification/issue-2794/README.md` for the measurement boundaries.
