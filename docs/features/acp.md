# ACP agents

Kollab can run an ACP harness as a Hub agent and expose a Kollab daemon to an
ACP client. The built-in ACP profiles are `claude-code` and `codex-cli`; their
commands and pinned adapter install guidance are defined in
[`acp-bridge.md`](../specs/acp-bridge.md). User-defined ACP profiles can run a
configured command, but their support and qualification depend on that command
and version.

If a built-in adapter is missing when selecting a model, the current model stays
active. Open Settings > Providers, choose the provider, and press Check Connection,
then Install to download its adapter. If Node.js is unavailable, Kollab also
installs a private runtime for its own use. Installation failures are shown there
and can be retried.

When a current Claude Code or Codex CLI is already installed, Kollab skips the
adapter's bundled CLI download. If that CLI is removed or becomes too old,
Check Connection offers to install the full adapter with its bundled CLI.

## Qualification status (2026-10-18)

Qualification applies to the adapter and harness versions that were exercised.
The recorded Claude resume run used Claude adapter 0.89.0 with Claude CLI
2.1.302. After a normal stop and restart on the same host, the adapter resumed
the original vendor session and recalled its context. This proves same-host
continuity for that pinned run; cross-device vendor continuity is not established,
nor is continuity across all adapter versions. The earlier 2026-10-14
restore observation in the qualification record saw vendor IDs rotate during a
different fallback path. The later run and its limits are documented in the
[`phase-one evidence`](../specs/acp-bridge-phase1.md#claude-vendor-session-continuity-after-restore-2026-10-18).

Antigravity CLI is not a built-in profile. Its ACP server can be launched with
`agy acp` in a custom profile, but positive Antigravity support has not been
qualified. The recorded Gemini CLI (since replaced by Antigravity CLI, #2163)
evidence covers missing-auth rejection and clean shutdown; those results do not
qualify Antigravity CLI, and its
supported-auth positive qualification remains open. See the
[`qualification gates`](../specs/acp-bridge.md#9-build-order-and-proof) and the
[`phase-one evidence`](../specs/acp-bridge-phase1.md).

## Run a harness on the Hub

Install the harness, log in on this device, and install its ACP adapter using
the pinned guidance shown by `/llm`. Built-in profiles are `claude-code`
and `codex-cli`. Concurrent requests for the same managed adapter wait for
the current installation and reuse its executable. A failed installation can be
retried; different adapters can install independently.
The engine also supports requesting a built-in adapter install on the agent's
computer when open trust and remote editing are enabled there. It reports
installation progress and failure for a remote client; the remote screen is
being delivered separately.

```sh
kollab --as claude --llm claude-code --detached
kollab --attach claude
```

The related in-app overview is **Learn > Provider profiles** (topic ID
`profiles`; route `/learn?topic=profiles`).

The qualification snapshot above summarizes the dated runs. It is evidence for
the recorded adapter versions, not a live provider test or a claim about every
user-defined ACP command.

The harness owns its model, login, tools and context. Kollab owns the Hub name,
windows, transcript, permission UI and routing. Provider API keys are stripped
from the child environment unless the portable profile explicitly lists them
in `pass_env`. Executables are resolved independently on each device. For
cleanup, each adapter also receives a fresh random owner marker; shutdown can
recover same-user descendants that call `setsid` before tree tracking sees them,
then rechecks their PID and birth identity before signalling. This is process
tracking, not OS containment: a child that removes the marker, changes user, or
cannot be inspected can escape recovery.

Custom profile example:

```json
{"provider":"acp","command":["my-agent","--acp"],"pass_env":[]}
```

The harness receives `kollab mcp hub` as a stdio MCP server. Its tools are
`hub_status`, `hub_agents`, `hub_msg`, `hub_ask`, `hub_spawn`, `task_checkpoint`
and `task_complete`. A harness cannot run Kollab's XML tool tags, so Hub task
reminders name the two task tools instead of the `<task_checkpoint>` tags.
Incoming requests carry an owned thread; their final answer is returned automatically.
Replies and broadcasts do not get automatic replies. Steering is used only
when negotiated; otherwise follow-ups wait for a new turn.
Once a harness accepts steering, Kollab reports it as accepted even if recording
the input in conversation history fails. A history failure is logged; the input
may be missing from the conversation history.

You can upload images to a harness that advertises image input. If it does not,
Kollab refuses an image-bearing message with a short notice. ACP currently
accepts uploaded image data, not image URLs or provider-file references.

Approvals use the offered opaque option IDs. Reusable grants are scoped to
the structured operation, workspace and harness profile. A vendor's saved
approval remains the vendor's setting and cannot be undone by Kollab.

In web chat, harness tool cards show the tool's title and status. Edits with
diff content include Before and After views while the conversation is live.

## Send a message while the agent works

In the web UI, a message you send during a job goes to the agent at once when its harness takes messages mid-job
(Codex and Claude Code say they do). The job goes on. If the harness refuses the message or cannot take messages mid-job,
Kollab stops the job and starts your message next. **Send Now** also stops the job and starts your message. Slash commands
always wait for the job to end.

## Use Kollab from an ACP client

```sh
kollab acp
kollab acp --llm my-profile
kollab acp --attach lapis
```

Example Zed configuration:

```json
{"agent_servers":{"kollab":{"type":"custom","command":"kollab","args":["acp","--attach","lapis"]}}}
```

An owned session starts a headless Kollab daemon in the client's folder. EOF
stops that daemon. An attached session requires one matching local agent and
folder; EOF detaches and leaves that agent running. A client's cancel targets
its own request, including while queued, rather than whichever turn the mesh
happens to be running.
Attached handles belong to one connection: a fresh connection opens a new
attached session instead of resuming the old handle. Owned sessions support
`session/resume`; attached sessions cannot be resumed by a different connection.

Owned sessions accept client stdio MCP servers and expose approval modes through
`session/set_config_option`. Attached sessions ignore those MCP servers and do
not expose a mode option. ACP v2 does not show turns started by the mesh outside
the client's prompt; Kollab's own windows continue to show them. Prompts
currently accept text.

`session/resume` with `replayFrom: {"type": "start"}` replays saved text,
thoughts and tool cards; ordinary `session/resume` restores context without
replay. Native file edits include diff cards for UTF-8 text files up to 256 KiB;
larger and binary files show their tool result.

## Model and effort picks

The picker can show a harness's model names while it is still learning effort
options. The running harness confirms a model and effort when you select them.

A model or effort pick belongs to the ACP session it was made in:

- A restart restores confirmed Model-panel picks ahead of ordinary profile
  defaults. An explicit loadout model or effort takes precedence over those
  saved picks without changing the saved file at launch.
- A named or default ACP loadout starts only when its requested model and
  effort are confirmed by the harness. Unsupported values, `temperature`,
  and `max_tokens` stop startup with an error; an unavailable old saved pick
  on its own remains a notice rather than a startup failure.
- The Session tab's effort applies only to that daemon. It survives a harness
  restart in that daemon and does not rewrite the shared Model-panel picks or
  change another daemon using the same profile.
- A restart into another profile does not apply the previous profile's picks.
  The new profile starts from its own loadout and its own saved picks.
- Selecting an ACP loadout inside the app applies its advertised model and
  effort through the active harness, then saves those confirmed picks like the
  Model panel. Unsupported model or effort values are refused.
- While an ACP profile or loadout change is running, competing changes are
  refused with a retry message. The new harness is ready only after its model
  and effort are applied; a refused or cancelled change restores the previous
  harness when one was active.
- Restart, resume and web history clear share that ownership. A competing
  change is refused before the conversation changes. If a reset or resume is
  interrupted after changing local state, the harness is stopped and the
  operation must be retried; local history may already have changed.
- After a model change, the effort you picked is re-applied. If the new model
  does not offer it, the highest effort the model offers is used, and a notice
  says so. If the harness refuses the effort, the notice says that instead.

For the implementation contract and qualification gates, see
[`../specs/acp-bridge.md`](../specs/acp-bridge.md).
The current evidence and open checks are recorded in
[`../specs/acp-bridge-phase1.md`](../specs/acp-bridge-phase1.md).

## Troubleshooting permission cards

The session log records each ACP permission card at INFO level using these shapes:

```text
ACP permission arrived id=<request-id> profile=<profile> kind=<tool-kind> options=<ordered-option-kinds> mode=<approval-mode>
ACP permission settled id=<request-id> path=<answer-path> option=<chosen-kind-or-none> waited_ms=<milliseconds>
```

The answer path identifies an existing grant, an automatic approval mode, a person,
a timeout, cancellation, a missing callback, or a malformed card. The lines omit
command text, file paths, file contents, and option labels.
