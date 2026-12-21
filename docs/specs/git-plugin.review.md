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
