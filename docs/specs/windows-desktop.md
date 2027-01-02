# Windows desktop (issue #268)

Status: the installer ships with every release; the rest of the runtime port is open. On windows-latest the
`windows-smoke` workflow installs the workspace, imports every module whose
optional packages are installed, and runs the agent smoke (`--agent-smoke`
against the venv `kollab.exe`): a detached agent starts, shows online in
`--hub status` and stops; and an engine session opens, returns its state and
closes (`scripts/engine_smoke.py`). The packaged binary and the
installed app run on windows-latest in `desktop-windows`
(`.github/workflows/binaries.yml`), which ships the installer with every release.

## What blocks Windows

Found by reading the code at `release/0.18.0`, not by running it on Windows: an
AST scan of the 566 Python files under `kollabor/`, `plugins/` and
`packages/*/src` for Unix-only stdlib modules and calls; a walk of each smoke
import's module-level import closure; the 72 runtime packages of `uv.lock`
checked for Windows wheels; and `pex==2.103.4`'s scie code. Line numbers are at
that commit; the function names are the stable handle.

### Runtime binary (the scie): feasible

| Question | Finding |
| --- | --- |
| Can pex build a Windows scie? | Yes. `pex --scie-platform` lists `windows-x86_64`; with `--scie-name-style platform-file-suffix` the file is `kollab-windows-x86_64.exe` (`pex/scie/science.py`, `qualified_binary_name`), and `--scie-hash sha256` writes `<file>.sha256` beside it. |
| Did our script allow it? | No. `scripts/build_binary.py:platform_name()` accepted only Darwin and Linux (`no kollab binary for Windows AMD64`). Fixed here, with `binary_filename()` for the `.exe`. |
| Do the dependencies resolve? | Yes. All 72 runtime packages in `uv.lock` ship a `win_amd64` or `none-any` wheel; none is sdist-only. `colorama`, `pywin32-ctypes` and `pywin32` arrive by `sys_platform == 'win32'` markers. |
| Does the scie launch? | Only when pex 2.98.2 builds it. pex 2.98.3 and later carry scie-jump 1.13.0, whose first launch on Windows fails reading back its `configure` env file (`invalid type: string "C:\\...", expected a borrowed string`, Binaries run 40969272150). `scripts/build_binary.py` and `scripts/desktop_release.py` pin 2.98.2 on Windows only; elsewhere they keep 2.103.4, since 2.98.3 made `--venv` scies survive a deleted `PEX_ROOT` cache (pex#3226). |
| Does the smoke import? | Not yet. On the runner (Binaries run 40971899270) `kollab --version` stops in `kollabor_cli_main.cli_main`, which imports `plugins/hub/halt_runtime.py` before anything else, and that module imports `fcntl` when it loads. The scan below missed it because that import sits inside `cli_main`. Otherwise: no Unix-only module is reachable by module-level imports from `kollabor_cli_main`, `kollabor.application`, `kollabor_engine`, `kollabor_webui`, `kollabor_voice` or `plugins`, the imports `build_binary.smoke` checks. The hub plugin is not among them (below). |
| `--web-ui` start-up | `kollabor/cli.py` (`--web-ui` handler, about lines 2312-2330) starts the engine as `sys.executable -m kollabor_engine serve` and the UI as `sys.executable -c "from kollabor_webui import main; main()"`. In a scie `sys.executable` is the pex venv's interpreter, so the re-exec contract holds. `kollabor/binary.py:running_binary()` (`SCIE` plus `PEX-INFO` in `sys.prefix`) is platform neutral; `app_launcher()` is only the macOS unpacked-runtime marker. No change needed. |
| Desktop browser tab | `kollabor_webui.main()` (`packages/kollabor-webui/src/kollabor_webui/__init__.py`, `open_browser_delayed`) always calls `webbrowser.open`. The desktop set `BROWSER=true` to silence it; Windows has no `true`, so Python fell through to the default browser. Done: the desktop sets `KOLLAB_WEBUI_NO_BROWSER=1` (port item 7). |

### Agent runtime: blocked, needs a real port

The web UI starts an agent by running `kollab --detached` and talking to it over
a Unix socket (`DaemonPool.spawn`, `packages/kollabor-engine/.../daemon_pool.py`
about lines 550-640). Every step below fails or does not exist on native
Windows.

| # | Blocker | Where | Why it fails |
| --- | --- | --- | --- |
| 1 | Detached start forks | `kollabor/cli.py:cli_main` (`--detached` branch, `os.fork` about 2604, `os.setsid` 2612); `kollabor/daemon.py:fork_daemon` (58, 71, 82), `stop_daemon` (192-198, `os.WNOHANG`, `signal.SIGKILL`), `_wait_for_ready` (246). `_should_use_daemon()` (2408) sends every interactive launch down this path. | [`os.fork` and `os.setsid` are POSIX-only](https://docs.python.org/3.14/library/os.html#os.fork): `AttributeError` before the agent exists. `Popen(start_new_session=True)` in `DaemonPool.spawn` is ignored on Windows. |
| 2 | Local IPC is AF_UNIX | Servers: `plugins/hub/messenger.py:AgentSocketServer.start` (450, `asyncio.start_unix_server`), `plugins/hub/network_attach.py` (210), `packages/kollabor-voice/.../service.py:VoiceService.start` (121), `plugins/deep_thought/socket_server.py` (70). Clients: `packages/kollabor-rpc/.../transport.py:open_unix_connection_with_large_buffer` (41, `create_unix_connection`), `plugins/hub/messenger.py:_open` (2372), `kollabor/application.py:_initialize_attach_proxy` (2150), `kollabor/attach_client.py:AttachClient.run` (105), `kollabor/mcp_hub.py` (39, 60), `plugins/hub/presence.py:_socket_responds_async` (352), `packages/kollabor-engine/.../hub_bridge.py:_query_socket_path` (307), voice `client.py` (29). | [Windows event loops do not implement `create_unix_connection` or `create_unix_server`](https://docs.python.org/3.14/library/asyncio-platforms.html#windows); `AF_UNIX` sockets are a Unix family. `presence.py:19` and `local_directory.py:173` hard-code `/tmp/kollabor-hub`, `hub_bridge.py:242` globs it. |
| 3 | `fcntl` imported at module level | Hub: `plugins/hub/coordinator.py:3`, `messaging_bridge.py:29`, `task_ledger.py:22` (all reached from `plugins/hub/plugin.py` by plain imports), `dns/discovery_publish.py`, `dns/discovery_store.py`, `dns/service_locator.py`, `dns/storage.py`, `relay_owner.py`, `relay_runtime.py`, `relay_selfhost.py`. Voice: `packages/kollabor-voice/.../bootstrap.py:6`, `service.py:11`. Call time: `kollabor_voice/classifiers.py:101`. | [`fcntl` is Unix-only](https://docs.python.org/3.14/library/fcntl.html): the hub plugin fails to import. Election (`coordinator.py`), poll ownership (`messaging_bridge.py`) and ledger serialisation (`task_ledger.py`) all rest on `flock`. Modules that already guard the import (`token_storage.py`, `provisioned_state.py`, `sidebar_order.py`, `dns/private_directory.py`, `enrollment_*.py`) run without their lock on Windows, a silent weakening to review. |
| 4 | `os.getuid()` | 40 calls in 15 files, among them `plugins/hub/messenger.py` (3), `local_directory.py` (3), `relay_runtime.py` (6), `relay_owner.py` (4), `relay_conversations.py` (4), `secure_session.py`, `device_record.py`, `enrollment_recovery.py`, `enrollment_delegations.py`, `presence.py`, `kollabor_config/provisioned_state.py`, `kollabor_ai/conversation_logger.py`. | Missing on Windows: `AttributeError` at call time, mostly in the socket owner checks of blocker 2. |
| 5 | Signals and process groups | `os.killpg` / `os.getpgid` / `signal.SIGKILL` in `kollabor_agent/process_manager.py:SubprocessStrategy.kill` (365-376), `shell_executor.py:_kill_unix_process_group` (375-383), `plugins/terminal_plugin.py:_kill_process` (583-594), `plugins/hub/plugin.py:_hard_kill_agent` (12804), `DaemonHandle.close` (`daemon_pool.py:446`), `plugins/hub/presence.py:pid_alive` (110, `os.WNOHANG`). `loop.add_signal_handler` in `kollabor_voice/service.py:serve` (942), `plugins/hub/relay_runtime.py` (810, 908), `relay_selfhost.py` (470). | No process groups or `SIGKILL` on Windows, and `ProactorEventLoop` has no `add_signal_handler`. |
| 6 | POSIX shell for agent tools | `kollabor_agent/shell_executor.py` (284, `SHELL` or `/bin/sh`), `shell_utils.py:55` (`/bin/bash`), `kollabor_ai/prompt_renderer.py` (944, `["/bin/sh", "-c"]`), `kollabor/llm/acp_bridge.py` (121, 220), `plugins/terminal_plugin.py` (280-290, 773; tmux). | A product decision first: Git Bash, PowerShell or WSL for agent tools. tmux has no Windows build. |
| 7 | Desktop browser tab | See the table above. | Done: `KOLLAB_WEBUI_NO_BROWSER=1` skips the tab on every platform. |

Not blockers for the desktop: the TUI's `termios`/`tty` imports are guarded in
`terminal_state.py`, `inline_editor_service.py`, `fullscreen/renderer.py` and
`commands/mcp_command.py`. `kollabor/attach_client.py` imports them unguarded,
but no module-level import chain from the smoke imports reaches it. The
self-host relay (`plugins/hub/relay_service.py`: `grp`, `resource`, `chown`) is a
Linux and macOS server and stays out of scope.

### Desktop shell (`desktop/src-tauri/src/main.rs`): done here, unverified

Before this change the file did not compile for Windows (`pre_exec`/`setsid`,
`libc::waitid`, `killpg`, `tokio::signal::unix`; `libc` is a Unix-only
dependency). Now:

| Piece | Windows behaviour |
| --- | --- |
| `bundled_kollab` / `windows_bundled_kollab` | `runtime\kollab.exe` beside `kollab-desktop.exe`, where NSIS puts the staged resource. |
| `installed_kollab` | `where.exe kollab.exe` (a GUI app gets the user's PATH from Explorer), then `~\.local\bin\kollab.exe`. |
| `spawn_webui` | `CREATE_NO_WINDOW`; working directory `%USERPROFILE%`; stdin is a pipe and `KOLLAB_STOP_ON_STDIN_EOF=1` is set, so closing stdin asks the runtime to stop. |
| `child_exited`, `stop_child` | `Child::try_wait` (the open handle keeps the id from naming another process). Stop closes the runtime's stdin; `kollab --web-ui` then stops its UI server and engine with Ctrl+Break, each in its own process group, and exits. After 10 s, `taskkill /PID n /T /F` is the fallback, then a wait of up to 5 s. |
| `quit_on_signals` | `tokio::signal::ctrl_c`. |
| `STATUS_PAGE`, `allowed_in_window` | WebView2 serves the app's files from `http://tauri.localhost/`, not `tauri://localhost/`. |
| `windows_subsystem = "windows"` | A release build opens no console window. |
| Tests | The `kernel_*` process-group tests, the `/proc` parser test and `kollab_version_reads_the_last_word` are `cfg(unix)`; the Windows lookup test is portable and runs on every host. |

## What ships

- **Installer**: NSIS (`Kollab_X.Y.Z_x64-setup.exe`), per-user (`installMode: currentUser`, no administrator prompt), not MSI: one file, no WiX download, no elevation. Released as `kollab-desktop-windows-x86_64-X.Y.Z-setup.exe` plus `.sha256`. The WebView2 bootstrapper is Tauri's default.
- **Runtime**: the verified scie stays opaque, as on Linux. `desktop_release.py stage --platform windows-x86_64` copies it to `binaries/kollab-x86_64-pc-windows-msvc.exe` and maps it to `runtime/kollab.exe` in the generated `tauri.release.json`. Nothing on Windows rewrites or signs it. It is not a release asset: `install.sh` and `/upgrade` know no Windows binary.
- **Unsigned**: SmartScreen says "Windows protected your PC"; More info, then Run anyway. Documented in `desktop/README.md`. Authenticode signing follows later, as the Apple helper did in #197.
- **Triggers**: `binaries.yml` runs only from `publish.yml` on a `v*` tag or by hand (`workflow_dispatch`), never on a pull request. `desktop-windows` adds no PR check.

### The gate: no installer for a runtime that cannot run agents

`desktop-windows` builds the scie, then runs `python scripts/build_binary.py
--agent-smoke dist/bin/kollab-windows-x86_64.exe`: with a throwaway home and
folder, a detached agent must start, show online in `kollab --hub status`, and
stop. That is native daemon start plus local IPC (blockers 1 to 5), no provider
and no model turn. It passes on windows-latest (binaries run 41102797314); a failure shows the
runtime's own error in the job log.

After staging, the job also runs `scripts/desktop_agent_shell_smoke.py
--no-sandbox` against the packaged runtime to check `echo hi` and `git status`.
Windows has no agent shell OS sandbox implementation, so this packaging smoke
checks command execution only; sandbox enforcement remains covered on Linux and
macOS.

The packaging steps still run after a failed gate, so the Tauri Windows build,
the NSIS installer and the installed-app smoke (`scripts/check_desktop_package_windows.py`:
silent install, launch against an isolated fixture web UI, render, close to the
tray, second launch) are checked meanwhile. The installer then goes only to the
non-release artifact `windows-desktop-unverified`; the job fails with "the
installer is not released", and the release artifact `kollab-desktop-windows-x86_64`
is uploaded only when every step, the gate included, passed.

`desktop-windows` runs for every release tag (through `publish.yml`) and on a
manual run, like `desktop` and `desktop-linux`, and `release-manifest` needs it:
a failed gate fails the job, so the release does not publish. Both workflows run
`desktop_release.py verify --windows required`, so a release without the
installer pair, with half of it, or with a changed installer fails. Without the
flag (a manual `verify`) the pair stays optional, but never half there.

### Promotion

Done. Binaries run 41102797314 (a manual run) passed `desktop-windows`, agent
check included, so the job lost its `if: github.event_name ==
'workflow_dispatch'` and its `continue-on-error`, `release-manifest` needs it,
and `binaries.yml` and `publish.yml` pass `--windows required`. The manifest is
22 files and eleven checksum pairs, and `publish.yml` adds the SmartScreen note
to the release notes.

## Port work (follow-up, in order)

### Project state after the Windows path encoding change

The previous encoder could produce a drive-relative name such as `D:_work_demo`.
The current encoder uses a safe directory name such as `D_work_demo`, but either
name can describe more than one workspace. For a new project, Kollab creates
the state directory and atomically records its exact project path. A marked
directory is reused only for that project. When the name already belongs to
another project, as with `C:\work\a_b` and `C:\work\a\b`, the second project
gets a directory of its own, `project-` and a hash of its path, and keeps it.
Kollab does not move or merge old and current directories. If an existing
directory has no trustworthy ownership marker, if a marker is unreadable, or if
both locations exist, Kollab stops with an error rather than guessing. This also applies to
headless starts. Simultaneous starts wait briefly for an in-progress ownership
marker; an abandoned or unowned directory still requires an explicit choice.

Close older Kollab instances before opening a project after the update. An older
process does not honor the ownership marker and could create or write its old
drive-relative state location after the updated process checks for it.

After inspecting the directories and deciding which project state to use, set
both environment variables for the Kollab process to the project's absolute
path and the chosen existing state directory's absolute path:

```powershell
$env:KOLLAB_PROJECT_DATA_PROJECT = 'C:\work\demo'
$env:KOLLAB_PROJECT_DATA_DIR = 'C:\Users\me\.kollab\projects\_work_demo'
kollab
```

The selection applies only to that project, and must be supplied again on later
starts that use the unmarked directory. Keep both directories until their
contents have been reviewed and backed up; the selection does not reconcile
them. A fresh cross-drive project with no old state uses its new directory.
For an old cross-drive project, the old location depended on the process's
then-current directory on that drive. Kollab checks the current drive-relative
resolution, the project directory, and the drive root; another historical
directory cannot be inferred or found without a search. If saved state is
missing, locate it on that drive and select it explicitly. An existing unmarked
directory is reported for inspection instead of being adopted automatically.

Very old nested vaults used the same drive-relative encoding. On a cross-drive
project the old name could drop the identity's parent path, so even a discovered
nested vault is ambiguous. To use an inspected existing nested vault directory,
set `KOLLAB_VAULT_DATA_PROJECT`, `KOLLAB_VAULT_DATA_IDENTITY`, and
`KOLLAB_VAULT_DATA_DIR` for that process. If flat and nested vault records both
exist, Kollab reports the conflict. Inspect and back up both, then use that
same selection to name the directory containing the desired records: the
identity directory for the flat record, or the nested directory for the older
record. Unset these variables for subsequent sessions that do not need the choice.

The upgrade smoke in `windows-smoke` seeds old-format state into isolated homes
and exercises the live startup and readers. A physical Windows/macOS network
is a separate verification.

1. **Detached start without fork.** `kollab --detached` is done (`daemon.spawn_detached_child`, through
   `proc_ctl.start_child`; proven by the agent smoke). Still forking: `fork_daemon`, the attached
   window's own daemon, and its ready pipe; on Windows a bare `kollab` skips it and runs in-process
   like `--no-daemon` (`_should_use_daemon`). The engine starts its session daemons through
   `proc_ctl.start_child` too (proven by the engine smoke). A Windows branch in `cli_main` and `kollabor/daemon.py`: start the agent as a `subprocess` with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`, own readiness through `_wait_for_ready`, and make `stop_daemon` and `DaemonHandle.close` use `TerminateProcess`.
2. **A local IPC transport.** The hub's agent sockets are done: on Windows `AgentSocketServer` serves
   and its clients connect through `kollabor_config.local_ipc` (loopback TCP behind an endpoint file
   at the same path, under `~/.kollab/hub-sockets`). The engine's daemon connection
   (`daemon_pool`) and its hub queries (`hub_bridge`) use it too, and so do the attached window
   (`application.py`, `attach_client.py`), the hub client (`state/hub_client.py`), the MCP hub
   calls (`mcp_hub.py`), presence's socket probes, Deep Thought's child streams and
   `network_attach`'s channel sockets (their tests run on Windows CI). Still AF_UNIX: voice, the halt
   runtime and its waiter's status socket (`hub_bridge.waiter_line`) and the relay's owner socket. One abstraction under `kollabor_rpc` and `plugins/hub/messenger.py` for the sites in blocker 2: named pipes (`\\.\pipe\kollabor-hub-<hash>-<name>`, `ProactorEventLoop` pipe server and client) or loopback TCP with a per-agent token. Keep framing (`LOCAL_MAX_LINE_BYTES`, `LARGE_BUFFER_LIMIT`) and the owner-only access the Unix sockets get from the filesystem. Replace the `/tmp/kollabor-hub` constants with a per-user directory. Design: `local_ipc` in `docs/specs/windows-platform-helpers.md`.
3. **One file-lock helper.** Done. `kollabor_config.file_lock` (`lock`, `try_lock`, `unlock`, `locked_file`) keeps `flock` semantics on both platforms, and its tests run on a Windows runner (`.github/workflows/windows-locks.yml`, #414).
   - Every lock in the hub plugin's coordinator, Telegram bridge, task ledger, service locator, private directory and enrollment, and in the engine's handover, MCP settings, sidebar order and PhoneLink, goes through it.
   - The kill switch (`halt_runtime.py`, #423) and the relay and dns files (`relay_owner.py`, `relay_runtime.py`, `relay_selfhost.py`, `dns/storage.py`, `dns/discovery_store.py`, `dns/discovery_publish.py`, #424) lock through `plugins/hub/file_lock.py`, a stdlib-only copy the headless relay ships. `tests/unit/test_hub_file_lock.py` keeps it byte-identical and keeps `fcntl` out of those seven files. The kill switch module loads on Windows (`windows-locks.yml` imports it).
   - `kollabor_voice` (`bootstrap.py`, `service.py`, `classifiers.py`, `speech_settings.py`) locks through `kollabor_voice/file_lock.py`, a second stdlib-only copy, because the voice package does not depend on `kollabor-config`: it runs in its own voice runtime. `tests/unit/test_hub_file_lock.py` keeps both copies byte-identical and `fcntl` out of these four files.
   - `kollabor_ai/oauth/token_storage.py` locks through `try_lock`, and `kollabor-ai` now declares its `kollabor-config` dependency.
   - The Docker kill-switch harness (`tests/docker/kill_switch/`) has not been rerun since the lock swap. The kill switch's other Unix-only calls (`os.O_NOFOLLOW` in `_lock_fd`, `os.pwrite` in `HaltListener.take_lock`, AF_UNIX, `/bin/ps -U`, `killpg`) move to the helpers in `docs/specs/windows-platform-helpers.md`.
4. **`os.getuid()` and private files.** `current_user_id()` (Windows: the user SID) for the `os.getuid()` calls, and owner, DACL and no-follow checks for the owner and mode sites: `private_fs` in `docs/specs/windows-platform-helpers.md`. The kill switch uses `private_fs` (`ensure_private_dir`, `open_nofollow`, `owned_private`) for its private folder, `halt.lock` and `halt.json`, as does the relay state store; device records and enrollment state landed in #437. The #439 branch also applies these checks to the relay owner and secure-session TLS identity files. `scripts/windows_halt_smoke.py` tests a single-machine halt with a test-only rule bypass. `scripts/windows_relay_halt_smoke.py` tests two homes and a relay in separate installations and requires the second home to record the network halt. A physical mixed Windows and macOS network remains unverified.
5. **Signals and trees.** The engine's session stop is done: it asks the daemon to shut down over local IPC, then ends it and the processes it started (`DaemonHandle._stop_windows`, proven by the engine smoke). Background processes (`process_manager`) stop as a tree through `proc_ctl.kill_tree`, and the tool-shell liveness check (`shell_executor._group_alive`) uses `proc_ctl.pid_alive`, since `os.kill(pid, 0)` ends a process on Windows. Job Objects for agent and shell trees in place of `killpg`; `SIGKILL` becomes `TerminateProcess`; replace `add_signal_handler` with `signal.signal` or console control handlers. Design: `proc_ctl` in `docs/specs/windows-platform-helpers.md` (`pid_alive` replaces every `os.kill(pid, 0)` probe, which on Windows sends Ctrl+C). The kill switch is ported: on Windows its process readers use psutil (the caller chain, argv, environment and a same-user process table whose parent links skip reused pids), `halt.sock` and the waiter's status socket use `local_ipc`, the listener starts through `proc_ctl.start_child`, a halt ends agents through `proc_ctl.kill_tree`, and a halted launch runs its restart as a child (exec there starts a new process). `scripts/windows_halt_smoke.py` halts and resumes a real agent on the runner (`windows-smoke`).
6. **Agent shell.** Done: `kollabor_agent.shell_utils.agent_shell()` resolves the shell — `KOLLAB_SHELL` (absolute bash.exe/pwsh.exe/powershell.exe, never WSL's System32 bash.exe), Git Bash install folders, Git-on-PATH, PowerShell 7, Windows PowerShell 5.1; `shell_executor` spawns string commands through its argv with `CREATE_NO_WINDOW` and a PATH cleaned of relative entries, `/terminal` starts it and stops the tree with `proc_ctl.kill_tree`, the prompt's session block names the resolved shell and its rule line, and raw trenders run through Git Bash or render nothing under PowerShell. The permission patterns cover PowerShell and cmd syntax. `scripts/windows_shell_smoke.py` proves each row on `windows-smoke`. Design: this file's "Agent shell" issue and `docs/specs/windows-desktop.md` (#438). tmux features stay Unix-only.
7. **No browser tab.** Done: `kollabor_webui.main()` opens no tab when `KOLLAB_WEBUI_NO_BROWSER` is set, and the desktop sets it.
8. **Desktop.** Graceful stop done: the app starts the runtime with a stdin pipe and `KOLLAB_STOP_ON_STDIN_EOF=1`, Quit closes it, and `kollab --web-ui` stops its UI server and engine with Ctrl+Break (each in its own process group), so the engine runs its shutdown; `taskkill /T /F` after 10 s is the fallback. A second launch with `--quit` quits the running app, which `check_desktop_package_windows.py` uses for a clean Quit with no GUI automation. WebView2 raises `on_navigation` for the `kollab-desktop://` report (the smoke's render check). Open: a Windows updater (`updater.rs` is macOS only: the prompt offers the release page elsewhere).
9. Promoted (see Promotion): `--agent-smoke` passes on windows-latest. The Windows work still open is tracked in #438 (agent shell) and #439 (relay owner socket).

## Issue #268 acceptance, as of this change

| # | Item | State |
| --- | --- | --- |
| 1 | Document the blockers | Done (this file). |
| 2 | Packaged CLI and engine run on Windows x86_64 | The CLI binary passes `--agent-smoke` on windows-latest (binaries run 41052290042), and from the workspace venv a detached agent and an engine session run (`windows-smoke`). Port work 3 to 6 is still open: the voice lock, the network's private files, the kill switch, the agent shell. |
| 3 | NSIS/MSI in the tag-triggered workflow, checksums, manifest | Released: `desktop-windows` runs for every release tag, the gate passed (binaries run 41102797314), and both workflows verify the pair with `--windows required`. |
| 4 | CI smoke: install, launch, render, close and relaunch, clean quit | Install, launch, render, close to the tray and relaunch passed on windows-latest (binaries runs 41052290042 and 41055194942). Clean quit: a second launch with `--quit` ends the app, and the app's own runtime stops through its stdin with no runtime process left (port work 8). |
| 5 | Unsigned, SmartScreen notes | Done (`desktop/README.md`; `publish.yml` adds the SmartScreen note to the release notes). |
| 6 | Docs list Windows | Done (`desktop/README.md`, `docs/release-process.md`). |

## Not verified

The `windows-smoke` workflow runs on windows-latest from the workspace venv:
every module whose optional packages are installed imports (numpy and a2a are
not, so 8 modules are skipped), `--agent-smoke` passes against
`.venv\Scripts\kollab.exe`, and `scripts/engine_smoke.py` opens a session through
the engine, gets its state and closes it, leaving no process behind.
On failure the engine smoke reports filtered diagnostics followed by the last
40 unfiltered lines of each log, so stalled startup progress is visible.
The packaged binary, the Windows-gated Rust and the installed desktop app run
on windows-latest in `binaries.yml`; nothing has run on a person's Windows
machine yet.
