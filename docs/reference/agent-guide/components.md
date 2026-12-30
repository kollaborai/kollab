# Components, panels and project layout

Part of the agent guide. `CLAUDE.md` holds the rules for every change and links here;
this page holds the reference for one area. Read it before you change that area.

## Key Components

### LLM AI Package (`kollabor_ai`)
- `api_communication_service.py` - API communication with rate limiting
- `conversation_logger.py` - Conversation persistence (KollaborConversationLogger)
- `conversation_manager.py` - Conversation state and history
- `model_registry.py` - Reads `bundles/data/models.json`: context windows, `supports_sampling`, per-provider model lists. Lookup is **longest-prefix match** on the model string, so every point release whose specs differ from its family needs its own entry (`grok-4.5` vs `grok-4`). `supports_sampling: false` means the model 400s on temperature/top_p/top_k and every provider omits them. `thinking_default: "adaptive"` marks Claude models that think by default but hide the text; the anthropic provider asks them for `display: "summarized"` (`providers/tuning.py:thinking_params`). Freshness gated by `scripts/validate_models.py`.
- `model_catalog.py` - Live "what models does this provider offer?" for the `/model` picker (codex backend, OpenRouter, Anthropic, any OpenAI-compatible `{base_url}/models`). Never raises; empty list on failure.
- `pricing_registry.py` - Cost rates. Seeded from `models.json` (authoritative) on top of `default_pricing.json`, then `~/.kollab/pricing.json`. Falls back across providers for the same model id, since rates belong to the model not the transport.
- `usage_ledger.py` - Per-agent, per-lane token and cost ledger (JSONL, owner-only, local). Unknown prices are "unpriced", never 0; missing provider usage is null, never 0. Fed by `plugins/usage_ledger_plugin.py` from `LLM_REQUEST_POST`. Doc `docs/features/usage-ledger.md`
- `profile_manager.py` - LLM profile management (`EFFORT_LEVELS`, per-field env resolution)
- `response_processor.py` - Response processing
- `response_parser.py` - Response parsing
- `prompt_renderer.py` - Dynamic system prompt rendering
- `prompt_composition.py` - Prompt libraries (`~/.kollab/prompt-libraries/`, `defaults` edits reach every role's `_base` sections) and role picks (`~/.kollab/prompt-roles/<role>.json`: per-variant `exclude` of `_base` keys and `add` of `library/key` sections; a variant with `providers` wins for that provider). `render_system_prompt` appends added sections only when given a bundle, so the per-turn rail is untouched; session context can never be excluded. Doc `docs/features/prompt-libraries.md`
- `providers/` - Provider implementations (OpenAI, Anthropic, etc.)
- `oauth/` - OAuth token management

### LLM Orchestration (`kollabor/llm/`)
- `llm_coordinator.py` - Main LLM orchestration (replaces old llm_service.py)
- `hook_system.py` - LLM-specific hook management
- `message_handler.py` - Message processing
- `streaming_handler.py` - Streaming response handling
- `session_manager.py` - Session lifecycle
- `status_service.py` - LLM status reporting
- `acp_discovery.py` - Model and effort discovery for ACP harnesses behind the Web UI's model picker: a bounded, isolated probe per Profile, learned once in the background when the engine starts (`warm_in_background`) and kept in memory (`known_outcomes`), so the model choices request never waits for a harness; `KOLLAB_PICKER_WARM=0` brings back probing on request (#953). See `docs/features/providers.md`.
- `voice_mode.py` - Whether the user listens to this agent right now, and what it is told about it: the note when voice goes on or off, what the user talked over, and the reminders to use the speak tool (#3506). The engine renews it (`state.voice_mode`) while a voice room lives; it ends by itself after 60 s. Native agents get the notes on the newest message (`QueueProcessor._attach_context`), agent CLIs with their next words (`LLMService._acp_voice_notes`). See `docs/specs/issue-3506-talk-to-the-agent.md`
- `permissions/` - Tool permission system
  - `hook.py` - Event bus integration at SECURITY priority (approval modes, risk assessment, response handling)
  - `README.md` - Permission system docs

### Agent role labels

`AgentManager` loads optional `display_name` and `division` from each bundle's
`agent.json` and keeps them through runtime serialization and the metadata
cache. The ID-derived title and an empty division are the defaults. The engine's
`GET /prompts` and `GET /agents/bundles` carry both fields. Web UI role labels
use the title for the applicable folder; IDs still drive commands, settings,
and launches. Division grouping is separate from this metadata contract.

The bundle response also carries an explicit `type` assignment. The sidebar
resolves this per workspace and reads the type name and description from `/agent-types`.
`AppSidebar` uses scoped row keys for pins. `AgentDock` presents those rows and
the pin shelf. `AgentRooms` connects two existing `LiveChatStore` instances.
The browser registers the two existing sessions at `/sessions/{id}/room-membership`.
Each daemon binds the room, peer, conversation and authenticated queue owner.
The agent sees its membership in the HUD on the next input. No extra agent
or model request is created. A shared user message goes to both existing
`/sessions/{id}/inputs` routes with the same ID, a fresh `room_exchange`
key and the other `room_peer`. Both daemons require this key on follow-ups.
The sending view releases it via `/sessions/{id}/room-stop` when the
exchange ends. It never enters the transcript or agent prompt.

`RoomComposer` shares `ComposerDock` and `ComposerSend` with solo chat. It
keeps a separate draft, converts images once and retries only failed recipients.
Follow-up invitations carry no images. Both daemons compare a digest of the
original text and images. `SessionPanel` and `SessionViews` use the selected
member’s authorized session. The room keeps both streams open across views.
The roster supplies the instance ID that the session detail response omits.
Each mascot beside the input reads its own live session activity and falls
back to that agent's presence between updates. Only the activity reaches the
mascot. Earlier messages keep their original portraits.

Only `room_reply(invitation, message)` can publish an agent’s words. The daemon
commits the post when the matching single-input turn finishes successfully.
The sender’s open view watches both streams. A new post can invite the other
agent through `state.chat_stream.room_reply` and `state.chat_stream.add_room_input`.
Both daemons check the original question and the engine supplies the speaker.
Native and ACP prompts receive the attributed text separately from user input.
Ordinary final answers stay in the session. Loading history never invites a turn.
Silence, repetition, Stop, disconnect, leaving the room or the five-minute
deadline disarm follow-ups. There is no counter limiting the discussion.
An agent without room RPC support returns HTTP 426. See `docs/specs/agent-dock.md`.

### Workspace filename discovery (`kollabor_agent`)

Workspace filename discovery uses the agent package's `file-find` tool and
`FileOperationsExecutor._execute_find`: a basename glob, a pinned workspace
directory, and no subprocess or symlink traversal. Its result explicitly reports
truncation. This is the only capability that confines filename discovery to the
workspace. General terminal commands (including `find`, wrappers and scripts)
and session input retain the user's filesystem access; a command-text check
cannot provide filesystem isolation. Keep general terminal confinement separate
from the bounded search contract. See
[File Operations](../../features/tools/built-in-tools.md#file-operations)
for the search contract and platform limits.

### Structured Git inspection (`kollabor_agent`)

The `git` bundle capability dispatches `status`, `log`, `diff`, and `show`
through its own tool, without granting `terminal`. The executor constructs a
temporary, configuration-free view of the workspace root's repository metadata
and runs fixed Git argv with an isolated environment. The workspace's `.git` is
untrusted: `_workspace_git_dirs` accepts it only as a real repository directory,
and refuses linked worktrees because their shared object store can belong to
another checkout. It also
refuses the call on any symbolic link in that metadata, on a `commondir` in a
repository directory, or on `objects/info/alternates`. The copy then opens each
metadata path component by component with `O_NOFOLLOW` (`_nofollow_directory`,
`_copy_file_at`, `_copy_directory_at`), so a link swapped in after validation refuses
the call too. Platforms without descriptor-relative traversal refuse it, as the
workspace search in `file_operations_executor.py` does. Keep the action allowlist
and XML/native dispatch aligned; see [Built-in Tools](../../features/tools/built-in-tools.md).

### Engine daemon transports (`kollabor_engine`)

`daemon_pool.py` keeps a connection attempt's socket local until handshake and
RPC/state setup succeed. Only its reader task may transfer an established
transport to a reconnect; every terminal reader exit closes RPC and the socket.
Close is irreversible, including during an in-flight attach. Detach failure or
cancellation still releases the transport. Reconnect delays use capped doubling,
and launcher reaping uses bounded waits with terminate/kill escalation.

### Terminal UI Package (`kollabor_tui`)

- `terminal_renderer.py` - Main terminal rendering with status areas
- `input_handler.py` - Raw mode input handling with key parsing
- `render_layout.py` - Terminal layout management; region heights count painted rows at the region's width
- `cell_wrap.py` - Terminal-cell-aware wrapping (`wrap_cells`, `cell_width`); uses `wcwidth` (a `kollabor-tui` dependency) so wide and combining characters and ANSI codes are measured as display cells, not `len()`
- `visual_effects.py` - Color palettes, visual effects, terminal color detection
- `status_renderer.py` - Multi-area status display
- `message_coordinator.py` - **CRITICAL** - Message flow AND render state coordination
- `message_renderer.py` - Message display rendering
- `buffer_manager.py` - Terminal buffer management
- `key_parser.py` - Keyboard input parsing
- `terminal_state.py` - Terminal state management
- `thinking_display.py` - Thinking animation display
- `tool_display.py` - Tool execution display
- `message_display_service.py` - Response formatting
- `design_system/` - Theme, colors, box rendering
- `widgets/` - UI widgets (Checkbox, Dropdown, Slider, TextInput, Label, Progress, SpinBox)
- `fullscreen/` - Fullscreen modal system
- `status/` - Status area views
- `input/` - Input subsystem (modal controller, etc.)

### Event System Package (`kollabor_events`)
- `bus.py` - Central event bus coordinator
- `registry.py` - Hook registration and lookup
- `executor.py` - Hook execution with error handling
- `processor.py` - Sequential event processing
- `models.py` - Event types, command definitions, hook models

### Commands (`kollabor/commands/`)
- `registry.py` - Command registration and lookup
- `executor.py` - Command execution
- `parser.py` - Command parsing
- `profile_command.py` - Profile management command
- `mcp_command.py` - MCP server management
- `ui_commands.py` - UI-related commands
- `system_commands/` - System command handlers

### Config Modal (`/config`)

Fullscreen modal for editing all application and plugin settings.

**Keyboard shortcuts:**
- `/` - Activate search filter (filters sections and widgets by label, help text, or config path)
- `Enter` - Lock filter and navigate filtered results
- `Esc` - Clear active filter (or close modal if no filter active)
- `Ctrl+S` - Save config (prompts Local vs Global target)
- Arrow keys / Tab - Navigate between widgets

### Panels (`kollabor/panels/`)

Daemon-owned screens the web UI renders as Settings tabs (spec `docs/specs/webui-unified-config.md`, user doc `docs/features/web-settings-panels.md`). The terminal's fullscreen views and the web call the same code, so a save from either shows in both.

- **Contract** (`base.py`): a `Panel` has `name`, `kind` (`form` | `picker` | `wizard`), `async describe(ctx, params)` (the screen as data) and `async act(ctx, action, payload)`. Return `ok_result(...)` / `error_result(msg, {path: text})`, or raise `PanelError(msg, errors=None, status=None)` for a request you cannot serve (400 default; 403 read-only, 404 unknown row/action, 503 service unavailable). Non-empty `errors` makes the route answer 400.
- **Registry**: each `kollabor.panels.<module>` exports `PANELS: dict[str, Panel]`; a name's first dash segment is its module (`connect-join` lives in `connect.py`). Lookup is lazy (`get_panel`, `require_panel`, `list_panels`) and a missing module or name is "unknown panel" (404), never an import crash. `COMMAND_PANELS` maps slash commands to panels; `PANEL_LOCATIONS` holds the "Settings → Tab" label a web command answers with.
- **Secrets**: build fields with `make_field(...)` (a secret keeps `is_set`, never its value; labels and managed paths are not editable). The one secret rule is `kollabor_config.secrets.is_secret_path`. Never log a payload: it can hold secrets and join codes.
- **A button on a row**: give a `label` field `actions` (`make_field(..., actions=[{"id", "label", "confirm"}])`), handle the ids in `act()`, and return the fresh panel. For work that takes a while, put `poll` in `describe()` so a reopened panel follows it too; `kollabor/panels/voice.py` (voiceprint) is the example.
- **Add a panel**: `kollabor/panels/<name>.py` with a `Panel` class and `PANELS = {Cls.name: Cls()}`; add the slash command to `COMMAND_PANELS` and a label to `PANEL_LOCATIONS`; keep action bodies to the payload contract in the spec's "deviations" section (row actions declare `payload_key`); add the tab in `packages/kollabor-webui/frontend/src/components/panels/PanelHost.tsx`.
- **Network panels** (`connect`, `connect-*`): one daemon per folder runs the network and the others describe it read-only (`read_only: true`). The engine (`routes/panels.py:_network_owner`) sends a read-only chat's network panel calls and actions to the live session in the same folder that runs it. Shared handlers choose browser-safe guidance from the WebUI request's input source; terminal sessions retain CLI wording.
- **Web commands**: a web-originated slash command that opens a fullscreen view (`AltViewStackManager.push`, `FullScreenManager.launch_plugin`) records the attempt in the `unavailable_attempts` ContextVar and raises `AltViewUnavailable`; `LocalStateService._run_web_slash_command` answers with one line and the turn ends. Pipe mode and `--detached` refuse the same way.

### Engine routes and folders

An engine route that takes a folder (`workspace`, `folder`, the picker's `path`) calls `folder_or_400` from `packages/kollabor-engine/src/kollabor_engine/workspace_folder.py` first and uses what it returns, never the request's own text: one rule (the folder exists, is a directory, and is inside home, the engine's folder, a folder an agent runs in or a recent web session folder), one place for CodeQL's `py/path-injection` sanitizer. Spec `docs/specs/engine-folder-rule.md`; new routes join `FOLDER_ROUTES` in `tests/test_workspace_folder_routes.py`.

The authenticated Code routes are an exception for folders on a session's daemon, which may be on another computer: the engine proxies the selection and never opens that path locally. The daemon resolves and validates the selected absolute directory on its own machine before serving files or Git (`docs/specs/floating-code-shell.md`).

### PR Chain

PR Chain is provided by an installable plugin. The built-in sidebar, dialog, routes,
and state reader were removed (#1672); plugin implementation details live with the plugin.

### Web UI on an iPhone

Both web UI pages set `viewport-fit=cover`, so iOS draws them under the status bar. A surface that reaches the top of the screen (the app shell, a left or right sheet, a full-screen dialog or overlay) takes the `safe-top` class from `frontend/src/styles.css`: its background still fills the screen and its content starts below the status bar. Centered dialogs use the height cap in `components/ui/dialog.tsx`; dialogs with their own `max-h-*` combine their preferred height with that cap. The full-screen product preview opts out because it uses `safe-top` directly. The phone safe-area tests cover these surfaces (#1893).

### Web UI trajectory history

`TrajectoryView` owns the selected record ID shared by the Table and Waterfall layouts. Each selectable row exposes `aria-expanded`; `TrajectoryRecordDetail` opens directly below it and bounds long content in a scrolling text area. Escape closes the current row in either layout.

### Web UI focus shade

Keyboard focus in the Web UI is a shade, not a ring: the global `:focus-visible` rule in `frontend/src/styles.css` paints `--focus-shade-strength` (10% light, 16% dark) of the foreground over the focused element. An `input` or `textarea` that declares `bg-transparent` has no surface of its own, so the rule skips it and the field must show focus another way: its rounded wrapper takes `focus-within:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),transparent)]` (the composer shell mixes into `--composer-bg` instead), or the field itself takes `focus-visible:bg-[...]` with the same value. `tests/composer-focus-shade-3046.test.ts` fails when a transparent text field has neither on itself nor on the wrapper right above it.

### Web UI Learn

The Learn dialog uses one renderer (`frontend/src/components/learn/`) and the typed catalog in `frontend/src/learn/`, under `packages/kollabor-webui/`. Each topic's JSON defines workflows, exact entry points, steps, command examples, expected results, recovery, and product media. Keep topic IDs stable and change the shared renderer for repeated presentation changes. See [Learn maintenance](../../features/learn.md) for the content contract and recording process.

Desktop images and optional recordings live in `frontend/public/learn/`. The phone-app build inlines only referenced image previews through `frontend/scripts/learn-phone-media-plugin.ts`; it uses those previews and written steps without requesting unsigned media or changing the portal CSP. Validate the catalog with `frontend/tests/learn-catalog.test.ts` and the actual browser surface with `tests/tmux/specs/learn_web_workflows.json` (requires the frontend dependencies and a Playwright-compatible Chromium executable).

## Project Structure

```
.
├── kollabor/                       # Core orchestration
│   ├── application.py             # Main TerminalLLMChat class
│   ├── cli.py                     # CLI entry point
│   ├── commands/                  # Slash command system
│   │   ├── registry.py           # Command registration
│   │   ├── executor.py           # Command execution
│   │   ├── profile_command.py    # Profile management
│   │   ├── mcp_command.py        # MCP server management
│   │   └── system_commands/      # System command handlers
│   ├── llm/                       # LLM orchestration layer
│   │   ├── llm_coordinator.py    # Main coordinator
│   │   ├── hook_system.py        # LLM hooks
│   │   ├── streaming_handler.py  # Stream processing
│   │   ├── message_handler.py    # Message flow
│   │   ├── session_manager.py    # Session lifecycle
│   │   └── permissions/          # Tool permission system
│   ├── config_hooks.py           # JSON hook loading
│   ├── fullscreen/               # Fullscreen command integration
│   └── logging/                  # Logging configuration
├── packages/                      # Extracted packages
│   ├── kollabor-ai/              # LLM services (kollabor_ai)
│   ├── kollabor-tui/             # Terminal UI (kollabor_tui)
│   ├── kollabor-events/          # Event system (kollabor_events)
│   ├── kollabor-config/          # Configuration (kollabor_config)
│   ├── kollabor-agent/           # Agent runtime (kollabor_agent)
│   ├── kollabor-plugins/         # Plugin framework (kollabor_plugins)
│   ├── kollabor-engine/          # Engine server (kollabor_engine)
│   ├── kollabor-rpc/             # RPC transport (kollabor_rpc)
│   └── kollabor-webui/           # Web UI (kollabor_webui)
├── plugins/                       # Plugin implementations
│   ├── modern_input_plugin.py
│   ├── hook_monitoring_plugin.py
│   ├── mcp_plugin.py, mcp_status_plugin.py
│   ├── agent_orchestrator_plugin.py
│   ├── context_service_plugin.py, context_compaction_plugin.py
│   ├── resume_conversation_plugin.py
│   ├── hub/, altview/, modern_input/, deep_thought/, fullscreen/
│   └── [other plugins]
├── bundles/                       # Agent bundles
│   ├── agents/                   # Agent definitions (prompts + agent.json skill names)
│   │   └── _base/                # Shared base template (all agents inherit)
│   └── skills/                   # Agent Skills: <name>/SKILL.md ([agentskills.io](https://agentskills.io/specification))
├── tests/                         # Test suite
│   ├── tmux/                     # JSON-based UI tests
│   │   ├── specs/                # Test specifications
│   │   ├── lib/                  # Test framework
│   │   └── README.md
│   ├── unit/, integration/, visual/
│   └── test_*.py
├── docs/                          # Documentation
│   ├── features/                 # Feature specifications
│   ├── guides/                   # Developer guides
│   ├── reference/                # API and architecture reference
│   ├── providers/                # Provider setup guides
│   ├── mcp/                      # MCP documentation
│   └── plugins/                  # Plugin specifications
├── main.py                       # Entry point
└── .github/scripts/              # Repository automation
```

**Runtime data (`~/.kollab/`):**
```
~/.kollab/
├── config.json                   # User configuration
├── agents/                       # Global agent definitions
└── projects/                     # Project-specific data
    └── <encoded-path>/
        ├── conversations/        # Conversation history (JSONL)
        └── logs/                 # Application logs
```

## Current State

Monorepo with 8 extracted packages. Recent development:
- Unified tool pipeline -- single code path for native + XML tools, plugin tags are real tools via `register_plugin_tag()`/`register_plugin_handler()`
- Structured crystallized memories -- CrystalStore with keyword extraction, dedup, nudge system, dreaming
- Agent prompt consolidation -- shared base template (`bundles/agents/_base/`), removed 28k lines of duplicate skill files
- 43 hub pipeline tags (hub_msg, scratchpad, task management, change feed, agent ops, vault_write)
- Vault system with three-tier persistence (stream, working memory, crystallized)
- LLM service refactored into llm_coordinator.py + extracted modules
- Dynamic system prompt rendering with `<trender>` tags
- Environment variable configuration for LLM profiles
- OAuth login (OpenAI)
- MCP integration
- Tool permission system with risk assessment

**The codebase uses Python 3.14+ with async/await throughout.**
