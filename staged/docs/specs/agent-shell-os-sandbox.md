# Agent shell OS sandbox

Issue: #1037  
Status: Implemented  
Owner: Kollab agent runtime

## Problem

An agent's terminal shell runs with the Kollab process user's filesystem and
network access. `trust_all` removes the approval prompt, so prompt-injected text
can use shell commands to read credentials or modify files outside the run's
folder. File-tool policies do not constrain arbitrary child processes.

## Goal and non-goals

The sandbox is opt-in: `tools.agent_shell_sandbox.enabled` defaults to `false`,
and a session in Trust All always runs without it (#1947). With defaults an
agent shell runs as the owner, as it did before 0.25. When the owner turns the
sandbox on, every agent terminal shell is confined by the operating system to read-only host
files, with write access limited to its run folder and, on macOS, its own
private temp folder. Credential directories are
hidden. Network access is disabled by default and can be enabled by the owner.
Linux uses bubblewrap and macOS uses Seatbelt. If the platform's enforcement
mechanism is unavailable, the shell fails closed. Other shell entry points such
as the owner's `!` command are outside this contract.

## What people see

The background terminal session list and `terminal-status` report
`OS sandbox: active` and whether network access is on or off. A shell that
cannot start its sandbox reports that the OS sandbox is unavailable and does
not execute the requested command.

## Contract

- Owner: `packages/kollabor-agent/src/kollabor_agent/shell_executor.py` applies
  the OS policy to the process before executing shell text or argv.
- Linux: bubblewrap mounts the host read-only, makes the run folder writable,
  hides the run folder's sibling folders, masks credential stores (also the
  ones inside the run folder, such as under a home run folder, #1918) and
  optionally unshares the network namespace.
- macOS: Seatbelt allows reads, restricts writes to the run folder and one
  private temp folder per command (the shell's `TMPDIR`, and zsh's
  `TMPPREFIX`; no other sandbox can read or write it, and it is removed when
  the command ends), denies reading and writing credential stores even when the run
  folder contains them, and optionally denies network operations. It allows
  what a shell needs to run at all: a named list of hardware and OS values
  (`sysctl-read`, never the whole tree), writing to `/dev/null`, and starting,
  inspecting and signalling processes inside the same sandbox only. Processes
  outside the sandbox cannot be inspected or signalled (#1915).
- macOS refuses a run folder that is the disk root, a top-level folder, a
  folder that contains the home folder, or a credential store.
- macOS limits, by design of path rules: a hard link that already exists inside
  the run folder and points at a credential file is not protected. A background
  session's temp folder lives until Kollab exits; after a crash the next Kollab
  process removes it. `GIT_CONFIG_GLOBAL` points at `/dev/null`
  so git runs without opening the hidden `~/.gitconfig`; as on Linux, git then
  has no global identity, so a commit needs the repository's own `user.name`
  and `user.email`.
- `tools.agent_shell_sandbox.enabled` defaults to `false`. The sandbox applies
  only when it is `true` and the session is not in Trust All; both are read for
  each command (#1947).
- `tools.agent_shell_sandbox.network` defaults to `false`.
- Background terminal session records include the active sandbox and network
  state so terminal session listings can display the policy.

## Scenarios

- If an agent reads `~/.kollab/engine.token`, then the OS denies the read.
- If an agent reads `~/.ssh/id_*` or a configured credential store, then the OS
  denies the read.
- If an agent writes inside its run folder, then the write succeeds.
- If an agent writes elsewhere, then the OS denies the write.
- If network access is disabled, then the shell cannot connect to a network
  service; when enabled, network access remains available.
- If bubblewrap or Seatbelt cannot enforce the sandbox, then no shell command is
  executed and the run status reports the sandbox as unavailable.

## Failure modes

- Missing bubblewrap: refuse launch and explain the required Linux dependency.
- Bubblewrap cannot create namespaces: refuse launch; never fall back to an
  unrestricted shell.
- Missing Seatbelt launcher: refuse launch; never fall back to an unrestricted
  shell.
- Unsupported platform: refuse launch because no OS sandbox is implemented.
- Missing run folder: refuse launch instead of granting a broader writable root.
- Linux credential symlink inside a home run folder that resolves outside the
  folder: refuse launch rather than leave the target readable.
- Malformed sandbox configuration: use network disabled and keep confinement.
- Repeated shell launch: each process receives the same independent policy.

## Decisions

- Use the native OS sandbox boundary rather than shell-text checks because
  arbitrary programs and nested shells can bypass command parsing.
- Default network access to off inside the sandbox; owners can enable
  it with `tools.agent_shell_sandbox.network`.
- Ship the sandbox off by default (#1947): with it on, everyday agent work
  (GitHub, network, `git commit`, package installs) fails and nothing lets the
  owner allow one command. It returns as a default once owners have a way to
  set up permissions.
- Use the terminal tool's resolved working directory as the run folder.
- Keep the owner-interactive `!` command outside this feature's scope.

## Test plan

- Add user-visible ShellExecutor tests that verify secret reads and outside
  writes fail while run-folder writes work.
- Run the confinement tests explicitly under bash, zsh, and sh. A test fails if
  the platform sandbox cannot start; Linux CI installs bubblewrap and probes
  its user namespace before running the tests.
- Run the same tests on a required macOS CI job using Seatbelt. On macOS, test
  the promised write restriction and credential-store denial without assuming
  Seatbelt hides ordinary host files.
- Before desktop artifacts can be published, run `echo hi` and `git status`
  through the staged packaged runtime with the OS sandbox enabled on Linux and
  both macOS architectures.
- Verify network denial and the fail-closed error path using the OS launcher.
- Verify Linux and macOS launch policies, the network setting, and terminal
  session list state.

## Docs and changelog fragment

- Update `docs/features/tools/built-in-tools.md`.
- Add `changes/1037.security.md`.

## Open questions

None.
