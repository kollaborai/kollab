# DoD `linked_issue` exemptions for dependency bots and merge-flow batches

Issue: #1815
Status: Implemented
Owner: Release and CI maintenance

## Problem
Automated dependency-update PRs (Dependabot, Renovate) have no separate GitHub tracking issue, and `merge-flow/` batch PRs that land only dependency PRs also link no issues. Enforcing `linked_issue` on these PRs trapped PR #1529 in repeated failed fix rounds because fixers hold no GitHub credentials to create issues.

## Goal and non-goals
- Goal: Allow repositories to explicitly opt in via `.github/pr-gates.toml` on the protected base branch to exempt configured dependency bots and non-fork `merge-flow/` batch PRs from the `linked_issue` DoD check.
- Non-goals: Weakening `linked_issue` (including self-reference rejection) for human or builder PRs, or exempting any bot or batch author by default.

## What people see
- `dod/ready-for-review` passes `linked_issue` for PRs opened by configured `linked_issue_exempt_authors` (such as `dependabot[bot]` and `renovate[bot]`) and for non-fork `merge-flow/` batch PRs carrying a valid `<!-- merge-flow {...} -->` payload opened by `linked_issue_exempt_batch_authors` (`kollaborai`).
- All other PRs without a separate `Fixes #N` / `Closes #N` / `Refs #N` link continue to fail `linked_issue`.

## Contract
Config keys under `[pr_gates.dod]` in `.github/pr-gates.toml`:
- `linked_issue_exempt_authors`: `list[str]`, default `[]`. Logins are normalized case-insensitively with `app/<name>` mapped to `<name>[bot]`. Empty strings or normalized duplicates raise `ConfigError`.
- `linked_issue_exempt_batch_authors`: `list[str]`, default `[]`. Same validation rules. Applies only when `head_ref.startswith("merge-flow/")`, `is_cross_repository` is `False`, and the body contains a valid `<!-- merge-flow {"base": "...", "heads": {...}} -->` JSON marker with non-empty `base` and `heads`.

Owning files: `scripts/pr_gates_dod.py`, `.github/pr-gates.toml`, `docs/operations/pr-gates-dod.md`, `tests/unit/test_pr_gates_dod.py`.

## Scenarios
- If `linked_issue_exempt_authors` is unset and `dependabot[bot]` opens a PR with no issue link, then `linked_issue` fails (fail closed).
- If `linked_issue_exempt_authors = ["dependabot[bot]", "renovate[bot]"]` and `dependabot[bot]` or `app/dependabot` opens a PR with no issue link, then `linked_issue` passes.
- If a non-exempt author opens a PR with no link or only `Refs #<this-pr>`, then `linked_issue` fails.
- If `linked_issue_exempt_batch_authors = ["kollaborai"]` and `kollaborai` opens a non-fork `merge-flow/batch-...` PR with a valid merge-flow marker, then `linked_issue` passes; a fork PR, non-`merge-flow/` branch, or missing/malformed marker still fails.

## Failure modes
1. Missing `head.repo` or `base.repo` in GitHub pull payload -> treated as `is_cross_repository = True` (fail closed, no batch exemption).
2. Duplicate normalized authors (`["app/dependabot", "dependabot[bot]"]`) -> `load_config` raises `ConfigError`.
3. Non-list or empty-string config values -> `load_config` raises `ConfigError`.
4. Malformed JSON or empty `heads` in `<!-- merge-flow ... -->` marker -> batch exemption returns `False` and `linked_issue` fails.
5. Untrusted or fork PR using a `merge-flow/` branch name -> rejected by both `is_cross_repository` and author allowlist checks.

## Decisions
- Maintainer confirmed exempting configured dependency bots in `pr_gates_dod.py` while keeping self-reference rejection strict for all non-exempt PRs.

## Test plan
- Red-first unit tests in `tests/unit/test_pr_gates_dod.py`: `test_linked_issue_exempt_authors_default_fail_closed`, `test_linked_issue_exempt_authors_normalized_and_case_insensitive`, `test_linked_issue_exempt_batch_authors_allows_non_fork_merge_flow_batch_only`, `test_linked_issue_exempt_config_rejects_invalid_values`, `test_repo_config_exempts_dependency_bots_and_merge_flow_batch`, `test_collect_pr_data_records_head_ref_and_cross_repo_fail_closed`.

## Docs and changelog fragment
- `docs/operations/pr-gates-dod.md`
- `changes/1815.added.md`

## Open questions
None.
