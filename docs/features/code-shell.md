# Code, Git and Terminal views

The web UI's session panel has three views beside Chat, Trajectory and Gallery. The first three show for a chat that has a folder; the Gallery shows for every chat. An attached remote session gets its workspace from the remote daemon. While that fact is being read, the panel explains that Code Editor, Git and Terminal are unavailable; they appear after the remote daemon reports its working directory.

- **Code Editor**: file tree, Monaco editor with tabs and split panes, quick open, search. Markdown preview links to workspace `.md` and `.mdx` files open those files in the editor. A file an agent names in chat, as inline code or as a Markdown link, is a link that opens it here, at the line when the message gives one (`src/app.ts:42`). Only files that exist in the agent's folder are links.
  The web UI security policy permits the editor’s background workers while retaining its script restrictions.
- **Git**: status, stage, commit, branches, stash, log, diff. It sits beside the same editor panes.
- **Terminal**: a real shell in the session's folder.
- **Gallery**: the images sent to this agent and the tool outputs its work spilled to disk. See below.

The daemon of the session serves all three. A session opened from another computer shows that computer's files, its git
repository and its shell, the same ones its user gets. Design and wire contract: `docs/specs/floating-code-shell.md`.
Terminal output is pushed over the attached daemon stream, so an idle terminal makes no polling RPCs. Engine terminal links
are owned by the app lifecycle and end promptly when their request, session, or app closes. On macOS, background
process discovery runs at most once per second per terminal; closing a terminal checks more frequently while reaping jobs.
Direct terminal WebSocket connections complete their handshake before the socket's auth message is checked.

The Git and Code views stay mounted so open files and shells survive switching back to Chat, but their background Git
requests pause while the view or browser tab is hidden. Requests run one at a time and are cancelled when the view is
hidden or closed. Git history loads when the Log tab is opened. When a branch has unmerged commits, the force-delete confirmation shows its commit and a command to restore it. If the branch moves before confirmation, deletion is refused; refresh and try again.

Large workspaces keep the same expandable file tree. Folder contents load when a folder opens, and long folders can be
continued with **Load more**.

## Gallery

The Gallery sits under Terminal in the session panel and shows for every chat, with or without a folder.

- **Sent images** lists every image sent to the agent, newest first, as a grid. Click one for a full-size
  view; the viewer steps through them oldest first (the order they were sent) with the arrow keys, and
  Escape or a click outside closes it. The viewer controls stay light against the dark backdrop in either theme.
  If the list cannot be loaded, the Gallery shows the request error
  and a Retry action; artifact loading remains independent.
- **Artifacts** lists the tool outputs too long to keep in the conversation (each session's
  `tool_outputs/` folder under the project data directory). Click one to read its text; a Download button
  saves it.

In the chat itself, an image you sent shows as a thumbnail in your message instead of a `[imageN]` token;
clicking it opens that exact image, even while the session image list is loading or unavailable. The engine
keeps a copy of each sent image (up to 10 MB, common web formats) under the session's `media/` folder, so
thumbnails survive restarts and reloads.

To show a literal image token in chat text, write `[[imageN]]`; it displays as `[imageN]` and consumes
no image slot. Real tokens use positive ASCII digits (leading zeroes are accepted). If an extra bracket
is unmatched, a valid token inside it still counts and the stray bracket stays text.

## Settings

The views have on and off switches and limits. Defaults are safe and nothing is locked. Full rules:
`docs/specs/code-shell-settings.md`.

| key | default | what it changes |
|---|---|---|
| `enabled` | true | false: the daemon refuses every code, git and terminal call (404 `code_disabled`). Lets a machine owner close the door |
| `read_only` | false | true: writes, creates, renames, deletes, git writes and terminal input are refused (403 `read_only`). Opt-in only |
| `terminal.enabled` | true | false: no shells |
| `terminal.pass_secret_env` | false | true: secret-looking names reach the shell (containing TOKEN, SECRET, API_KEY, APIKEY, PASSWORD, PASSWD, CREDENTIAL, PRIVATE_KEY, ACCESS_KEY or DATABASE_URL, or a `_`-separated word PAT) |
| `terminal.pass_kollab_env` | false | true: `KOLLAB_*` and `KOLLABOR_*` reach the shell |
| `terminal.env_allow` | [] | exact names that always pass, even if a filter above would drop them |
| `terminal.env_deny` | [] | exact names that never pass |
| `terminal.env_set` | {} | extra `NAME: value` pairs set in the shell |
| `terminal.shell` | "" | shell program; empty = `$SHELL`, else zsh, else sh (Windows: see the Windows section) |
| `terminal.login` | true | start the shell with `-l` |
| `terminal.start_command` | "" | one line typed into a new shell once it is ready |
| `terminal.max_shells` | 8 | most live shells per daemon |
| `terminal.idle_reap_minutes` | 10 | minutes a shell with no viewer lives; 0 = never |
| `terminal.scrollback_kb` | 256 | output kept for a reconnecting viewer |
| `files.max_file_kb` | 2048 | largest file the editor opens or saves |
| `files.show_hidden` | false | list dot-files and the skipped folders (`node_modules`, `dist`, ...) in the tree; `.git` is never listed and its contents cannot be opened, even through a symlink |
| `files.search_max_files` | 20000 | files one search scans |
| `files.extra_roots` | [] | extra absolute folders the editor may reach besides the daemon's folder (`~` is expanded; a relative entry is dropped) |
| `files.follow_symlinks` | false | false: file reads and writes through symlinks are refused; true: symlinks are read and listed even if they point outside |
| `git.allow_outside_workspace` | false | true: commit even when files outside the folder are staged |
| `git.read_only` | false | true: git writes refused, reads work |

Names are looked up exactly; the env filters compare case-insensitively on the name only. Values are never logged.

### Where to set them

- **Web UI**: Settings → System Configuration, section "Code And Terminal". It saves to the project or the global config file.
- **Terminal**: `/config`, then Tab until the "Code And Terminal" section shows.
- **Config files**: `.kollab/config.json` (this project) or `~/.kollab/config.json` (all projects), under `kollabor.code`:

  ```json
  {
    "kollabor": {
      "code": {
        "read_only": true
      }
    }
  }
  ```

- **Per agent**: the `"code"` object in the active agent's `agent.json`, next to its `system_prompt.md`, with the keys
  above without the `kollabor.code.` prefix. Nested or dotted keys both work:

  ```json
  {
    "code": {
      "read_only": true,
      "terminal": { "enabled": false, "max_shells": 2 }
    }
  }
  ```

The order is first hit wins: the agent's `agent.json`, then the project config, then the global config, then the default.
A setting is read when a request or a shell starts. A shell that is already running keeps the environment it started with.
The daemon resolves these, so a session on another computer follows that computer's config and agent.

## What a refusal looks like

A refusal names the setting that caused it. Examples:

- `Read only is on for this agent. Setting: kollabor.code.read_only` (403 `read_only`)
- `Terminals are turned off for this agent. Setting: kollabor.code.terminal.enabled`

The CLI refuses `kollab --hub stop all` from code terminals hosted by a Hub
agent daemon. The PTY cannot establish whether a person or the daemon is driving
its input. To stop every agent as an operator, use `/hub stop all` in Kollab
chat; that command checks the caller's Hub context. Failed CLI ancestry or Hub
presence checks also report that caller verification failed.

## The terminal's hidden variables

A new shell gets only the environment the filters allow. The Terminal view's header shows "Env: N Hidden". Hover it to
see the names, one line per reason: "Secret names", "Kollab names" or "Denied by setting". Only names are shown, never
values. The same list comes from `GET /sessions/{id}/code/terminal/env`.

## An older daemon

A daemon started before Code, Git and Terminal were added has no `state.code_call` method, so the engine answers 502
`daemon_outdated`. Terminal, Code and Git show the same recovery notice as the chat, including when the very first
folder-list request of the Code or Git view is the one refused: an agent with no published version
gets **Restart Agent**; a versioned agent gets the same action regardless of the setting, because the route accepts
user-requested restarts when it is off. Terminal does not offer Retry for `daemon_outdated`, since
the same daemon would refuse the request again.

## Behaviors worth knowing

- Delete and rename act on a symlink itself, never on the file or folder it points to.
- A file that is not UTF-8 opens as Latin-1 and saves back byte for byte. If the new text holds a character Latin-1
  cannot hold, the save is refused (`encoding_unsafe`) instead of rewriting every other byte; save under another name.
- Guarded commits from a subfolder are unavailable because another Git process can change the index after the scope check. Open the repository root to commit, or explicitly enable `git.allow_outside_workspace`.
- Stash deletion from the UI is unavailable: Git selects a positional entry, which can change during a concurrent stash operation. List, create, and apply remain available.
- The git stash button stashes this folder only. Applying a stash that includes paths outside the folder is refused unless `git.allow_outside_workspace` is enabled.
- A save checks for a file changed or deleted since it was opened and offers an explicit overwrite when it detects a conflict. An external writer can still race the final replacement. Unsaved tabs kept after switching folders or devices can only be saved from their original workspace.
- A commit that would carry staged files from outside this folder is refused unless `git.allow_outside_workspace` is on.
- `terminal.start_command` does not run when `read_only` is on.

## Not built yet

- A per-agent editor for these settings in the web UI (mockup first; until then edit `agent.json` or Settings).
- Windows ConPTY.
- Multiple terminal tabs with rename, terminal search, font-size shortcuts (the Terminal view already has a sessions
  sidebar).

## Related

- `docs/specs/floating-code-shell.md`: the views, the daemon, the wire contract.
- `docs/specs/code-shell-settings.md`: the settings, their resolution and the rules.
- `docs/specs/code-shell-windows.md`: the Windows design.
- `tests/tmux/specs/code-shell.json`: the `/config` check for the Code And Terminal section.

## Worktrees

The Code and Git views list the agent computer's linked Git worktrees in the folder selector, which can also browse any readable folder on that computer. A single delivered assignment that names an available linked worktree opens it initially. When no unique assignment is available, the daemon's folder opens first. Selecting a folder changes the editor and Git view; terminal shells still start in the daemon's folder.

On a phone, Git opens with the list of changes. A tap on a file or a commit opens it and closes the list; the button beside the word **Git** shows the list again. The buttons that stage and unstage a file always show on a touch screen.
