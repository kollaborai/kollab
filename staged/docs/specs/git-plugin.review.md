# Git specs: adversarial review log

Specs reviewed: `docs/specs/git-plugin.md` (#1673) and the twenty feature specs `docs/specs/git-01-*.md` to `git-20-*.md` (parent #3068).

Each round runs twelve read-only reviewers in four lanes (security, design, data, other; three angles each) over five spec groups, plus one deeper read-only reviewer per group from a different model family. Group 0 is the plugin spec; groups 1 to 4 hold five feature specs each. The editor verifies every P0 and P1 against the code, writes shared rulings, and the fixers apply them. One commit per round.

## Round 0: editor pass before review

The drafts were written by one agent and read in full by the editor. Fixed before any reviewer saw them: private paths and notes outside the repository, titles, one effort score off the scale, scores recomputed, failure modes turned into numbered lists, messages in sentence case, eight success metrics that relied on telemetry the product does not have (#421), and one contradiction: thirteen specs assumed a plugin-side Git daemon and five put Git in the engine, against the plugin spec. Every spec now puts new Git operations in the core daemon service `kollabor/code_service/git.py`.

## Round 1

Findings (lanes + deeper reviewer): group 0: 4 P0, 31 P1; group 1: 2 P0, 52 P1; group 2: 6 P0, 49 P1; group 3: 5 P0, 41 P1; group 4: 2 P0, 51 P1. Decisions: 163 accepted, 51 rejected.

What the P0s were, and the rulings that settled them:

1. Pop could drop a different stash: Git deletes stashes by position. Ruling: drop by identity as built in #3065 (drop, check the commit Git reports, restore any other stash), and Pop depends on that fix.
2. Amend and Undo could rewrite a published commit, because local remote-tracking refs can be stale. Ruling: fetch first, refuse if the commit is on any remote-tracking ref, refuse if a fetch fails.
3. The status subscription had no transport: the daemon bridge returns one answer per call. Ruling: long-poll the way the terminal already does, one request held at a time.
4. Discard rested on an open question. Ruling: restore through the existing guarded writer `_checked_write`, keep a free recovery copy as a Git blob, and state the remaining race.
5. PR checkout could run hook scripts shipped inside the PR. Ruling: checkouts of content the person did not write run with an empty hooks path.
6. PR features had no credential source. Ruling: the daemon user's own GitHub CLI login, never leaving the daemon host.
7. The plugin bridge was described as a security boundary while plugin code shares the page. Ruling: say plainly that it prevents mistakes, not malicious plugin code, and name the closed list of allowed actions.
8. Per-row actions and blame were mouse-only. Ruling: every row action is a real, always-rendered button; blame has a keyboard-reachable list.
9. A reviewed diff sent to chat could carry instructions to an agent that runs tools without asking. Ruling: send it as fenced data and say in the confirm dialog when the session runs tools without asking.
10. A slow pre-commit hook would be killed by the 30 s read timeout. Ruling: network steps and commits with hooks get their own timeouts.

Other shared rulings: older daemons answer `unknown_action` and the panel asks for an agent restart; the one-click commit, push and PR flow uses separate requests and rebuilds its state from Git instead of a run store; generation runs in the session daemon on its own Utility profile; timeouts never delete `.git/index.lock`; worktree assignments live in the repository's common Git directory; one lane at a time edits `git.py`.

Rejected, with reasons (sample): migration-only specs keep today's response shapes (out of scope); a cross-spec writer queue is set once in the plugin spec, not per spec; a new load-failure mockup duplicates the existing plugin failure state; disabling fsmonitor is out of scope; index fingerprints on every stage and unstage are out of scope for the migration.

Open for round 2: a total Sync deadline; the plugin entry file name across specs; trust for project agent definitions inside a PR worktree; mockups before build for new UX; issue numbers for each feature.

Verdict: FAIL (P0s found). Round 2 follows.

## Round 2

Findings (lanes + deeper reviewer): group 0: 1 P0, 39 P1, and the deeper reviewer passed the plugin spec; group 1: 3 P0, 51 P1; group 2: 4 P0, 47 P1; group 3: 7 P0, 43 P1; group 4: 2 P0, 45 P1. Decisions: 120 accepted, 53 rejected.

What the P0s were, and the rulings that settled them:

1. A PR worktree could run the PR author's project hooks. Kollab loads a folder's `.kollab/hooks.json` with no trust check (`kollabor/config_hooks.py:333`); filed as #3093. Ruling: PR worktrees start untrusted and Start Agent there waits for the #3093 trust list. This replaces round 1's label-only answer.
2. Commit could not be bound to the reviewed index. Ruling: `commit` takes the staged fingerprint and the previewed HEAD and refuses with 409 when either changed.
3. The repository lock had no builder. Ruling: the plugin spec's daemon lane builds it once, keyed by the common Git directory, and every write handler takes it.
4. Amend and Undo moved HEAD without a compare-and-swap. Ruling: HEAD moves only through `git update-ref HEAD <new> <previewed-head>`; Amend runs hooks with `git hook run` and builds the commit with `git commit-tree` (Git 2.36+).
5. The amend preview fetched from remotes while registered as a read. Ruling: the preview is fetch-free; the fetch runs inside the write, after the read-only gate.
6. Removing a worktree could not see agents using it. Ruling: removal reads agent folders from hub presence and refuses while any agent uses the worktree, or when presence cannot be read.
7. A conflict resolve could overwrite a concurrent editor save. Ruling: hold the repository lock from the final version check through the file replacement.
8. Revert and cherry-pick path checks could miss renamed paths. Ruling: list a commit's paths with renames off, NUL-delimited, and apply the workspace policy to every path.
9. Stash and Switch could overwrite ignored files. Ruling: refuse when an ignored file has the same path as a file the target branch tracks.
10. Discard's recovery copy went through clean filters. Ruling: save it with `git hash-object -w --no-filters`.
11. Changed-file rows open only on a mouse click (`git-panel.tsx:72`). Ruling: the plugin move makes them real buttons.
12. A commit draft survived a folder switch. Ruling: a folder switch clears the draft and disables Commit, Push and Stage All until the new folder's status loads.
13. Generation had two provider homes, and the plugin move had lanes waiting on each other. Rulings: one home, the session daemon; lane 2 merges with the old mount in place and lane 3 removes it last.

Also settled: tag targets must resolve to a commit; discard refuses mode changes; the plugin entry is `web/src/index.tsx` in every spec; Sync has per-step timeouts and no total deadline; new UX gets an approved mockup before code.

Rejected, with reasons (sample): findings that repeat a round 1 decision without new evidence (settled); a Git-only trust store (the trust list belongs to #3093 and covers every project folder); per-spec writer queues (the plugin spec owns build order); light-theme contrast work (the web UI is dark-only, `src/main.tsx:10`).

Verdict: FAIL (P0s found). Round 3 follows.

## Round 3 (final)

Findings (lanes + deeper reviewer): group 0: 3 P0, 38 P1; group 1: 4 P0, 49 P1; group 2: 6 P0, 40 P1, and the deeper reviewer passed group 2; group 3: 2 P0, 46 P1; group 4: 5 P0, 47 P1. No P0 was new in kind: each tightened a ruling already made. The editor settled them in one set of rulings and the fixers applied only those.

What changed:

1. Commit commits the checked tree: hooks run first, then `git write-tree`, the staged fingerprint is checked again, and `git commit-tree` plus a compare-and-swap `update-ref` lands it. A hook that changes the staged files makes the person review again. A lost response is resolved by comparing HEAD's parent and tree.
2. The repository lock is an OS file lock in the common Git directory, taken by every Git write and editor save, so two sessions on one repository serialize.
3. A safety field added to an existing action gets a new action name, so an older daemon refuses instead of ignoring it.
4. Text generation never sends secret-shaped files, lists what it will send, names the provider and model through a read that sends nothing, and checks every path in a PR comparison against the workspace policy.
5. Writes in a PR worktree run with an empty hooks path until the folder is trusted (#3093).
6. Amend re-checks publication and the index right before moving HEAD and keeps the original author.
7. Conflict Resolve and Save hold the lock through the file replacement; the Result editor names Ctrl+M to move focus out.
8. Unsaved-buffer gates are UI-only, through one host call; each spec says other windows are not seen.
9. The bridge allows exactly the daemon's action tables. Branch creation for one-click commit is its own write action.
10. Force branch delete has no tip check in today's product (`kollabor/code_service/git.py:635`); filed as #3100 and linked from the plugin spec.

Rejected: `<N>` paths and missing mockup links (filled when each issue is filed and each mockup approved, by design); P1s that restate settled rulings.

Verdict: stopped at the three-round limit. Remaining P1s are wording and test detail; each spec's build lane re-reads its spec against current code before writing code.
