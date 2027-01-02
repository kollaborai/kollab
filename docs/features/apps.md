# Apps

One place to give your agents more tools: MCP servers, CLI tools and skills, plus mascots for how they look.

- **Web UI**: the **Apps** button in the sidebar (above Settings). Session Controls → **MCP Servers** shows each configured server and its connection status; long names truncate before the status on phone screens.
- **Terminal**: `/mcp`. The manager screen lists the catalog's MCP servers (`a` adds one); `/mcp browse` lists every kind as text.

## what you can add

| kind | what Add does | where it lands |
|------|---------------|----------------|
| MCP server | saves the server and connects it to the current session | `~/.kollab/mcp/mcp_settings.json` |
| CLI tool | installs it with a package manager you already have (brew, npm, uv or pipx) | your PATH |
| Skill | downloads it from its GitHub repo into the skill library | `~/.kollab/skills/<name>/` |
| Mascot | checks a character or hat that ships with Kollab and copies it into the mascot library | `~/.kollab/mascots/` |

Everything you add is available to every agent on this computer, and the
session you added it from uses it right away (no restart).

An MCP server that needs a key (a GitHub token, an API key) asks for it before
it is saved. In the terminal, `/mcp add` saves such a server turned off and
tells you to set the key with `/mcp setup`, so secrets never go through a
slash command.

A CLI tool that needs a login (`gh auth login`, `vercel login`) tells you the
command to run in your own terminal after it installs.

An app that needs a program you do not have installs that program first, when
Kollab can. Add on the OfficeCLI Word, Excel or PowerPoint skill installs
OfficeCLI, then the skill. Add on an MCP server that runs with `npx` or `uvx`
installs Node.js or uv first, on a computer with Homebrew (uv also with pipx).

When Kollab cannot install it, the app says which program is not installed on
this computer. Docker and Node.js have installers of their own, so the button
reads **Get Docker** or **Get Node.js** and opens the download page; the row
changes to **Add** when you come back to Kollab. For any other program **Add**
is greyed out: press it to open the row and read the reason.

A mascot shows up in Agent Settings → Appearance as soon as Add finishes (no
restart). Add checks every file with the engine's mascot validator first; a
package that fails is refused with the file and field named, and nothing is
copied. Remove takes it out again; an agent that wore it goes back to its roster
look and Appearance says so. Clay Walker, Puddle and Hamburger Hat are listed
under **Mascots** (`docs/specs/mascot-extension-system.md`).
To make your own, ask an agent or see [Make Your Own Mascot](../guides/make-your-own-mascot.md); each
mascot row links there.

## terminal

```text
/mcp browse                       a few of each kind, and how many more there are
/mcp search <words>        every match, by name, description or tag
/mcp add <id>              add (e.g. /mcp add context7, /mcp add cli:gh)
/mcp add registry:<name>   show what an MCP Registry server runs, and its code
/mcp add registry:<name> <code>   add exactly that
/mcp remove <id>           remove an MCP server, skill or mascot added from Apps
```

Ids are `<kind>:<id>` (`mcp:github`, `cli:gh`, `skill:pdf`); the bare id works
when only one kind uses it.

## the MCP Registry

The directory is a curated list. Type two or more letters in the search and
Apps also searches the [official MCP Registry](https://registry.modelcontextprotocol.io)
(about 40,000 servers) and lists its matches under **MCP Registry**, after the
directory's own. Kollab has not reviewed these servers, so:

- **Add** first shows the exact command it will run (**Runs**) and the settings
  it needs. Nothing is saved or started until you press **Add** there. If the
  registry entry changed in the meantime, Add refuses and shows the new command.
- A hosted server runs through `mcp-remote` (`npx -y mcp-remote <url>`), so only
  that bridge runs on your computer. A package runs the publisher's code with
  `npx`, `uvx` or `docker run`.
- Apps won't add a server it can't run safely, and its row says why: a secret on
  a command line, a header or address that would read this computer's
  environment or paths, a setting such as `NODE_OPTIONS` or `npm_config_registry`
  that changes what gets installed, or a docker flag that reaches past the
  container (`-v`, `--privileged`, `--network`).
- An added registry server is listed under **MCP Servers** with a **Registry**
  badge. Remove and Turn On work like any other server.

The registry is sometimes slow: a search takes from under a second to about
30 seconds, and its results are kept for 10 minutes. In the terminal,
`/mcp search <words>` lists registry matches after the directory's; it waits up
to 10 seconds, and a slower search keeps going so the same search a moment later
answers at once. `/mcp add registry:<name>` shows the command and a code;
nothing is saved until you run it again with the code.

## states

- **Added**: installed (MCP: saved and on; CLI: on your PATH; skill or mascot: in the library)
- **Turn On**: an MCP server that is saved but off
- **Add**: available
- **Add (disabled)**: something it needs is missing, e.g. `npx` for a Node server

Skills that ship with Kollab are listed under **Built-in Skills** and are
always there. Skills you wrote yourself (in `~/.kollab/skills` or a project's
`.kollab/skills`) are listed under **Your Skills**. Apps never deletes either;
Remove only deletes a skill folder that Apps downloaded, an MCP server Apps
added (a server you set up by hand under the same name keeps its config), or a
mascot whose files are still the exact ones Apps placed (a file you changed, copied back by hand or put in
with `kollab --mascot install` makes the mascot yours, and it stays; Apps keeps its list in
`~/.kollab/mascots-from-apps.json`).
**N installed** counts everything added except the built-in skills.

## adding your own entries

Put extra entries in `~/.kollab/apps.json` with the same shape as the bundled
catalog (`bundles/data/apps.json`, schema in `docs/specs/apps-marketplace.md`).
An entry with the same kind and id replaces the bundled one. Check it with
`python scripts/validate_apps.py`.

The runtime also provides a private, checksum-verified Node.js installer for
future integration. It stores the pinned release in Kollab's local data directory
without changing PATH or shell configuration. Existing Node.js installations
remain preferred. The installer is not yet connected to the Apps screen.
