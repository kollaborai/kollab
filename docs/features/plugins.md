# Using plugins

Plugins extend Kollab with features such as commands, views, background processes,
agent runs and hooks. Install only plugins you trust: plugin code runs as your user
and can access your files and credentials. The permission review is **not a sandbox**.

## Install a plugin

On the computer running Kollab, open **Settings → Plugins**, choose **Add Plugin**,
enter the plugin's Git URL and review the source, pinned commit, contributions
and declared uses. Choose **Add Plugin** to approve and install it, or **Cancel**
to stop. You can also add a plugin from the Plugins section of Apps. PhoneLink
shows plugin settings read-only; manage plugins on the computer itself.

In a terminal, use:

```sh
kollab plugin add <git-url>
```

You can append `#<ref>` to the URL to select a Git ref. Review the prompt and
confirm the installation. This command needs an interactive terminal. Kollab pins
installed code to the reviewed commit; updates require another review and
confirmation. Nothing updates automatically.

## Review permissions and manage plugins

The review lists what a plugin adds and what it declares it uses. Approving the
install or update grants its declared uses; there is no individual grant toggle
in the review. These entries mean:

| Declared use | Meaning |
| --- | --- |
| `agents` | Start agent runs that ask for approval before each tool call. |
| `agents:unattended` | Start runs in `trust_all` mode, allowing tools without asking. |
| `secret:<NAME>` | Read the named plugin secret through Kollab or give it to an eligible read-only agent run. |
| `run:<programs>` | Declare programs the plugin runs itself. |
| `net:<hosts>` | Declare hosts the plugin contacts itself. |
| `files:<paths>` | Declare files or paths the plugin accesses outside its data folder. |

Kollab refuses undeclared agent, unattended-agent and secret requests made
through its plugin interfaces. The `run:`, `net:` and `files:` entries describe
what the plugin says it does; Kollab does not enforce them as restrictions.
Plugin code and agents with shell access can act outside those interfaces with
your permissions. Review the source and trust the publisher before approving.

In **Settings → Plugins**, select an installed, development or built-in plugin to
see its details, uses, settings and background processes. Installed plugins can
be updated or removed; installed and built-in plugins can be switched on or off.
Turning one off stops its background processes. Disable or removal is refused
while its agent runs are active; cancel those runs first. Removing a plugin with
`kollab plugin remove <id> --purge` also deletes its data folder after confirmation.
Use `kollab plugin list` to see the terminal list.

## Make your own plugin

Create Plugin comes with Kollab and is off at first. Open **Settings → Plugins →
Create Plugin**, switch it on and choose **Approve and Enable**. Then open the chat
that works in the folder you want to use, and choose **Create Plugin** in the menu on
the right.

1. Pick a template. An agent starts to fill its panels.
2. Drag the **Panel** icon to where you want a panel, and write in it what it should do, or
   press **Talk** and say it. Kollab writes it down on your own computer and keeps no sound.
3. Use the refresh icon on a panel whenever you want new content.
4. Choose **Make Plugin**, then **Add to Kollab**, and review it like any other plugin.
   It starts with what its panels show now and with your notes, so look at those before
   you give the plugin to somebody else.
5. To change it later, open the plugin and choose **Edit Layout**. Your changes are saved at once.

A panel can list the text files (`.md`, `.markdown`, `.txt`) of that folder, open one in an
editor, or hold your own notes. Only **Save** changes a file, and Kollab keeps the version
from before. Filling a panel about a document sends that document, and the start of the
others in the list, to the model you picked.

## Give a plugin a secret

After approving a plugin that declares a secret, select it in **Settings →
Plugins**. Under **Secrets**, enter the value beside the named secret and choose
**Save**. A saved value is never shown again; use **Replace** to change it.
Values are kept in Kollab's secret store in a slot for that plugin. Saving a
secret starts or restarts background processes that receive it. If saving fails,
check that the secret store is open and try again.

Alternatively, in a terminal, run `kollab plugin secret <id> <NAME>` and enter
the value at the hidden prompt. Use `--replace` to overwrite a saved value. Only
names granted to that plugin can be saved. Avoid putting the value in a command
argument or shell history.

## Plugin agent runs

A plugin can start a one-turn agent session using a configured loadout. Active
runs appear in the sidebar under the plugin's **Agent Runs** group; open a run
to follow its chat and trajectory. The plugin can set a working folder, allowed
tools and time and token limits. Runs normally ask before every tool, including
when the project has saved approvals; unattended runs need the separate
`agents:unattended` grant. A run can receive a granted secret only when its tools
are restricted to file-read, file-grep and file-glob. These safeguards do not
confine plugin code or an agent with a shell.

For plugin authors, see the [development guide](../plugins/development.md) and
[plugin design](../specs/plugins.md).
