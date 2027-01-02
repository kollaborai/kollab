---
title: "Slash Commands"
created: 2026-02-24
modified: 2026-11-17
status: active
---
# Slash Commands

Slash commands provide a way to interact with Kollab features and execute operations directly from the chat interface.

## Command Menu

Type `/` to open the command menu. Commands are filtered as you type:

```
/input>
  /

  Available Commands:
  ├─ help           Show available commands
  ├─ llm            Browse model loadouts
  ├─ setup          Configure a provider connection
  ├─ model          Select a model or reasoning effort
  ├─ agent          Switch agent bundles
  ├─ hub            Coordinate hub identities
  ├─ permissions    Manage permission settings
  ├─ mcp            Manage MCP servers
  └─ save           Save conversation
```

Use arrow keys to navigate, Enter to execute.

## Built-in Commands

### Core Commands

| Command | Aliases | Description |
|---------|---------|-------------|
| `/help` | `?` | Show available commands |
| `/version` | - | Display version information |
| `/save` | - | Save conversation (transcript, markdown, jsonl, clipboard) |
| `/llm` | `/loadout`, `/ld` | Switch model loadouts (provider + model + params) |
| `/model` | `/mod`, `/m` | Select a model; `/model effort <level>` sets reasoning effort |
| `/setup` | `/onboard`, `/wizard` | Configure a provider and save a profile |
| `/agent` | - | Select or clear the active agent bundle |
| `/skill` | `/skills` | Load or unload Agent Skills |
| `/hub` | - | Inspect and coordinate the local agent mesh |
| `/permissions` | `/perms`, `/security` | Manage permission modes |
| `/mcp` | `/mcps`, `/servers` | Open the MCP manager |
| `/resume` | - | Resume previous conversation |
| `/sessions` | `/history` | Browse, search, and resume conversations |
| `/fork` | `/forks` | Browse previous conversations |
| `/branch <id> <index>` | - | Branch a saved conversation at a message |
| `/terminal` | `/tmux`, `/t` | Manage tmux sessions |
| `/login` | - | OAuth login for providers |
| `/config` | `/settings`, `/preferences` | Edit configuration |
| `/status` | `/info`, `/diagnostics` | Show runtime diagnostics |
| `/updates` | - | Browse recent release notes |
| `/matrix` | - | Matrix rain effect |
| `/widgets` | `showcase`, `widget-showcase`, `storybook` | Interactive widget gallery |

### Session Pickers

In Web UI chat, `/resume`, `/resume search <query>`, `/fork`, `/fork search
<query>`, and filtered `/resume` lists such as `/resume --limit <count>` show
session rows with details and a follow-up `/resume <session_id>` command.
`/branch` rows show `/branch <session_id>`, including `/branch current` for
the active conversation; branch-point rows show
`/branch <session_id> <message_index>`. Rows without a safe follow-up are
hidden; if none remain, the command's message is shown.

### Web UI Recovery

In a Web UI chat, `/welcome` reopens the welcome guide at the step where it was
left. The guide's Skip and close controls show this command in a dismissible
notice; finishing the guide does not show that notice.

The Web UI command menu loads the selected session's live command catalog. While
it loads, after an empty result, or when the request fails, the composer shows
that state instead of offering an unverified built-in list. An unavailable
catalog can be retried without losing the text in the composer. Engines that
return 404 because they do not support the catalog endpoint use a labeled
built-in compatibility list; other request failures stay visible.

### Subcommands

Many commands support subcommands:

```
/llm              → Opens the loadout picker
/llm fable-slim   → Activates a loadout by name
/llm new          → Create a loadout (pre-filled form)

/mcp                    → Opens MCP manager
/mcp setup              → Opens MCP manager (alias)
/mcp show               → Shows server status
/mcp list               → Shows server status (alias)
/mcp servers            → Shows server status (alias)
/mcp tools [server]     → Shows available tools
/mcp test <server>      → Tests one server connection
/mcp enable <server>    → Enables a server in config
/mcp disable <server>   → Disables a server in config
/mcp reload             → Reloads config, reconnects enabled servers, and reports failures
```

`/mcp status` is accepted as a compatibility alias for `/mcp show`. The
top-level aliases `/mcps` and `/servers` open the manager. In the manager,
press `g` to toggle global MCP; Space toggles, `a` adds, `d` deletes, `t`
tests, `r` reloads and reports failures, `/` filters, and Esc exits. See
[features/mcp.md](mcp.md) for configuration details.

## Command Categories

Commands are organized by category:

- `SYSTEM` - Core system operations
- `LLM` - LLM and profile management
- `UI` - Interface and display settings
- `AGENT` - Agent and skill management
- `PERMISSION` - Security settings
- `MCP` - MCP server management
- `CUSTOM` - Plugin-provided commands

## CLI Invocation

Commands can be invoked from the command line:

```bash
# Show the current CLI surface
kollab --help

# Execute a hub command without opening the TUI
kollab --hub status

# Start the local engine and browser UI
kollab --web-ui
```

## Implementation

### Registry

`kollabor/commands/registry.py` - Central command registry

```python
from kollabor_events.models import CommandDefinition

command_def = CommandDefinition(
    name="mycommand",
    description="My custom command",
    category=CommandCategory.CUSTOM,
    aliases=["mc", "mycmd"],
    handler=my_handler_function,
    subcommands=[
        SubcommandInfo("action1", "", "Execute action 1"),
        SubcommandInfo("action2", "<arg>", "Execute action 2"),
    ]
)
command_registry.register_command(command_def)
```

### Executor

`kollabor/commands/executor.py` - Handles command execution, error handling, and event bus integration.

### Parser

`kollabor/commands/parser.py` - Parses slash command input into structured commands.
Unquoted Windows drive, UNC, and rooted path arguments retain their backslashes,
including a trailing separator before another token. Multi-segment relative
paths also retain their backslashes, including around `.` and `..` components
and a trailing separator before another token. Quote paths that contain spaces or shell-escaped characters.

## Plugin Commands

Plugins can register custom commands:

```python
from kollabor_events.models import CommandDefinition, CommandCategory

class MyPlugin(BasePlugin):
    def register_hooks(self, event_bus):
        cmd = CommandDefinition(
            name="mycommand",
            description="Plugin command",
            category=CommandCategory.CUSTOM,
            plugin_name="my_plugin",
            handler=self._handle_command,
        )
        self.command_registry.register_command(cmd)
```

## Reserved Commands

These core commands cannot be overridden by plugins (from registry.py):
`help`, `version`, `config`, `status`, `permissions`, `agent`, `skill`, `model`,
and `cd`. Provider setup and model switching use `/setup` and `/llm`; `/profile`
is historical terminology, not the current interactive command.

## Command Result Display

Commands return `CommandResult` objects:

```python
from kollabor_events.models import CommandResult

return CommandResult(
    success=True,
    message="Operation completed",
    display_type="success",  # info, warning, error
    data={"key": "value"},
)
```

## Events

Commands emit events:
- `SLASH_COMMAND_DETECTED` - Command recognized
- `SLASH_COMMAND_EXECUTE` - Execution started
- `SLASH_COMMAND_COMPLETE` - Execution finished
- `SLASH_COMMAND_ERROR` - Execution failed
