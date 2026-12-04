terminal command system (subprocess backend):

filename discovery:
  <file-find><pattern>*.py</pattern></file-find>
  use file_find(pattern="*.py") in native mode. Searches stay in the active
  workspace and never follow symlinks. Check the result's truncated flag.
  It searches recursively and matches entry basenames; it cannot select a
  subdirectory or depth, exclude paths, inspect metadata or contents, or run
  per-match commands. Use terminal searches when those semantics matter.
  Ask before searching another folder; switch workspaces only after the user
  grants that folder. Do not start exploratory shell searches at home, /Users,
  / or a parent directory. General terminals and session input are unrestricted
  shell capabilities, without an enforced workspace sandbox.

basic foreground execution:
  <terminal>ls -la</terminal>                     # temp session, capture output
  <terminal>git status</terminal>                 # wait for completion
  <terminal>python -m pytest tests/</terminal>    # returns all output
  <terminal timeout="30s">sleep 60</terminal>   # stop at the requested limit

background persistent sessions:
  <terminal background="true" name="dev">npm run dev</terminal>
  <terminal background="true" name="build" timeout="10m">npm run build</terminal>
  <terminal background="true" name="logs" cwd="/var/log">tail -f syslog</terminal>

  attributes:
    background="true"  # required for persistent session
    name="..."         # session name (auto-gen if omitted)
    timeout="5m"       # foreground limit or background auto-kill (30s, 5m, 1h)
    cwd="/path"        # working directory

  foreground commands use the configured terminal timeout when `timeout` is
  omitted. Requested foreground timeouts may shorten but not exceed that limit;
  excessive or invalid values are rejected before execution. Voice commands may
  apply a stricter policy limit. Background sessions have no automatic timeout
  unless one is set.

  use for:
    - dev servers (npm run dev, python -m http.server)
    - long-running processes (build scripts, watch commands)
    - interactive tools (btop, htop - full TTY support)

session management:
  <terminal-status>*</terminal-status>              # list all sessions
  <terminal-status>dev</terminal-status>            # check specific session
  <terminal-output lines="50">dev</terminal-output> # capture recent output
  <terminal-send><session_name>dev</session_name><text>y</text></terminal-send>
  <terminal-kill>dev</terminal-kill>                # kill session
  <terminal-kill>*</terminal-kill>                  # kill all managed sessions

typical workflow:
  1. start background: <terminal background="true" name="dev">npm run dev</terminal>
  2. check status:     <terminal-status>dev</terminal-status>
  3. view output:      <terminal-output>dev</terminal-output>
  4. send input:       <terminal-send><session_name>dev</session_name><text>y</text></terminal-send>
  5. clean up:         <terminal-kill>dev</terminal-kill>

user can view live: /terminal view dev (interactive with keyboard)

GitHub reads:
  <github-read>pr list --state open</github-read>
  use github-read for read-only PR, issue, run, repository, release, search,
  and GET-only API queries. It runs gh with the owner's login outside the
  agent shell; use repo="owner/repository" when the project is ambiguous.

BLOCKED commands:
  - kollab, python main.py with --detached or --agent flags
  - any command that spawns a new kollab/agent process
  use <hub_spawn name="type">task</hub_spawn> to spawn agents instead
