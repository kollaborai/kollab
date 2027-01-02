---
title: "Getting Started"
created: 2026-02-24
modified: 2026-08-06
status: active
---
# Getting Started

## Installation

Kollab can be installed via several methods. Choose the one that fits your workflow.

### Curl Installer (Cross-platform)

```bash
curl -sS https://raw.githubusercontent.com/kollaborai/kollab/main/install.sh | bash
```

This installs the single-file `kollab` binary for your machine into `~/.local/bin`, with
no Python needed: macOS 11+ and Linux (glibc 2.28+) on x86_64 or arm64. It checks the
download's SHA-256 and that it starts before replacing anything. Anywhere else it installs
the Python package with uv, pipx or pip. Add `~/.local/bin` to your PATH if needed.
After installing, the script checks the executable and version produced by the selected
method and confirms a new shell will resolve that same executable. If another command
comes first on PATH, or the install directory is missing from PATH, it reports the path
to fix and exits without claiming verification.

`KOLLAB_INSTALL_METHOD=binary|uv|pipx|pip` uses only that method, `KOLLAB_VERSION=X.Y.Z`
installs that release, and `KOLLAB_INSTALL_DIR` picks the binary's folder. In the binary,
`/upgrade` (or `kollab --update`) swaps in the latest release's binary the same way.

### Python Package Managers

```bash
# uv (recommended for speed)
uv tool install kollab

# pipx (isolated environments)
pipx install kollab

# pip (system-wide, may conflict)
pip install kollab
```

For development mode from source:
```bash
git clone https://github.com/kollaborai/kollab.git
cd kollab
pip install -e ".[dev]"
python main.py
```

## Quick Start

Kollab automatically detects API keys from standard environment variables. Just set a key and run:

```bash
export ANTHROPIC_API_KEY="<your-anthropic-api-key>"
kollab
```

That's it. No config files needed.

### Supported API Keys

| Environment Variable | Provider | Notes |
|----------------------|----------|-------|
| `ANTHROPIC_API_KEY` | Anthropic | Claude models |
| `OPENAI_API_KEY` | OpenAI | GPT models, standard API |
| `GEMINI_API_KEY` | Google | Gemini models (default: gemini-3.1-pro-preview) |
| `OPENROUTER_API_KEY` | OpenRouter | 100+ models gateway |
| `AZURE_OPENAI_API_KEY` | Azure | Requires additional env vars |

## OpenAI OAuth (ChatGPT Subscription)

Use your existing ChatGPT Plus/Pro account without an API key:

```bash
kollab --login openai
```

The terminal will display a verification code and open your browser. After authorizing, your tokens are stored and automatically refreshed. Tokens expire in about 8 days.

**Prerequisites**: In ChatGPT, go to Settings > Security and enable "Device code authorization" (sometimes called "Codex" toggle).

## Custom Profiles via Environment Variables

For more control than the default auto-detection, create named profiles using the `KOLLAB_{NAME}_{FIELD}` pattern:

```bash
# Local LLM via Ollama
export KOLLAB_OLLAMA_PROVIDER=custom
export KOLLAB_OLLAMA_BASE_URL=http://localhost:11434/v1
export KOLLAB_OLLAMA_MODEL=llama3.3
kollab --llm ollama

# Azure OpenAI
export KOLLAB_AZURE_PROVIDER=azure_openai
export KOLLAB_AZURE_API_KEY="<your-azure-api-key>"
export KOLLAB_AZURE_MODEL=gpt-5.4
export KOLLAB_AZURE_AZURE_ENDPOINT=https://your-resource.openai.azure.com
kollab --llm azure

# Custom endpoint with auth
export KOLLAB_CUSTOM_PROVIDER=custom
export KOLLAB_CUSTOM_BASE_URL=https://api.example.com/v1
export KOLLAB_CUSTOM_API_KEY="<your-api-key>"
export KOLLAB_CUSTOM_MODEL=custom-model-name
kollab --llm custom
```

### Profile Fields

| Field | Description | Example |
|-------|-------------|---------|
| `PROVIDER` | Provider type | `openai`, `anthropic`, `custom`, `azure_openai`, `gemini` |
| `API_KEY` | API key | `<your-api-key>` |
| `BASE_URL` | Custom endpoint URL | `https://api.example.com/v1` |
| `MODEL` | Model name | `gpt-5.4`, `claude-sonnet-4-6` |
| `TEMPERATURE` | Sampling (0.0-2.0) | `0.7` |
| `MAX_TOKENS` | Response limit | `4096` |

### Saving Profiles

After creating a profile via env vars, save it to your config:

```bash
# Save to global config (~/.kollab/config.json)
kollab --llm myprofile --save

# Save to local project config (.kollab/config.json)
kollab --llm myprofile --save --local
```

Once saved, you can use `kollab --llm myprofile` without setting env vars each time.

### Overriding model and effort at launch

`--llm` picks the connection; `--model` and `--effort` layer on top of it.
Neither writes to config — they apply to this run only.

```bash
# After signing in with kollab --login openai, use its profile with a model and effort
kollab --llm openai-oauth --model gpt-6-luna --effort max

# A saved loadout, with one field overridden
kollab --llm fable-slim --effort ultra

# No --llm: both apply to whatever profile is already active
kollab --model gpt-5.6-terra --effort high
```

`--effort` is validated at parse time and rejected with the valid list, because
providers return a 400 for anything else. `--model` is deliberately *not*
validated against the catalog — a model id the registry has never heard of
still launches, matching what `/model` allows you to type.

## Pipe Mode

For scripting and automation, pipe mode reads from stdin, processes, and exits:

```bash
# Direct query
kollab "What is the capital of France?"

# From stdin (query becomes instruction)
echo "Explain this code" | kollab -p

# Stdin as context, query as instruction
cat document.txt | kollab "summarize this" -p

# With timeout
git diff | kollab "write commit message" -p --timeout 30s

# Timeout formats include fractional seconds, such as 0.5s, plus 5min and 1h.
kollab --timeout 1h "long analysis task"
```

In pipe mode, stdin content is treated as context and the optional query argument is treated as the instruction for processing that context.

## System Prompts

Use a custom system prompt file:

```bash
kollab --system-prompt my-prompt.md
```

Bare filenames also search the local and global default-agent directories, with
an optional `.md` extension. Paths containing a directory are resolved as given;
if the file is missing, Kollab reports a prompt load failure.

System prompt files support dynamic content via `<trender>` tags:

```markdown
<!-- Project structure -->
<trender type="project_tree" max_depth="3" />

<!-- File listings -->
<trender type="file_list" pattern="**/*.py" />

<!-- File contents -->
<trender type="file_content" path="README.md" />
```

System prompts also resolve via environment variables:
- `KOLLAB_SYSTEM_PROMPT` - Direct string content
- `KOLLAB_SYSTEM_PROMPT_FILE` - Path to custom file

In the web UI, open **Settings > Prompts** or type `/prompts` in the chat to
browse the default prompt and agent bundles. Select a section, edit sections
marked editable, and use **Preview** to inspect the assembled prompt. Saved
overrides live under `~/.kollab/prompt-overrides/<bundle>/<section>.md`; bundled
prompt files stay untouched. Generated and runtime sections are read-only.

## CLI Flags

Common flags:

| Flag | Description |
|------|-------------|
| `--llm <name>` | Use a configured profile or loadout |
| `--model <id>` | Model id, applied over whatever `--llm` selected |
| `--effort <level>` | Reasoning effort: `low`, `medium`, `high`, `xhigh`, `max`, `ultra` |
| `--agent <bundle>` | Use a specific behavior bundle |
| `--as <identity>` | Run the selected bundle under a stable hub identity |
| `--attach <identity>` | Attach interactively to a running agent |
| `--hub <command>` | Inspect or control the hub without opening the TUI |
| `--web-ui` | Start the local engine and browser UI |
| `--login <provider>` | OAuth login (currently `openai`) |
| `--save` | Save auto-created profile |
| `--local` | Save profile to local config |
| `--simple` | Plain text output (no boxes/colors) |
| `--timeout <duration>` | Pipe mode timeout (0.5s, 5min, 1h) |
| `--reset-config` | Reset config to defaults |
| `--font-dir` | Print usable local fonts directory path |

Run `kollab --help` for the complete list including plugin-registered flags.

## Next Steps

- [Configuration Guide](configuration.md) - Profiles, config files, directories
- [Providers Guide](providers.md) - All supported providers and their setup
- [Providers and Profiles](features/providers.md) - Add connections and choose model Profiles
- [Reasoning Effort](features/reasoning-effort.md) - Set provider-aware thinking effort
- [Agent and Hub Guide](features/agents.md) - Bundles, identities, skills, and org roles
- `/providers`, `/profiles`, and `/setup` commands - Manage provider connections and Profiles
- `/permissions` command - Configure tool approval modes
- `/save` command - Export conversations
