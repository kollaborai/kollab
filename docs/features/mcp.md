---
title: "MCP (Model Context Protocol)"
created: 2026-02-24
modified: 2026-11-16
status: active
---
# MCP (Model Context Protocol)

MCP enables Kollab to integrate with external tools and services through local
stdio servers and remote Streamable HTTP servers. This allows the LLM to
interact with filesystems, databases, APIs, and more.

Remote HTTP supports anonymous servers and local-device OAuth sign-in. Remote
and phone sign-in are still under development. The remaining protocol work is
tracked in [the client specification](../specs/mcp-standard-client.md).
If a remote tool call is interrupted, it may already have changed the server;
check the server's state before retrying.

## Overview

MCP servers provide tools that the LLM can call:

| Server | Tools | Use Case |
|--------|-------|----------|
| Filesystem | `read_file`, `write_file`, `create_directory` | File operations |
| Git | `git_status`, `git_log`, `git_commit` | Version control |
| GitHub | `create_issue`, `create_pull_request` | GitHub integration |
| Brave Search | `brave_web_search` | Web search |
| SQLite | `query_sqlite_db` | Database queries |
| Puppeteer | `puppeteer_navigate`, `puppeteer_screenshot` | Browser automation |

## Quick Start

### 1. Create Configuration

```bash
# Global config
mkdir -p ~/.kollab/mcp
cp docs/mcp/mcp_settings.example.json ~/.kollab/mcp/mcp_settings.json

# Project config
mkdir -p .kollab/mcp
cp docs/mcp/mcp_settings.example.json .kollab/mcp/mcp_settings.json
```

### 2. Configure Servers

`~/.kollab/mcp/mcp_settings.json`:

```json
{
  "servers": {
    "filesystem": {
      "type": "stdio",
      "command": "npx -y @modelcontextprotocol/server-filesystem /Users/yourname",
      "enabled": true
    },
    "git": {
      "type": "stdio",
      "command": "npx -y @modelcontextprotocol/server-git --repository .",
      "enabled": true
    }
  }
}
```

### 3. Start or Reload Kollab

Servers auto-connect on startup if enabled. If Kollab is already running,
use `/mcp reload` to reload both global and project configuration and reconnect
enabled servers.

## Configuration

### Priority Order

1. Local project - `.kollab/mcp/mcp_settings.json`
2. Global - `~/.kollab/mcp/mcp_settings.json`

Local overrides global for the same server name.

### Server Schema

In App Settings, select **MCP** to manage servers. Agent Settings → **MCP
Servers** shows and controls the selected agent's connections.

To add a remote server, choose **Add Server**, select **Remote HTTP**, enter its
name and server URL, and save it. In the agent's **MCP Servers** settings,
choose **Connect**. If the server requires authorization, follow the sign-in
prompt on the device running Kollab. Remote-device and phone sign-in are not
yet generally available.

Some authorization providers require a published OAuth client metadata
document. If the provider supplies one for your client, open **Advanced
sign-in** and enter its HTTPS address as **Client metadata URL**. This address
is a public client identifier, including any query string: do not put secrets
in it. Kollab uses the document when the provider advertises support and uses
dynamic client registration when that is advertised instead. A private metadata
host on a different origin from the MCP server is currently not supported.
Changing the metadata URL selects a different client identity; a new sign-in may
be required, and credentials belonging to the previous identity remain stored.

If the provider has already registered a client for you, save the server first,
then choose **Edit → Advanced sign-in → Set up client registration** on the
computer running Kollab. Enter the
authorization issuer, client ID, and the required client authentication method
and secret. Public clients do not need a secret. For sign-in on this computer,
the provider must allow `http://127.0.0.1/callback` with varying loopback ports.
The secret is kept in this computer's credential storage and is not shown when
you reopen settings. You can replace a saved registration, but sign-in removal
is still under development. Until it is available, a server with a saved or
previously attempted sign-in cannot be deleted or have its URL or transport
changed. Disconnecting does not revoke access at the provider.

Settings sync does not copy a server's saved sign-in or URL query credentials to
another device. Set up those servers on each device; existing local definitions
are kept when sync needs attention.

For a connected server that advertises resources or prompts, expand
**Browse server content** to list resources, templates, and prompts. Read a
resource by selecting it or by entering a URI from a template; select a prompt,
provide its arguments, and choose **Get Prompt**. Content is shown as text for
you to inspect. **Add to Draft** appends it to the open chat for that agent and
device; review the draft before sending. It is never sent automatically. Long lists
show 200 entries at a time. Responses above the display limit are rejected.
Tool, resource-list, and prompt-list changes refresh or mark the relevant
view stale when the server supports notifications. Kollab also monitors each
explicitly read resource when its server supports subscriptions. It monitors up
to 64 resources per server connection and warns if monitoring is unavailable;
disconnecting ends those subscriptions. Interactive server requests appear in
the active chat. Automatic agent use of browsed content remains under development.

For native tool calls, supported vision models on the Responses and Anthropic
providers can receive PNG, JPEG, GIF, and WebP images returned by MCP tools.
Images are held in bounded session memory and expire when that session ends.
Native tool calls can also pass validated WAV audio to GPT-6.3 Astra through
the Responses API. Other provider paths and XML tool calls receive a text notice
for unsupported media. Other audio formats and binary results are not yet passed
to models.

An anonymous remote server can also be configured as:

```json
{
  "servers": {
    "remote-docs": {
      "type": "http",
      "url": "https://example.com/mcp",
      "enabled": true
    }
  }
}
```

The server name and endpoint contribute to remote tool identities. Changing
either changes the tool identities presented to the permission system.
When saved through Kollab, a URL's query is kept in the existing credential
store and is masked in settings. If credential storage is locked, unlock it or
re-enter the URL in Settings → MCP. A query typed directly into a configuration
file remains in that file. Re-save a global server through Settings → MCP to
move its query into protected storage; project-local files are not editable from
that page. The credential store is local to the device and is not copied with
the settings file.

```json
{
  "servers": {
    "server-name": {
      "type": "stdio",
      "command": "command to start server",
      "enabled": true,
      "description": "Human-readable description",
      "env": {
        "ENV_VAR": "value"
      }
    }
  }
}
```

## Common Servers

### Filesystem

```json
{
  "filesystem": {
    "type": "stdio",
    "command": "npx -y @modelcontextprotocol/server-filesystem /allowed/path",
    "enabled": true
  }
}
```

**Tools**: `read_file`, `write_file`, `create_directory`, `list_directory`, `move_file`, `search_files`

### Git

```json
{
  "git": {
    "type": "stdio",
    "command": "npx -y @modelcontextprotocol/server-git --repository .",
    "enabled": true
  }
}
```

**Tools**: `git_status`, `git_log`, `git_diff`, `git_commit`, `git_branch`

### GitHub

```json
{
  "github": {
    "type": "stdio",
    "command": "npx -y @modelcontextprotocol/server-github",
    "enabled": true,
    "env": {
      "GITHUB_TOKEN": "<your-github-token>"
    }
  }
}
```

**Get Token**: https://github.com/settings/tokens (needs `repo` scope)

### Brave Search

```json
{
  "brave-search": {
    "type": "stdio",
    "command": "npx -y @modelcontextprotocol/server-brave-search",
    "enabled": true,
    "env": {
      "BRAVE_API_KEY": "<your-api-key>"
    }
  }
}
```

**Get Key**: https://api.search.brave.com/app/keys

### SQLite

```json
{
  "sqlite": {
    "type": "stdio",
    "command": "npx -y @modelcontextprotocol/server-sqlite --db-path ./database.db",
    "enabled": true
  }
}
```

## Environment Variables

API keys can be set via:

### In Config

```json
{
  "env": {
    "GITHUB_TOKEN": "<your-github-token>",
    "BRAVE_API_KEY": "xxx"
  }
}
```

### Shell Environment

```bash
export GITHUB_TOKEN="<your-github-token>"
export BRAVE_API_KEY="xxx"
```

## MCP Commands

The bare command and `setup` open the interactive MCP manager in the normal
TUI. The manager reads runtime status and provides per-server actions; the
slash subcommands below are also usable from attach mode where supported.

| Command | Description |
|---------|-------------|
| `/mcp` | Open the interactive MCP manager |
| `/mcp setup` | Open the interactive MCP manager (alias) |
| `/mcp show` | Show server status |
| `/mcp list` | Show server status (alias) |
| `/mcp servers` | Show server status (alias) |
| `/mcp tools [server]` | Show available tools |
| `/mcp test <server>` | Test one server connection |
| `/mcp enable <server>` | Enable a server in configuration |
| `/mcp disable <server>` | Disable a server in configuration |
| `/mcp reload` | Reload MCP config and reconnect enabled servers; report failures |
| `/mcps`, `/servers` | Top-level aliases for `/mcp` |

`/mcp status` is accepted as a compatibility alias for `/mcp show`.

Inside the `/mcp` manager:

- `g` toggles the global MCP subsystem (`plugins.mcp.enabled`).
- Space toggles the selected configured server.
- `a` adds the selected available server to the global configuration.
- `d` deletes the selected configured server from the global configuration.
- `t` tests the selected server; `r` reloads enabled servers and reports failures.
- `/` filters; arrows, Page Up/Down, Home, and End navigate; Esc exits.

The manager's add, delete, and enable/disable actions write the global
`~/.kollab/mcp/mcp_settings.json`. Edit `.kollab/mcp/mcp_settings.json`
directly for project-specific configuration, then run `/mcp reload`.

## Session-Requested Servers

An engine session can request configured MCP servers for its daemon. Those
servers are enabled in that daemon's memory and connected individually;
their saved `enabled` settings do not change. Use `/mcp enable` or the Settings
panel to change a saved preference for later sessions.

The Web UI's session panel shows session connection state separately from global
server definitions. If either request fails, it keeps the other source's results,
names the unavailable source, and offers a retry. A missing global definition is
not evidence that an agent supplied the server; edit and delete controls stay
disabled until global configuration is known. Connection controls stay available
when session state is known.

Disconnecting a server from the session panel closes it for that session and
removes its tools from the live agent. The saved MCP settings are unchanged, so
later sessions can still use the server.

## Tool Execution

MCP tools integrate with the permission system:

```
[tool] mcp:filesystem:read_file
[server] filesystem
[path] /Users/you/file.txt

approve? [o]nce/[s]ession/[p]roject/[d]eny
```

Use `mcp:<server>:<tool>` to identify a tool in agent scopes or on-demand
loading. Providers receive a safe wire name tied to the server and tool. A raw
tool name is accepted only when it identifies one registered server; use the
qualified name if multiple servers advertise the same tool.
Reserved characters in either component are percent-encoded, for example
`mcp:reports%3Aarchive:lookup%3Aid`.

## Multiple Instances

Run multiple servers of the same type:

```json
{
  "servers": {
    "fs-work": {
      "command": "npx -y @modelcontextprotocol/server-filesystem /work"
    },
    "fs-home": {
      "command": "npx -y @modelcontextprotocol/server-filesystem /home"
    },
    "git-work": {
      "command": "npx -y @modelcontextprotocol/server-git --repository /work"
    },
    "git-personal": {
      "command": "npx -y @modelcontextprotocol/server-git --repository /personal"
    }
  }
}
```

## Protocol

Local stdio connections currently use JSON-RPC 2.0 and the older initialize
handshake shown below. Remote HTTP connections use the MCP SDK to negotiate
the applicable protocol revision; current revisions do not use this handshake.

### Initialize

```json
→ {"jsonrpc":"2.0","id":"1","method":"initialize","params":{...}}
← {"jsonrpc":"2.0","id":"1","result":{...}}
→ {"jsonrpc":"2.0","method":"notifications/initialized"}
```

The client continuously drains each server's stderr so verbose diagnostics do not
block protocol responses. Diagnostic contents are discarded because they may
contain secrets. When a failed server is known to have exited, startup diagnostics
include its exit code and the number of bytes drained so far.

### List Tools

```json
→ {"jsonrpc":"2.0","id":"2","method":"tools/list","params":{}}
← {"jsonrpc":"2.0","id":"2","result":{"tools":[...]}}
```

### Call Tool

```json
→ {"jsonrpc":"2.0","id":"3","method":"tools/call","params":{"name":"read_file","arguments":{...}}}
← {"jsonrpc":"2.0","id":"3","result":{...}}
```

## Implementation

### Key Files

- `packages/kollabor-agent/src/kollabor_agent/mcp_integration.py` - MCP client and protocol
- `packages/kollabor-agent/src/kollabor_agent/mcp_manager.py` - MCP configuration and server operations
- `kollabor/commands/mcp_command.py` - slash-command handler
- `plugins/altview/mcp_wizard_altview.py` - interactive MCP manager
- `docs/reference/commands.md` - canonical command reference

### Tool Registry

Discovered tools are stored in `tool_registry`:

```python
{
    "tool_name": {
        "server": "server-name",
        "definition": {...},
        "description": "..."
    }
}
```

## Troubleshooting

### Server Not Connecting

1. Test command manually:
   ```bash
   npx -y @modelcontextprotocol/server-filesystem /tmp
   ```
2. Check logs: `~/.kollab/projects/*/logs/kollab.log`
3. Verify Node.js 18+: `node --version`

### Tools Not Available

1. Verify `"enabled": true` in config
2. Open `/mcp` for manager state or `/mcp show` for status output
3. Review logs for initialization errors

### Permission Errors

MCP tools respect the permission system. Use `/permissions` to configure.
