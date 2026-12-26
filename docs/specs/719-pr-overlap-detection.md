# Pull request overlap detection

Issue: #719
Status: Implemented
Owner: Kollab repository automation and Koordinator

## Problem

Open pull requests can implement the same issue or overlap in their branch or changed lines. CI passing independently does not detect duplicate intent or conflicting edits, so the duplication can survive until review or merge.

## Goal and non-goals

On pull request open, reopen, push, edit, and close events, identify likely duplicate or overlapping open pull requests and maintain a summary on the newer PR. Prompt Koordinator to compare intent and consolidate or close one with a reason. Before dispatching a lane for an issue, Koordinator checks for an existing open pull request for that issue.

The detector flags candidates only. It does not close, merge, or rewrite pull requests. Existing pairs require a separate coordination decision.

## What people see

The newer pull request receives one summary listing the older PRs with shared issue, branch, or overlapping changed-line evidence. Subsequent events update the summary in place. When no overlaps remain, the summary says so. Existing pair comments are left in place and prevent a second notification for the same pair.

## Contract

- `.github/workflows/pr-overlap.yml` runs from the trusted base branch on `opened`, `reopened`, `synchronize`, `edited`, and `closed` pull request events.
- `.github/scripts/pr_overlap_detector.py` compares open PRs in the same repository. It recognizes `Fixes #N`, `Closes #N`, `Resolves #N`, and `Refs #N` in titles and bodies, identical head branches, stacked head/base branches, and intersecting changed lines in a shared source file.
- Merge bases and changed lines come from git: the check fetches the open PRs into a temporary bare repository and only reads them. GitHub API calls are left for the list of open PRs, this bot's comments (two GraphQL queries for up to 50 PRs) and changed summaries, because all workflows share one hourly quota (#3617).
- Line comparisons use the merge base of each PR. Files without patches, different merge bases, lockfiles, and the generated workflow inventory do not provide line evidence.
- A stable summary marker identifies the bot's comment on the newer PR. Serialized runs reconcile the open set and update existing summaries only when their content changes.
- The action has read access to repository contents and write access only to PR issue comments. It does not execute PR code.
- Koordinator's repository intake instruction checks `gh pr list --state open` and inspects matching PRs before dispatching a new lane for the same issue.

## Scenarios

- If a second PR references the same issue or shares a head or stacked branch, the newer PR's summary lists the older PR.
- If two PRs change the same source lines from the same merge base, the summary lists the shared file.
- If PRs share only a filename, generated file, ordinary base branch, or unchanged diff context, no line-based alert is posted.
- If the action retries, the summary remains unchanged. If a PR closes or changes, existing summaries are refreshed.
- If GitHub returns an API error or malformed data, the workflow fails visibly and does not claim a clean comparison.
- If no candidate overlaps, the workflow posts no new comment.

## Failure modes

1. GitHub API access fails: fail the action with the API error; do not publish a no-overlap result.
2. A patch is absent for a binary or oversized file, or merge bases differ: issue or branch evidence can still flag the pair.
3. More than one page of open PRs or comments exists: read all pages. Changed files come from git and have no pages.
4. Two workflow events race: serialize runs per repository and reconcile summaries from the open PR set.
5. A branch name is missing: skip branch comparison and retain issue/file checks.
6. An open PR has no issue reference and disjoint changes: do not flag it based on the common base branch alone.

## Decisions

- A shared base branch alone is excluded because it is the normal shape for unrelated PRs.
- Intersecting changed lines on a common merge base are the threshold for file-based evidence. Issue and branch evidence are independent and sufficient.
- The workflow flags only. Humans and Koordinator decide consolidation or closure; automation does not make destructive PR changes.

## Test plan

- Red-first unit tests exercise linked issue references, same and stacked branches, overlapping hunks, multiple shared files, ordinary shared base branches, disjoint hunks, and stable summary markers and legacy pair comments.
- Run the workflow by opening or pushing to a test PR in an authorized repository; confirm the newer PR's summary and retry idempotency. This requires GitHub runtime access and is not performed by the builder.

## Docs and changelog fragment

- Update `docs/features/agents.md` and the repository-coordinator issue intake guidance.
- Add `changes/719.added.md`.

## Open questions

None.
