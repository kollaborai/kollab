# Entry points, configuration and system prompts

Part of the agent guide. `CLAUDE.md` holds the rules for every change and links here;
this page holds the reference for one area. Read it before you change that area.

## Entry Points

1. **`kollab` command** (after `pip install`): Entry point `kollab = "kollabor_cli_main:cli_main"` in `pyproject.toml`
2. **`python main.py`** (development): Direct execution from local `kollabor/`

Both initialize `TerminalLLMChat` in `kollabor/application.py`.

Runtime path helpers live in the stdlib-only `kollabor_paths` module shipped by
the config workspace package; `kollabor_config.config_utils` re-exports them.
Use these helpers for global and project paths, including model-free relay
code. Dev global state resolves to `~/.kollab-dev/.kollab/` before and after
startup. CLI environment preparation lasts for one invocation and is restored
on return or exception. The standalone relay ships the path helpers without
loading configuration services or preparing provider sessions.

## Configuration System

Invalid saved provider timeouts use the provider default, and invalid active profile selections are ignored. Invalid MCP server entries are omitted from the server list. Each case is logged; saving another MCP server preserves the invalid entry for correction.

ACP profiles may set `session_mode` to an advertised adapter mode to override the Approval Mode mapping; full access requires an explicit choice.

**Dot notation:** `config.get("kollabor.llm.enable_streaming", False)`

**Global directory (`~/.kollab/`):**
- `config.json` - User configuration
- `agents/` - Global agent definitions
- `projects/` - Project-specific data

**Project data (`~/.kollab/projects/<encoded-path>/`):**
- `conversations/` - JSONL logs
- `conversations/raw/` - Raw API logs
- `conversations/memory/` - Intelligence cache
- `conversations/snapshots/` - Snapshots
- `logs/` - Application logs

**Path encoding:** `/home/user/myproject` -> `home_user_myproject`

**Local directory (`.kollab/` - OPTIONAL):**
- `agents/` - Project-specific agents (override global)

**Agent resolution:** Local -> Global -> Bundled (`AgentManager.find_agent_dir`, the one resolver: the engine's `POST /sessions` uses it too, with the chat's folder as the local tier (`AgentManager(project_path=...)`); app start also seeds the bundled agents into the global dir)

**Config save targets (`/config` modal, `Ctrl+S`):**
- Local (`L`): Saves to `.kollab/config.json` in cwd (project-specific overrides)
- Global (`G`): Saves to `~/.kollab/config.json` (user-wide settings)
- Only overrides (diff from defaults) are persisted, not the full config tree
- Creating a missing global or local config writes only that layer; other layers still apply in memory but are not copied into the new file
- **Reload:** `ConfigService` polls the config files' mtimes once a second on the event loop (no watchdog) and reloads, notifying callbacks, when another process saved. Its own writes refresh the stored mtimes, so a save is not reloaded twice.

### Dynamic System Prompts with `<trender>` Tags

System prompts support dynamic content rendering at runtime (`kollabor_ai.prompt_renderer`):

```markdown
<!-- File includes (most common) -->
<trender type="include" path="sections/00-header.md" />

<!-- Agents + skills listing -->
<trender type="agents_list" />

<!-- Shell aliases detected from user's shell -->
<trender type="shell_aliases" />

<!-- Connected MCP servers and tools -->
<trender type="mcp_tools" />

<!-- Active LLM profile (provider, model, endpoint, log file) -->
<trender type="active_llm" />

<!-- Hub tags (require event_bus with hub_plugin service) -->
<trender type="hub_identity" />
<trender type="hub_roster" />
<trender type="hub_vault" />
<trender type="hub_work_queue" />
<trender type="hub_peers" />

<!-- Raw shell command execution -->
<trender>git log --oneline -5</trender>
```

**Implemented types** (see `packages/kollabor-ai/src/kollabor_ai/prompt_renderer.py`):
`include`, `agents_list`, `shell_aliases`, `mcp_tools`, `active_llm`,
`hub_identity`, `hub_roster`, `hub_vault`, `hub_work_queue`, `hub_peers`,
plus raw `<trender>cmd</trender>` shell execution.

Unknown `type=` attributes are left in the prompt as-is (no error, but no render).

**Priority order:** CLI `--system-prompt` arg -> `KOLLAB_SYSTEM_PROMPT` env var -> `KOLLAB_SYSTEM_PROMPT_FILE` env var -> Local `.kollab/agents/default/system_prompt.md` -> Global `~/.kollab/agents/default/system_prompt.md` -> Bundled `bundles/agents/default/system_prompt.md` -> Built-in fallback
