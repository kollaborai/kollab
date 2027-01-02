# Web Settings Panels

The web UI (`kollab --web-ui`) has a **Settings** dialog with a left menu of app settings areas and an **App Settings / Agent Settings** switch. Each area appears only when its content is available. Configuration, Network and Voice use the same daemon-owned state as the terminal's `/config`, `/connect` and `/voice config` panels. Providers is a custom area for provider connections, model catalogs and Profiles assigned to jobs; Add Provider opens a three-step connection flow. Prompts is browser-only: it edits shared prompt libraries and picks which sections each role sends, per model variant, without changing bundled files ([Prompt Libraries and Roles](prompt-libraries.md)). On a phone Settings opens to the area menu, then shows the selected area as a second screen with Back to the menu.

Design and deviations: [`docs/specs/webui-unified-config.md`](../specs/webui-unified-config.md).

Settings rows, selected choices, and list boxes use theme-aware foreground shades so their surfaces remain visible in both light and dark themes.
Successful panel actions and the Session connected indicator use the theme highlight; failed actions show an error color.
Tabs are plain words; a line in the theme highlight color marks the active one.

The gear at the bottom of the session model picker opens **Providers** directly. Opening it does not change the session model or provider.

## App Settings areas

| Area | What it is | Where a change goes |
| --- | --- | --- |
| Sidebar Settings | Preview agent names, activity, provider icons, models and dock motion. | **Save** applies the display preferences in this browser. |
| Agent Types | Shared role names, prompt sections, tools and skills. | **Save Agent Type** writes a new version on the selected engine. |
| Configuration | Core configuration fields, in collapsed sections with a count per section. Plugin settings have their own Plugins area. Checkboxes, sliders, dropdowns and text fields; managed settings are read-only. | The footer saves to **Project** (`.kollab/config.json` in the workspace) or **Globally** (`~/.kollab/config.json`). The two real paths are printed on the buttons. Only values that differ from the defaults are written. |
| Providers | Provider connections and model catalogs, plus Profiles assigned to Default, Voice and Utility jobs. Add Provider opens the connection flow; existing providers can be inspected, refreshed and edited. Set a model as default in its Models list before switching off the previous default; Edit Provider also lets you enter the default model. | The engine's provider profile and job APIs. |
| Network | Overview shows the network and this device. Access contains trust, device name, join requests, and New Join Code. Knocks contains incoming and outgoing knocks, missed knocks, blocked routes, contacts, and who may knock. | The network state the terminal `/connect` and `/connect knocks` use. |
| PhoneLink | Link a phone with an expiring QR code and local approval over the existing Kollab connection. | Private phone identities on this computer; no provider credential sync to the phone. |
| Voice | Transcript context, speech engine, Kokoro and VibeVoice settings, plus transcription, microphone and current readiness (terminal `/voice config`). | **Save for This Device**, to `~/.kollab/voice/preferences.json` on the device running Kollab. Saving never starts listening. |
| Prompts | Libraries (Defaults plus your own) and Roles. Tick the sections a role sends, per variant (All Models, Local Models...), edit a section for every role or only one, and preview the assembled prompt. | Library edits in `~/.kollab/prompt-libraries/<library>/<key>.md`, role picks in `~/.kollab/prompt-roles/<role>.json`, a role's own copy in `~/.kollab/prompt-overrides/<role>/<key>.md`; bundled prompt files are unchanged. |
| Plugins | Installed, development and built-in plugins, their declared uses, background processes and settings. PhoneLink shows a read-only view; install and management actions require a local page. | The engine plugin registry and each plugin's settings store. |

A change that is not saved yet is marked "changed" on its field; closing the dialog with unsaved changes asks first.
Dropdown settings accept only an offered value; boolean choices are distinct from numeric choices.

On phones, Gem Studio opens as a full-screen sheet with a compact preview and a scrolling column of controls.

## Sidebar Settings

Open **App Settings → Sidebar Settings**. The shortcut in an agent's
actions menu opens the same page. Preview **Agent Names**, **Last Activity**,
**Provider Icons**, **Model Names** and **Dock Motion**. Select **Save** to
keep them in this browser, even when viewing an agent on another device.
**Reset Display** previews the defaults. Select **Save** to apply them.
Pins, folders and rooms stay in place.
The blue dot marks new activity observed while another chat was open.
Amber indicates an approval is waiting. Provider icons identify recognized
connections. A custom endpoint can have no matching logo.

## Agent Settings

The Session connection card shows when the selected agent's background process started in local time and its elapsed lifetime. The duration updates while the card is open; refresh loads the latest daemon state, including for agents on other devices. When the start cannot be determined, the card says so.

The scope switch is at the top of the Settings menu. **Agent Settings** has Appearance and Session for one agent. Agent Settings opens on Session from an agent row or a live agent's gem. Session is the first area. Edits go to the agent it was opened for, even while another chat is active.

The black Top Hat has a light rim around its crown and band so its shape stays visible against dark backgrounds.

On narrow screens, the gem preview stays visible as you scroll through appearance options in Agent Settings or Gem Studio.

| Area | What it is | Where a change goes |
| --- | --- | --- |
| Appearance | The agent's gem look, the same editor as Gem Studio. Shown only while the agent is online; for an offline agent the dialog opens on Session. | Saved the same way as Gem Studio. |
| Session | That agent's model and profile override, and its Hub switch. The model picker offers profiles, model search, favorites and effort choices, including harness models. Picks apply immediately. The switch shows the state the engine confirmed; if a change fails, it goes back and shows the error. | The override lasts as long as the session. The Hub switch joins or leaves the hub. |

The built-in gem hats include outlines on pale details so their shapes remain visible against light backgrounds.

A gem finishing a longer task completes its celebration before showing resumed work. Errors and offline status appear immediately.

Within Gem Studio, the Hat tab lists holiday groups in the same order as the Season choices.

## Version and build identity

Settings → Agent Settings → Session → Versions shows the engine, frontend bundle, and frontend build ID. The Web UI asks for a reload only when the engine release differs from the bundle or their known build IDs differ. A source build's short engine SHA is compared with the frontend build SHA; missing or malformed build IDs do not claim the builds match and do not trigger a reload by themselves. The notice includes the page release and build ID alongside the engine version.

## Network sections

The Network area has four sections:

- **Overview** shows the daemon's current network, trust, device, connection, and agent details. Its Knocks Address is plain text from the connection that owns the network, with a Copy action only when the daemon explicitly permits it. A missing address reads **Unavailable**. Copy reports the browser's actual result; it does not open the address.
- **Access** shows Trust as one choice among the options supplied by the daemon. Changing a choice uses the existing trust action and its permission semantics. The device-name field has an explicit **Save** button; its unsaved text stays intact when switching sections or changing Trust. Pending join requests refresh automatically every two seconds while Access is visible and keep their Accept and confirmed Reject actions. **New Join Code** still shows a one-time reveal with no Copy action while requests refresh.
- **Devices** lists this computer and agents on connected devices. Select a device and agent to see the workspace and open its App Settings or Agent Settings. The settings header names the destination. Open network trust lets members edit supported settings by default. Turn off **Allow Remote Edits** on this computer to keep authorized remote access read-only. Credentials and device authorization use the target device's own controls.
- **Knocks** shows the existing `/connect knocks` controls and rows: Who May Knock, expected and blocked routes, incoming and outgoing knocks, missed knocks, blocked routes, contacts, who sees each contact's messages first, messages waiting for you, and devices let in for an hour. A waiting message too long for its row can only be declined here; the Knocks card in an agent's session panel shows all of it, with Accept. Recent is only on that card. Expected and blocked route text stays local until **Apply** or Enter; a successful submission clears only that field, while rejection keeps its text and field error. Who May Knock still changes immediately. Row confirmations and **Clear Missed** keep their existing actions. Refresh reloads this section without leaving it or discarding an unsaved device name.

Sections do not create another network state or action path. Join forms and wizards still open on the existing panel stack and return with Back. A read-only or unavailable network shows its existing notice and no extra actions; a device with no network retains **Start a New Network** and **Join With a Code** in Overview.

Switching top-level settings areas retains Knocks route drafts. Leaving Knocks for Overview or Access closes that child view and discards its unsaved route text, matching Back. The device-name draft remains on the Network root until saved or the dialog closes.

## Stopping a chat turn

When Stop or Send Now stops a turn before the agent answers, the chat says
“Stopped before the agent answered.” A turn that finishes with no reply instead
shows “The model sent an empty reply.”

## Slash commands in the chat

Typing a panel command in the web chat opens its area instead of sending a message:

| You type | Opens |
| --- | --- |
| `/config` | Settings, Configuration |
| `/llm` | Settings, Providers |
| `/model` (also `/mod`, `/m`) | Settings, Providers |
| `/setup` (also `/onboard`, `/wizard`) | Settings, Providers |
| `/connect`, `/connect code`, `/connect knocks` | Settings, Network |
| `/voice config` | Settings, Voice |
| `/prompts` | Settings, Prompts |

`/voice`, `/voice on` and `/voice off` control listening through normal chat commands. `/voice status` reports runtime diagnostics.

`/model effort high` and `/llm <name>` with an argument run as typed and answer in the chat. Picking a command from the slash menu opens its area too. A command that only works in a terminal (`/matrix`, for one) answers "needs the terminal UI" and the turn ends; it never hangs.

The terminal commands continue to open their existing fullscreen screens; `/prompts` is a web-chat panel command. An attached terminal (`kollab` in daemon mode) still opens `/config`.

## Secrets and join codes

- A secret setting (API keys, tokens) is shown as a password field. The server tells the page only that it is set, never its value. Leave it alone to keep it; clear it to remove it.
- A join code is shown once, with a countdown, and has no copy button. It is dropped when you press Done, close the dialog or it expires.
- `/connect` refuses a join code typed as an argument. Join codes are redacted from the engine's log output and from the saved conversation.
- Panel payloads can carry secrets, so they are never logged.

## Read-only network

One process per workspace runs the network. When that is another chat in the same web UI, the engine answers this chat's Network area from that chat's daemon, Knocks and New Join Code included, so every chat in the folder shows the full area. Only when a terminal window, or an agent left running by an earlier web UI, runs the network does the Network area show the network and device read-only, with one plain line saying so; connect actions then answer 403.

## Config reloads

The daemon polls the config files once a second and reloads when another process saved, so a terminal `/config` Global save reaches a running daemon (and its web UI) within a second or two.

## Keyboard focus

The web UI shows keyboard focus mainly as a change in surface shade rather
than a ring (#2947). A global `:focus-visible` rule in
`packages/kollabor-webui/frontend/src/styles.css` replaces the outline and Tailwind
rings on most controls (a few components still set their own ring) and paints an inset shadow in the control's own text color at
`--focus-shade-strength` (10% in light, 16% in dark). It skips `html`, `body`
and dialogs. Under forced colors the control uses the system `Highlight` and
`HighlightText` colors instead. Selection and hover styles are separate from the focus rule. A ring that
marks a validation error can be hidden while the control has focus.

## Testing

- Frontend summary, copy-metadata, and Knocks draft contracts: from `packages/kollabor-webui/frontend`, run `node --test tests/panel-summary.test.ts tests/option-label.test.ts tests/knocks-controls.test.ts`. Clipboard permission, typing and Apply, and the rendered Network sections need a browser check separately.
- `tests/unit/test_fullscreen_unavailable.py`, `tests/unit/test_altview_unavailable.py`: web commands never open a fullscreen view.
- `tests/tmux/specs/config_attach_daemon_opens.json`: default (daemon plus attached window) launch in a throwaway HOME; the attached `/config` opens and a Global slider save persists in the file. Run with `tests/tmux/lib/test_runner.sh tests/tmux/specs/config_attach_daemon_opens.json`.
