---
title: "Kollab Environment Variables"
created: 2026-04-21
modified: 2026-10-20
status: active
---
# Kollab Environment Variables

Complete reference for all `KOLLAB_*` environment variables read by the
app. Most users will never touch these — they exist for CI, multi-agent
deployments, security posture changes, and debugging.

See also:
- `docs/reference/commands.md` — CLI flags and slash commands
- `CLAUDE.md` — architecture and config system
- `docs/providers/` — provider-specific setup


## User-facing

Variables you might actually want to set.

### KOLLAB_RUNTIME_CHANNEL

Select the isolated `dev` runtime namespace for one launch. Source checkouts
and nightly `.dev` binaries select it automatically. Stable runtimes default
to their existing state paths.

```bash
KOLLAB_RUNTIME_CHANNEL=dev kollab
```

In a dev runtime, provider credentials must use the `KOLLAB_DEV_` prefix, such
as `KOLLAB_DEV_OPENAI_API_KEY`. Ordinary provider key variables are discarded
before the app and its child processes start.

### KOLLAB_COLOR_MODE

Terminal color mode override. Auto-detected by default.

Accepted values (case-insensitive):
- True color: `truecolor`, `24bit`, `true`
- 256 color: `256`, `256color`, `extended`
- 16 color: `16`, `basic`
- Monochrome: `none`, `off`, `no`

```bash
KOLLAB_COLOR_MODE=256 kollab
export KOLLAB_COLOR_MODE=truecolor
```

Use `none` on dumb terminals, `256` on Apple Terminal, `truecolor` on
modern terminals (iTerm2, Ghostty, etc). See CLAUDE.md → "Terminal Color
Support" for detection order.

### KOLLAB_SYSTEM_PROMPT

Override the system prompt with a literal string. Takes precedence over
`--system-prompt` flag, agent bundles, and config.

```bash
KOLLAB_SYSTEM_PROMPT="you are a terse bash expert" kollab
```

### KOLLAB_SYSTEM_PROMPT_FILE

Path to a system prompt file. Used if `KOLLAB_SYSTEM_PROMPT` is not set.

```bash
KOLLAB_SYSTEM_PROMPT_FILE=~/prompts/devops.md kollab
```

Priority: `--system-prompt` arg > `KOLLAB_SYSTEM_PROMPT` env > `KOLLAB_SYSTEM_PROMPT_FILE` env > agent bundle > built-in.

### KOLLAB_NO_AUTO_DETECT

Disable auto-detection of LLM provider from existing env vars
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, etc.).

```bash
KOLLAB_NO_AUTO_DETECT=1 kollab --llm my-custom-profile
```

Useful when you have both provider env vars set AND want to force a
specific named profile.

### KOLLAB_PROJECT_ROOT

Override the project root used for hub siloing and conversation storage.
Defaults to git root or cwd. Normally set by `--project` flag, but can be
set directly.

```bash
KOLLAB_PROJECT_ROOT=/path/to/project kollab
```

Path is encoded the same way as `~/.kollab/projects/<encoded-path>/`.

### KOLLAB_HUB_SOCKET_ROOT

Override the directory used for Hub sockets and POSIX live presence. Use the
same short absolute path for every process in a stack. An unset or empty value
uses the normal platform and runtime-channel default. On Windows, presence stays
in per-user state, so use a separate scratch HOME as well. On all platforms,
keep the stack's HOME and configuration isolated when testing: discovery also
reads older presence records from the configuration tree.

```bash
KOLLAB_HUB_SOCKET_ROOT=/tmp/my-test-hub kollab
```

### KOLLAB_HUB_PROJECT_SCOPED

Silo hub metadata and vaults under the current project instead of the
global `~/.kollab/hub/`. This is enabled by default. On POSIX, live
presence records and sockets use a separate project-hashed runtime directory
that is independent of `HOME`; Windows keeps presence in per-user state.

```bash
KOLLAB_HUB_PROJECT_SCOPED=1 kollab --agent coder --as lapis
```

Typically set automatically when running inside a project directory. Set
manually only when debugging or forcing behavior in a script.

Values: `1`, `true`, `yes`, `on` (truthy)

### KOLLAB_HUB_DISABLED

Disable the hub for one process without changing saved config. This also
skips daemon/attach auto-forking because daemon readiness uses the hub
socket. Use this when you want a plain single-process session.

```bash
KOLLAB_HUB_DISABLED=1 kollab
```

Alias: `KOLLAB_NO_HUB=1`.

Values: `1`, `true`, `yes`, `on` (truthy)


## Profile overrides

Kollab LLM profiles can be fully configured via environment variables.
Two patterns:

**Profile-specific** — targets one named profile:
```
KOLLAB_{PROFILE_NAME}_{FIELD}
```

**Global** — applies to the active profile:
```
KOLLAB_{FIELD}
```

Profile names are normalized: lowercased, non-alphanumeric → `_`, then
uppercased. Examples:
- `my-local-llm` → `KOLLAB_MY_LOCAL_LLM_*`
- `my.profile` → `KOLLAB_MY_PROFILE_*`
- `  fast  ` → `KOLLAB_FAST_*`

### Profile fields

| Field | Type | Description |
|-------|------|-------------|
| `API_KEY` | string | API key/token |
| `MODEL` | string | Model name (required for auto-created profiles) |
| `PROVIDER` | string | Provider type (default: `custom`) |
| `BASE_URL` | string | API endpoint URL |
| `MAX_TOKENS` | integer | Max response tokens |
| `TEMPERATURE` | float | Sampling temperature (0.0–2.0). Omitted for models that reject sampling params (`supports_sampling: false` in `bundles/data/models.json`) |
| `TIMEOUT` | integer | Request timeout in ms |
| `TOP_P` | float | Nucleus sampling (0.0–1.0). Omitted alongside `TEMPERATURE` for those models |
| `EFFORT` | string | Reasoning effort: `low`, `medium`, `high`, `xhigh`, `max`, `ultra`. Unset = the model's own default (nothing is sent) |
| `STREAMING` | bool | Enable streaming (`true`/`false`) |
| `SUPPORTS_TOOLS` | bool | Enable tool calling (`true`/`false`) |
| `DESCRIPTION` | string | Human-readable description |
| `AZURE_ENDPOINT` | string | Azure OpenAI resource URL. Unset = `BASE_URL`; `azure_openai` needs one of the two |
| `API_VERSION` | string | API version for `azure_openai` or `anthropic`. Unset = the provider's default |
| `DEPLOYMENT_ID` | string | Azure OpenAI deployment name. Unset = the model name |

### Examples

```bash
# Override the active profile's model globally
KOLLAB_MODEL=gpt-5.6-terra kollab

# Profile-specific: create a "fast" profile from env
export KOLLAB_FAST_PROVIDER=anthropic
export KOLLAB_FAST_MODEL=claude-haiku-4-5
export KOLLAB_FAST_API_KEY="<your-anthropic-api-key>"
kollab --llm fast

# Persist the auto-created profile to config
kollab --llm fast --save              # global
kollab --llm fast --save --local      # project-local
kollab --llm fast --default           # set startup default (global)
kollab --llm fast --default --local   # set startup default (project)

# Multiple fields at once
KOLLAB_MAX_TOKENS=8192 \
KOLLAB_TEMPERATURE=0.3 \
kollab
```

### Fallback chain

For any field, lookup order is:
1. `KOLLAB_{PROFILE}_{FIELD}` (profile-specific env)
2. `KOLLAB_{FIELD}` (global env)
3. Profile config value
4. Built-in default

### Provider-specific aliases

Some providers have legacy env var names that still work:

- `KOLLAB_CLAUDE_API_KEY`, `KOLLAB_CLAUDE_TOKEN` — Anthropic key
- `KOLLAB_API_KEY` — generic fallback

Auto-detected provider profiles can also read provider-native aliases:

| API key env var | Model env var | Notes |
|-----------------|---------------|-------|
| `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` | `ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL` | `ANTHROPIC_BASE_URL` overrides the Anthropic endpoint for compatible gateways |
| `OPENAI_API_KEY` | `OPENAI_MODEL` | |
| `AZURE_OPENAI_API_KEY` | `AZURE_OPENAI_MODEL` | requires `AZURE_OPENAI_ENDPOINT` |
| `GEMINI_API_KEY` | `GEMINI_MODEL` | |
| `OPENROUTER_API_KEY` | `OPENROUTER_MODEL` | |
| `XAI_API_KEY` | `XAI_MODEL` | |
| `ZAI_API_KEY` | `ZAI_MODEL` | native Z.AI OpenAI-compatible profile |
| `MOONSHOT_API_KEY` | `MOONSHOT_MODEL` | |

Example:

```bash
export OPENROUTER_API_KEY="<your-openrouter-api-key>"
export OPENROUTER_MODEL="deepseek/deepseek-v3.2"
kollab
```

Check `docs/providers/` for each provider's full env var list.


## Security-sensitive

Read these carefully. Setting them wrong weakens your security posture.

### KOLLAB_ALLOW_PLAINTEXT_KEYS

Store API keys as plaintext in `config.json` instead of the encrypted
keystore. Disables Tier 4 key protection.

```bash
KOLLAB_ALLOW_PLAINTEXT_KEYS=true kollab   # only for dev/CI
```

Only set this when:
- Running in a sandboxed CI environment
- The `keyring` library can't be installed
- You understand keys will be readable from disk

Never set this on a developer workstation or shared machine. Prefer
`pip install keyring` and let the OS keychain handle encryption.

### KOLLAB_NO_KEYRING

Never touch the OS keyring — no reads, no writes, no auto-migration of a
plaintext config key into it.

```bash
KOLLAB_NO_KEYRING=1 kollab
```

Set this for tests and headless runs. On macOS, every read or store of a
missing Keychain entry pops a system dialog, so booting the app with a key in
`config.json` prompts on every launch. The tmux harness
(`tests/tmux/lib/test_runner.sh`) exports it for every spec and shell step, and
it is off automatically under pytest (`PYTEST_CURRENT_TEST`) — a test run must
never prompt the developer.

With the keyring off, keys resolve from env vars and `config.json` as-is.

Storing *fails loudly* while off: `APIKeyManager.store_key()` raises
`KeyringDisabledError` rather than returning quietly, because callers treat a
successful store as permission to delete their plaintext copy. Migration then
falls through to the next storage tier, or leaves the key in `config.json`.

### KOLLAB_KEY_ENCRYPTION_PASSWORD

Password for the fernet-encrypted keystore (Tier 2 protection, used when
OS keychain is unavailable).

```bash
KOLLAB_KEY_ENCRYPTION_PASSWORD="<your-key-encryption-password>" kollab
```

If you lose this password after keys are encrypted, the only recovery is
deleting the keystore file and re-entering keys.

### KOLLAB_ALLOWED_API_HOSTS

Extend the built-in API host allowlist with additional hosts. Comma-
separated. This is an **addition** to the default list, not a replacement.

```bash
KOLLAB_ALLOWED_API_HOSTS="my-proxy.example.com,internal-llm.corp" kollab
```

Use when routing API calls through a corporate proxy or running a
self-hosted LLM behind a custom domain.

### KOLLAB_ENGINE_BYPASS_AUTH

**DANGEROUS.** Disables authentication on the kollabor-engine server.
Allows any local process (or network client if bound to non-localhost)
to connect without credentials.

```bash
KOLLAB_ENGINE_BYPASS_AUTH=1   # never in production
```

Set only in tests or trusted single-user dev loops. Never expose an
auth-bypassed engine to a network interface.

The engine rejects empty and non-ASCII bearer tokens. Generated engine tokens
are written atomically with owner-only file permissions.


## Hub bridge (Telegram)

Alternatives to interactive setup (`/hub bridge setup`).

### KOLLAB_HUB_BRIDGE_TOKEN

Telegram bot token from `@BotFather`.

### KOLLAB_HUB_BRIDGE_CHAT_ID

Telegram chat ID from `@userinfobot`.

```bash
export KOLLAB_HUB_BRIDGE_TOKEN="<your-telegram-bot-token>"
export KOLLAB_HUB_BRIDGE_CHAT_ID=-100123456789
kollab --agent koordinator
```

Interactive setup is easier for first-time use. Env vars make sense for
deployed/detached agents.


## Hub DNS (experimental)

### KOLLAB_WELL_KNOWN_RSYNC

Rsync destination for publishing the hub's `well-known/agent-keys` file
to an external server. When set, the coordinator syncs after every
update. When unset, publishing is skipped entirely.

Format: standard rsync destination string.

```bash
export KOLLAB_WELL_KNOWN_RSYNC="user@host:~/.kollab/hub/dns/well-known/"
```

Fire-and-forget: failures are logged but non-fatal. Experimental — the
DNS layer is still evolving and this var may be replaced or renamed.


## WebUI

These settings control the bundled browser UI served by `kollab --web-ui`.
The WebUI uses direct private binding and a same-host engine.

### KOLLAB_WEBUI_PORT

Port for the direct-bound `kollabor-webui` server. `kollab --web-ui` treats an
explicit value as fixed; when unset it uses 8080 for Stable or 8081 for Nightly
and tries up to 20 consecutive ports if the default is occupied. Direct
`kollabor-webui` launches use this port as-is.

Default: `8080` (Stable); `8081` (Nightly `kollab --web-ui`)

### KOLLAB_WEBUI_NO_BROWSER

Any non-empty value starts the WebUI without opening a browser tab. The
desktop app sets it, since its own window shows the UI.

Default: unset (a tab opens on `http://127.0.0.1:<port>`)

### KOLLAB_WEBUI_HOSTS

Comma-separated literal interface IPs to bind besides `127.0.0.1`, such as the
host's home-LAN address. Only loopback, RFC1918, IPv6 ULA, and
link-local IPs are accepted. Wildcard, unspecified, public, and hostname values
fail at startup; a private address not assigned to an active interface is
skipped with a warning. The WebUI trusts the exact CIDR assigned to each bound
interface; it does not trust arbitrary RFC1918 clients. Uvicorn forwarded-header
rewriting is disabled, forwarded client chains are rejected, and Host/Origin are
checked. This is direct private binding only; reverse proxies and public port
forwarding to the WebUI are not supported. Every allowed page can receive the
engine token, so bind only to networks you trust. Whenever a bound address is
not loopback, startup prints a warning that the UI is exposed beyond this
machine (#674); the desktop app shows the same warning in its window before
opening the UI.

Default: unset (127.0.0.1 only)

`kollab --web-ui --web-ui-hosts 192.168.1.20` is the per-launch equivalent and
overrides the shell's `KOLLAB_WEBUI_HOSTS` value for that launch. An explicitly
empty value (`--web-ui-hosts ""`) also overrides the environment, forcing
`127.0.0.1` only for that launch. The desktop app accepts the same
`--web-ui-hosts IP[,IP]` argument and forwards it to kollab.

### KOLLAB_ENGINE_URL

URL of the same-host `kollabor-engine` server that the WebUI connects to. The
engine must remain reachable over loopback; remote engine/proxy deployments are
not supported. PhoneLink relays paired phone requests through the WebUI and does
not expose the engine directly to the phone.

Default: `http://127.0.0.1:7433`

## Dev-only (not in pip package)

These packages are in the monorepo but not distributed via `pip install
kollab`. Only relevant if you're running from source with the full
workspace.


## Internal (do not set manually)

These are set by the app itself to coordinate daemon forking, IPC, and
spawn context. Setting them manually will confuse the runtime. Listed
here so you know to leave them alone.

| Variable | Purpose |
|----------|---------|
| `KOLLAB_DAEMON_PID` | PID of forked daemon — set by `--daemon` path |
| `KOLLAB_DAEMON_READY_FD` | Pipe FD for daemon-ready signaling |
| `KOLLAB_PARENT_PID` | Parent watchdog — child self-terminates if parent dies |
| `KOLLAB_ROOT_SOCKET` | Socket namespace for hub coordination |
| `KOLLAB_AGENT_NAME` | Agent name inherited by spawned sub-agents |
| `KOLLAB_DEEP_THOUGHT_INSTANCE` | Deep-thought plugin instance marker |
| `KOLLAB_DEEP_THOUGHT_CHILD` | Deep-thought child process flag |
| `KOLLAB_DEEP_THOUGHT_SOCKET` | Deep-thought IPC socket path |


## Deprecated / aliases

None currently. History:

- `KOLLAB_DESIGNATION` → use `--as` CLI flag (renamed to "identity" in
  commit 3193622, 2026-04-06)


## Debugging env var lookup

List all `KOLLAB_*` vars currently set in your shell:

```bash
env | grep ^KOLLAB_
```

To trace which env vars kollabor actually reads at startup, use the
platform's syscall tracer:

```bash
# macOS
sudo dtruss -f kollab 2>&1 | grep KOLLAB

# Linux
strace -e openat,access -f kollab 2>&1 | grep KOLLAB
```
