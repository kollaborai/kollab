# Pipe-mode per-run tool allowlist

Issue: #989  
Status: Implemented  
Owner: CLI and agent runtime

## Problem
Scripts cannot narrow the tools available to one pipe-mode run without creating
a separate agent bundle. The tool executor already enforces bundle scopes, but
the CLI has no per-run scope.

## Goal and non-goals
`kollab -p --tools file-read,terminal` limits tool execution and model-visible
tool schemas to the named registry tools. The option intersects with the active
agent bundle; it cannot add tools. `*` means all tools the bundle allows.
Interactive and detached invocations do not use this option. This does not add
new tools or change tool definitions.

## What people see
`--tools NAMES` appears in CLI help. Names are comma-separated registry names
used by `agent.json`. An unknown or empty name produces an argument error and a
non-zero exit before application startup or any model request. Passing the
option outside pipe mode is an argument error.

## Contract
`kollabor/cli.py` parses and validates the list using the tool registry.
`TerminalLLMChat.start_pipe_mode` installs it after LLM core initialization and
before hooks or provider requests. `ToolExecutor` checks it at call time, while
`MCPIntegration` uses the intersection when preparing native tool schemas.
The original bundle scope remains separately enforced.

## Scenarios
- If a pipe run allows `file-read` and the bundle allows `file-edit`, then
  `file-edit` is neither advertised nor executable.
- If a pipe run allows `file-edit` and the bundle only allows `file-read`, then
  `file-edit` remains unavailable.
- If the pipe run allows `*`, then all tools permitted by the bundle remain
  available.
- If the list contains an unknown name, then argument parsing exits non-zero
  before constructing the application.
- If `--tools` is passed in interactive mode, then argument validation reports
  that pipe mode is required.

## Failure modes
- Empty list entries are rejected with an argument error.
- Unknown names are rejected with the offending names in the message.
- A bundle with no explicit scope is narrowed to the requested list.
- A bundle with an explicit scope remains the upper bound.
- An attempted out-of-scope call is rejected by the executor.
- Native schema refresh failure is logged by the existing scope-change path;
  execution checks still reject denied calls.

## Decisions
- Reuse canonical registry names because those are the names bundle `tools`
  already accepts.
- Treat `*` as no additional restriction; the bundle scope still applies.
- Reject use outside pipe mode so the flag cannot silently look effective in
  interactive sessions.

## Test plan
Red-first unit coverage in `tests/unit/test_issue_989_pipe_tool_allowlist.py`
checks argument parsing, unknown-name errors, execution denial and schema
filtering. Existing pipe-mode tests remain applicable; no live provider is
needed.

## Docs and changelog fragment
Update `docs/features/pipe-mode.md`; add
`changes/989.added.md`.

## Open questions
None.
