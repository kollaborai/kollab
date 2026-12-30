---
title: "Providers and Profiles"
created: 2026-12-11
modified: 2026-12-11
status: active
---
# Providers and Profiles

A **Provider** is a connection Kollab can use to run a model. It can use an API
key, ChatGPT sign-in, a local server, or an agent app started over ACP. A
**Profile** names one Provider and selects a model and effort. Profiles can be
assigned to the Default, Voice, and Utility jobs.

For provider-specific endpoints, fields, and model details, see the
[provider reference](../providers.md).

## Web Settings > Providers

Open **Settings > Providers** to see saved Providers. The list groups them under
**Harnesses** and **Direct Connections**. Select a Provider to see its details,
including its connection type, model catalog or ACP information, and available
edit, connection-check, and remove actions. Removing a Provider also removes
Profiles that use it after confirmation.
Removal also clears the saved provider and its stored key from personal settings
and the current project's provider settings. If a settings file cannot be
updated, removal reports a failure.

Select **Add Provider** to open the three steps. When adapter availability is
unknown, the dialog stays open and offers Install only after a supported adapter
is confirmed missing:

1. **Provider**: choose an available harness, direct connection, or custom
   endpoint. Harnesses include Claude Code, Codex, OpenCode, Antigravity CLI,
   and Local ACP Command. OpenCode and Antigravity CLI start their own ACP
   server (`opencode acp`, `agy acp`), so install the app and sign in to it
   first (`opencode auth login`, `agy login`). Check Connection suggests
   OpenCode's npm install on macOS and Linux; Windows package managers are
   unsupported, so install its standalone CLI binary there. Direct
   Connections include Anthropic API, OpenAI API, ChatGPT, OpenRouter, Gemini
   API, Azure OpenAI, and Custom Endpoint.
   For another hosted API, type its name in the **More API providers** search
   under the Direct Connections tiles. It lists Cerebras, DeepInfra, DeepSeek,
   Fireworks AI, Groq, Hugging Face, Mistral, Moonshot (Kimi), Nebius Token
   Factory, Perplexity, Together AI, xAI, and Z.ai. Picking one fills in a
   Custom Endpoint in OpenAI format with that provider's name and base URL;
   paste its API key on the Connect step. Any API the search doesn't list still
   works through **Custom Endpoint**.
2. **Name**: set the name used in the Provider list, model pickers, config, and
   terminal. ChatGPT skips this step and uses the fixed **ChatGPT** label in the
   Web UI because its sign-in and token refresh use a fixed profile identity.
3. **Connect**: provide the connection details. Depending on the choice, this
   can be an API key, sign-in, server address, custom endpoint details, or an
   ACP command and environment variables. Use **Check Connection** where
   available, then select **Add Provider**. For an API key connection, you can
   read the key from a named environment variable instead of pasting it.
   The connection description stays visible while the Connect details scroll,
   including when a connection check shows an installation result.
   ChatGPT sign-in retries temporary connection failures automatically. If the
   sign-in is refused, its provider shows **Not Signed In**; select **Sign In With ChatGPT** to start again.
   Temporary connection and server errors do not change the sign-in status.

When adding the first harness Provider, Kollab uses the models found by the
successful connection check while the saved Provider's model catalog refreshes.
The first Profile is created from that catalog and assigned to Default.

Provider cards display a leading mark. Local ACP Command uses a terminal glyph,
and Custom Endpoint uses a server glyph.

After **Check Connection** finds a Provider's models, each model has an on and
off switch, with **All On** and **All Off** for the models the search shows.
Only the models left on show in the model pickers, in the web UI and the
terminal. The Provider's default model always shows. A Provider's details in
**Settings > Providers** have the same switches, and each change saves at once.

The **Profiles** table lists saved model choices. Its **Default**, **Voice**,
and **Utility** columns show each Profile's job assignment. A job cell cycles
through **Use**, **Fallback**, and a dash when selected. A Profile can be
assigned to more than one job.

Refreshing an activated Profile picks up its saved changes while keeping other
Profiles and model choices made only in the current session.

The chat model picker lists added Providers. Engine built-in profiles stay
hidden unless the current session is already using one; its active profile stays
available for model changes. Discovery warnings name only added Providers.

Default is used for standard chats. Voice is used for spoken conversations.
Utility is used for short background work, including conversation summaries
and session titles. If a selected Profile hits a usage limit, rate limit, or
expired sign-in, Kollab reports the problem and offers that job's fallback; it
does not switch automatically. If Utility is unset, those short tasks use
Default.
An OpenAI-compatible `429` response with `insufficient_quota` is reported as a
usage limit, so the notice points to adding credit or choosing another Profile.

In the Agents library, **Launch** opens a sheet to choose a folder and Profile
for one agent. Choosing **Default** uses the Default job Profile, even when the
agent declares a Profile. **Configure & Launch** opens the team sheet, where
each member can use a different Profile. From the terminal, launch a team with
`kollab --hub org <team> --member-profile NAME=PROFILE`; repeat the flag to
choose Profiles for more members.

Choosing a provider for a chat, or signing in for the current session only,
does not change the saved active provider used by new agents. Use the save or
make-default option when the choice should also apply on the next launch.

For a harness Provider, saved ACP command and argument text is private. The
browser receives only a marker (`••••••••`) when a command is configured, or an
empty command when it is not. It also receives the known adapter label or
`ACP adapter configured`; environment variable names may be shown, but their
values are not returned. To change a saved command, replace the complete
command and arguments. Environment values stay on the computer and are not
shown again after saving.

## Terminal

- `/providers` opens the Provider picker, where you can inspect, edit, add, or
  remove a connection.
- `/profiles` opens the Profiles picker. It shows Default, Voice, and Utility
  job assignments and lets you set or clear them. It also accepts a Profile
  name to activate it, `new` to create one, and `default <name>`, `voice <name>`,
  or `fallback <name|off>` to change the corresponding selection.
- `/setup` opens **Add Provider**.

## Jobs configuration

The `kollabor.llm.jobs` configuration block stores the Profile in use and an
optional fallback for each job. An empty string means that no Profile is
selected for that field.

```json
{
  "kollabor": {
    "llm": {
      "jobs": {
        "default": { "use": "Sonnet High", "fallback": "Local Medium" },
        "voice": { "use": "Haiku Fast", "fallback": "" },
        "utility": { "use": "Haiku Fast", "fallback": "Local Medium" }
      }
    }
  }
}
```

Each `use` or `fallback` value is a Profile name. Profiles and job assignments
are shared by the Web UI and terminal.

## Profile details

The engine keeps connection credentials private. Web responses do not include
API keys or harness environment values. Harness responses expose only the
configured-command marker and environment variable names.

When a running detached agent is restarted, its current Profile, model, and
effort carry into the new process. This does not change the saved startup
selection.

OpenAI, Anthropic, Gemini, OpenRouter and Azure OpenAI connections support SOCKS
proxies configured through standard proxy environment variables such as `ALL_PROXY`.
