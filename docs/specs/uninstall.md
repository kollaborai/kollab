# Uninstall scripts

Issue: #2780  
Status: Implemented  
Owner: install and packaging  
Priority score: 3 x 1 x 3 / (1 + 1) = 4.5 | Blocks go-live: no

## Problem
Kollab ships an installer but no uninstaller. Kollab can live in up to eight places
(release binary, uv tool, pipx, pip, Homebrew, Kollab.app, the Linux .deb or AppImage,
the Windows NSIS installer), plus `kollab service` units, data folders and OS keyring
entries. Removing it by hand means knowing all of them. Measured on a maintainer Mac:
Kollab.app, a stale uv tool install and a source checkout, all at once.

## Goal and non-goals
Goal: one command per OS that finds every Kollab install and removes it, and keeps the
data unless asked to delete it.
Non-goals: removing a source checkout; removing project `.kollab/` folders (the script
cannot know every project); removing shared caches other tools also use (pex, scie,
Hugging Face); removing the Homebrew tap.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | | 3 | removes a real pain: today it is a scavenger hunt |
| Reach | | 1 | people uninstall rarely |
| Confidence | | 3 | asked for by the maintainer |
| Effort | | 1 | two scripts and a test file |
| Upkeep | | 1 | a new install method needs a new finder |

## User experience
1. Run `uninstall.sh` (curl | bash) or `uninstall.ps1` (irm | iex).
2. It prints "Left alone:" (data it keeps, source checkouts, a look-alike Kollab.app),
   then "Will remove:" with one line per process, service, install and (with `--purge`)
   data folder and keyring entry.
3. It asks `Continue? [y/N]` on the terminal. `--yes` skips the question; with no
   terminal and no `--yes` it refuses and changes nothing.
4. It removes each item, prints "Failed:" for any that did not go (exit 1), warns when
   a `kollab` is still on PATH, and ends with "Kollab is uninstalled."
Nothing found: "Nothing to remove: no Kollab install found." (exit 0).

## Surfaces
- `uninstall.sh` (macOS, Linux; bash), `uninstall.ps1` (Windows PowerShell 5.1 and 7),
  at the repo root beside `install.sh`; README "Uninstall" section.

## What people see
The plain-text lists above. No colors, so the output pastes cleanly into an issue.

## Contract
Order: services (a service manager restarts what it owns), then processes, then
installs, then data.

| What | macOS / Linux | Windows |
|---|---|---|
| Services | `~/Library/LaunchAgents/ai.kollabor.kollab-*.plist` (`launchctl bootout`); `/etc/systemd/system/kollab-*.service` (sudo) | N/A: `kollab service` has no Windows manager |
| Processes | program `kollab` / `kollab-desktop`, or Python running kollab's console script, `-m kollabor_*` or `-c from kollabor_*`. Never a command line that only mentions kollab. SIGTERM, 60 s, then SIGKILL | `kollab*.exe`, or `python*.exe` with the same arguments; `Stop-Process -Force` |
| Binary | `${KOLLAB_INSTALL_DIR:-~/.local/bin}/kollab` when it is a binary, not a symlink or script | N/A: no Windows binary is released |
| uv, pipx | `uv tool uninstall kollab`, `pipx uninstall kollab` | same |
| pip | `python3 -m pip uninstall -y kollab kollabor-*`; an editable install is reported and kept | `python` or `py` |
| README venv | `~/.local/share/kollab/venv` | N/A |
| Homebrew | `brew uninstall kollab` | N/A |
| Desktop app | `/Applications` and `~/Applications/Kollab.app` with bundle id `ai.kollabor.kollab`; the .deb owning `/usr/share/kollab/runtime/kollab` (`dpkg -r`, sudo); `[Kk]ollab*.AppImage` in `~/Applications`, `~/.local/bin`, `~/Downloads`, `~/Desktop` | the "Kollab" entry under the HKCU/HKLM Uninstall keys, run with `/S` |
| Data (`--purge`) | `~/.kollab`, `~/.kollab-dev`; macOS `~/Library/*/ai.kollabor.kollab*`; Linux XDG data, cache and config `ai.kollabor.kollab` | `%USERPROFILE%\.kollab`, `.kollab-dev`, `%APPDATA%` and `%LOCALAPPDATA%\ai.kollabor.kollab` |
| Keys (`--purge`) | Keychain services `kollab`, `kollab-dev` (`security delete-generic-password`); Secret Service (`secret-tool clear service ...`) | Credential Manager targets `kollab`, `<name>@kollab` and the `-dev` pair (`cmdkey /delete`) |

## Configuration
`KOLLAB_INSTALL_DIR` (same meaning as in `install.sh`). `KOLLAB_UNINSTALL_ROOT` prefixes
`/Applications` and `/etc` for tests.

## Packaging
N/A: the scripts are served from the repository like `install.sh`, not packaged.

## Security and privacy
It deletes only paths in the table. Data and keys go only with `--purge`, after the
list and the question. sudo is asked for by `sudo` itself, only for /etc units and the
.deb. `irm | iex` runs in the caller's session, so the script never calls `exit` there.

## Scenarios
Covered by `tests/unit/test_issue_2780_uninstall_scripts.py`: dry run, remove, purge,
no terminal, editable checkout, pip console script, process matching, macOS
service and app, Linux service, .deb and AppImage, and the three PowerShell cases.

## Failure modes
A failed step is listed under "Failed:" and the rest still run; exit 1. A process that
ignores SIGTERM for 60 s is killed. A keyring prompt (macOS may ask to allow
`security`) is the user's to answer.

## Decisions
- Stop every Kollab process, a source checkout's included: they hold the data open and
  rewrite it. The list shows them before anything happens.
- Scripts, not a `kollab uninstall` command: it must work when kollab is broken or
  half-removed.

## Build plan
Done in #2780.

## Test plan
The unit file above, with stubs for every external command. The PowerShell cases and
the real-process case carry `host_process_enumeration`, so they run in the guarded
CI/tests job (ubuntu runners have pwsh).

Live checks:
- Windows: `.github/workflows/uninstall-smoke.yml` installs Kollab with uv, pip and the
  released NSIS installer on a Windows runner, adds data and a Credential Manager entry,
  then runs `uninstall.ps1 -Yes -Purge` in Windows PowerShell 5.1 and checks every install
  is gone while a decoy credential and a decoy python process survive.
- Linux: a systemd container with the released .deb, the release binary from
  `install.sh` and a real `kollab service install`; `uninstall.sh --yes --purge` removed
  all of them and stopped the service.
- macOS: `uninstall.sh --dry-run` on a Mac with Kollab.app, a uv tool install and a
  source checkout.

## Measuring success
N/A: no telemetry; an uninstall report is an issue.

## Docs, site and changelog
README "Uninstall"; `changes/2780.added.md`. kollabor.ai can serve the scripts next to
its install command later.

## Open questions
None. Not yet run for real: the macOS removal (launchd unit, Kollab.app, keychain) and
Homebrew, which only run against stubs and a dry run.
