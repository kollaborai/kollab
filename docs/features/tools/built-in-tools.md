---
title: "Built-in Tools"
created: 2026-02-24
modified: 2026-12-23
status: active
---
## Built-in Tools

note: these are XML tags parsed by kollabor_ai.response_parser, not tools/
  directory entries. execution happens in packages/kollabor-agent/.

A model can also write a call under the tool's function name, such as
`<file_read><file>notes.md</file></file_read>` for `<read>`. It runs like the
native call of that name, and is skipped when the same reply holds native calls.

A tool tag quoted inside another tool's text (a saved note, a hub message, file
content) or inside a code span is text and does not run, as long as the outer tag
has its closing tag.

### Room replies

An agent can use `room_reply(invitation, message)` to share an answer in a
[two-agent room](../agents.md). On a room turn, Kollab offers this tool to
native models even when the agent's usual tools omit it. The addition lasts
for that invitation only. Requests that withhold tools still do so.
Explicit CLI and plugin tool limits apply to both native and XML replies,
even if the model sends the call without seeing the tool. The session checks
the invitation before accepting a post.

### Web Search

`web-search` reports an error when the search site returns a non-200 HTTP
status. If the site blocks the request, use `web-fetch` to read a known URL.
A successful search with no matches still reports that no results were found.

### Web Fetch

`web-fetch` reads JSON-LD scripts whose media type is
`application/ld+json`, including types with MIME parameters. A standard, Open
Graph, or Twitter meta description is returned ahead of semantic content when no
JSON-LD article body is available, even when the page text is longer. The longest
meta description competes with the JSON-LD description, and a tie keeps the
JSON-LD description. When a JSON-LD article body is available, it and the meta
description are compared with semantic HTML and readable page text, and the
fullest candidate is used. A JSON-LD description is used only when it is longer
than the extracted page text, so metadata does not mask fuller article content.
Fallback text extraction removes script, style, `pre`, and `code` bodies. The
agent package installs Beautiful Soup and uses Python's built-in HTML parser;
lxml is not required. If Beautiful Soup is unavailable, the regex fallback
returns the longest meta description ahead of semantic content and strips
script, style, `pre`, and `code` contents, but does not extract JSON-LD.
Self-closing non-content tags such as SVG icons do not remove text that follows
them.

### Terminal Commands

The LLM can execute shell commands through the `terminal` XML tag.

XML tag syntax:
```
<terminal>ls -la</terminal>
```

`<terminal><command>ls -la</command></terminal>` is read as the same command.

Background execution:
```
<terminal background="true" name="dev-server">npm run dev</terminal>
```

On POSIX, background terminal commands run through the configured user shell,
so assignments, command substitutions, pipes, and redirections work as they do
for foreground terminal commands.

Use `file-find` for filename discovery in the active workspace:

```xml
<file-find><pattern>*.py</pattern></file-find>
```

The native tool is `file_find(pattern="*.py")`. It accepts a basename glob,
with no root path, working-directory override, command or session input.
It lists matching files and directories as workspace-relative names without
running a shell or following symlinks. A symlink's own name may match.
The JSON result contains `matches` and `truncated`; when `truncated` is true,
the search reached its traversal or output limit and the list is incomplete.
Errors, including permission failures, are returned explicitly. Platforms
without safe directory descriptor traversal refuse the search.

Ask the user before searching another folder and switch workspaces only after
they grant that folder. Do not start exploratory terminal searches at home,
`/Users`, `/`, or a parent directory. Agent terminal commands run as the owner by
default, with the owner's files, logins and network. The owner can turn on an OS
sandbox with `tools.agent_shell_sandbox.enabled` (off by default); Trust All
always runs without it. With the sandbox on, commands run inside bubblewrap
(Linux) or Seatbelt (macOS): the run folder and, on macOS, a private
temp folder are writable, host files are read-only, credential stores are hidden
(tools such as `gh` cannot sign in from an agent shell, and git runs without
the global `~/.gitconfig`), and network access is
off by default. Set `tools.agent_shell_sandbox.network` to `true` to allow
network access. If the sandbox is on and cannot start, the command is refused
rather than run without confinement. This applies to foreground commands,
background sessions, and session input. The owner's interactive `!` shell is
not an agent shell and remains outside this sandbox.

With working directory:
```
<terminal cwd="/tmp">pwd</terminal>
```

#### Kollab commands from agent terminals

Agents may run Kollab commands from terminals by default, including background
and informational ones such as `kollab --hub status`. An owner who wants agent
terminals kept off the Kollab CLI can opt in:

```json
{"tools": {"block_kollab_terminal_spawn": true}}
```

The setting defaults to `false`. When it is `true`, agent terminals refuse:

- agent launches (`--agent`, `--detached`), including through wrappers such as
  `bash -c`, `env`, `nohup`, or `python -c`;
- the stop-all command `kollab --hub stop all`;
- any Kollab command started in the background, including informational ones.

The refusal explains the alternative: run informational commands in the
foreground, use `<hub_spawn>` to start peers, and use `/hub stop all` to stop
agents owned by the current caller. The `kollab` CLI applies the same setting
to agent launches started from a tool shell.

`<hub_spawn>` reports success only after the child appears in Hub presence. It
waits up to five seconds for startup; if the child does not join, the tool
returns an error with the identity, agent type, and captured startup output.
The agent may still be starting after a timeout, so check its status before
retrying. A spawned agent joins its parent's Hub and works in the parent's
current workspace, even when that workspace has changed. Repeating a spawn for
a running agent reports its starting folder.

When this setting is enabled, the terminal tool's shell-text guard scans
commands before quote context is lost. Quoted command and process-substitution
examples are treated as literal text; shell-executed substitutions remain
checked for blocked launches. This guard is a shell-text heuristic, not an OS
sandbox.

The terminal session list and `terminal-status` report whether each background
agent session has the OS sandbox active and whether network access is on.

Execution methods:
- OS-sandboxed subprocesses for agent foreground and background commands
- direct subprocess fallback when the terminal session plugin is unavailable

The `timeout` attribute sets a foreground command's maximum runtime. It can
shorten but cannot exceed the configured terminal timeout; excessive and invalid
values are rejected before execution. Voice-origin commands may have a stricter
policy limit. Durations use seconds, minutes, or hours (`30s`, `5m`, `1h`). For a
background session, `timeout` schedules an auto-kill. Without it, the session has
no automatic timeout. When a foreground command times out, its process group is
terminated, including background children that the shell started.

Agent bundles that need terminal inspection without shell writes can grant the
`terminal-read` tool alongside `file-read` and `file-grep`:

```json
{"tools": ["file-read", "file-grep", "terminal-read"]}
```

Call it with a read-only command such as `git log --oneline -1`. It parses the
command into argv and runs it without a shell. Writes, unsupported shell syntax,
untrusted executables, and working directories outside the project are refused
with a reason. The existing `terminal` tool keeps its normal behavior. See the
[read-only terminal specification](../../specs/agent-read-only-terminal.md) for
the full policy.

A bundle that needs Git inspection without general terminal access can grant
`git` instead:

```json
{"tools": ["file-read", "file-grep", "git"]}
```

The dedicated `<git><action>status</action></git>` tool accepts the actions
`status`, `log`, `diff`, and `show`. Native calls use `git` with an `action`
argument. It accepts no options, paths, or shell commands. It inspects the
workspace repository root with isolated Git configuration and without a shell.
It reads only a repository root with a real `.git` directory. Linked worktrees,
submodules, and separate Git directories are refused, as are symbolic links in
the Git metadata, a `commondir` file in a repository directory, and alternate
object stores. The metadata is then copied through
descriptors opened without following links, so a link that appears after that check
refuses the call too, and platforms without that traversal refuse every call. Status
honors the repository’s `.git/info/exclude` as well as `.gitignore`.
The output is bounded. Grant `terminal` separately for arbitrary commands or
Git writes. An empty repository has no history for `log` or `show`.

### Workspace Switching

`workspace-set` changes the agent's session workspace at runtime:

```xml
<workspace-set><path>../sibling-project</path></workspace-set>
```

The path must exist and be a directory. Relative paths resolve from the current
workspace; after a successful switch, file operations and terminal commands
without an explicit `cwd` use the new directory. File path access checks and
automatic backup locations also use the new workspace. The change is session-scoped
and requires the normal medium-risk tool approval.

### File Operations

The LLM can read, create, and modify files. All file operations go through
the FileOperationsExecutor with safety features:
- Automatic backups before destructive changes
- Protected path checking
- Binary file detection
- Size limits

Text operations (`file_read`, `file_grep`, `file_edit`, `file_append`,
`file_insert_after`, and `file_insert_before`) require a regular file. They
report directories and other non-regular files as tool errors before checking
size or probing content. Filesystem errors retain their reason; only decoding
failures are classified as binary. Symlinks follow the normal path-access rules.
`file_grep` searches a single file and does not recurse into directories.

XML tag syntax:

Read file:
```
<read>
<path>src/main.py</path>
</read>
```

Edit file (replaces ALL occurrences):
```
<edit>
<path>config.json</path>
<old_str>"timeout": 30</old_str>
<new_str>"timeout": 60</new_str>
</edit>
```

Create new file:
```
<create>
<path>new_file.py</path>
<content>
print("hello world")
</content>
</create>
```

Create or overwrite:
```
<create_overwrite>
<path>output.txt</path>
<content>content</content>
</create_overwrite>
```

Delete file:
```
<delete>
<path>old_file.txt</path>
</delete>
```

Move/rename:
```
<move>
<path>old_name.py</path>
<destination>new_name.py</destination>
</move>
```

Copy:
```
<copy>
<path>source.py</path>
<destination>backup.py</destination>
</copy>
```

Copy with overwrite:
```
<copy_overwrite>
<path>source.py</path>
<destination>backup.py</destination>
</copy_overwrite>
```

Append:
```
<append>
<path>log.txt</append>
<content>New log entry</content>
</append>
```

Insert after pattern:
```
<insert_after>
<path>config.py</path>
<pattern>import os</pattern>
<content>import sys</content>
</insert_after>
```

Insert before pattern:
```
<insert_before>
<path>config.py</path>
<pattern>if __name__</pattern>
<content># Main entry point</content>
</insert_before>
```

Create directory:
```
<mkdir>
<path>new_directory</path>
</mkdir>
```

Remove directory:
```
<rmdir>
<path>empty_directory</path>
</rmdir>
```

Search file:
```
<grep>
<path>main.py</path>
<pattern>TODO</pattern>
</grep>
```

### MCP Tools

MCP (Model Context Protocol) servers provide external tools. See [mcp.md](../mcp.md)
for full details.

Common MCP tools:
- `filesystem::read_file` - Read file contents
- `filesystem::write_file` - Write files
- `filesystem::create_directory` - Create directories
- `git::git_status` - Git status
- `git::git_log` - Git log
- `git::git_commit` - Commit changes
- `github::create_issue` - Create GitHub issues
- `github::create_pull_request` - Create PRs
- `brave_search::brave_web_search` - Web search
- `sqlite::query_sqlite_db` - Database queries
- `puppeteer::*` - Browser automation

