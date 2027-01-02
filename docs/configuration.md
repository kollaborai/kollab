---
title: "Configuration"
created: 2026-02-24
modified: 2026-08-06
status: active
---
# Configuration

Kollab's configuration system is layered: global defaults, project settings, and local overrides can all coexist.

## Profiles System

Profiles define how you connect to LLM providers. Each profile specifies the provider, model, API key, and parameters.

### Profile Fields

| Field | Type | Description |
|-------|------|-------------|
| `provider` | string | `openai`, `anthropic`, `azure_openai`, `gemini`, `openai_responses`, `openrouter`, `custom`, `auto` |
| `model` | string | Model identifier (e.g., `gpt-5.6-terra`, `claude-sonnet-5`) |
| `api_key` | string | API authentication key; for OpenAI, omit it or provide a string (including an empty string) |
| `base_url` | string | Custom endpoint URL; starts with `https://`, or with `http://` for a server on this computer (`localhost`, `127.0.0.1`, `[::1]`) |
| `temperature` | float | Sampling randomness (0.0-2.0, default: 0.7; must be a number, not a boolean) |
| `max_tokens` | int | Maximum output tokens to generate (default: 16384; must be an integer of at least 1, not a boolean; standard Responses providers send this as `max_output_tokens`, while ChatGPT OAuth/Codex uses its backend default) |
| `timeout` | float | Request timeout in seconds (default: 60.0) |

### Environment Variable Pattern

Create profiles on-the-fly using `KOLLAB_{NAME}_{FIELD}`:

```bash
# Syntax: KOLLAB_<PROFILE_NAME>_<FIELD>=value
export KOLLAB_WORK_PROVIDER=anthropic
export KOLLAB_WORK_API_KEY="<your-anthropic-api-key>"
export KOLLAB_WORK_MODEL=claude-sonnet-5
export KOLLAB_WORK_TEMPERATURE=0.5

kollab --llm work
```

Profile names are case-insensitive but typically use uppercase for consistency.

### Managing Profiles Interactively

Manage provider connections with `/providers` or add one with `/setup`. Use
`/profiles` to choose Profiles and set the Default, Voice, and Utility jobs; see
[Providers and Profiles](features/providers.md):

```
/providers                       # Browse provider connections
/profiles                        # Browse and choose Profiles
/setup                           # Add a provider connection
```

Provider connections are stored in `config.json` under
`kollabor.llm.profiles`. Job selections are stored under
`kollabor.llm.jobs`. When adding a profile, Kollab checks both the shared and
project config for names saved by another window and chooses a free name.
Editing an existing profile continues to update it.

## Config File Locations

### Development runtime namespace

Source checkouts and nightly `.dev` binaries start in the `dev` runtime channel.
They use `~/.kollab-dev/.kollab/` for global Kollab state and `.kollab-dev/`
inside each project for project-local state. Stable installs keep using
`~/.kollab/` and `.kollab/`. A stable binary can opt into the isolated namespace
for one launch with `KOLLAB_RUNTIME_CHANNEL=dev`.

The model-free relay uses the same selected state root, including in the
standalone relay artifact. Its default signing state lives under
`~/.kollab-dev/.kollab/relay/<domain>/` in dev. It does not prepare provider
sessions. Calls to the CLI from another Python process restore that process's
environment when the command returns or raises; launched children inherit the
command's namespace.

Dev relay services use `kollab-relay:dev-<domain>` as their systemd unit name;
stable services keep `kollab-relay-<domain>`. Generated units preserve the
selected channel, and uninstall removes only that channel's unit.

The dev runtime also gets a private home directory at `~/.kollab-dev/`, separate
XDG config, data, cache, and state directories, and a distinct `kollab-dev`
keyring identity. It does not fall back to stable provider credentials from
the shell. For example, provide a dev-only key with
`KOLLAB_DEV_OPENAI_API_KEY=... python main.py`; the dev launcher removes ordinary
provider credential variables before starting Kollab and child processes.
Configure provider profiles in the dev config for persistent use.

Provider command line tools that honor `HOME` use sessions in the dev home.
Tools that use an operating-system account store or ignore `HOME` may still
share credentials outside Kollab; configure those tools separately before using
them from a dev runtime.

Kollab uses a layered configuration system. Settings are loaded and merged in this order:

1. **Global config** - Base layer, applies to all projects
2. **Project config** - Project-specific defaults
3. **Local config** - Local override (optional)

When you remove a provider from the Models list, Kollab removes its saved
profiles for the current folder and for all projects. If a configuration cannot
be updated, the result names the affected scope; retry removal after resolving
the problem. Successfully removed profiles stay removed.

### Global Config

```
~/.kollab/config.json
```

Default location for user-wide settings. Created automatically on first run.
Set `KOLLAB_CONFIG_DIR` to select another global state directory, including for
the engine token. A nonempty value takes precedence in both stable and dev
channels; surrounding whitespace is removed and `~` is expanded. An unset or
blank value uses the channel's default directory. The plugin store is the
exception: installed plugins and `plugins.json` stay under `~/.kollab/plugins/`
and `~/.kollab/plugins.json` whatever `KOLLAB_CONFIG_DIR` says, and the engine's
plugin install, update and remove jobs read that same location (#3005).
Agent file tools deny access to plugin code and plugin data under both the
default and custom configuration roots, as well as their engine tokens. This
does not prevent shell commands from accessing files as the user.
Creating a missing config file writes to that requested path, even when the current project already has a local config.

Config files are written whole (a temporary file renamed over the old one, mode
`0600`), so kollab windows started together never read half a file. A file kollab
cannot read or parse, such as a hand edit with a stray comma, is treated as an
unreadable or malformed layer rather than as missing configuration. Ordinary
saves, startup migrations, and automatic plugin updates pause so they cannot
replace that file with defaults. A settings save reports the affected layer and
the recovery action without displaying configuration values. Back up the file,
repair it as a JSON object or restore a valid backup, then reload before saving.
If another process changes a config file after it was loaded, saving is refused;
reload before retrying so the other writer's changes are preserved. Backups keep
the original bytes and file mode, and a new backup does not overwrite an older
one. Reloading a valid empty object (`{}`), a missing file, or a file that
cannot be read or parsed clears that layer's in-memory settings. A JSON value
that is not an object also clears the layer.

### Project Config

```
~/.kollab/projects/<encoded-path>/config.json
```

Each project directory gets its own config. The path is encoded:
- `/home/user/myproject` → `home_user_myproject`

### Local Config (Optional)

```
.kollab/config.json
```

If present in your project root, this overrides global and project settings.

Use this for per-project customization that shouldn't be shared (e.g., API keys for local development).

### Config Priority

When settings conflict, the priority is:
```
local > project > global > defaults
```

Changes via `/llm`, `/setup`, and other commands save to the highest-priority existing config.

## Configuration Structure

The base config is divided into sections:

```json
{
  "kollabor": {
    "updates": {
      "check_enabled": true,
      "auto_update_enabled": false,
      "check_interval_hours": 24,
      "github_repo": "kollaborai/kollab"
    },
    "llm": {
      "auto_detect_provider": true,
      "max_retries": 5,
      "save_conversations": true,
      "conversation_format": "jsonl",
      "oauth": {
        "auto_refresh": true,
        "token_expiry_buffer_seconds": 300
      }
    }
  },
  "terminal": {
    "render_fps": 20,
    "status_lines": 4,
    "thinking_effect": "shimmer",
    "interactive_shell": true
  },
  "tools": {
    "block_kollab_terminal_spawn": false,
    "agent_shell_sandbox": {
      "enabled": false,
      "network": false
    }
  },
  "input": {
    "ctrl_c_exit": true,
    "history_limit": 100,
    "paste_min_chars": 500
  },
  "logging": {
    "level": "INFO",
    "format_type": "compact"
  },
  "plugins": {
    "modern_input": {
      "enabled": true,
      "width_mode": "auto"
    }
  }
}
```

Agent terminal shells run without the OS sandbox by default. Set
`tools.agent_shell_sandbox.enabled` to `true` to confine them on Linux and
macOS: writes are limited to the run folder (on macOS also one private temp
folder per command), credential stores are hidden and network access is off. Set
`tools.agent_shell_sandbox.network` to `true` to allow network access inside
the sandbox. Trust All always runs without the sandbox. If the sandbox is on
and unavailable, agent shell commands fail closed.

### Accessing Config Values

The config system uses dot notation for nested access:

```python
config.get("kollabor.llm.enable_streaming", False)
config.get("terminal.render_fps", 20)
```

`kollabor.llm.max_retries` is the shared provider retry limit. It defaults to 5
retries after the first request; set it to 0 to disable retries. Fallback retries
use bounded exponential backoff with jitter. Valid `Retry-After` and
`Retry-After-Ms` values up to 120 seconds are honored; longer provider-directed
delays fail fast.

## Updates

Kollab checks GitHub releases in the background during startup. By default it
only prints a notification when a newer release exists.

Enable automatic installs from `/config` → Application Settings → Auto Update
Kollab, or set:

```json
{
  "kollabor": {
    "updates": {
      "auto_update_enabled": true
    }
  }
}
```

Automatic updates use the active install style when possible:

- the binary from `install.sh`: downloads the latest release's binary for this
  machine, checks its SHA-256 and that it starts, then replaces itself
- source checkouts: safe fast-forward Git update plus editable reinstall
- `uv tool`: `uv tool upgrade kollab`
- `pipx`: `pipx upgrade kollab`
- Homebrew: not currently advertised; follow
  [homebrew-tap/README.md](../homebrew-tap/README.md) until a published wheel
  and real formula SHA are available
- pip fallback: current Python runs `python -m pip install --upgrade kollab`

With automatic updates on, launching kollab in a terminal installs a newer
release before anything starts (the chat, its agent, the daemon), then restarts
as the new version with the same arguments, so nothing running is interrupted.
The release comes from the startup check above (cached for
`check_interval_hours`), so a release found during a session installs in the
background and runs from the next launch. A failed install leaves the launch on
the current version and reports that the known newer release remains available.
Only the window you launch installs:
detached agents and `kollab service` daemons just report the new release.

### Nightly builds

Every night at 09:00 UTC, when `main` has changed and its `ci/tests` passed, CI publishes a nightly build:
the single-file binaries as a GitHub prerelease tagged `nightly-<version>`, for
example `nightly-0.22.2.dev202611200900`. Stable installs never see one. To
follow nightlies with the binary from `install.sh`, set:

```json
{
  "kollabor": {
    "updates": {
      "include_prereleases": true,
      "auto_update_enabled": true
    }
  }
}
```

Set them in the global `~/.kollab/config.json`. With `include_prereleases` on,
the update check, `/upgrade` and `kollab --update` take the newest release,
nightly or stable. With `auto_update_enabled` also on, each launch installs the
newest one first. Nightlies are binaries only: `uv tool`, `pipx`, `pip` and
Kollab.app installs ignore `include_prereleases` and stay on releases. To
install one nightly directly, run `KOLLAB_VERSION=<version> bash install.sh`;
to go back, turn the setting off and run
`KOLLAB_VERSION=<release> bash install.sh`.

If `/upgrade` has a newer release cached but the package installer leaves the
older Kollab version in place, it reports the available and installed versions
and the Python version used for the attempted upgrade.

## Project Data Directory

Each project has its own data directory:

```
~/.kollab/projects/<encoded-path>/
├── config.json           # Project-specific config
├── conversations/        # Conversation history (JSONL)
│   ├── raw/              # Raw API logs
│   ├── memory/           # Intelligence cache
│   └── snapshots/        # Conversation snapshots
└── logs/                 # Application logs (daily rotation)
```

The encoded path transforms separators to underscores:
- `/Users/john/dev/myapp` → `Users_john_dev_myapp`

## Color Modes

Kollab auto-detects terminal color support, but you can override:

```bash
# Force specific color mode
KOLLAB_COLOR_MODE=truecolor kollab   # 24-bit color
KOLLAB_COLOR_MODE=256 kollab          # 256-color
KOLLAB_COLOR_MODE=basic kollab        # 16-color
KOLLAB_COLOR_MODE=none kollab         # No colors
```

### Detection Order

Without override, detection follows:
1. `COLORTERM` environment variable
2. `TERM_PROGRAM` (iTerm, Terminal.app, etc.)
3. `TERM` variable (`xterm-256color`, etc.)
4. Apple Terminal (defaults to 256-color)
5. Falls back to 16-color basic

### Color Modes

| Mode | Colors | When Used |
|------|--------|-----------|
| `truecolor` | 16M (24-bit) | Modern terminals (iTerm2, WezTerm, kitty) |
| `256` | 256 | Terminal.app, older iTerm, tmux |
| `basic` | 16 | Fallback for unknown terminals |
| `none` | 1 | Explicitly disabled or pipes |

## System Prompts

System prompts define the AI's behavior. They support dynamic content via `<trender>` tags.

### Priority Order

1. `KOLLAB_SYSTEM_PROMPT` environment variable (direct content)
2. `KOLLAB_SYSTEM_PROMPT_FILE` environment variable (file path)
3. `.kollab/agents/default/system_prompt.md` (local project)
4. `~/.kollab/agents/default/system_prompt.md` (global)
5. `bundles/agents/default/system_prompt.md` (bundled, for a computer nothing has seeded yet)
6. Built-in fallback

### Dynamic Tags

```markdown
<!-- Project structure tree -->
<trender type="project_tree" max_depth="3" />

<!-- List files matching pattern -->
<trender type="file_list" pattern="**/*.py" exclude="__pycache__" />

<!-- Include file contents -->
<trender type="file_content" path="README.md" />

<!-- Current timestamp -->
<trender type="timestamp" format="%Y-%m-%d %H:%M:%S" />
```

Commands are executed at startup with a 5-second timeout each.

### File Paths

When using `<trender type="file_content" path="sections/intro.md" />`, the path is resolved relative to the system prompt file's directory. This allows modular system prompts with includes.

## Resetting Configuration

To reset all configs to defaults:

```bash
kollab --reset-config
```

This recreates:
- `~/.kollab/config.json`
- `.kollab/config.json` (if exists)

Back up your `config.json` before resetting if you have custom profiles.

## Plugin Configuration

Plugins can define their own configuration sections, which merge into the main config under the `plugins` key:

```json
{
  "plugins": {
    "my_plugin": {
      "enabled": true,
      "custom_setting": "value"
    }
  }
}
```

Plugin config schemas are auto-discovered and validated. Use `/config` or edit `config.json` directly to modify plugin settings.

