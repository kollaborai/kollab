# Changelog

All notable changes to Kollab will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.37.0] - 2027-01-02

### Added
- Open provider settings directly from the session model picker. (#3901)
- Read-only terminal calls can run approved command sequences joined with && (#3869).
- Add a private, verified Node.js runtime installer for future adapter setup (#3788).
- A server can hear you and speak in place of a Mac: one of your own with a graphics card, your company's, or an online
  service. In Settings → Voice → Runs On press Your Own Server or Online Service, type its address and press Test. Kollab has
  it speak a sentence and hear it again, and uses it only when that works. It connects with the API that most speech servers
  have, with LiveKit, or with a small WebSocket protocol that is described in the new guide (#3685).
- A spend limit now also stops a chat with Claude Code. Codex does not say what it costs, so its chats show No price known (#3559).
- Kollab can tell a paired phone when an agent finishes or needs approval; the phone app shows it in a later version (#3534).
- Editors can use Kollab ACP v2 for session replay, approval modes, permissions, attachment, cancellation, and close. (#3431)
- Knocks gets a Recent list of messages from contacts from the last day, newest first, each with what became of it: waiting for you, waiting for its agent, delivered, refused, declined or ended (#3074).
- Let In Once: a ringing knock can let its device message one of your agents for one hour, without saving it as a contact. End Now ends that hour early (#3073).
- Knocks: choose who sees a contact's messages first. Always Allow lets it message any of your agents, Allow Some Agents only the ones you allow, and Ask Me holds each message on the Knocks card and the knock screen until you accept or decline it. Also `/connect trust <device> open|agents|ask` (#3071).
- The first press of the microphone opens one page that sets voice up: it downloads by itself while you listen to the
  seven voices, pick one and read what the microphone shows. Close it and keep working. A ring at the top right of every
  screen fills up with the download, and its card pauses it, says what stopped it, and starts your first talk when voice
  is ready. The setup now belongs to the computer: it goes on when you switch chats, reload the page or restart Kollab
  (#2976).
- Add a user guide for installing and managing plugins, permissions, secrets and agent runs (#2356).
- Voice in the web UI now works on computers that cannot run it, for example a small Linux computer. One of your Macs with an
  Apple chip hears you and speaks, and the agent answers wherever it lives. Kollab picks that computer by itself, or you
  pick it once for all of your computers in Settings → Voice → Runs On. The computer in front of you then downloads 0.1 GB
  instead of 5 GB (#904).

### Changed
- Settings → Voice is one page with a row for each thing, in place of a form with 21 fields, and every change is saved at
  once. Press a name to hear that voice and pick it. Pick another microphone for the computer or phone in front of you,
  and test it. Choose Casual, Neutral or Professional and hear an example. Runs On shows the voice models on your computer
  and brings another one when you ask, and voice goes on with the one you have until it is there. The page needs no open
  chat, and `/voice config` in the terminal uses the same names (#3638).
- Only My Voice, which was called Speaker Gate, learns your voice with the device in front of you, so it also works from a
  phone. What it leaves out is no longer lost: the last ten lines go along with the next thing you say, marked as
  somebody else's. It leaves you out less often, because it now asks for a match of 35 percent, not 45 (#3638).
- An agent thinks as long in a voice talk as it does in its chat. It did not think at all before, which made it faster
  and less careful. Low and Off are under Settings → Voice → How It Talks → More (#3638).
- In the web UI's voice mode you talk to the agent itself. It hears you while it works, answers with what it knows and
  goes on, and says out loud only what is worth hearing; the rest stays in the chat. What you ask while it works shows
  in the queue box until it takes it. Talk over it and it stops talking, not working. Say "stop" to end the work and
  "bye" to end voice. At its spend limit it says that it paused. The old Quick Model setting is gone; the Voice column
  in Settings → Providers → Profiles picks the profile for voice turns. Words spoken over the agent's greeting reach it,
  including during LiveKit's first three seconds (#3506).
- The voice lesson in Learn begins with the microphone in the message box in place of commands, and explains how to mute it
  and go on, and how that differs from ending the talk (#2333).
- The Connect Learn topic now shows an updated network poster that matches the current interface (#2305).
- Without a connection, the phone app says whether the phone has no internet, the relay does not answer, or the computer is offline. When kollabor.ai does not answer, it links to the new status page, https://kollaborai.github.io/status/ (#2173)
- In the phone app, the agent who did something last is at the top of its project (#2169)

### Removed
- The Web UI no longer serves its obsolete checked-in interface when the current frontend bundle is unavailable (#3884).

### Fixed
- Reject oversized project cleanup retention values with an argument error instead of crashing (#3961).
- Reject empty attach targets instead of starting a regular session (#3949)
- Reject non-string OpenAI API keys during configuration validation (#3945).
- Asking whether voice is ready takes milliseconds again, and voice starts a few seconds sooner. Kollab read all 4.5 GB of voice models each time. So Settings > Voice opened slowly, the first setup kept a CPU core busy, and a busy Mac could be called off when another computer wanted to use its voice (#3932).
- Keep Add Provider open when adapter availability is temporarily empty (#3931).
- Respect the symlink setting when reading or writing files through internal links (#3917)
- Keep discovered OpenRouter model prices available for session spend limits (#3903).
- Show successful and failed tool counts separately in collapsed chat groups. (#3900)
- Reduce worker startup context by omitting repeated agent skill catalogs (#3899)
- Reject profile output token limits below 1 during whole-profile validation (#3897)
- Use This Computer's Network now works from any chat in the folder (#3888).
- Improve ACP executable lookup for desktop launches and avoid repeatedly forcing discovery during first-provider setup. (#3885)
- Empty file read pages no longer show a reversed line range. (#3879)
- Keep the provider connection description visible when installation details appear on a phone. (#3876)
- Reject boolean temperature and token limits in OpenAI profile validation (#3820).
- Reject zero line numbers in file read requests. (#3797)
- Prevent concurrent installs of the same ACP adapter from running npm twice. (#3787)
- Isolate local Hub sockets by user account so multiple users can run agents on the same computer. (#3779)
- Install a private Node.js runtime automatically when an ACP adapter needs it (#3777)
- Show installation guidance when a built-in ACP adapter is missing during a model switch (#3775).
- Prevent leftover hover card timers from updating unmounted sidebar components. (#3774)
- Report missing explicit system prompt paths instead of loading an unrelated file with the same name (#3756)
- Explain unanswered web requests and let people retry starting a session. (#3747)
- After you raise an agent's spend limit, the web UI shows again that the agent works: Stop is there until it is done,
  and what it writes comes last in the chat, below a message that you sent in the pause (#3744).
- Preserve Windows path separators around dot components in slash command arguments (#3714)
- Pick another model for a chat while voice is on, and it answers the next thing you say. Before, the old one kept
  answering until you turned voice off and on (#3701).
- While you drag an agent to another place in the list, no small white dot stands beside it anymore (#3695).
- Allow a replacement coordinator to issue working device join codes for an existing network (#3683).
- Reject boolean values for numeric dropdown settings and numbers for boolean choices (#3658)
- Preserve the reason a voice room stream stopped while audio is still being sent (#3646).
- Keep valid providers and MCP servers available when a saved setting has the wrong type (#3611).
- Keep the MCP status line accurate after tool failures and server reconnections (#3610).
- Keep session-only provider switches from changing the saved active provider (#3609)
- Support SOCKS proxies for hosted provider connections. (#3608)
- Remove deleted providers and their saved keys from the current project as well as personal settings. (#3603)
- Read and write crystallized memories as UTF-8 regardless of the system locale (#3601)
- Remove chat-specific tool grants when starting a new chat. (#3600)
- Keep agent instructions current and intact when reopening a conversation (#3599).
- Log ACP permission card decisions without exposing their contents (#3596)
- The microphone button and the slash commands come back by themselves after the connection dropped while a chat opened (#3532)
- On a Mac, a paused child program no longer freezes the agent or the engine. Its time limit and Stop end it as usual (#3509).
- Prevent new profiles from replacing project profiles saved by another window. (#3492)
- Preserve other session profiles and model choices when activating a refreshed profile (#3491)
- On a computer that cannot run voice, the microphone and Settings → Voice say so and show which of your other computers can,
  in place of a setup that never came (#3393).
- Fixed Code Editor background workers being blocked by the web UI security policy. (#3313)
- Refuse mascot models with invalid rotation keyframes or buffer view strides. (#2727)
- Avoid downloading bundled Claude Code and Codex CLIs when current installations are available, and offer recovery if they go missing or become outdated (#2707)
- Show when a saved ChatGPT sign-in has been refused so you can sign in again (#2652).
- Show phone browser download progress and recover from lost app replies (#1977)
- Fix live ACP harness tool cards to show their status and edit diffs. (#1862)
- When you close an agent that runs on another of your computers, the two computers go on answering each other at once.
  They could wait five seconds for each other when both ends closed at the same time (#904).
- A computer that wakes up shows its agents to your other computers within a second or two. It counted as off for up to
  15 seconds after it was back (#904).

### Security
- Refuse editor file reads inside Git metadata directories, including through symlinks (#3916).
- A VibeVoice voice file of your own can no longer run code when it is loaded. Kollab reads only what a voice is made of
  and refuses everything else (#3638).

## [0.36.0] - 2026-12-27

### Added
- The paperclip in the phone app has **Take Photo** on phones whose picker comes without a camera (#3533)
- Kollab now speaks ACP protocol v2 with adapters that support it, falls back to v1 for those that do not, and shows the negotiated version when a session is ready and in the Harness Models panel (#3429).
- Web UI: a file an agent names in chat is now a link when it exists in the agent's folder. Clicking it opens the file
  in the Code Editor, at the line when the message gives one (`src/app.ts:42`) (#3304).
- Set a spend limit for an agent and see its chat cost in Session Controls (#2168)
- Edit waiting text messages from the web and phone chat without losing an existing draft (#2166).
- Kollab can ship built-in plugins with their own web screens. The build packages their web files, they can be
  turned off like any other plugin, and another plugin cannot take a built-in plugin's name (#1673).
- The relay can pass sealed notifications on to push services (#3535).
- The Help menu has Support and Privacy Policy, and the phone app's first screen links to the privacy policy. Both open in
  your browser. (#3380)
- Before its first pairing, the phone app says that your computer sends messages to the AI provider set up there, and asks
  you to agree. (#3380)
- Settings > Providers > Add Provider: a copy icon sits next to the ChatGPT sign-in code, so it no longer has to be
  selected or retyped by hand (#3298).
- Settings > Voice has buttons to record, redo, cancel and delete a voiceprint, with the text to read and a bar that counts the 30 seconds. Voice that is off is turned on for the recording only. The text is longer, so one reading is enough, and nothing read before the speaker model is ready or right after the recording reaches the agent (#3165)
- Share your ChatGPT login with a device on your network: press `s` on its join request, run `/connect share <device>`, or use Settings > Network > Access. One device keeps the login fresh for all of them (#3085).
- An agent's session panel has a Knocks row under Context. Its card copies this computer's knock address without showing it, knocks a pasted address, and lists Expect A Knock, the Knock List with which agents each device may message, and missed and blocked knocks. A ringing knock walks you through Accept, Decline or Block, then which agents may be messaged, and the notice above the composer now says View and opens it. Long knock messages are cut at three lines with the whole text on hover. (#3075)
- The web UI's Apps page has a Plugins section: each installed plugin with what it does, where it works and an on/off switch, plus Add Plugin and a link to Settings for the built-in plugins (#3070)

### Changed
- The microphone in the message box is now the whole voice screen of the web UI: white is off, a ring shows the start and
  the first download, green listens and glows with your voice, and grey with a line through it is muted. A press mutes,
  the X beside it turns voice off, and the agent's face shows when it thinks and talks. The strip with status words and
  timings above the message box is gone. When something goes wrong, one line says so with the button that fixes it, such
  as Start Again, Use It Here or Allow Microphone (#3627).
- Photos from the phone app are made smaller before they are sent, so a large photo arrives in seconds. A picture that is still too
  large is refused with a clear message, and the text stays (#2167)
- Voice sets itself up much faster, and speaks with VibeVoice from the start on a Mac with Apple silicon. Everything it
  needs is downloaded at the same time and counted together, only for the engines you use: Whisper Base and Kokoro are
  no longer downloaded for everybody. A connection that drops goes on by itself, a slow one is never cut off, models
  you already have from Hugging Face are used, and voice says when the disk has too little space before it starts.
  VibeVoice takes half the memory it did, and starts without the internet (#3004).
- Refreshed the overview media for seven Learn topics (#2305).
- Voice in the web UI waits longer while you think. A pause now ends your turn after 0.7 to 4 seconds instead of 0.5 to
  3, and voice learns from how you talk where in that range to wait. A sentence with a pause in it stays one message,
  also when the computer is busy (#3501).
- Voice says files, folders, links, commits, versions, percentages and issue numbers the way people talk: "I fixed a
  file and pushed a commit" instead of the path and the id. Emoji and struck-out text are no longer read out, and the
  lines of a list have a pause between them (#3500).
- The Claude Code adapter pin moves from `claude-agent-acp` 0.89.0 to 0.119.2, which can
  serve ACP protocol v2. An installed 0.89.0 keeps working until 0.119.2 is installed (#3430).
- The pictures in the app stores show a team of agents at work. `scripts/store_shots/run.py` takes them all again after
  a change to the phone app (#3347).
- The store docs hold the answers given to Apple about privacy, age rating, price, countries and devices, and the relay
  guide says that phone connections are never written to an access log (#3342).
- The empty chat screen offers **Start Session** and **Guided Setup**. Gem Studio opens from **Agent Settings** > **Appearance** (#3043).
- Reduce encrypted relay message overhead by reusing peer key agreement and avoiding redundant JSON parsing (#2062).

### Fixed
- On a phone or tablet, an agent's chat opens also when your finger rests a little longer on the agent in the list.
  Before, such a tap did nothing (#3693).
- VibeVoice no longer reads out a piece of an audiobook in place of the answer. When it leaves its sentence, it notices in
  less than a second, says "Sorry," and starts the sentence again (#3702).
- A file opened at a line from the chat no longer stays at line 1 now and then, which happened mostly on a phone-sized
  screen (#3697).
- A file opened at a line, from the chat or from the search in the Code Editor, shows that line again when the
  editor was already used. It opened at line 1 (#3690).
- With the computer offline, the question before you unpair a phone now stays until you answer it. Before, it closed by itself after a few seconds (#3684).
- In the phone app, the switches under **Settings > Security** turn off only after Face ID, Touch ID or the passcode.
  While approvals ask for Face ID, so does a change to an approval mode that asks less often, such as Trust All (#3667).
- Android no longer restores phone pairing data from backups or phone transfers; pair again after reinstalling or moving to a new phone (#3654).
- On a phone or tablet, the keyboard stays closed when a chat, the model list or the folder list opens. It comes up when
  you touch the text field (#3653).
- Voice that you turn off and right back on stays on. The new talk was handed the one that was just ending, and ended with
  it a moment later (#3642).
- When the phone app locks, the lock now also covers the agent list, the settings and any other page that was open (#3630).
- On a touch screen, the button that removes a picture no longer covers the picture above the message box (#3533)
- In the web UI, a provider or a ChatGPT sign-in that was saved while the agent could not switch to it no longer ends in
  an error. The form starts over and says what is still open, so nobody adds the same provider twice (#3490).
- The model chosen while signing in with ChatGPT is saved with the sign-in. Before, the default one took its place. When a
  project's own settings or the environment name another model for it, the form says which one runs. When only the model
  cannot be saved, the sign-in still counts, and the form or `/login` says so (#3490).
- A background agent with nothing to do uses much less of the processor: it no longer draws a screen nobody sees or looks for a keyboard it does not have (#3364).
- Keep ChatGPT sign-in waiting through temporary connection failures and allow expired sign-ins to restart. (#3325)
- Arrow keys on tabs and on Gem Studio's activity row no longer get lost when you press them quickly or the computer is
  busy (#2709).
- Tabs in the web UI are plain words with a highlighted line under the active one, in place of a gray capsule with a
  raised pill (#2423).
- A new chat starts without the cost and the size of the chat before it (#2168)
- In the background, the web UI takes the list of agents that your computer already has when it is less than 5 seconds
  old. Before, every open page asked for two new lists every 3 seconds, or every 15 on a phone. What you do yourself,
  such as opening New Session or starting an agent, still gets a new list at once (#2161).
- A message sent from the web UI while an ACP agent works now reaches it during the job. If the agent refuses the message, the job is stopped and the message starts next. Slash commands still wait for the job to end (#1653).
- Chats with an ACP agent such as Claude Code or Codex now have Send Now. It passes the message into the running job, or stops the job and starts the message next when the agent takes no messages mid-job (#1102).
- A chat started with New Chat is still there after its agent restarts, and an agent you open again shows its
  latest messages (#3592)
- App Review phones now wait for the sample chat before connecting after a clean start (#3581).
- The web UI starts on a computer that uses a proxy. Kollab's calls to its own servers on this computer do not
  go through the proxy (#3575).
- Make long dialogs scroll on small screens so MCP server forms remain reachable. (#3549)
- Show when a stopped chat turn ended before the agent answered. (#3526)
- Trust All now stops permission prompts from Claude Code and Codex (ACP) agents, and changing Approval Mode during a conversation reaches the agent, so leaving Trust All makes it ask again. In the default approval mode a Claude Code session that starts in the adapter's own
  `auto` mode is set back to asking (#3514).
- Voice in the web UI no longer goes deaf when the computer is busy for a few seconds. A busy minute loses nothing,
  and after a longer one the room takes voice back by itself (#3504).
- iPhones with a Home button say **Touch ID** in **Settings** > **Security** and in the message after a refused command, where they said Fingerprint (#3494).
- The iPhone app needs iOS 17 or newer. On older versions it could be installed, but then showed an empty screen or "Load failed" (#3486).
- In **Settings** > **Providers**, a Profile's row on a phone or tablet names its provider beside the model, as on a computer (#3483).
- The phone app's lock screen comes back after a visit to another app instead of an empty screen, and closing the
  locked app no longer skips Face ID (#3480).
- On a phone, **Git** opens with its list of changes, and one tap on a file or on a commit shows its diff with the list
  out of the way. The buttons that stage and unstage a file show all the time on a touch screen. A match from the Code
  Editor's search also opens without the list over it (#3478).
- Accept provider responses with missing or null token usage (#3452).
- Azure OpenAI answers again: requests go to the deployment and carry the API version, and the server address from Add Provider or `AZURE_OPENAI_ENDPOINT` is used (#3451).
- A profile made from environment variables can use Azure OpenAI: Kollab now reads the endpoint, API version and deployment from them (#3446).
- On a phone's **Git** and **Code Editor** pages, the ends of the empty editor's text no longer show beside the open file list (#3425, #3427).
- Typed text shows again in a focused field on Android phones whose web view was never updated. There the field was
  filled with the color of its own text (#3417).
- In the phone app's demo, the message box stays visible above the keyboard (#3414).
- The phone app now directs users to update an old computer with Update Now and retry. (#3413)
- The keyboard no longer covers the message box of the phone app on older phones (#3411).
- The phone app no longer opens on an empty screen when the phone is busy, and a demo that cannot start says so (#3407).
- Tapping a web link no longer freezes the phone app on some phones (#3404).
- The back button of the phone app closes what is open, such as the sidebar, Settings or the terminal, before it leaves
  the app. The app no longer crashes when it is opened again right after that (#3401).
- Windows paths given to a slash command keep their backslashes when they start with `\\?\`, and when a path in double quotes starts with two backslashes or ends with one (#3399).
- The phone app's demo no longer locks itself, and a computer paired after the demo opens straight into the chat
  (#3396).
- **What's New** in the iPhone app shows no entries about other phone platforms, and the app is a little smaller (#3394).
- With an iPhone on its side, the agent list, the **Session** panel and wide windows such as **Settings**, **Apps** and
  **Learn** keep clear of the camera cutout. Before, it covered the first agent's picture, the corner of a row or the
  button that closes a window (#3390).
- Apps says in plain words which program an app needs ("Docker is not installed on this computer.") instead of
  "Needs docker on PATH". **Add** on an MCP server installs Node.js or uv first when the computer has Homebrew,
  **Get Docker** and **Get Node.js** open the download page, and pressing a greyed-out **Add** opens the row with
  the reason, also on a phone (#3386).
- Adding a skill in Apps on a computer without internet says that the computer could not reach GitHub. It showed a Python
  error. (#3383)
- **Unpair This Phone** erases everything that the app saved on the phone. Unsent messages, folder names and room names
  used to stay. (#3380)
- Web links open in the phone's browser when you tap them in the phone app. They did nothing. (#3379)
- On a paired phone, the Gallery, pictures in a chat, and the Agent Types, Providers, Voice and Network > Devices
  settings load. They showed "This action is available only on the computer." (#3375)
- **Connect** in **MCP Servers** shows that it is working, and says in the server's row why a server did not start. Before, nothing changed on the screen, and the panel behind it called the server connected. A server that you edited starts with its new command, where a running agent used to keep the old one (#3374).
- A new phone opens the computer's agent when it was started in the terminal, instead of the setup guide (#3369).
- Keep relay rooms available when a device disconnects during a roster update (#3366)
- Agent Settings > Plugins says where plugins are chosen, and MCP Servers shows only the chat's servers. In the phone
  demo, the Terminal opens on an iPhone, Git lists the sample change, the sample agent's Agent Type, Tools, Skills and
  Gallery pages open, and App Settings pages that need a computer say so instead of showing an error (#3362).
- The phone app opens on its start screen again after **Unpair This Phone**, and when a scanned code was never approved (#3361).
- Include persona prompts and team briefs when ACP agents start a fresh session (#3358)
- Leaving an open diff in the Code Editor no longer causes an error in the background (#3356).
- Clarify web approval requests and show the approval dock only when needed (#3355)
- Kollab starts without a "Failed to instantiate plugin BasePlugin" error in its log (#3354).
- The web UI no longer says "Ready" when no AI provider can answer. Home offers Add Provider instead, and a message that fails for that reason says so in plain words with a button to Providers, not a command to type. Once a provider is added or fixed, the message sent again is answered in that same chat (#3353).
- Adding your first provider in the web UI now creates a Profile for it and sets it as Default, so the next session can answer. A new install already listed a built-in `local` provider, which hid this step (#3352).
- The first launch of Kollab in a terminal opens Add Provider by itself when no AI provider is set up, right after the Connect notice. Before, the setup screen never appeared, and the first message failed until you typed `/setup`. Setup also no longer says a provider is ready when the running agent did not switch to it, and it refuses a server address that cannot work before it saves anything (#3351).
- The iPhone app's camera prompt now says that the camera also takes the photos you attach to a chat, not only that it
  scans the pairing QR code (#3338).
- Linked phones now show the computer’s pinned agents, primary agent, custom rows and chat rooms. Display settings and folded folders stay on each device (#3335).
- The store phone app now has the parts that were missing from it: the Face ID or fingerprint lock and its
  Security settings, Unpair This Phone, voice through the phone's own microphone, and the pictures in Learn.
  A phone without a passcode is never locked out, and the voice bar fits a phone screen (#3334).
- An agent that a new version of Kollab removed no longer stays in the agent list as an empty folder (#3331).
- A phone that is still pairing reconnects by itself when the connection drops, for as long as its pairing link is valid. It used to stay on the offline screen until you tapped Try Again.
- **Settings** > **Prompts** no longer shows a terminal command under every role (#3327).
- A reply that is only a tool call no longer says "The model sent an empty reply." beside the tool card (#3326).
- Route task completion reports and review decisions to remote agents and report notification failures (#3323)
- A finished task can be sent back again. The report no longer asks for an approval that was already given, `<task_reject>` works until the reviewer approves, and a role's tool list no longer blocks the tags the hub itself asks agents to write (#3320)
- The iPhone keyboard no longer covers the message box in the phone app, no longer pushes the header off the screen, and no longer shows a white strip. The app opens dark instead of white.
- Keep knock action results visible on phone screens and distinguish refusals from confirmations (#3318).
- Speaker Gate now filters browser and phone voice conversations and reports omitted speech. (#3317)
- The uninstaller on a Mac finishes when there is nothing to remove or no data folder to find, instead of stopping with an unbound variable error (#3316).
- Folders and agents whose name contains two dots, such as `release..backup`, are no longer refused (#3311).
- Agents with a limited set of tools now see the reply tool when a room invites them to speak (#3310).
- The store version of the phone app pairs with a computer again. Its security policy blocked the encryption library, so
  every pairing ended in an error. The box for a pasted link no longer makes the iPhone zoom in (#3309).
- A failed tool call in the chat shows its reason. Before, the red line said only "Tool call failed" over an empty
  **Error** box, and a call waiting for your OK looked like a failure (#3305).
- The computer that app store reviewers pair with now works: its link lasts for the whole review, every
  phone gets a clean start, and its terminal cannot reach anything but Kollab's own connection service (#3303).
- Each mascot beside the room input now shows what its own agent is doing (#3301).
- Settings > Prompts lists only the sections a role really sends, so each one opens and **Used by** counts the right
  roles. Unticking **Engineering** can no longer empty a role's prompt, project agents show their shared sections, and
  long role names keep their own row (#3300).
- Settings > Plugins in the store version of the phone app lists the computer's plugins instead of "Loading plugins…"
  forever. The app still loads no plugin code (#3297).
- The phone app's demo answers a message with what the demo is and how to run real agents, instead of two send
  errors. Its terminal says it is a sample, a screen the demo leaves out says so in plain words, and the demo banner no
  longer covers the bottom of the sidebar (#3292).
- iPhone builds say their encryption needs no export documents, so App Store Connect accepts the upload (#3290).
- OpenRouter models no longer take the lower context and output limits of their `:tee`, `:batch` or `:free` variant. Max Output Tokens accepts the real limit of models such as Kimi K3, Qwen 3.7 Plus, Gemini 4 Argon and DeepSeek V4.1 Flash, and long chats with them are compacted later (#3281).
- Voice starts on a new computer without a terminal. Kollab downloads the two programs voice needs,
  `livekit-server` and `uv`, checks them, and keeps them in its own folder. Before, the microphone showed an error
  about a missing voice server that no button could fix (#3268).
- The README Quick Start table lists Ollama and LM Studio, with the environment variables to run a local model (#3238).
- Links on the PyPI project pages for kollab and kollabor-webui open the docs on GitHub instead of returning a 404 page (#3237).
- A base URL that only mentions localhost, such as `me@localhost` or plain text, is refused with a message instead of being saved and failing later. Plain http needs an address on this computer; `http://[::1]` and names that end in `.localhost` count as one (#3217).
- **Agent Settings** > **Agent Type** shows the chosen type and its buttons at once on a phone or tablet. The list of types is one line there, where it used to fill the screen (#3142).
- The code editor on an iPhone or iPad no longer shows a grey keyboard picture over the text. A tap on the text opens the keyboard (#3122).
- Refuse force deletion when a branch moves after confirmation, and show its recovery command (#3100).
- Hovering the open Context card in the session panel no longer opens the Context explainer on top of it. (#3075)
- The web UI's knock messages, network trust help and resume notice no longer tell you to type `/connect` commands. A knock you placed shows its countdown with Stop Knocking or Stop Redialing, and an accepted contact in the sidebar opens Knocks to choose its agents. (#3075)
- Delete on a missed knock in the session panel asks first, because it cannot be undone. (#3075)
- An agent's persona prompt and team brief now stay in its system prompt on every call, including after it leaves the hub or its history is compacted (#3063).
- Open Agent Settings on Session and choose its model with the shared model picker (#3049)
- Voice first start shows the live setup step (installing the runtime, downloading a model, warming it), labels fallback model downloads, shows a "Cancel" control that ends the setup with its installer and downloads unless another chat waits for it, and notes that a first start can take several minutes (#2975).
- Add Provider waits for the saved harness catalog to include the models found by Check Connection before creating the first Default Profile (#2749).
- Gem Studio says where to change the look of an agent in another folder or on another computer: its menu in the sidebar, then **Agent Settings** > **Appearance** (#2420).
- The zigzag of a gem's squealing microphone has a dark edge, so it also shows on a white page (#2419).
- The sound rings of a gem's megaphone have a dark edge, so they also show on a white page (#2418).
- Save a plain gem portrait during short idle visits so it is available as a fallback. (#2416)
- The wall that a gem pushes against in Wall Push is invisible now, as it was meant to be (#2415).
- Make the raised hand on a stuck gem easier to recognize. (#2414)
- Make the black Top Hat's silhouette visible on dark backgrounds (#2411)
- In a gem's Super Mode, the laptop that was there first stays solid while the second one fades in and out, also when the gem turns (#2389).
- Open computer-local chat links from the phone on the paired computer or copy them, and open other HTTP links in the phone browser (#2172).
- The iPhone app no longer shows a bar with arrows and a checkmark above the keyboard. It covered the last line of the terminal. Tap outside a text field to close the keyboard.
- Reduce conversation rendering work during streaming in the web UI (#2104).
- Reduce mobile audio processing overhead during PhoneLink voice calls (#2095)
- Reduce idle macOS web terminal process scanning overhead while preserving job cleanup (#2089)
- Attached RPCs stay responsive during slow handlers and display backpressure, with turn requests kept in order (#2087).
- Remote Web UI clients use the native WebSocket proxy for terminals, hub feeds and plugin sockets (#2073).
- Speed up PhoneLink portal loading with compressed, revision-cached assets and hardened headers (#2069).
- Reduce relay work when forwarding messages and updating linked-device presence (#2067).
- Reduce relay message and admission overhead at high occupancy while preserving expiry and capacity limits (#2063).
- Turning the email bridge off, or closing an agent that uses it, no longer hangs for up to 25 seconds on a Mac (#1514).
- Existing global agent copies now receive bundled updates when unchanged, while user edits are preserved and replaced or removed seed files are backed up (#1303).
- Two project folders with similar paths, such as `a_b/c` and `a/b_c`, no longer share chats and settings on macOS and Linux; existing projects keep their data (#1201).
- Branching a live conversation now saves the original session and opens a separate branch without truncating its history (#1033).
- Keep interrupted voice replies and their conversation threading in the original session when a session resets (#851).
- Keep delivered ACP steering accepted if recording its history fails. (#583)

### Security
- Protect temporary TLS identity keys and check peer session encryption and key exchange (#2065).

## [0.35.0] - 2026-12-23

### Added
- Add 6 models to the built-in catalog, including Claude Opus 5.6 and Claude Sonnet 5.6, and refresh output limits, context limits and pricing (#3279)
- Pin agents, choose a primary, search and fold folders, and customize the sidebar in App Settings. Two existing agents can discuss your request in a room, reply privately or stay quiet. Room posts stay off the Hub. Use the regular chat composer and switch between members’ session controls.
- A paired phone manages PhoneLink and sets up the network the same as the computer: it invites, approves and revokes phones, opens the setup and connect panels, joins a network, and uses the Halt and Resume panels. The PhoneLink event log records those actions with the client kind `phone` (#3081).
- Settings > Plugins now shows what each plugin does and where it works (terminal, web UI, or both). Plugin manifests can declare `surface`. (#3061)
- Settings > Network > Knocks has an Allow section: for each device whose knock you accepted, it lists your agents with Allow or Remove, the same grant `/connect allow` and `/connect deny` set. (#3041)
- Add Team Lead, Engineering Lead, Frontend Engineer, Backend Engineer, and Infrastructure & DevOps Engineer roles; move the Analytics Lead, Legal Ops Lead, Campaign Lead, Head of People, Head of Product, Research Director, Head of Sales, Security Lead, Store Operations Lead, Support Lead, Social Media Strategist, Engineering Director, Platform and Applications Engineering Managers, CTO, Frontend Engineer, Backend Engineer, Infrastructure Engineer, DevOps Lead, and DevOps Engineer team personas to their new roles (#2610).

### Changed
- Show the cost and model for the latest completed round when the status bar has room (#3169).
- Polish the web UI chat thread: align expanded tool groups, standalone tool calls, and reasoning cards flush with the message column, show one active progress indicator at a time, simplify shell and file tool labels, make markdown tables keyboard-scrollable, and improve permission and queue card contrast in light and dark themes (#3011).

### Removed
- Removed the last leftover of the old built-in PR Chain reader, an unused menu hover card. (#1671)

### Fixed
- Keep pale gem hat details visible against light backgrounds (#2410).
- Keep mascot bodies visible alongside their hats when the browser restores its graphics context.
- Keep Settings open and show an error when Prompts or Schedules receives incomplete data.
- Keep pins in the same spot after dragging an agent out and choosing Show (#3259).
- Keep the next agent visible when you open a room while a chat is loading (#3259).
- Prevent duplicate execution when a reply repeats a native tool call as a matching tool tag (#3255)
- File-watch reminders count working peers instead of all online agents. (#3250)
- Deliver context ledger updates over local agent sockets without spurious failed-send traces (#3249)
- Clear pending replies when their tasks are reported complete and show each agent only its own requests (#3248).
- Keep spawned agents in their parent's Hub after a workspace change and clarify spawn failures (#3247)
- Report blocked web searches as errors instead of empty results (#3246)
- File tools now use the active workspace after switching directories (#3245).
- A tool call that a model writes as text under its function name (`<file_edit>...</file_edit>`, or
  `<terminal><command>...</command></terminal>`) now runs. Before, a file call did nothing and showed as raw text in
  the chat, the terminal command always failed with exit code 1, and the agent could report the work as done (#3234).
- Reject reversed line ranges in file reads instead of reporting an empty successful read (#3226)
- Allow slow-starting agents to use the full startup timeout and explain attach timeouts. (#3216)
- Clear previously loaded settings when a configuration reload fails (#3206)
- Detached runtimes now wake an idle event loop and run graceful cleanup after SIGTERM (#3192).
- Detached sessions now finish shutdown when SIGTERM arrives just as the event loop goes idle (#3192).
- Voice Quick Model usage is priced against the provider and model actually called (#3169).
- Return requested file ranges even when earlier reads were recorded in context (#3151)
- Reject negative file-read offsets and limits with a clear error. (#3150)
- Keep overlapping terminal permission prompts and their answers separate (#3149).
- Intel macOS (`macos-x86_64`) desktop and CLI builds statically link OpenSSL instead of the CI runner's Homebrew OpenSSL, fixing `Kollab.app` engine startup failures on Intel Macs (#3090).
- Settings > PhoneLink no longer labels Link a Phone "Creating Code…" while a phone is being approved or revoked (#3081).
- An unsaved tab shows a "save" button at all times instead of a download-style icon on hover; on touch screens the save and close buttons are finger-size and close shows without hovering (#3079).
- The stash Refresh, Create, Apply and Delete buttons show a tooltip on hover (#3078).
- Stash messages wrap to two lines, and the Apply and Delete buttons stay visible and readable, in a narrow Git sidebar (#3077).
- Stash rows show the branch each stash was made on instead of "unknown" (#3076).
- The editor's unsaved marker blinks amber and lines up with the preview toggle; the status bar uses the same word (#3067).
- Commit patches opened from the Git log are colored as a diff and wrap long lines (#3066).
- Deleting a Git stash in the Code view removes that stash, and only that one (#3065).
- Settings > Plugins no longer lists the internal Base class as a plugin. (#3062)
- Settings > Plugins no longer shows an empty grey bar under "No plugins yet." (#3060)
- Use the theme highlight for panel success notices and the Session connected indicator (#3057).
- Adding a plugin in Kollab.app no longer fails when Python packages are installed in the user site folder. (#3052)
- Correct agent type usage counts for definitions, running agents, and team members (#3050)
- The update notice shows for a new release you have not closed or put off. Closing it keeps that release closed on every browser and phone of this computer, and Remind me later hides it for a day. A failed check on page load stays quiet, a Check Again shows its result, a paired phone can check for updates and run Update Now (#3048).
- Text fields that sit inside a rounded box (the chat box, the Prompts filter, the model search) no longer show a square grey block when focused; the whole box changes shade slightly instead (#3046).
- A knock on this computer now shows in the web UI and the desktop app, whichever chat is open: a notice names the device that is knocking and opens Knocks to answer it, then shows the call's outcome or the missed count. The Knocks view refreshes by itself while it is open, and a missed knock has Knock Back to call that device back. (#3037)
- Hub presence now shows the display name and division of the reconciled agent bundle. (#3028)
- Preserve the coordinator identity across immediate daemon restarts when the previous presence record is still clearing. (#3027)
- Keep the web UI slash command palette open across spaces for subcommands and argument completions (such as `/hub `, `/agent set `, and `/skills load `), and scope `/skills load` and `/skills unload` suggestions to the active session agent's available and loaded skills (#3011).
- Re-enable WebGL scissor testing and clear color in the gem renderer after context restore, and skip frames while a WebGL context is lost, so animated gem avatars stop flickering or losing their 3D bodies after idle restore cycles (#3011).
- Session previews show assistant text after tool calls. (#3008)
- Honor KOLLAB_CONFIG_DIR consistently for global configuration and engine authentication (#3005)
- Fix terminal layout overlap and redraw artifacts when content wraps, including wide and combining Unicode characters (#3002).
- Hub chat messages and recovered hub-note parts render Markdown like assistant messages (#2930).
- Match Gem Studio hat holiday groups to the Season order (#2424)
- Label the Gem Studio hat choices and explain Auto in plain language (#2422)
- Keep the Gem Studio preview visible while scrolling appearance options on narrow screens (#2421)
- Make the Temple Tap thinking label easier to read and keep it clear of hats (#2413)
- Give Gem Studio more room on phones with a full-screen sheet and smaller preview (#2406)
- Let gems finish their chosen celebration when work resumes (#2388)
- Isolate scratch Hub presence with a configurable socket root (#2367).
- Skills with YAML lists in `allowed-tools` load correctly; malformed values no longer prevent skills from loading (#1158).
- Prevent stale ACP queue workers from consuming or clearing work after a runner is closed and restarted (#820).

### Security
- A tool tag that an agent quotes inside another tool's text, such as a saved note, a message to another agent or a
  file it writes, is now kept as text. Before, Kollab also ran the quoted call, including shell commands (#3242).
- Protect plugin code and data in custom configuration directories from agent file tools (#3133).
- Sanitize session prompt fallbacks and keep the engine responsive while rebuilding prompts (#2082)
- Provider errors and raw API logs redact credentials in failure messages (#835).

## [0.34.0] - 2026-12-19

### Added
- Phone conversations now include the phone's time zone and preferred language in turn context (#2171)
- Add 11 models to the built-in catalog and refresh context limits, output limits, capabilities, and pricing (#3015)

### Changed
- Restore the Agents folder picker fill and use surface shading to make keyboard focus clearer across the Web UI (#2947)

### Fixed
- Corrected maximum output limits for OpenRouter models, including DeepSeek, GLM, and Kimi aliases (#3017).
- Keep positional arguments after boolean slash-command flags available (#2993)
- Reject negative project archive retention values before cleanup can delete recent archives (#2987)
- Clear loaded configuration values when the configuration file is deleted and reloaded (#2983)
- Resolve bundled agent role slugs as built-in Agent Types on a fresh install (#2972)
- Let users change a provider's default model and hide the previous default in the Web UI (#2927)

## [0.33.0] - 2026-12-15

### Added
- `kollabor-harness` now covers Kollab operations, plugin creation, scheduling,
  and self-hosted networks. Contextual Hub nudges point to the relevant
  available skill, including `mascot-creation` for agent mascots and hats. The
  hook checks the active catalog and works in solo mode without Crystal. (#2836)
- Open settings for a connected device from Network → Devices. Open networks allow remote settings edits by default. Each device can turn off incoming edits while keeping its settings readable to authorized peers.
- Add an AST mutation-testing pilot for config, hook, hub-delivery, and permission paths, with
  deterministic samples, changed-line filtering, isolated test execution, and a measured score /
  cost report. Add behavioral regression assertions for surviving high-risk mutations. (#2814)
- Add a history-ranked Kollab unit-test fast tier with conservative full-suite fallback and measured selection coverage (#2814).
- `uninstall.sh` (macOS, Linux) and `uninstall.ps1` (Windows) remove every Kollab install they find, its
  `kollab service` units and running processes; `--purge` also deletes settings, conversations and the API
  keys in the OS keyring, and `--dry-run` only lists what would go (#2780).
- Preview installed characters’ available animations in Appearance (#2779).
- App reviewers can pair with a disposable hosted Kollab computer using a review token (#2642).
- Add Restaurant Manager, Kitchen Manager, Real Estate Agent Assistant, Transaction Coordinator, Property Manager, Estimator, Scheduler & Dispatcher, Small Business Advisor, Reputation Manager, and Website & Local SEO Manager roles with playbooks and evaluations. (#2615)
- Add the Dispute Resolution Specialist role, with a dispute playbook skill and behavior evals, for chargebacks, refunds, deposits, unpaid invoices and claim denials (#2607).
- Route Personal Crew and Small Business Crew disputes to the Dispute Resolution Specialist (#2607).
- Team members can start in their own folder and stay connected to their team's Hub (#2346).
- Add Provider: OpenCode and Antigravity CLI are now harness choices. Each starts its own ACP server (`opencode acp`, `agy acp`) with the app's own tools and sign-in. On macOS and Linux, Check Connection suggests OpenCode's npm install when it is missing; Windows package managers are unsupported (#2345).
- Add Provider: the search under the provider tiles finds 13 more OpenAI format API providers: Cerebras, DeepInfra, DeepSeek, Fireworks AI, Groq, Hugging Face, Mistral, Moonshot (Kimi), Nebius Token Factory, Perplexity, Together AI, xAI and Z.ai. Picking one fills in a Custom Endpoint with its name and the base URL from its own docs (#2344).
- Settings > Providers shows Signed In or Not Signed In for ACP harnesses and the ChatGPT OAuth profile, on both rows and details. Harness state comes only from the last Check Connection and disappears when its launch inputs change or the engine restarts; OAuth state comes from the existing local login marker without refreshing tokens (#2342).
- Store phone users can unpair their phone and erase its saved PhoneLink data from Settings > Computers (#2156).
- Store phone builds can lock with Face ID or fingerprint and require device authentication before approving commands (#2152).
- PhoneLink now identifies incompatible phone app and computer API versions and gives a direct update path (#2150).
- Store phone builds include an offline, read-only demo with a sample chat, terminal, files, and records (#2148).

### Changed
- Show role titles from agent metadata throughout the web UI while keeping their existing IDs (#2608)
- Share coding rules through an engineering pack included by bundled roles (#2605).
- Use Provider and Profile wording in terminal, command, Hub, and context threshold messages (#2349).
- The web UI sidebar footer shows four icons: Learn and What’s New open from one Help menu, and Gem Studio opens from Agent Settings > Appearance (#2301).

### Fixed
- Improve image viewer control contrast in light theme. (#2944)
- Correct the CLI help model override example to use the OpenAI sign-in profile (#2938)
- PR overlap alerts now ignore shared filenames alone and consolidate matches into one comment on the newer PR (#2934).
- A `hub_spawn` written as a self-closing XML tag (`<hub_spawn name="coder" task="..."/>`) or with the task in the `task` attribute is now parsed, hidden from the reply text, and shown as a tool call card in the web UI instead of raw XML (#2931).
- Avoid false failures when the engine handover test's fake owner registers slowly under load (#2870).
- Signal handover lifecycle tests tolerate delayed owner registration and shutdown under load (#2868).
- Tests and docs no longer carry a developer's absolute home-folder path: tmux specs use the repo's own venv, and browser proofs write screenshots under the frontend's `dist/` unless given a folder (#2850).
- Network Access shows newly pending join requests automatically while its section is open (#2831).
- tmux specs seed source-mode dev configuration and use short, spec-hashed sockets that fit macOS path limits (#2829, #2830).
- The network roster now filters local agent mirrors by machine identity while preserving same-name peers on other computers (#2826).
- The Agent Type tab explains an empty shared-type store and identifies the bundled agent role (#2818).
- Hub spawn confirms the child joined the roster before reporting success (#2816).
- Provider Profile edits now preserve saved state and report a failure when configuration writes fail (#2815).
- Show actionable storage errors when saving model Profiles and keep renames with edits atomic. (#2813)
- Developer ID builds sign the macOS `.dmg` before notarizing it and publish a `.dmg.sha256` that matches the stapled image (#2812).
- Role evaluations now use the same project path as their child processes when the temporary directory is a symbolic link (#2794).
- README screenshot demo agents now start with names the CLI resolves as loadouts (#2791).
- Refine the web UI setup label, context status, composer and user message corners (#2759).
- Starting an offline agent reopens its last saved Web UI conversation; New Chat remains fresh (#2755).
- Fresh Web UI installs skip the What's New announcement until a later release (#2750).
- Empty assistant replies show a notice in the turn (#2745).
- The chat model picker hides unadded built-in profiles and their discovery warnings (#2744).
- The Agents library uses a singular label for a roster or team with one agent (#2742).
- Windows desktop releases smoke agent shell commands through the staged runtime without the unavailable OS sandbox (#2740).
- Engines started directly from source checkouts and their session daemons now use the same isolated dev runtime state (#2733).
- The single-agent launch sheet now fits its contents on larger screens and stays full-height on phones (#2724).
- Add neutral glyphs to the Local ACP Command and Custom Endpoint provider cards (#2723).
- Web UI workflow inventory keys stay stable when controls move within a file (#2703).
- Windows desktop packaging checks staged agent shell echo and git status commands (#2693).
- ChatGPT setup skips the unused name step and displays ChatGPT as its provider label (#2653).
- Release builds of the macOS desktop app are Developer ID signed and notarized, so the `.dmg` opens without the Privacy & Security "Open Anyway" step (#2602).
- A Developer ID release stops before the build if Apple rejects the notarization login (#2602).
- Team roster rows show the lead role once beside the lead's name (#2597).
- The Agents folder picker displays its icon and name without a shaded frame, with keyboard focus still visible (#2597).
- The team launch reporting tree no longer repeats the lead's `Lead` role (#2576).
- Markdown preview links to workspace Markdown files open in the Code Editor without navigating away from the app (#2562).
- The prompt section editor now covers the underlying list on small screens, keeping its title and controls readable (#2360).
- An agent started from the sidebar, or brought back after an app restart, runs on the model and effort last picked for it. If that pick cannot be restored, the chat shows a notice with Try Again instead of silently running the profile default (#2312).
- Agent Settings > Session of an agent on another computer lists that computer's profiles, not this computer's (#2304).
- Gem Studio remains reachable from Agent Settings when a selected local agent has stopped (#2301).
- The model picker of an agent on another computer lists that computer's models instead of failing with "The full model list did not load." (#2296)
- Terminal tabs and their live shells now persist when switching between agent sessions (#2255).
- A queued message in the web UI shows only in the Queued messages box; it enters the chat when a turn takes it (#2254).
- Unknown slash commands use the same concise reply in chat and command help (#2175).
- Web and phone-created sessions now use the computer's approval mode and configured loadout (#2170).
- The Android app switcher no longer shows the open chat, terminal or file: Android 13 and later turn off the recents screenshot, and older versions blank it while the app is paused (#2152).
- The Web UI keeps model choices loaded during startup and pauses discovery polling while its page is hidden (#2105).
- Voice calls recover after brief event-stream drops and keep PhoneLink bridges present during reconnects. (#2096)
- Relay connections now throttle frame and byte bursts without dropping clients for a single overrun. Idle client pacing refills once, raw PhoneLink mux rejections reach their owning session, and the per-source byte budget is shared across workers through the relay backend (#2060).
- Failed image attachments keep their original positions in live and restored chat bubbles, and `[[imageN]]` stays literal. (#1148)

### Security
- The phone app keeps page navigation within its bundled screen, opens approved external links in the phone browser, and applies a strict mobile Content Security Policy (#2097).

## [0.32.0] - 2026-12-12

### Added
- Providers: each model a Provider lists now has an on and off switch, in Add Provider and in a Provider's details, with All On and All Off. Only the models left on show in the web and terminal model pickers, and the Provider's default model always shows (#2343).
- ChatGPT, OpenAI API, OpenRouter, Azure OpenAI and OpenCode show their brand marks in Add Provider, the Providers list and Setup's provider choices. The one-color marks turn white in the dark theme (#2689).
- Agents can make mascots: the bundled `mascot-creation` skill copies a starter (a gem hat, a 2D character or a 3D character with its hat), edits it to your brief and installs it. `kollab --mascot new <starter> <folder>` and `kollab --mascot install <folder>` do the same by hand, with the checks Apps uses. Guide: `docs/guides/make-your-own-mascot.md` (#2635).
- Apps lists the bundled mascots (Clay Walker, Puddle, Hamburger Hat) under Mascots. Add checks the package with the engine's mascot validator and copies it into `~/.kollab/mascots/`, and Agent Settings → Appearance lists it without a restart; Remove takes it out again (#2634).
- Agent Settings → Appearance → Hat lists installed gem hats (profile `gem.crown.v1`, such as the Hamburger Hat example) under Installed, and the gem wears the picked one on hair, fur and every cut in place of its built-in, born or seasonal hat (#2632).
- Agent Settings → Appearance lists the characters installed in `~/.kollab/mascots/` under Avatar, with a tab per slot a character offers (Hat for headwear), and the agent shows as the picked character wherever its avatar does (#2631).
- Add structure and real-model behavior evaluation gates for bundled roles (#2606).

### Fixed
- Empty replies from local OpenAI-compatible streams now show an error; Ollama endpoints include context-length guidance (#2746).
- The PhoneLink browser proof loads Playwright only after its harness is ready (#2738).
- The model picker shows the Codex and Claude Code marks for Profiles added in Settings > Providers, in its left rail, under each model and on the Model button, instead of a letter (#2766).
- Document the GLB extension and node naming rules for mascot creation (#2762).
- Flat avatars now use the same agent color in rows, the composer, and Appearance settings (#2761).
- New Session in the web UI starts on the Profile marked Default in Settings > Providers, including a Profile on Claude Code or Codex and one set after the page loaded (#2743).
- The gem routine integrity test now has enough time to complete (#2728).
- Windows smoke checks now read Hub presence from the launched checkout's runtime channel (#2697).
- Saving agent looks no longer undoes looks another window saved after this one opened; only the fields you changed are saved over them (#2629).
- Agent shell CI and desktop release checks now exercise OS sandbox behavior on Linux and macOS (#1920).

## [0.31.0] - 2026-12-12

### Added
- Every page and view a web plugin adds now gets a slash command that opens it, named from its id. A command the plugin declares itself with the same name wins, and a built-in command keeps its name (#2677).
- The web command list now says where each command works (`surfaces`) and which screen it opens (`screen`). The command palette shows the screen name beside each command that opens one and never lists commands that only work in the terminal (#2676).
- Quitting the Kollab app can now keep your agents running: choose it in Settings under When Kollab Quits, or answer when Kollab asks (#2674).
- Launch one agent from the Agents library with a chosen Profile and folder (#2572).
- Providers can read API keys from a named environment variable (#2393).
- `tests/docker/network_e2e/run.sh` runs a pre-release check in Docker: three machines join a network by code, message each other on a real OpenRouter model, and knock across networks (#2142).
- Development and nightly runtimes keep configuration, sessions, caches, service identities, and provider credentials in an isolated namespace (#1447).

### Removed
- Removed the old guided provider setup wizard. No command opened it any more: `/setup` and first run use the Add Provider dialog. It was also the one place that showed part of an API key on screen (#2627, #2623).

### Fixed
- Prevent voice admission listeners from accumulating across engine tests (#2717).
- The desktop app's AppImage environment tests run only on Linux and macOS, so the Windows release build no longer fails on them (#2714).
- Harness connection checks report sign-in requirements, and New Profile explains why a harness has no models (#2712).
- A failed Check Connection in Settings > Providers shows the sign-in message instead of a raw error code such as `authentication_required` (#2711).
- Claude Code and Codex sessions now run the `claude` or `codex` you already have installed, when it is at least as new as the copy the adapter bundles; with none installed they keep the bundled copy.
- Settings > Providers names each harness's adapter instead of showing a masked placeholder (#2698).
- OpenAI and ChatGPT setups now default to gpt-6-luna, a model the ChatGPT catalog offers, instead of the deprecated gpt-5.6-luna (#2675).
- Launch sheets offer the Profiles added or changed in Settings > Providers, not only No Profile (#2672).
- The web chat commands `/add-provider` and `/agent` now open the Add Provider dialog and the Agents screen instead of saying they need the terminal. Every other command with a web screen (`/providers`, `/profiles`, `/mcp`, `/updates` and more) opens it too, and terminal-only views no longer appear in the web command palette.
- The model picker now marks the model a chat runs on, scrolls to it and shows the harness brand mark on its chip, lists each provider once instead of repeating the built-in Claude Code and Codex models, and the session sidebar no longer repeats the harness, model and token lines.
- Add Provider and the Providers list now show the brand mark beside Claude Code, Codex, Anthropic API and Gemini API (#2668).
- Adding Claude Code or Codex no longer asks you to run an npm command: Kollab shows an Install button that installs its own adapter, and it finds Node.js even when the app is opened from the Dock. The command stays under Show Command (#2667).
- A Claude Code or Codex harness added with its suggested name ("Claude Code", "Codex") now starts and lists its models. Kollab finds its own adapter by the harness command instead of requiring the names claude-code or codex-cli (#2664).
- A Profile's name can be changed from Edit Profile in Settings > Providers, and its Default, Voice and Utility picks follow the new name (#2663).
- Adding ChatGPT now saves the newest model your ChatGPT plan offers, instead of the outdated gpt-5.6-luna. A model you pick yourself is kept (#2662).
- Settings > Providers keeps showing ChatGPT after Kollab restarts. A ChatGPT sign-in rebuilt from stored tokens is no longer treated as a built-in profile, so the Providers list no longer comes up empty (#2656).
- Add Provider now adds ChatGPT: after you sign in, Add Provider saves the sign-in instead of failing with "Model is required", Check Connection no longer appears for ChatGPT, and the button reads Signed In once the sign-in succeeds (#2651).
- An agent running on an ACP harness such as Codex or Claude Code starts again after an in-place restart or an update, instead of exiting with "--model/--effort are not supported for ACP profile" (#2650).
- Plugin agent runs no longer count prompt tokens served from the provider cache against their token limit or the plugin's daily cap (#2637).
- The Linux desktop AppImage starts kollab instead of always showing the install page: kollab and the browser no longer inherit the AppImage's Python and library paths (#2567).
- OpenAI-compatible quota errors now identify the usage limit and suggest choosing another Profile (#2510).
- Engine artifact, media, plugin, prompt, and MCP config routes keep the event loop responsive during local file access (#2462).
- Keep dev relay signing and network state in the selected namespace, and restore the caller's environment after CLI commands (#1447).

### Security
- Upgrade the Linux desktop's Tauri GTK/WebKit dependencies so its runtime graph uses patched GLib 0.22 (#2601).

## [0.30.0] - 2026-12-11

### Added
- Settings > Plugins shows each secret a plugin was granted as Saved or Not Saved and saves it from the web UI, then starts the processes that use it (#2590).
- The profile API now configures ACP harness commands and environment values while returning redacted arguments and environment names only (#2347).
- Team launches now let people choose a Profile per member in the web UI or set repeatable terminal `--member-profile NAME=PROFILE` flags. Members without an override keep their saved Profile (#2339).
- Settings now includes Providers and a Profiles table for managing Default, Voice, and Utility job assignments, with an Add Provider dialog and no separate Loadouts, Model, or Setup areas. (#2330)

### Changed
- The docs now have one Providers and Profiles page in place of the loadout, profile and setup pages (#2348).
- The Networks Learn walkthrough and captions now reflect the current settings navigation (#2305)

### Fixed
- The mobile store app now shows the chat and its message box after it connects, and its buttons no longer get the pairing screen's borders (#2560).
- Invalid configuration versions are reported as recoverable config errors instead of crashing config loading (#2586).
- Long member names and roles wrap in the team launch reporting tree on narrow screens (#2581).
- Reloading an empty config now clears previously loaded settings (#2570).
- Project sweeps recheck workspace provenance before purging quarantined state (#2563).
- The mobile store app now opens the chat after it connects, instead of showing that the phone app did not render (#2557).

### Security
- Saved harness commands and arguments stay private; edits preserve them unchanged or replace the complete command (#2347).

## [0.29.1] - 2026-12-10

### Fixed
- The mobile store app now connects to the relay saved in its invite (#2552).
- Agent creation rejects names that could write outside the agents directory (#2543).
- Web UI tool rows preserve shell commands and harness titles as written (#2504).
- The Web UI keeps its composer, touch controls and terminal polling usable on phones (#2162).
- Git and Code views pause background requests when hidden, and Git history loads only when opened (#2100).
- Stopping a plugin service while it is starting no longer briefly shows it as running again (#1602).

## [0.29.0] - 2026-12-09

### Added
- Agent Settings now lets you edit an agent's role prompt, choose shared prompt sections, and edit provider variants for its Agent Type (#2139).
- Route conversation compaction summaries and session titles through the Utility Profile, with its fallback and then Default used when needed (#2340).
- Voice model failures name the Voice fallback Profile and show how to switch to it explicitly (#2341).
- Agent Settings now shows read-only MCP server status and a Plugins setup note (#2129).

### Changed
- Make phone chat denser, support mascot resizing and side-drawer pulls by touch, and use a black session backdrop (#2495).
- Release media capture records the current scripted product demo and creates MP4, WebM and poster assets (#1846).
- Refresh the README screenshots from the v0.28.0 release (#1846).
- Refresh the Hub Messaging Learn image to match the current web interface (#2305).

### Fixed
- Creating a missing config file no longer rewrites an existing local config (#2517).
- Newly created config files keep profiles and keys from other layers out of the new layer (#2526).
- OpenAI-compatible insufficient quota errors are classified as usage limits and stop retrying (#2510).
- Disconnecting an MCP server from a session closes it for that session without changing saved settings (#2492).
- Fixed iOS and Android store builds to find the frontend assets package (#2535).

## [0.28.0] - 2026-12-09

### Added
- `kollab plugin secret <plugin-id> <NAME>` saves a secret a plugin was granted, without echoing it. Each plugin's secrets are kept apart from model keys and other plugins (#2357).
- Gems shuffle through animation routines in every mode instead of playing one loop: each resting, thinking, busy,
  reading, talking, done, dreaming and stuck gem picks one of 12 to 18 routines at random and switches every few
  seconds. Errors get routines of their own (Pound It slams the keys), every hat is redrawn with real shading,
  and gems dress up for six more holidays: New Year, Valentine's Day, St. Patrick's Day, Easter, Fourth of July
  and Thanksgiving (#2326).
- Default, Voice and Utility now use Profiles from one jobs setting; startup migrates the previous picks once, and the engine provides Profile and job routes (#2250).
- Goals no longer stop at 40 turns or 2 hours by default: they run until a reviewer judges them done. A new Goals settings area (TUI `/config` and web Settings) sets optional turn, time and token limits, and the reviewer's prompt and profile; `/goal` also takes `--turns`, `--time` and `--budget` when you start a goal (#2234).
- Phone app store builds ship the interface, styles, and editor workers, skip app update checks, and show a single offline screen until the paired computer connects (#2147).
- Agent Settings has an Agent Type tab: it lists the shared types with how many agents use each, opens one to edit,
  uses it for this agent with Undo, creates a new one, and saves edits as a copy or for every agent that uses it (#2050).
- Plugins can start agent runs: `ctx.agents.run()` and `POST /plugins/{id}/agents`, with a tool list, approval
  mode, time limit, token limit and a daily cap (#1028).
- A run reports its model and, when the model has a known price, its cost.
- The web UI sidebar lists a running plugin agent under a group named after its plugin.

### Changed
- The terminal now manages provider connections with `/providers`, displays redacted endpoint details, manages model Profiles and Default/Voice/Utility picks with `/profiles` (alias `/llm`), and adds connections through the Provider, Name and Connect wizard at `/setup` (#2338).
- The website can prepare documentation and screenshot updates after a stable Kollab release (#2324).
- Site release notifications use a short-lived GitHub App token, with scheduled reconciliation if notification fails (#2323).
- Refreshed Learn media for eleven topics to match the current UI (#2305)
- Refreshed the System Prompts image in Learn to match the current interface (#2305).
- Clarify that current-build network acceptance is unestablished without live source and installed-package runs (#2195).
- Plugin installation warns when the built stylesheet contains selectors outside its plugin scope (#1204).

### Fixed
- Fix session context checks on Linux so missing tools and Kubernetes configuration are reported correctly (#1677).
- The sidebar logo now keeps its flat mark visible without a broken canvas when glass rendering cannot start or loses its context (#2305).
- Settings rows and option buttons retain visible shades in the light theme (#2484).
- File tools accept filenames containing consecutive dots while still rejecting parent-directory traversal (#2482).
- The pull request definition-of-done check no longer fails with an unrecognized `--event-name` argument on pull requests that are behind `main` (#2474).
- Invalid non-object JSONL records no longer hide otherwise readable conversations from session history (#2467).
- The ACP bridge startup timeout test allows scheduler delays while confirming a stuck launcher times out (#2438).
- Make the Prompts editor wider with resizable columns and an expand control (#2358).
- A plugin background process whose secret cannot be read now shows an error naming it instead of staying at starting (#2352).
- The PhoneLink lesson now explains how to link the installed phone app again from its reconnect message after a link is removed. (#2331)
- Release screenshots avoid an unanswered demo startup and fall back to a collapsed tool card when an edit diff is unavailable (#2325).
- An agent on an ACP harness can save progress on and finish a Hub task with the kollab-hub `task_checkpoint` and `task_complete` tools, and task reminders name those tools instead of tags it cannot run, so the reminder stops repeating (#2322).
- Main-red issues refresh and reopen correctly, stale opt-outs lose stale labels, and overlapping-file PRs are detected (#2320).
- Direct terminal WebSocket connections reach the terminal authentication flow instead of failing with HTTP 500 (#2314).
- Opening a session by a malformed agent@computer name is refused instead of creating a local session under that name (#2311).
- Windows release agent smoke allows a cold runtime to start without timing out (#2309).
- Agent Settings of an agent on another computer offers Appearance, and no longer shows a Hub card that said the running agent was not running. (#2300)
- An agent in another folder of this computer no longer shows a second time under the network, as a device named for its folder. (#2299)
- The MCP Hub server and its tools work with MCP 2.3.0. (#2283)
- Stabilized host-load-sensitive terminal, hub presence, and tool-shell unit tests (#2262).
- Web UI galleries show sent-image request errors and let you retry loading the images (#2258).
- Bundled agents now write replies in markdown that reads cleanly in both the terminal and the web UI (bold, bullets, numbered lists, inline code, fenced code; no tables, headings or emojis), and their todo example uses the `todo:` label the web task panel reads. Settings > Prompts names every bundled section in Title Case instead of showing its first line, an include tag or a blank name (#2256).
- The web UI no longer says "Goal completed" under a `/goal` message as soon as the goal starts; the reply shows the command's own text, and a failed command still says "Goal failed" (#2232).
- Comment-triggered DoD checks skip stale verdicts when a pull request head moves during fact collection (#2231).
- Automatic startup updates report when the known newer release remains uninstalled (#2230).
- The Web UI composer uses a short “Message…” placeholder on phone-width screens so it fits beside the agent's gem (#2199).
- Hub status queries network details through a reachable local agent when the coordinator is unreachable (#2189).
- Keep a pending approval available above the Web UI composer and hold new messages until it is answered (#2176).
- The Code editor shows the top folder as soon as it opens and loads the full file tree in the background, once per open instead of twice; on the phone a large repository no longer waits for the whole tree (#2141, #2101).
- Stopping plugin loads cancels their pending fetches and timers, while plugin API polling pauses in hidden tabs and cleans up on unmount (#2107).
- Reduced Web UI chat cache work during streaming and recovered the cache when the browser closes its database handle (#2103).
- Web UI requests recover together when the engine rotates its token, and malformed event streams release their reader (#2102).
- PhoneLink starts with a smaller chat bundle and loads signed Code and Terminal modules when opened (#2099).
- PhoneLink validates online directory status and opens saved cached apps while offline (#2098).
- Voice session events release disconnected subscribers, publish state changes immediately, and discard terminal session data after a bounded replay grace (#2094).
- RPC replies serialize once, malformed requests return structured errors, and client timeouts cover blocked writes (#2093).
- Voice replies keep their final transcript and show each response across tool calls (#2092).
- PhoneLink microphone mute keeps assistant playback and the call active until unmuted (#2090).
- Session and network presence refreshes no longer block the engine event loop, and concurrent roster writes stay complete (#2086).
- Assistant streams preserve events across disconnects and clean up handover timers when sessions close (#2084).
- Cancelled or failed chat streams now release their daemon subscribers, and token deltas avoid unnecessary deep copies (#2080)
- Web UI session history no longer revives cleared disk messages or loses incremental prefixes, and daemon disconnects promptly clear pending permission prompts (#2078).
- Hub presence scans and daemon lifecycle I/O no longer stall active engine streams (#2077).
- Engine daemon reconnects now release failed sockets, back off after short sessions, and reap detached launchers (#2076)
- WebUI static assets avoid repeated frontend scans, compress and cache hashed bundles, and close plugin asset snapshots safely (#2075).
- The WebUI keeps engine configuration responsive and streams proxied requests while preserving upstream headers (#2074).
- Keep relay health probes moving during worker teardown, reset restart backoff after sustained health, and bound supervisor log drains and status writes (#2070).
- PhoneLink reconnects promptly when the app returns to the foreground or network, and stale socket sends no longer delay a replacement connection (#2056).
- Records loads one history page at a time, follows the app's existing event stream, cancels stale requests, and correctly marks successful tool calls (#2054).
- PhoneLink Terminal tabs use an encrypted WebSocket tunnel and no longer occupy ordinary request slots while idle (#2053).
- The web UI no longer says "Send was not confirmed" under a message the agent received but could not answer; it says the agent hit an error on that message, and keeps the retry advice for a send that never reached the agent (#2043).
- Tool result display handles missing output and error text without interrupting the agent turn (#2041).
- A failed engine turn shows its reason once in the failed reply row and does not suggest resending an accepted input (#2040).
- The web UI chat follows a reply that grows past the bottom of the screen, so new lines no longer slide under the message box (#2035).
- Large inputs with many unmatched plugin tags are parsed with fewer allocations (#2010).
- Web UI browser acceptance runs remove temporary suite homes and Chromium profiles after cleanup (#2008).
- Trajectory record details wrap long text to fit phone screens (#1990)
- OpenAPI checks now gate changes, resource leak checks isolate prior tests, and goal store shutdown waits for active operations (#1978).
- Plugin install CSS warnings require a containment proof and inspect nested grouping rules instead of trusting scope-shaped text (#1204).

### Security
- The web UI now uses a patched DOMPurify version for Monaco's dependency (#2294).
- Updated the Web UI's DOMPurify dependency to a patched release (#2293).
- The web UI now resolves Monaco's DOMPurify dependency to a patched release (#2291).

## [0.27.0] - 2026-12-07

### Added
- Learn topics now show their matching icons, and session panel hover cards show the context card and working view shortcut (#2140).
- Agents can share ordered, provider-aware prompt sections through reusable Agent Types (#2050).
- Agent Types can now be created, edited, and restored from Settings (#1676).

### Changed
- ACP docs, specs and provider UI tests now call the Google agent app Antigravity CLI and use `agy acp` in its launch example (#2163).
- The feature spec template now asks for a priority score, user experience including the phone path, every surface touched, configuration, packaging, security, a build plan, a success measure and the docs and site pages to update (#2157).
- PhoneLink streams app traffic and Terminal output over one encrypted push connection, uses hybrid post-quantum key exchange with current peers, and opens the verified cached app while reconnecting (#2051).
- Add a boundary-aware verifier and guide for agent-network acceptance evidence (#938)

### Fixed
- An agent with a restricted tool list can now report a goal's outcome: tool scopes no longer refuse `goal_report`, so such a goal completes instead of repeating that it is done until it hits its turn limit (#2251).
- When a folder's coordinator agent exits, another agent in that folder takes the coordinator role on its next heartbeat, so join codes from that folder work again without restarting an agent (#2240).
- The only counting machine on a network can no longer stop counting, which left no machine able to add a device; a network already stuck this way counts that machine again, and one-click join refusals no longer end with two periods (#2238).
- Use This Computer's Network is offered as soon as the other folder starts its network, not only after it made a join code (#2236).
- `npm run inventory:workflow` rewrites the web UI control inventory after a `.tsx` change, and the inventory test names it when the list is out of date (#2205).
- The New Session agent menu shows each agent's saved look for the selected folder (#2165).
- The tagged-text performance regression check now compares input sizes to avoid load-sensitive timing failures (#2145).
- One-click folder joins are offered only through a local network owner that can admit the folder (#2135).
- Rebuilding an agent's system prompt now installs it on the running session daemon (#2133).
- Running chats pick up an agent's updated skills from the next turn after a definition save (#2110).
- Terminal output streams over the daemon connection, and engine terminal links are cleaned up with their app and session (#2088).
- History paging avoids repeated full-history serialization and cursor-key reads no longer double-close descriptors (#2083).
- Plugin engine requests now share reloads, recheck enabled state after retirement, and consistently guard forwarded local-only routes (#2081).
- Phone voice calls recover cleanly when a phone reconnects, and audio teardown preserves PCM16 alignment and bridge errors (#2079).
- WebUI binding resolves IPv6 interface netmasks to the correct private subnet (#2072).
- Keep relay reads responsive while sending immediate replies, and bound and cancel incoming knock work (#2066).
- Keep relay health and peer leases current when room updates encounter stalled sockets (#2061).
- Hub daemons recover when their socket path is replaced, and status marks refusing sockets unreachable (#1796).
- The web UI can restart older agents in place; outdated-agent notices always offer Restart Agent, regardless of the preference. It gets page-based recovery guidance for engine, network, voice, and Hub errors. Shared network panel handlers select browser copy on the server while terminal sessions retain CLI wording. (#1459)
- The Web UI setup guide stays dismissed when saved progress has an unknown step (#1327).

### Security
- Engine authentication rejects empty and non-ASCII tokens and stores generated tokens atomically with owner-only permissions (#2071).
- Relay admission limits now aggregate IPv6 addresses by `/56`, keep WebSocket knock budgets independent from HTTP enrollment traffic, and derive short-code lookup tags with scrypt (#2064).
- Cross-worker relay sends now honor the 448 KiB ciphertext limit without taking down a relay worker on an oversized route (#2059).

## [0.26.4] - 2026-12-05

### Added
- Context meters now highlight usage near the compaction threshold and identify when staged compaction will apply before the next message (#2116).
- Drag the context card marker to set a session or loadout compaction threshold (#2114).
- Agent Settings now lets you choose which built-in tools an agent can use in a workspace (#2112).
- Agent Settings lets you assign bundled skills for an agent in the selected workspace (#2109).
- Added per-session context and Compact Now engine APIs for native and ACP sessions (#1681).
- The Web UI engine API can read and edit agent prompts, tools and skills with global or project scope, while keeping bundled definitions unchanged (#1677).

### Changed
- Settings pages use the approved layouts for network, phone linking, schedules, prompts, plugins, and setup (#2038)
- Plugin rows and Agent Cron Jobs use the approved Settings layouts (#2038)
- The session panel now shows inline approval choices, MCP connection counts, New Chat, and live context details (#2015)
- The sidebar header opens Session Options from one person button, and the footer no longer repeats Agents while Hidden Agents announces its count (#2003).
- Unified web UI busy states on the metaball loader, with one shared WebGL context across sizes and an SVG fallback when WebGL is unavailable or lost (#1941).
- Show the current provider, model and effort as one clickable row that opens the searchable model picker (#1678).
- The web UI Settings dialog has a compact left menu with filled icons, a switch between App Settings and Agent Settings,
  and on phones a menu that opens each page; setup providers and session profiles are direct choices (#1676).

### Fixed
- The context meter refreshes after turns and compaction, and approval mode changes no longer reload MCP state (#2106).
- Records loads its history once when it opens, instead of twice with the first load thrown away (#2054).
- An open terminal tab on the phone no longer holds one of the request slots the other pages share, so pages load while a terminal is open (#2053).
- A turn no longer ends with "list index out of range" when a tool returns only blank text, such as the capture of an agent that has just started; a turn that fails for another reason now logs the line that raised (#2036).
- **Taps on the phone cost one trip to your computer instead of two to four**: a request with a small body or none now travels as one message and its reply carries the response. Through a relay with two workers a simple read went from about 0.4 to 0.14 seconds and a small save from about 0.65 to 0.24 seconds (#2033).
- Remote lookups now report connection failures instead of misidentifying an unreachable agent as offline (#2032).
- Routed directory lookups keep signed peer requests valid across slower transit hops (#2031).
- **The phone app sends a tap's requests at once**: the phone spaced every message 130 ms apart, even after a quiet minute, so opening a chat trickled out over seconds. It now sends up to 12 messages at once and paces itself only when it gets near the relay's limit; 16 requests at once went from 4.2 to 2.7 seconds through a relay with two workers (#2029).
- A schedule aimed at the coordinator's own agent now reaches that agent and runs a turn; before, the fire was logged as delivered and then dropped (#2027).
- **The phone app answers taps right away while agents are idle**: a live event stream with nothing to send held one of the phone's two request slots for 15 seconds at a time, and the app keeps three streams open, so a tap could wait 15 to 30 seconds. Waiting streams now have their own slots and ordinary requests have four. Measured through a relay with two workers: 15.4 seconds before, 0.33 seconds after, with two idle streams open (#2021).
- Close the captured subprocess output pipe after reading a peer start token, preventing a `ResourceWarning` (#1998).
- The network attach test now waits for the agent-side stream writer to finish closing (#1968).
- Release publishing waits for PyPI's workspace package listings to catch up before exposing `kollab` (#1882).
- Manual Binaries runs derive macOS desktop asset versions from the staged runtime when no version is supplied (#1873).
- Linux and Windows desktop package checks now match the stable or nightly package identity (#1872).
- Web UI helper startup checks now tolerate slower child process imports (#1855).
- The stale PR sweeper removes `status/stale` after recent activity and lists removals in its digest (#1797).

## [0.26.3] - 2026-12-04

### Added
- Each agent has one Settings dialog for its appearance, live session controls and Hub switch (#1946).
- The folded session rail now peeks open near the pointer or keyboard focus, with a button to keep it open (#1943).
- Sidebar agent mascots, the home and welcome gems and the composer gem grow when you scroll up over them and shrink back when you scroll down; each place keeps its own size (#1933).

### Changed
- Code and Git use the shared workspace picker to choose folders on the agent's computer (#1945).
- Trajectory records now open their details inline in the Table and Waterfall views (#1944).
- Refreshed the chat shell, menu guidance, provider marks, and Learn topic titles (#1942).
- Every icon in the web UI now comes from one filled icon set (@aliimam/icons) instead of lucide outline icons (#1940).
- The chat recorder (`npm run record:chat`) opens each flow on a fresh browser profile and adds three permission-prompt flows: `prompt-stop`, `prompt-turn-ended` and `prompt-stale-stop` (#1451).

### Removed
- Removed the redundant Who Is Online menu and roster panel; agent messaging guidance remains in Learn under Hub messaging (#1680).

### Fixed
- **The phone app no longer gets stuck on "Getting Kollab from your computer"**: a relay with more than one worker dropped the larger pieces of the phone app whenever the phone and the computer were connected to different workers, so a first load (a new link, or the first launch after the computer was updated) could wait 30 seconds and then fail. The computer now sends the app in pieces small enough to always pass. The fix is on the computer, so it works through a relay that has not been updated (#1977).
- Relay self-host tests close child process output pipes after shutdown (#1912).
- **The phone app's home screen icon is the Kollab mark**: the iOS and Android phone apps carried the stock icon of the toolkit they are built with. Both now use the same white mark on black as the Mac and Windows apps. A phone gets the new icon when the app is built and installed again (#1971).
- **A phone whose link was removed can link again without reinstalling the app**: when the Kollab phone app cannot reach your computer, its "Reconnecting to your computer…" bar now has a Scan QR Code button that opens the app's link screen. Before this, removing a phone in Settings → PhoneLink left the app waiting forever, and the only way back was to delete it and install it again. The bar is served by the relay and your computer, so the phone app itself needs no reinstall (#1967).
- Bootstrap logging closes a file handler that cannot be attached to an already configured root logger (#1932).
- Explicit shell cancellation remains safe when run cleanup races a detached child (#1906).
- The Gallery lists each sent image once; it showed the queue copy and the model-upload copy of every picture (#1924).
- Chat images and the Gallery now show the images and tool outputs of an agent opened in a different folder than the one the app engine started from; they were blank or broken before (#1919).
- PhoneLink settings opened from another device say that phones are managed on the computer running Kollab,
  instead of showing setup steps and a retry button that cannot work there (#1901).
- **The phone app no longer hides its top row under the iPhone status bar**: the notice line, the chat header, the sidebar, the session panel and dialogs now start below the status bar. The phone app is served by your computer, so the fix reaches a phone once Kollab on that computer is updated to this release; the phone app itself needs no reinstall (#1893).
- Selecting another chat cancels a pending remote-agent open so a late result cannot switch the view (#1619).
- The session panel reports MCP configuration failures and session-only servers accurately (#923).

## [0.26.2] - 2026-12-04

### Changed
- Agent terminal commands run without the OS sandbox by default again, so GitHub (`gh`), network access,
  `git commit` and package installs work as they did before 0.25. Turn the sandbox on with
  `tools.agent_shell_sandbox.enabled`; Trust All always runs without it (#1947).

### Fixed
- A fresh install or release binary no longer picks up `opentelemetry-api` 1.46.0, which made the engine
  answer every request with an error so the web UI and desktop app never loaded (#1954).
- The weekly first-push CI pass rate now counts required checks only and excludes incomplete or superseded cancelled runs (#1794).

### Security
- On Linux the agent shell sandbox hides credential stores that lie inside the run folder: with the home folder as
  run folder, a shell command could read and write `~/.ssh`, `~/.kollab` and the other hidden stores (#1918).

## [0.26.1] - 2026-12-04

### Fixed
- A schedule saved for an agent in a second workspace on the same computer now fires: that workspace wakes its schedule timer after the save instead of sleeping until it restarts (#1923).
- On macOS with zsh as the login shell, agent terminal commands run again: since 0.25.0 every command ended
  with exit code 1 and no output. Redirects to `/dev/null`, here-documents, `mktemp` and `git` work in the agent shell (#1915).
- **The Terminal screen now works in the phone app and in a web UI served on a private address**: both reach the engine through the web UI, which carries plain requests only, so the terminal now runs over requests there (a WebSocket is still used on the computer itself). The fix arrives with the computer's Kollab update; the phone app needs no reinstall (#1896).

### Security
- The macOS agent shell sandbox no longer lets a command read the arguments of other processes, refuses a run
  folder that is the disk root or contains the home folder, protects credential stores under a home folder with
  non-ASCII characters in its name, denies writing to credential stores, and hides `~/.config/git` (#1915).

## [0.26.0] - 2026-12-03

### Added
- A workflow stages a scripted demo after each published release and captures the five README screenshots with no login (#1846).
- Voice mode can mute and resume its microphone without ending the session (#1412).

### Fixed
- On touch screens the composer's voice, send and stop buttons stay inside the input box and one line of text
  sits level with them. An empty composer stays one line tall: a placeholder that does not fit is cut at the
  edge (with an ellipsis in Safari) instead of wrapping (#1908).
- The coordinator reports exact-build live acceptance as incomplete when a required source-mode or installed-package run is missing, failed, or unverifiable (#1884).
- Release reviews validate the model directory snapshot prepared with the release instead of checking against changing live catalogs (#1861).
- Network-agent work cannot be reported complete without exact-build source and installed-package acceptance runs (#1843).
- Send Now batches now forward through the engine to daemon-backed agents (#1802).
- The composer-clear browser acceptance harness now accepts repeated thread mounts (#1732).
- Define safe failure and concurrency contracts for user and agent state, and serialize concurrent scratchpad updates across instances (#951).

## [0.25.1] - 2026-12-03

### Added
- A folder on a computer that is already on a network joins it in one click: Settings > Network offers
  Use This Computer's Network, with no join code to make or type. The screen now says "This folder is not on a
  network yet" where it used to say "This computer" (#1844).
- Other computers show a folder that joined through its computer under that computer, in a row named for the
  folder, instead of as a device of its own (#1844).

### Changed
- Documented source and installed-package network acceptance records tied to exact source and artifact identities (#1811).

### Fixed
- The Linux and Windows desktop app builds pass their start-up check again: the check now serves a web UI the app recognizes as its own release channel (#1867).
- CI jobs now stop after bounded timeouts so hung steps cannot hold required checks indefinitely (#1821).
- The PhoneLink browser proof now follows the chat stream for recent and older messages and lazy tool output (#1820).
- Coordinator completion reports require both live source-mode and installed-package acceptance runs when specified (#1814).

### Security
- Agent terminal shells run in an OS sandbox with writes limited to the run folder, credential stores hidden, network off by default, and sandbox state shown in session lists (#1037).

## [0.25.0] - 2026-12-02

### Added
- Allow `.github/pr-gates.toml` to exempt configured dependency-update bots and non-fork `merge-flow/` batch PRs from the `linked_issue` DoD gate (#1815).
- A browser acceptance suite covers plugin message tags across streamed completion and responsive chat widths (#1468).
- Nightly desktop apps install side by side with stable apps, show their channel and version, and use an isolated runtime and ports (#1448).
- Pipe runs can stop at per-run token or known-cost limits with a distinct budget result (#990).

### Changed
- Desktop release packaging leaves its temporary staging directory to the hosted runner's lifecycle (#1759).
- Image input now tries unlisted models by default, honors explicit catalog denials, and preserves rejected attachments as private session artifacts with actionable guidance (#1169).

### Fixed
- PhoneLink keeps the load error and its Try Again button on screen when the connection reports a new state after the failure. (#1798)
- Phone app downloads stay within the relay backplane message limit: engine chunks are 32 KiB, down from 160 KiB (#1798).
- `/upgrade` reports when a newer release stays unavailable after a package install attempt, including the Python version (#1795).
- The PR hygiene gate requires linked issue references to point to a separate issue (#1790).
- OpenAI configuration rejects boolean `max_tokens` values (#1780).
- Desktop app updates show their stage through restart and offer recovery after failure (#1764).
- Stable release desktop packaging uses the normalized release version when checking and naming app bundles (#1745).
- Remote attach closes the channel and reports uncertain input delivery when a write is cancelled or times out (#1664).
- Remote agent sessions show Code Editor, Git, and Terminal as soon as the remote workspace is known, with an explanation while it is unavailable. (#1660)
- Test Connection now checks ACP profiles through an isolated adapter session and prompt (#1657).
- Large workspaces retain the expandable Code file tree and load folder contents on demand (#1517).
- Relay clients can use a supplied DNS resolver for controlled connection environments (#1513).
- The Web UI history error banner's Retry action is at least 44px high on touch screens (#1325).
- Keep the Web UI welcome guide dismissed when recovering an unknown saved step (#1317).
- Make Hub relay-order queue assertions wait for delivery, avoiding timing-related CI failures (#1228).
- Oversized daemon conversation RPC replies are paged below the frame limit, and dropped replies log their method and request ID (#1161).

## [0.24.0] - 2026-12-01

### Added
- Nightly releases now include checksummed desktop packages with commit provenance, and macOS desktop apps update only within their installed release channel (#1446).
- Pipe mode can stop after a configured number of model requests with `--max-turns` (#988).
- Add a maintained, checked inventory of Web UI browser workflows and coverage gaps (#910).
- Document the ACP protocol v2 migration and verification plan (#1649).
- Pipe runs can choose a process-local tool approval mode with `--approval`; calls that need confirmation return promptly with a needs-approval result (#991).
- Pipe mode accepts `--tools` to narrow a run to named tools allowed by its agent bundle (#989).
- Pipe mode can emit a JSON result with status, tool calls, usage, and session ID using `--json` (#890).
- Scheduled hub jobs persist across restarts, sync to joined devices, and fire prompts to their agents on a fixed grid. The web UI Schedules tab adds, edits, pauses and deletes them, and still lists each agent's in-memory hub cron jobs (#612).

### Changed
- Spawned agents now outlive their spawner's clean shutdown by default, with an opt-in setting to stop them (#1537).
- Testing rules: a PR's new tests go in a new test file named for its issue, so PRs that add tests stop clashing in shared test files (#1506).
- Clarify that workspace filename discovery is bounded only through `file-find`; general terminal commands are not a workspace sandbox (#1421).
- ACP harness chats now expose Send Now for queued inputs (#1371).
- Clarify that Hub rebirth acknowledges historical stream events without replaying them and uses the TaskLedger for current assignments (#1004).
- Clarify ACP profile setup and date the adapter-specific qualification evidence (#943).
- Tests now compare complete engine and browser gem birth appearances against one shared fixture (#909).

### Removed
- Removed the built-in PR Chain sidebar, dialog, engine routes, and state reader; use the installable plugin instead (#1672).

### Fixed
- `/llm` matches filter words across loadout settings and preserves harness activation errors; session-only selection is excluded (#908).
- The PR readiness gate accepts branches with a recent merge-base and reports stale or conflicting branches (#1705).
- The PR overlap bot no longer reports merge-flow batch PRs, which only land other approved PRs, as possible duplicates (#1692).
- `/hub stop all` remains available to operators in Kollab chat; the CLI refuses Hub agent process trees, including code terminals hosted by an agent daemon, and reports failed caller checks distinctly (#1661).
- ACP sessions start in a sandbox mode chosen from the current Approval Mode, and an ACP profile can opt into another advertised mode with `session_mode` (#1648).
- Hub-triggered restarts keep detached agents detached and resume their current conversation (#1621).
- Web UI: the message box clears as soon as a sent message shows in the chat, including for agents on another computer. A failed send puts the text and images back. (#1617)
- Plain-text Web UI messages and slash commands can reach older running agents (#1535).
- Agent restarts keep the active provider profile and model and resume the existing conversation after the harness starts (#1516).
- Settled stale cancellations no longer drop later queued messages or Send Now, a remote-task Stop still waits for its relay cleanup, held Send Now items explain when dispatch is unavailable, and cancellation logs name their origin and generation (#1515).
- Tests: the detached ACP child test waits for a slow-starting driver up to the driver's own 45 s alarm instead of 8 s, and a timeout reports what it saw (#1511).
- Tests: the process enumeration fuzz test no longer fails when the test worker's own pid is one of the pids it generates (#1509).
- Hub: connecting to a relay no longer fails when the machine has no DNS configured; the private-range check no longer builds a resolver, and the web UI source-archive test builds with the installed hatchling instead of downloading it (#1508).
- Session-readiness child-process checks now allow for cold startup while preserving their behavior assertions (#1492).
- Type submitted media slots to allow failed image placeholders alongside stored refs (#1491).
- Browser acceptance tests no longer time out while loading their helper modules (#1487).
- Learn browser event tests allow their child Node processes enough time to complete (#1486).
- The native Learn browser-event tests allow acceptance child processes time to start before their own behavior deadlines are checked (#1485).
- Learn session readiness checks start without eagerly loading browser runtime dependencies (#1484).
- The session-readiness regression checks allow the browser helper enough time to load (#1483).
- The deferred ACP lifecycle cleanup check runs with its required host process scan in sanctioned CI (#1480).
- The deferred ACP lifecycle integration test runs with its sanctioned process-scan authorization (#1478).
- The desktop Hello View browser proof waits for the plugin tab to finish loading before clicking it (#1470).
- The PR-chain binary-mode check now ignores unrelated file opens during route requests (#1457).
- Learn browser acceptance deadline checks no longer time out while loading browser-only dependencies (#1456).
- Web plugin icons, long names, failure titles, and renderer conflict reporting handle renderer review follow-ups (#1444).
- Live plugin tool renderers receive native tool call arguments when the call starts (#1443).
- The Web UI reports the effective model and effort without guessing that an environment override caused every mismatch, and restarting the agent preserves its active profile and model selection (#1442).
- Web UI MCP server names now truncate before their connection status on phone screens (#1440).
- Preserve non-Linux voice transcription files while detached Whisper writers may still be active (#1438).
- Non-Linux Telegram voice transcription stops Whisper descendants that are still attached to it when a transcription times out or is cancelled (#1437).
- Visual text-wrapping test output now points to its source issue (#1306) (#1423).
- Run the slash command catalog browser acceptance proof in the web UI CI suite (#1419).
- Chat thread controls now provide 44px touch targets on coarse pointers (#1418).
- The welcome guide keeps its dismissed state when saved progress points to an unknown step (#1386).
- Show session deletion failures in the active chat while leaving the session open (#1384).
- Branching the active conversation preserves image content and hides internal voice instructions from previews and displayed history (#1369).
- Setup guide and What's New browser acceptance suites run in CI (#1360).
- Cached nightly releases retain their original tag and prerelease status (#1354).
- `/goal` status now shows the correct resume option after automatic time and turn limits (#1345).
- `web-fetch` reads JSON-LD scripts with MIME parameters, including graph-wrapped articles (#1341).
- Web fetch now uses page description metadata when it contains more text than the extracted page content (#1340).
- The web-fetch regex fallback preserves page text after self-closing SVG icons (#1339).
- Web-fetch extracts HTML meta descriptions ahead of semantic page content (#1338).
- Voice transcription cancellation no longer waits indefinitely for detached descendants to close inherited pipes (#1337).
- Correct the unified tool loading RFC to document the 120-second foreground terminal default (#1334).
- Timed-out foreground commands terminate background children left in their process group (#1333).
- Cancelling a running terminal call also stops later calls in the same tool batch (#1332)
- The unified tool loading RFC now gives the correct 120-second default for foreground terminal commands (#1331).
- Corrected the unified tool loading RFC's foreground terminal timeout description (#1330).
- Shortened the saved conversation history error status beside its Retry button (#1326).
- Darkened the light-theme error text token so history errors meet contrast requirements (#1324).
- Surface unreadable task cards in handoff supervision and preserve their task messages during compaction (#1323).
- Rebirth context identifies unreadable TaskLedger cards instead of reporting that no work is assigned (#1322).
- `/hub status` marks the idle-supervisor task counts incomplete when task cards cannot be read (#1321).
- `/hub work` marks partial TaskLedger results as unavailable and never reports unreadable cards as an empty queue (#1320).
- `/hub work` marks its open-card count partial when task cards cannot be read (#1319).
- Hub JSON captures keep each Hub box once and retain rendered output beside state markers (#1311).
- Agent prompts and Settings preserve saved shared header instructions after an upgrade (#1310).
- Hub session state updates report unknown fields instead of silently ignoring them (#1307).
- The `/agent` editor explains why global and bundled agents are read-only and no longer offers a failing Save action (#1304).
- MCP startup failure handling is resilient to a concurrent connection close while stderr is draining (#1298).
- The slow-MCP integration test now formats its temporary directories consistently and documents the Windows cleanup window accurately (#1297).
- Hub agents restore saved session context on their first model request after restart (#1296).
- CI fails tests when an unawaited coroutine hides an assertion (#934)
- The local Homebrew smoke test no longer replaces an installed formula by default and checks exact CLI versions (#932).
- Give Git-only agent bundles a structured read-only Git tool without granting terminal access; linked worktrees are refused because their shared object store can expose another checkout (#895).
- Empty agent tool lists now deny all tools, and invalid agent metadata prevents loading (#893).
- Secure RPCs no longer wait behind queued network attach stream frames (#885).
- Network membership revocation tests use the relay transport without starting nested TLS mesh exchanges (#884).
- The F6 kill-switch test checks a tool PID's start time before cleanup signals it, avoiding kills to a reused PID (#879).
- ACP Hub binding tests inspect real adapter process arguments when the adapters are installed (#860).
- Windows halt smoke timeouts now include presence, halted waiter, and waiter log diagnostics (#840).

### Security
- Mixed-case 19-character GitHub tokens are detected and redacted in plugin diagnostics (#1460).

## [0.23.2] - 2026-11-27

### Added
- The weekly PR throughput report shows CI runs per merged PR: pull request `ci.yml` run attempts in the window divided by PRs merged in it (#1496).
- Web UI plugins can render tool-call cards and inline cards for registered tags in assistant message text. Their slash commands appear in the composer palette and run locally from the composer (#1028).

### Changed
- Web UI test discovery uses stable patterns, and tool calling guidance is split by section to reduce unrelated edit conflicts (#1474).
- CI now repeats changed tests on pull requests, tracks red-to-green flakes, and runs quarantined tests in a non-blocking lane (#1471).
- Retired the `ci/base-fresh` workflow and its operations page while keeping the blast-radius analysis script (#1471).

### Fixed
- Invalid GitHub API JSON marks affected KPI metrics missing and keeps the report running (#1499).
- Native input terminal outcomes retry transient history write failures and warn when the result cannot be saved (#1497).
- Merge-flow window pull requests no longer trigger overlap notices with their source pull requests (#1495).
- External cancellation outcome coverage waits for its persistence task (#1494).
- Test files are selected by their `node:test` or Vitest import syntax (#1482).
- Capturing a background terminal session right after its command exits returns the command's full output instead of sometimes nothing (#1465).
- The Telegram voice cleanup tests pass on macOS: their fake whisper process now stops the way the non-Linux path stops it (#1463).
- A chat stream that cannot reconnect now shows a plain retry notice instead of leaving a raw stream error in the conversation (#1452).
- Web UI chat follows one daemon-owned transcript, so sent messages, replies and turn status stay in place as the stream updates (#1451).
- Clearing history publishes the new conversation to every connected chat client so the prior transcript disappears immediately (#1451).
- System initialization prompts stay in model context and are excluded from visible chat snapshots (#1451).
- Transcript reloads hide model-only tool batches, HUD text and compaction summaries while preserving structured hub notes, native tool results, reply segments and private goal input IDs (#1451).
- Keep native goal attempts associated with their running chat turns across a web page reload (#1451). Expose the persisted goal and attempt binding through an authenticated conversation-scoped engine read.
- Web UI chat groups a turn's tool steps again, opens a saved picture in the viewer, shows a reopened chat's saved
  messages while it cannot connect, and tells you how to restart an agent that runs older code than the chat (#1451).
- Send Now and Stop during a tool call end the running turn, a message sent from the queue shows where its turn
  starts, and a failed tool call no longer marks the whole step group as an error (#1451).
- Send Now stops the running turn at once, even mid tool call, and starts the queued message as the next turn; the
  stopped reply shows as cancelled and its tool results stay in the conversation (#1451).
- A message removed from the queue leaves the chat, and the note that asks the model to continue a cut-off reply no
  longer shows as your message (#1451).
- A web chat whose connection drops for more than about half a minute, such as while the engine restarts, keeps
  checking and comes back on its own; until then it says the connection is lost, with a Retry. A queued message's
  stopped or finished state is now saved, so a reload no longer shows a stopped message as finished (#1451).
- With an ACP agent, Send Now saves the stopped turn's reply and tool calls before your new message, so a reloaded
  chat shows them in the order they happened. Queued slash commands move below the earlier turn like messages (#1451).
- Hide visible scrollbar chrome across the web UI — native scrollbars (both axes, including portaled dialogs), the shared Radix ScrollArea scrollbar, Monaco editor and minimap sliders, and xterm's own scrollback scrollbar — while scrolling itself stays fully available through wheel, trackpad, touch, keyboard, and script (#1174).
- Plugin commands reserve built-in names and follow declared enable order. Malformed contribution refreshes retain last-good declarations; dropped declarations count as omissions, and each contribution row binds exactly one identity. Renderer recovery tracks streamed args, unload ignores late failures, and tag renderers preserve code across lazy blockquote continuations. Inventory exposes all six normalized contributions; error logs redact suffixed credential names and PEM private-key blocks (#1028).
- Plugin slash submits stay with their original draft during session switches, returned contribution updates take effect, and common credential formats are redacted consistently in the browser and plugin logs (#1028).

## [0.23.1] - 2026-11-24

### Added
- When CI fails on main, a new workflow opens one priority issue naming the failed jobs, the merged PR and the revert command (#1428).
- A new workflow posts a ci/base-fresh status on every open pull request, shadow only: it is not a required check (#1425).
- A weekly workflow runs the PR throughput report and uploads its JSON and Markdown as an artifact (#1424).
- Nightly builds: CI publishes the single-file binaries from `main` every night as a prerelease tagged
  `nightly-<version>`. Setting `kollabor.updates.include_prereleases` to true now makes updates follow them; until
  now the setting had no effect (#1349).
- In the web UI, a message you send while the agent is working shows as Queued and is sent when the agent
  finishes its turn. Send Now under the message, or Cmd+Enter (Ctrl+Enter off a Mac), sends it into the running
  turn at once: the agent reads it at its next step. A chat with an ACP harness (Claude Code, Codex) queues the
  message and has no Send Now yet (#1102).
- Busy WebUI chats now show daemon-owned queued messages, stage images for retry-safe admission, and offer FIFO Send Now with per-message removal (#1366).
- Plugins: a service that will not stop now reports the failure and leaves its plugin off, a staged install or update can be cancelled, and the web UI serves an installed plugin's files only while they still match the hash approved at install (#1028).
- Settings has a Plugins tab: see each plugin's state, turn installed and built-in plugins on or off, start, stop or restart installed and development plugin services, update or remove installed plugins, and add a plugin after reviewing what it adds. Over PhoneLink the list is read-only (#1028).
- The bundled Hello plugin adds a web view, page, dialog and notice with a dev loop and generated SDK types; its menu row is labeled “Hello Page,” and touch targets grow in the session panel, notices and plugin surfaces (#1028).
- The web UI loads plugins: an installed plugin can add a right-hand menu row that opens its own page, plus notices, chat tabs and dialogs. A plugin that fails shows Failed to Load while the rest keeps working, and `?plugins=off` in the page URL loads none (#1028).

### Changed
- The web UI logo is now a 3D glass K with the electric mist swirling behind it, seen through the glass; it tilts toward the pointer and flares on hover, and falls back to the flat mark without WebGL2 (#1246).

### Fixed
- `/hub stop all` typed in a session now stops every agent in that session's folder, and both it and `kollab --hub stop all` / `kollab --hub status` name live agents in other folders instead of reporting none; `kollab --hub stop all --everywhere` stops those too. The agent `hub_stop` tool still stops only agents its caller started (#1408).
- Send Now stops displaying events from the previous request after a queued message takes over (#1377).
- Plugin staging and apply jobs publish terminal statuses only after cleanup finishes; failed cleanup paths are retained and reported as warnings. (#1373)
- ACP steering now rejects a receipt if its target turn changes before confirmation (#1371).
- Assistant transport waits for every admitted message turn and keeps separate-turn replies in separate rows (#1368).
- Assistant streams preserve a completed reply when cancellation races with event delivery, preventing it from disappearing on reconnect (#1368).
- After Send Now, the chat keeps drawing the finishing step and pending permission prompts while the next request runs, binds each response to its exact prompt owner even when tool IDs are reused, scopes Stop to the parent request, and keeps parked or sibling prompts isolated (#1367).
- In the web UI, pressing Enter while the agent is working now sends your message like the Send button does,
  instead of starting a new line (#1365).
- In the web UI, the chat no longer scrolls you away from what you are reading when another message arrives while
  the agent works on yours (#1364).
- A message you send in the web UI while the agent is busy now shows once, next to any message someone else sent at the
  same time, even with the same words or a picture, and the chat settles to the saved conversation when the turn
  ends instead of keeping a stale copy until you reload (#1359).
- In the web UI, a reply that starts with a tool call no longer fades out and back in, jumps the chat or shows a
  "2 / 2" switcher when its turn is reloaded, a message waiting to be sent keeps its place while other messages
  arrive, and the red "Couldn't load older messages" line no longer blinks each time you scroll up or shows in a
  chat that already has its first message on screen (#1359).
- In the web UI, a chat whose connection to a reply dropped no longer shows your messages and the reply twice,
  hides the next message you send, or leaves an empty error box: it takes the saved conversation where it stands,
  without reloading. A chat that only watches a turn no longer shows each tool call twice or loses the reply for
  a moment when the turn ends, a saved message that changes now updates in place instead of blanking the chat,
  and the "2 / 2" switcher that did nothing is gone (#1359).
- When a reply finishes in the web UI, the chat no longer goes blank for a moment and jumps its scroll position,
  and a reply that arrived while your message waited no longer flickers away or shows a "2 / 2" switcher (#1358).
- A message sent from the web UI while the agent is busy shows once in the chat, not again at the bottom
  after the agent's later replies (#1356).
- Slash commands preserve backslashes in unquoted Windows paths (#1293).
- Malformed pending-reply entries are sanitized so one corrupt timestamp cannot block the remaining replies (#1279).
- The welcome guide no longer has its own "Choose a provider" card. "Get Started" opens Settings > Setup, the one provider screen, until a provider is chosen, and the built-in profiles no longer count as one (#1217). While provider facts are pending or unavailable, an explicit "Open provider setup" action keeps that screen reachable without an automatic handoff.
- The Web UI setup wizard supports ChatGPT sign-in and activates the shared OAuth profile (#1210).
- Restored Web UI image drafts keep one token per attached image and remove orphaned tokens (#1176).
- Completed Hub tool rows use readable labels and show recipients instead of internal thread ids (#1175).
- Web UI: image thumbnails always open the matching attachment when session media is stale or unavailable (#1170).
- Workspace filename discovery now fails if a scanned directory changes, including a move out and back. Bundled guidance routes workspace inventories through `file-find`; general terminal searches remain unrestricted (#1167).
- Terminal spawn checks allow quoted literal substitution examples while checking executable substitutions (#1163).
- Connect explains whether a local session or the relay refused authorization to create a device join code and gives a safe next step. (#1146)
- Terminal, Code and Git show the correct recovery action for outdated agents, including before engine-version metadata loads; long stop commands wrap without splitting `--hub`, and Terminal hides Retry until the agent is current. (#1141)
- The Prompts settings tab hides role controls when prompt libraries fail to load and offers a retry (#1110).
- Long drafts stay clear of the Web UI composer’s send and stop controls while a turn is running (#1109).
- Long assistant and user messages are restored in full when reopening a Web UI conversation (#1105).
- Git-only agent bundles can run permitted read-only Git commands without granting general terminal access (#1036).
- Saved-session branches now switch through the state service and keep the active conversation, log, and API session aligned (#1032).
- Web UI chat now shows actionable session and branch-point rows for /branch, /fork, /resume, /resume search, /fork search, and filtered /resume lists (#1031).
- Sidebar footer buttons meet the 44px touch target on phone and tablet layouts (#1010).
- Deleting a session clears its in-memory composer text without affecting other chats' drafts (#981).
- New sessions prefer the profile's last completed model and effort after the default loadout, skipping models marked unsupported until the provider lists them again (#962)
- Pause saves and automatic config rewrites when a layer is unreadable or malformed, with explicit backup, repair, and conflict handling (#947)
- The Web UI distinguishes failed update checks from current installs and bounds repeated release lookups (#944).
- The installer verifies the executable and version produced by its selected method, resolves Windows user Scripts from the selected pip interpreter, and reports PATH conflicts clearly (#940).
- Hub rejects new durable task controls when an offline mailbox is full and preserves unreadable or invalid-JSON records from pruning (#936).
- Mailbox replay validates timestamps, keeps valid messages until delivery is acknowledged, and holds ambiguous receiver cancellations without automatic replay (#935).
- Web fetch extracts JSON-LD first, then omits script and code bodies from fallback text (#925).
- web-fetch streams responses within byte limits, bounds its complete output, and keeps browser fallback input within the same cap (#924).
- The Web UI slash menu distinguishes loading, empty, and unavailable session command catalogs, with retry that preserves the draft (#922).
- Telegram voice transcription remains local, with private artifact cleanup hardened across failures, timeouts, and cancellation (#931).
- Model catalog pricing and limits are corrected: dynamic OpenRouter prices stay unknown instead of negative, a cached-input price is corrected, and four output caps persist across refreshes.
- The web UI terminal sends keys that pile up behind a slow link to a remote agent as one input, instead of one round trip per key (#1431).
- File saves now reject stale edits even when filesystem timestamps share a tick, preventing one save from silently replacing another (#1434).

### Security
- When a package plugin's Python entry fails while loading, Settings shows a fixed safe message and points to the process log for details; plugin-raised text is not copied into plugin error metadata (#1401).
- Patched vulnerable Python and frontend dependencies in the application, discovery, relay, and web UI dependency locks (#1072).
- Git-only bundle grants now allow read-only Git inspection without shell, pager, hook, credential, or external transport execution (#1070).

## [0.23.0] - 2026-11-20

### Added
- The bundled model directory refreshes from models.dev and the OpenRouter public catalog during release preparation, and model lookups resolve supported vendor-prefixed IDs such as `openai/gpt-6-luna` to their catalog capabilities (#1177)
- Web UI: the Kollab logo in the sidebar and on the Start a Session screen now carries an animated electric mist (static mark under reduced motion) (#1125)
- The web UI greets a release with a What's New dialog on the first load of a
  version this browser has not seen: the release's Added and Changed entries
  from the packaged changelog (up to six lines, then "And N more."), fixes as
  a count, See All Changes opens the full What's New page, and Got It or the
  close button records the version so it shows once per release. It stays
  away on a first run (the guided setup owns that moment) and on releases
  with no Added or Changed entries (#1106).
- Add terminal plugin package management, per-plugin settings, and supervised background services (#1028).
- Add plugin engine routes, scoped service credentials, remote-management safeguards, and confined web assets (#1028).
- Pull request overlap checks flag likely duplicate work on both PRs and ask Koordinator to review before dispatch (#719).

### Changed
- Clarify the macOS terminal teardown boundary: jobs that detach and close all PTY descriptors between scans may survive terminal close (#1025).
- Agents can run Kollab commands from terminals by default; the new `tools.block_kollab_terminal_spawn` setting (default off) opts in to blocking agent launches, stop-all, and background Kollab commands, and its refusal explains the foreground alternative (#1147).
- Bundled team personas are shown by their role instead of a person's name, and each one is a furry gem with hair in a contrasting shade and no hat; the look is fixed per agent (#1129)
- Require independent current-head review for finding-linked regression tests, retain reference checks, and report red-first execution as a reviewer responsibility rather than inferring it from contributor metadata (#721).

### Fixed
- Each bundled agent now introduces itself once, as itself, at the top of its system prompt. The shared base no longer adds a second "i am kollabor" line, and the creative-writer, tech-dude and technical-writer prompts describe their scope, working method and limits (#1301).
- Hub task views warn when unreadable ledger cards make their results partial (#1288).
- Context compaction removes the obsolete placeholder from previously saved task excerpts (#1281).
- Recovery summaries now report how many live task messages were omitted when the 24-message preservation cap is reached (#1254).
- The setup guide fully covers the staged action row beneath it on phone screens (#1234).
- Profile deletion now keeps the profile available when its config update fails (#1229).
- Pipe mode preserves fractional timeout durations instead of truncating them to zero (#1212).
- Reopen a dismissed Web UI welcome guide with `/welcome` (#1207).
- The scroll-to-bottom action button now uses the standard control radius (#1195).
- Keep the thread scroll-to-bottom control below the message region so it does not cover the last line (#1189).
- Updated ACP integration tests to find live daemons in the project-scoped Hub presence directory (#1188).
- Opening a resolved setup-guide step advances from the step shown (#1186).
- Foreground terminal commands honor requested timeouts within the configured limit and reject excessive or invalid values before execution (#1168).
- Model fallback now suggests explicit loadout selection instead of automatically changing shared routing or saved profiles; same-model targets are reported without retrying (#1166).
- Clean shutdowns identify real task failures, suppress cancellation noise, skip raw-mode restoration for detached daemons, and preserve late Hub messages for the next start (#1162).
- Clip over-range synthesized audio before voice framing while rejecting non-finite samples, and flag active voice services from older installs as stale (#1160).
- Remote agent directories keep working when newer peers add descriptor fields, and skip malformed rows (#1156).
- Text file operations report directory and filesystem errors accurately and reject non-regular files before probing content (#1155).
- Raw API log retention now applies globally across project folders, and matching turn histories are stored as linked deltas (#1154).
- Bundled default model pricing ships with Kollab's wheel and single-file binary (#1153).
- Background terminal commands run through the configured shell on POSIX (#1152).
- Messages an agent sends back to its spawner (completion wakes and spawn offers) reach the conversation again; hook results no longer replace the injected message (#1151).
- Stop the agent terminal guard from rejecting ordinary search and file-existence commands as encoded launches (#1143).
- Keep the Web UI reading position while older history loads and context compaction updates the transcript. (#1142)
- Long team member labels wrap on narrow screens instead of being cut off (#1134).
- Engine session requested MCP servers are enabled only in that daemon's memory (#1127).
- Sent image bindings stay aligned across failed slots; escaped tokens stay literal, unresolved tokens preserve their spelling, and only positive ASCII image tokens consume slots (#1124).
- Starting a session no longer changes the saved approval mode; only changing it yourself does (#1111).
- ACP chats: `/compact` and the automatic compaction trigger now ask the harness to compact its own context with the `/compact` command it advertises, instead of rewriting kollab's copy of the history. With `ask_model_first` on, the harness is first asked what to keep and its notes become the focus of that command. A harness that advertises no compaction command gets a plain message (#1104).
- An explicit `token_threshold_k` (the global setting, or a loadout's `compaction_threshold_k`) now wins over the automatic ratio and the 272K cap, and never exceeds the model's context window (#1104).
- Pasted images in the web UI composer now survive switching agents and reloading the page: image attachments are retained in memory per draft key and in IndexedDB across reloads, then re-attached so their thumbnails and synchronized `[imageN]` tokens return together. If an attachment cannot be restored, the orphan token is removed and the user is asked to paste the image again. (#1103)
- The guided setup opens by itself on a first run again: the guide no longer writes its storage record until the tour is engaged or dismissed, so startup's first-run check sees a clean browser.
  Browsers already affected by the mount-write record also get the guide back; engaged tours and dismissals still survive reloads (#1098).
- The guided setup footer no longer shows Skip when there is nothing left to skip: the final step shows Finish alone, and steps without an action keep their header escape hatch (#1092).
- Size the guided setup panel to its content while keeping it within the viewport (#1092)
- The arrival notice for a new agent names its agent bundle and that bundle's description, and reports the model and effort an ACP harness runs. Values the notice does not know are left out instead of shown as unknown or default (#1087).
- Goal driver failures are shown in the session, and active goals can be resumed after a storage error (#1085).
- `/goal resume --time N` raises a goal's total active-time ceiling after it reaches the cap (#1049).
- ACP session cleanup stops descendants that detach with `setsid` before they are observed (#1044).
- OpenAI device-code sign-in logs its first "still pending" line and its first network warning right away, even on a machine that booted less than a minute ago (#1041).
- The conversation browser is now `/sessions` (`/history`); use `/branch` to create a branch from a message in a saved conversation (#1034).
- The update notice uses version-free visible text, keeps the version in its hover detail, and labels the action `Update Now` (#965).
- Hub session updates preserve unreadable state and report persistence failures instead of claiming success (#950).
- Scratchpad tools report storage failures and preserve saved notes when updates fail (#949).
- Engine handover state stays aligned with replaced manifests, and logs flag uncertain directory-sync durability (#948).
- Emergency context rollover keeps actionable excerpts from oversized active tasks and directs agents to ask their assigner to resend omitted text (#942).
- The Web UI compares release and build identity before asking for a reload (#921).
- MCP stdio readers validate JSON-RPC frames before dispatch and reject unsupported server requests clearly (#920).
- Prevent verbose MCP servers from blocking requests when their stderr pipe fills (#918).
- DNS registry and capability-index updates retain unrelated concurrent records and preserve unreadable data for recovery (#915).
- Pending images are preserved when sending during an active turn, and duplicate submits are suppressed while image conversion is pending (#898).
- Built-in tools remain available on the first request when MCP discovery is slow (#897).
- Web UI API alerts show the server message while retaining the HTTP status, and prompt library load errors remain visible without empty-library counts (#853).
- The web UI now shows when a conversation message or reply could not be saved (#847).
- Keep an in-flight OAuth refresh from overwriting the credentials or account headers of a newer profile (#844).
- Terminal status, output, and kill operations follow the agent's `terminal` tool scope (#842).
- Setting `plugins.tmux.enabled` to `false` prevents the tmux plugin from loading (#841).
- Warn when a global skill differs from a same-named bundled skill and mark the active copy in skill lists (#823).
- Web UI peer windows show observed Hub notes when they arrive (#665).
- The Web UI no longer loses a followed turn's output that arrives while you send a message from the same window: what the other turn says in that moment now appears when your send finishes, instead of leaving a gap in its text (#593)
- Shell and ACP orphan tests use bounded PID-and-birth checks; surviving
  detached helpers defer to the ephemeral CI runner after cleanup failures
  or interruption (#570).
- ACP shutdown cleans same-group descendants through the private process group
  recorded when the adapter starts, without scanning the host process table
  (#570).
- On Windows, ACP shutdown retains descendants of the directly owned adapter
  so cleanup can terminate them without relying on POSIX process groups (#570).
- The process-scan guard preserves Windows paths, rejects malformed command
  quoting, and checks nested `cmd /c` and `cmd /k` payloads. PowerShell scripts
  fail closed unless their exact payload is allowlisted as benign, including
  encoded commands; WMIC allows only explicit benign targets and WQL classes.
  PowerShell allowlisting requires `-NoProfile`; unhandled PowerShell-family
  executable variants are opaque. This blocks process-table enumeration paths
  (#570).
- On POSIX, the ACP adapter starts in its own session with no controlling
  terminal, so a tool that prompts on /dev/tty fails at once instead of
  hanging. A small anchor process in that session keeps the adapter's process
  group id from being reused; cleanup never signals the group once the anchor
  is gone, and close gives every group member its SIGTERM grace before SIGKILL.
  The adapter keeps the default SIGPIPE, and a failed adapter start reports
  the operating system's error (#570).
- Remove provider profiles from `/llm` or web Settings → Loadouts when one config file needs updating; refuse multi-config removals to avoid partial changes, and retain saved keys another project may reference (#445).

### Security
- Plugin confirmation screens no longer display declared service secret names (#1028).
- Generated coverage now exercises process enumeration variants, and ACP child scans continue after per-process races (#711).

## [0.22.1] - 2026-11-15

### Added
- Images sent to an agent show as thumbnails instead of [imageN] tokens, click one for a full-size viewer, and each agent's new Gallery lists every image sent to it plus the tool outputs its work spilled to disk (#1088).
- Optional Developer ID signing and notarization is wired into the macOS desktop
  packaging job behind a manual `apple_signing_mode` choice; developer-id runs
  notarize and staple the `.dmg` too (#1086).

### Fixed
- When the engine or the web UI process behind Kollab stops, Kollab starts it again by itself: `kollab --web-ui` restarts a dead engine on the same port, and Kollab.app restarts a runtime whose web UI stopped answering, instead of leaving the window on "Load failed" until Kollab is reopened. After three restarts in ten minutes the app shows its error page with a Retry button (#1123)
- Guided setup's primary footer action no longer carries a trailing chevron (#1118).
- Guided setup completed steps now use the app's highlight accent (#1116).
- In the setup guide, the Network step's Open action now opens the Settings dialog on the Network tab before any session exists, instead of only advancing the step (#1115).
- In the setup guide, the Provider step's Open action now actually shows provider Settings: the setup wizard mounts without a session and a saved profile activates from the engine host's config (#1114).
- Devices on 0.22.0 see and open each other's agents again; each had refused the other's agent list because
  it carried the new version and build fields (#1093).
- The guided setup dialog shows one close button again: the header skip control; the dialog frame's second, duplicate X is gone (#1091).
- The macOS desktop dmg carries an Applications shortcut next to the app, so
  the standard drag-to-install gesture works (#1083).
- Voice turns from a LiveKit room to an ACP harness (Claude Code, Codex) now carry the voice tag and queue behind the running turn instead of interrupting it, matching `/voice` mic turns (#1079).
- MCP calls interrupted by a shared connection close now report when a written request may have an unknown outcome (#919).
- Oversized MCP stdout frames now fail pending requests with a bounded error and close the unusable reader session (#917).
- MCP stdio responses now handle UTF-8 characters split across reads and discard malformed or oversized frames safely (#916).
- Hub work reports an unavailable task ledger and marks partial results instead of implying durable work is empty (#911).
- A recurring job's refused send to a plain local target is no longer counted
  as delivered: the refusal is recorded and does not use up the hourly cap
  (#870).
- A wake hook skipped by a target's cooldown no longer locks that target out of
  the event: a repeat wakes it once the cooldown ends (#867).
- Web UI chats catch up on messages and replies that arrive during a local turn (#849).
- Auto provider detection matches vendor domains against the endpoint host (#848).

## [0.22.0] - 2026-11-14

### Added
- The web UI's session panel has Code Editor, Git and Terminal views beside Chat and Trajectory, shown for a chat that has a folder. Code Editor is a Monaco editor with file tree, search, quick open and split panes; Git is its own view (status, stage, commit, branches, stash, log, diff) with the git panel beside the same editor panes; Terminal is a real shell. The daemon of the session serves them, so a session opened from another computer shows that computer's files, git and shell (#987). The on and off switches, the terminal's environment filters and shell limits, the editor's file size and folder rules, and the Git rules all have settings (#987). The Terminal view shows a plain notice to restart the agent when the session's daemon is older than this change (#987). On narrow screens the editor's Markdown preview wraps long code, links and table cells, an empty pane offers a touch button for the file tree, split panes switch from visible controls, and picking a file closes the sidebar. Terminal jobs stop when their terminal closes, sits idle or the daemon shuts down, concurrent opens leave unsaved edits alone, and editor colors stay readable in light and dark themes (#987, #1011, #1063).
- Code and Git share a folder selector that discovers linked worktrees and browses the agent computer. Guarded subfolder commits, subfolder stash creation and stash deletion are unavailable because concurrent Git activity can change the checked index or stash position (#987, #1011).
- The web UI shows the agent's latest todo list as a Todo card under the Session Controls panel: a count, the items with finished ones struck through, and a header that opens and closes it (#973).
- `/restart` restarts a detached agent in place on the installed Kollab version and keeps its conversation; `/new` and `/clear` clear it. A web chat whose agent runs an older version than the engine says so, with a Restart Agent button when `kollabor.updates.restart_agents` is on (default off) and the `/restart` line when it is off. Agents publish the version and build they run in presence and in the network rows. An agent that cannot restart itself (it started before Restart Agent existed) gets a stop command and instructions to select its Offline row in the sidebar to start it again, without a button. An attached terminal stays open through an in-place restart and reattaches by itself, a restart that cannot save the conversation stops with the agent still running and offers Try Again, and the version notice fits phone width and lets touch users open the running and engine versions (#968).
- Agent bundles can grant read-only terminal access with `terminal-read`. It rejects recursive or symlink-following `ls` commands that could inspect paths outside the project, and its read-only Git commands ignore inherited `GIT_*` overrides and disable fsmonitor helpers so they never run local programs (#889).
- The web UI sidebar has a PR Chain dialog that shows the review pipeline's status when that pipeline runs on the same machine; elsewhere it opens empty (#1008).
- `/llm fallback` lets an agent switch once to a configured loadout after usage, quota, rate-limit or login errors (#548).

### Changed
- Learn pages use feature-specific workflows with real product visuals, exact entry points, command examples, expected results, and recovery guidance across all eleven topics, including Connect and Knocks (#1006).
- Migration: engine folder routes now refuse a folder unless it sits inside your home folder, the engine's own folder, a folder a kollab agent runs in, or a recent web session folder (see Security). To use a project elsewhere, start its agent from that folder or move the project under your home folder (#980).
- New Session lists profiles and model choices for the folder it starts in, and a profile saved only in the chosen workspace starts there too: the chosen workspace's own profiles, loadouts, and default loadout are read for that folder, not the engine's (#972).
- A busy role no longer borrows another role's persona (#928).
- `name=<persona> identity=<x>` now honors the explicit identity (#928).
- Harness mode is detected from the bundle or inherited profile (#928).
- Agent tool lists treat `*` as allow all and warn when listed tool names are redundant (#892).
- `--detached` waits for startup and reports a child refusal with a failing exit status (#872).
- Profile creation validates reasoning effort against the effective API key, and `none` is labeled `none (no reasoning)` in effort pickers (#854).
- The sidebar now shows the agent-type glyph on rows for agents running on other computers in your network. New peers opt in to the field; older peers keep using the original directory request and roster shape (#662).
- A message typed into an agent's window now reaches the other agents addressed to that agent (`<user> -> lapis`), not to everyone (`<user> -> *`), and they see it dimmed as observed (#659).

### Fixed
- Hub ledger mutations leave files with corrupt trailing data untouched and report how to repair them before retrying (#914).
- New Session in a folder typed in other letters than it has on disk (`~/projects/cASEpROJECT` for `~/projects/CaseProject`)
  no longer waits 45 seconds and fails with "daemon did not publish a socket" on a computer whose disk ignores case
  (macOS, Windows). The engine now answers a folder the way the disk spells it, so the agent it starts is found at once
  (#980).
- The web UI keeps the text you typed in a chat's message box when that chat's thread is rebuilt. Before, opening an
  agent whose history the engine had not loaded yet showed a saved copy first, and the agent's own history
  replacing it rebuilt the thread and emptied the box mid-sentence. A draft now stays in its own chat, also when you
  go to another chat and back, and text you deleted or sent does not come back. Reloading the page still starts with
  an empty box (#976).
- A configuration service that uses its own file now reads and writes only that file. It no longer overwrites your saved `config.json` when it starts or saves (#967).
- The model picker no longer leaves a config file poller running after every
  refresh while a New Session form stays open (#966).
- A deleted startup default loadout no longer starts the terminal on a similarly named loadout: the saved default is matched by exact name, falling back to the active profile (#964).
- A session whose agent runs older code than the engine now answers a settings change with a clear message
  ("restart the session") instead of "daemon unreachable (TypeError)", and an unknown action on an ACP agent's
  model panel is a 404 instead of a bare string (#955).
- The web UI's Model picker is ready before you click it: the engine learns each harness's models and efforts
  in the background when it starts and keeps the list, and the page asks for it as it loads, instead of waiting
  about 30 s on every opening. Retry keeps loading until fresh options arrive, and editing an ACP profile's
  launch settings removes its old model rows while the matching list is warmed. Each workspace keeps
  its own ACP discovery cache, so requests for another folder do not cancel or discard its warm results (#953).
- Configured hook subprocesses are reaped when the hook task is canceled or the hook loader shuts down: SIGTERM, a short grace, then SIGKILL, always awaited, with cleanup failures reported instead of silently claimed (#930).
- ACP `hub_spawn` now resolves bundle roles to roster identities, while preserving exact and explicitly selected names in chat (#928).
- Saved conversation durations now account for timestamp timezone offsets (#906).
- ACP profile mirroring preserves the daemon's image capability across profile and panel refreshes (#900).
- Native-tool providers no longer receive the XML tool reference (#896).
- Agent terminal commands can send Hub messages beginning with `-a` or `-d` without tripping the spawn guard (#878).
- Usage ledger labels session-stat token fallbacks and documents per-request timing and ACP coverage (#871).
- Retired Hub work slots stop repeating TaskLedger cleanup and are removed after 30 days (#863).
- Hub stale sweeps resolve upstream refs in each slot's repository (#862).
- The sandbox gate blocks case-variant paths into protected roots on case-insensitive filesystems (#861).
- Conversation logger mode tightening prioritizes transcript files ahead of lock sidecars (#850).
- The web UI no longer shows a version-mismatch banner on source checkouts, where the engine's version carries a build suffix after the release number (#684).
- Transient turn dedupe: a repeated prompt's new reply is no longer dropped when only its user row was stored and an identical earlier answer exists. A transient block is dropped only when its rows match the newest stored rows in order (#666).
- Compaction no longer shows a retained paged tool result twice after its output reference is renumbered, and a live tool turn is kept when an earlier stored turn only shares its words: a transient turn is replaced by its stored copy only when both carry the same request id, or the same tool calls, results and pictures (#637).
- A new picture turn is no longer dropped when an earlier stored turn has the same words: without a shared request id the turn stays, so it can show twice until reload (#637).
- Unsent chat drafts now survive page reloads during agent compaction and are restored for the same agent and conversation (#637).
- Failed chat sends keep their unsent composer draft available after reload (#637).
- The Settings dialog uses its neutral surface instead of a decorative gradient outline (#548).
- Image goal submissions with a client request ID no longer pile up in goal storage: a committed or discarded submission keeps answering replays for 7 days from when it settled, a pending one for as long as it is pending, and after that its saved ID is deleted so the same ID is accepted as a new submission (#540).

### Security
- Engine routes that take a folder (`workspace`: profiles, agents, rosters, teams, New Session; `path`: the folder
  picker) hold it to one rule: it must exist, be a folder, and sit inside your home folder, the engine's own folder,
  a folder a kollab agent runs in, or a recent web session folder. `..` and symlinks that lead out are refused, and
  the picker's Up button stops at the top of those folders. A folder an agent ran in, or a recent one, grants access
  only while its pathname still leads to itself: a symlink put in its place grants nothing. On a volume that ignores
  case (macOS and Windows), a folder typed in other letters than it has on disk is the same folder (#980).
- Web UI files, PhoneLink page files and prompt role and library names are held below their own folder. A NUL byte in a web UI or phone page path now answers like any other missing file instead of failing with a server error (#980).
- Prevent `tool-load` from granting tools outside an agent's declared tools list (#891).
- Preserve task IDs in logs while redacting OpenAI keys and tolerate malformed exception info (#852).

## [0.21.1] - 2026-11-08

### Fixed
- New Session in the web UI now starts on your default loadout (the model and level you set as the default), as the
  terminal does. Before, it started on the active profile's own saved model, so a default such as Luna at max was
  skipped and a saved model the provider no longer serves could be used instead. A default loadout that sets no
  level keeps its profile's own, and a default whose saved name matches no loadout is ignored instead of being
  matched to a similarly named one. The default is the one of the folder the session starts in, so a folder
  whose own config sets a different default starts on that one, whichever folder the engine runs in (#957).
- New Session now says so in the chat when the model you picked did not apply and the session runs another one, with a
  Try Again button; before, the message was kept but only shown on the empty screen with no session open. The notices
  above the chat (failed pick, page and engine on different versions, update available, context compaction) are now one
  compact, muted line each with a button for the way out, and the versions no longer show in the line (#956).

## [0.21.0] - 2026-11-08

### Added
- Web UI: Search configured profiles, models and reasoning efforts from New Session and the session panel. A selection applies only to that session; Manage Profiles opens the profile editor from Loadouts (#552).

### Fixed
- A chat with an agent on another computer keeps its messages after you switch to another agent and back, or
  reopen the web UI; until that agent's history arrives the chat says it is still syncing instead of showing an
  empty conversation (#927).
- Read changed regression tests from the pull request's immutable file blobs while keeping the readiness checker on trusted base code.
- The PR readiness gate keeps every finding-ID mention blocking unless a trusted current-head reviewer annotates that exact comment occurrence; each accepted suppression is audited (#724).

## [0.20.0] - 2026-11-08

### Added
- Retrospective page generator skeleton (`.github/scripts/build_retro.py`, opt-in via `retro.enabled`, default off): repo-agnostic standalone script in the `build_dedup_report.py` form factor that renders all six retro sections (shipped, dragging, incidents, KPIs vs explicit `retro.kpi_targets` with no-target-labeled, agent activity, issues/plan status) with missing collector data rendered as "missing", never zero, and every future number linked to its source; collectors land in follow-up slices (#730).
- Usage ledger (off by default, `plugins.usage_ledger.enabled`) records token counts, cache counts, wall time and estimated cost for every LLM turn, per agent, lane, PR, model and day, in a local owner-only JSONL file. Missing provider usage reads as missing, and models without a known price read as unpriced, never zero. `/usage` and `/usage json` report rollups, and optional budget alerts fire once per window (#723).
- Real-object lifecycle tests cover TUI subscribers, EventBus hooks and HookRegistrar teardown (#713).
- Startup sweeps `~/.kollab/projects` for session directories orphaned by
  removed or renamed projects: each entry is proven live by round-trip decode,
  an owner marker, a tmp-path match or a pruned prefix search; ambiguous
  look-alike slugs are only reported, never moved. On boot, confirmed orphans
  are quarantined under `projects/_trash` and empty orphan directories are
  removed, never while the project still exists or a session is active; set
  `kollabor.projects.sweep_boot_enabled` to false to turn this off.
  `kollab --cleanup-projects` previews the sweep without touching anything;
  add `--execute` to apply it and purge quarantined entries older than the
  14-day retention, `--retention-days N` to tune it (#647).
- The `hub_queue` tool accepts optional explicit `upstream_refs` for GitHub issues and PRs; refs are never inferred from task descriptions (#640).
- PR throughput KPI report (`.github/scripts/pr_throughput_kpi.py`, opt-in via `kpi.enabled`, default off): closed PRs per hour against a target of 3 on 1h, 8h and 24h rolling windows, with supporting open-PR, review, first-push CI and per-author/lane metrics. Missing data is reported as missing, never zero (#729).
- Scheduled stale-PR sweeper (daily workflow) lists open PRs with no commit and no review activity for 5+ days in a single digest with head-versus-main state, qualified CI verdicts, and suggested actions, and applies the `status/stale` label to flagged PRs (honoring `status/no-stale` exemptions, with close suggestions escalating at the rulebook 45/60-day marks) without ever closing, commenting, or unlabeling. A best-effort ntfy ping links the operator to the digest and is skipped with a warning when NTFY_TOPIC is unset (#718).
- Optional merge bot for maintainers: `.github/workflows/auto-merge.yml` can merge a PR once CI, an independent review of its exact head, approval and resolved conversations all hold. It ships off; `docs/operations/pr-gates-auto-merge.md` has the steps to turn it on (#736).
- Coordinators can page through all of their unresolved hub dispatches with `<hub_dispatch_list page="N" per_page="N"/>` (newest first, 10 per page, at most 50) and read any one of their dispatches in full with `<hub_dispatch_read dispatch_id="ID"/>`. Both are read-only, limited to dispatches the coordinator assigned, and off by default: enable with `plugins.hub.dispatch_list_enabled`. When enabled, the rebirth recovery summary names them in its overflow line; its bounded size is unchanged (#656).
- Contributor docs now state the productization rule: every enhancement ships as an opt-in, default-off, repo-agnostic product surface (skill, extension, agent, or plugin), with the policy, checklist, and a mapping of every issue in the #711-#730 batch to its surface in `docs/productization.md` (#731).
- A definition-of-done check (`pr-gates`) runs configurable hygiene checks on every PR -- docs-path rules, unresolved threads, base currency, Conventional Commit title, linked issue, and regression-test coverage of review finding ids -- and reports every failed item in exactly one check run (default `dod/ready-for-review`), never comments. Every commits, files, and comments page is read and review-thread pagination is followed, so nothing beyond the first page is silently skipped; pagination is bounded and repeat-guarded (identical pages, null or repeated cursors, and runaway loops fail closed with a loud error -- hang never, silently truncate never); base currency is judged by the PR head's merge-base against the target branch tip, so a branch missing commits from main fails. This repository runs it enabled (`pr_gates.dod.enabled = true` in `.github/pr-gates.toml`), with signed-commit validation left out until agent commits are signed (#755); the feature defaults to off elsewhere, and it is usable as a local CLI before pushing (#724).

### Changed
- CI also runs on GitHub merge-queue groups (`merge_group`), so a merge queue can be turned on for `main` once the repository is owned by an organization; GitHub does not offer merge queues on personal-account repositories (#857).
- Changelog entries now go in one file per PR under `changes/` instead of `CHANGELOG.md`, so open PRs no longer conflict on it; a release PR folds them in with `python scripts/changelog.py build`, and `ci/standards-check` refuses a direct `CHANGELOG.md` edit outside `release/` and `changelog/` branches (#855).
- The `LLM_REQUEST_POST` event payload carries the `provider` and a `usage_source` (`provider`, `estimated` or `none`) so consumers can tell reported usage from its absence.

### Fixed
- Fix peer exchange failures when gossip exceeds the message size limit (#881).
- Agents on another device opened from the web UI no longer fail with "rpc call timed out after 10.0s": their state calls get 60 seconds, since their replies cross the relay.
- Keep operator stop-all scoped to the current folder and block abbreviated agent launch options in tool shells (#875).
- Prevent the project cleanup sweep from quarantining live workspaces whose names share a prefix with a sibling directory (#873).
- When a reply is cut at the output limit and the model's last continuation comes back without token usage, the cut call's tokens and cost are now counted in the session totals and the status bar instead of being dropped (#421).
- A Windows local IPC connection no longer fails with `local IPC handshake failed` when the machine is busy: the handshake now has 30 seconds to finish instead of 5, which loaded CI runners could exceed (#774).
- fix(errors): structured error type/code propagates provider -> engine -> UI/ACP; classification reads type/code first and falls back to bounded text markers for untyped exceptions — it never classifies from free-form rendered text (#720, closes #549 misclassification class).
- Hub recurring jobs: the coordinator can now send five opt-in jobs on a schedule (koordinator refresh, idle sweep, re-review check, KPI rebuild, hub heartbeat) from `plugins.hub.hub_jobs.<name>` config, all off by default. Each message ends with the rule to never merge, approve, close, push or restart; jobs keep their last run across restarts, skip a run that is still sending, and stop at a per-hour message cap (#728).
- Hub agents can now be woken by opt-in event hooks (review verdict on the current head, a blocking issue or PR clearing, an idle agent with open work, a new commit on a PR with open findings, a message left undelivered, a missed koordinator heartbeat). Every hook is off by default (`plugins.hub.hooks.<name>.enabled`) with its own targets, thresholds, cooldown and hourly cap; each event is acted on once per PR and head, an agent is never woken by its own action, and a hook never starts another hook. `docs/features/hub-wake-hooks.md` lists the settings. Event sources for each hook are not connected yet (#727).
- Adversarial cross-agent review has a policy engine, off by default (`adversarial_review.enabled`): one review per head SHA, round caps by finding severity (low 1, medium 2, high or critical 3) after which the owner is asked, only new or regressed findings reopen a round, a cooldown between rounds, a reviewer who is never the author, lane or fixer, and a PR verdict that records head SHA, base SHA, commands and PASS/FAIL without reviewer identity (#726).
- A promotion gate keeps agents out of shared checkouts until their scratch change has passed validation: with `sandbox_gate.enabled` on (default off), writes and commands that touch a protected root are refused and logged unless the agent first runs `sandbox-promote`, which runs the configured validation commands in a clean scratch checkout and issues a one-use, 15-minute token tied to that commit and root; the owner's time-boxed override is environment-only and every decision goes to an audit log (#725).
- A message sent to an ACP agent while its harness is restarting after a failed turn is now queued and answered by the restarted harness instead of being refused as "ACP runner is not started" (#714).
- The engine's streams now have contract tests that pin the exact event order and counts a caller reads (tokens, one `turn_complete`, errors, cancels, a model fallback inside a turn, unsubscribe and reconnect), so a stream that drops its caller before the whole turn arrives, as in #549 round 1, fails a test (#712)
- A halt no longer leaves background processes running when the system's process list reports their start a second or two before the agent's own record of it; the sweep tolerates the same clock drift as its other start checks (#710).
- Connect explains why it cannot create a device code for a non-HTTPS relay address or a relay using a port other than 443 (#693).
- `kollab --as <name>` now refuses a name that a busy hub agent still holds (live process, slow to answer) instead of starting a second agent under the same identity, and a plain launch skips that name too (#673).
- POSIX Hub presence now uses the shared runtime directory immediately for
  new and restarted agents (project-scoped when enabled). Agents already
  running during the upgrade keep heartbeating under their original
  HOME-scoped path and remain undiscoverable from a different HOME until
  restarted; Windows presence remains HOME-scoped.
- Hub presence is advertised only after the local IPC endpoint answers a handshake: the gating probe awaits the handshake off the event loop (the answering server runs on that same loop, which a blocking probe starves of the turns needed to answer), and when the endpoint never answers within 30s the record still publishes, degraded, with an error logged. The daemon-ready signal for the fork parent fires before the gate (the parent's 15s ready budget is mostly consumed by plugin startup), and the gate deadline (10s) nests inside that budget so a never-answering socket cannot delay the signal or the degraded publish past it (#692).
- An agent running `/hub stop all` in a TUI session now stops only the agents that session started: peers launched by other sessions or the operator are immune and reported in the result, and the command is advertised only to sessions that started agents. The operator CLI remains mesh-wide, but refuses normal foreground or background tool children by checking ancestry against Hub presence in any local project, even when a terminal tool filters context markers or changes the working directory. Stop-all ownership uses the live Popen child and its OS process creation time, with no 120-second timestamp window (#669).
- Terminal-tool children and agents cannot launch a nested CLI agent with `--agent`: the terminal spawn guard inspects PowerShell/pwsh and `cmd /c` wrappers, including encoded PowerShell commands, and CLI startup refuses launches when its shell/agent markers are present (#669).
- A loadout that was rejected after it started (for example because the `--effort` given with it is not offered) no longer comes back as the model on the next plain start of the same ACP profile when no earlier harness was running; the profile's own model is used (#651).
- Hub stale-queue sweeps recheck closed issues and unmerged closed PRs; only
  merged PRs count as terminal. Completed slots retire; pending slots retire
  when their linked TaskLedger card is terminal or all explicit GitHub refs are
  terminal. Assigned slots stay assigned, active linked cards keep their slot
  status with an idempotent stale-upstream note, and legacy slots without refs
  or a linked card are report-only (#640).
- `kollab hub capture` now shows an agent's streamed answer as one Assistant block when the model's reasoning chunks arrive between the words, instead of one Assistant line per word (#632).
- Development and live checkouts no longer masquerade as release builds:
  the CLI, application info, and the engine's `/version` and `/status`
  report a PEP 440 local segment (`0.18.5+<short-sha>`) derived from the
  checkout, while installed releases and release artifacts keep the exact
  base version, and an unresolvable revision reports `+unknown` instead
  of hiding (#630).
- A message steered into a running ACP turn is accepted. The send no longer shows "input not accepted" for a message that was delivered (#616, #583).
- Saving a provider profile with no usable OS keyring (`KOLLAB_NO_KEYRING`, a headless machine, a container) no longer writes the API key into `config.json` as plain text: the key goes to an encrypted password vault at `~/.kollab/vault/` and the config keeps only its `secret:keyring:<profile>` reference, which resolves in pipe mode and `--detached` without a prompt (#610).
- Closing an ACP session no longer reads the environment of other processes to find the ones it started, so their API keys and other variables never enter Kollab's memory. It now finds leftover child processes by the adapter's session id and checks that the adapter's pid was not reused; a child that leaves that session with setsid() before Kollab sees it is no longer found. On Windows, which has no session ids, this lookup is skipped, so a child whose parent exits before Kollab sees it is not found either (#608).
- A stalled ACP runner close no longer holds the session activation indefinitely: after 30 seconds the close is set aside to finish on its own, so switching to another profile works, and the old runner can no longer close or write into its replacement (#602).
- Voice no longer loses a spoken request that a restart caught mid-delivery: on the next start a request the agent never received is delivered again, one the agent already accepted is never sent twice, and one whose outcome cannot be known is listed in `/voice status` and cleared with `/voice dismiss` (#599)
- A message steered into a busy ACP harness is no longer sent a second time when the harness's receipt times out or the connection drops: Kollab now reports the steer as unconfirmed instead of queueing the same text as a new turn, and still queues it when the harness explicitly refuses steering (#588).
- ACP harnesses no longer get the Hub child binding token on their command line: the `kollab-hub` MCP server entry names an owner-only credential file instead of carrying the token in its env, which adapters such as the Claude one copy into a `--mcp-config` process argument. The file is replaced on every binding rotation and removed when the session closes (#587).
- Switching profiles with `/model` while another activation (the state service, used by the Web UI and setup) is in progress no longer leaves the selected profile and the request provider on different profiles: the two now take turns, and a switch that fails or is cancelled after the provider moved puts the previous provider back (#585).
- Attaching a window, or one already attached, after `/resume` or a new session no longer shows the previous conversation's messages, goal status, replies, errors or completions: each live-view event now carries the conversation that produced it, and only the live conversation's events are replayed or delivered (#525).
- A rejected ACP model, effort or loadout switch now says so when the rollback cannot resume the previous harness session (its earlier context is lost), and says the previous harness could not be restarted when that restart fails, instead of only logging it (#502).
- Google API keys in provider errors and logs are now redacted even when the key was not submitted by the user, and every log file (the app's `kollab.log` and the engine's log) now redacts provider keys whichever code wrote the line, including exception tracebacks (#835, #843).
- Profile setup now reports state-service provider startup failures instead of claiming success, restores the previous profile when possible, and keeps provider secrets out of errors and logs (#832).
- Voice-turn rewrites now coordinate with transcript appends (the logger's and compaction's summaries and checkpoints) and session snapshots across processes; rows appended after a rewrite reads its cut survive the atomic replacement (#834).
- Switching from an ACP profile to a native one now answers the peer messages the harness was still holding: one native turn starts for them and no harness is offered them again (#560).
- A conversation history write that fails is no longer reported as saved: the logger raises instead of returning a message id, a partly written record is rolled back so later records stay intact, and the agent logs the failure and keeps going (#580)
- Failed profile switches now restore the previous API profile, API request provider and coordinator provider if target initialization fails or the coordinator provider-registry lookup raises, keeping subsequent requests on the prior runtime (#836).
- Switching to an OAuth profile whose model is still `codex` no longer overwrites a model, effort or profile edit made while the model lookup was running. The stale switch is cancelled, the edit stays, and the switch can be run again (#595).
- A reply from an ACP turn that finishes or is stopped after you resume another conversation now stays in the conversation it was sent from, instead of appearing at the end of the one you just resumed (#596).
- A voice reply cut by one window or process no longer leaves a later message from another logger on the same session pointing at a reply that is gone; it now threads under the nearest reply that stays (#586).
- A hub message sent from the Web UI now goes to the agent whose row was selected: the message carries the row's agent id, so a same-named agent in another folder no longer receives it, and a message to an agent that has gone is refused instead of redirected (#568).
- Dreaming no longer stalls the agent's event loop while it saves insights or loads the vault: the saves run in a worker thread, the vault loads at startup, and shutdown waits for a save still in progress (#562)
- Resuming a network halt no longer fails on Windows when another process is reading the halt file at that moment: the write waits briefly for the reader, and if it still cannot replace the file it reports the error and leaves the halt in place (#573).
- When an ACP agent is the active backend, hub wakes and injected messages no longer start a native reply behind it; they show an error instead, `/compact` no longer asks the model on an ACP chat, and a finished `/sub` agent's summary is shown to you instead of being written into native history behind the ACP agent (#579).
- A voice turn no longer puts the old provider back over a model or profile you chose while it was running; it restores chat's provider only if the turn still holds the active one (#584).
- A provider's model list in `/llm`, Settings → Loadouts and the voice panel's loadout list now shows the provider's live catalog once that catalog is cached, instead of adding every bundled registry model to it. A cached catalog counts however old it is, so `kollab --llm <name>` and `/llm <name>` no longer bring the registry back an hour after the picker was last opened. A model the account's catalog omits, such as gpt-6-luna for an account that lists only gpt-5.6-luna, is no longer offered, and the profile's own model stays listed. The Anthropic catalog now reads every page of `/v1/models`, so a model past the first page stays listed; a listing that cannot be read to the end is treated as not fetched. A cached catalog belongs to the provider and endpoint it was fetched from, so editing a profile to another provider or endpoint no longer keeps the old catalog as its list. Settings → Model is unchanged (#558).
- Web hub mentions (@agent and @broadcast) now persist to the session JSONL like addressed LLM turns, so wake and broadcast turns survive resume and reload instead of vanishing on reload (#672).
- An ordinary turn queued while a detached completion (hub mention or voice reply) runs now parents from the user row logged at its admission, so a concurrent completion can no longer re-parent the queued reply under the detached turn (#676).
- Queue batches without an admission serial, including corrective nudges, cannot advance the conversation cursor or overwrite a tracked turn (#676).
- Goal turns reserve their admission ticket before awaiting HUD logging and yield cleanly to admitted human input; settle wakes received while a goal is running are replayed (#768).
- A turn typed in the terminal can no longer draw twice in the Web UI after the fact: at turn end the daemon aligns the streamed rows it published with the refreshed history ids and only records a sync point when every streamed row is proven in that snapshot by content (tool rows by call id); otherwise it clears the sync point so the page reloads the whole history instead of appending rows past a stale count (#666).
- Reasoning effort `none` and `minimal` can now be picked and sent: `/model effort`, the model picker and the profile editor refused them, and a saved value was dropped before the request went out. Anthropic does not take them, so they are not offered for Anthropic profiles and an Anthropic profile refuses them when written. `/model effort none` now sets `none` where the provider lists it instead of clearing the level (use `default` to clear), and `*_EFFORT=none` is now sent. A saved loadout level the provider never sends is ignored while the rest of the loadout applies, and `--effort` on an Anthropic profile is refused before the daemon switches profile (#559).
- `auto` profiles follow the provider their key, then their endpoint, resolves to: `/model effort`, the web model panel and the Profiles editor accept every level for an `auto` profile that resolves to OpenAI, and offer no `none` or `minimal` for one that resolves to Anthropic. The Profiles editor reads a saved profile's resolved provider from the server, since its key is never sent back (#559).
- Hub shutdown now joins in-flight secondary membership starts, isolates per-peer close failures, and finishes remaining cleanup before propagating cancellation (#356).
- The Profiles dialog keeps profile model details readable on narrow screens:
  provider, model and effort wrap onto the row instead of truncating to an
  ellipsis, and the Test/Edit/Copy/Delete actions wrap below the text at phone
  widths, so no detail needs hover to read (#578).
- Closed-PR review and first-push check-run collection in the throughput KPI paginates all pages and fails closed on repeated pages, malformed responses, or pagination-cap exhaustion rather than reporting partial metrics (#747).
- Input handler hook cleanup now detaches its hooks from the event bus: `HookRegistrar.unregister_all_hooks()` passed a `Hook` object to an API that takes the owning plugin and hook name, so cleanup silently left every input hook registered and firing (#735).
- Agent startup now preserves existing global agent/skill files, refuses to seed through linked/reparse-point directories, and publishes missing seed files without overwriting concurrent creations; safely retired seed copies are restored if changed (#698).
- `kollab --hub capture` accepts `--cursor N` to resume a window from a truncation marker's `next_cursor` and `--follow` to drain subsequent pages (bounded, stop-and-say-so on a stuck cursor), so scripted polling can read past `... (truncated, next_cursor=...)` (#752).
- A hub message reports `sent` only when the recipient's hub acks that message: ACP `hub_msg` results now carry `delivery` (`confirmed`, `accepted`, `queued` or `unconfirmed`), and a queued or unacked message no longer reads as sent (#609).
- `kollab --hub capture` shows the hub messages an agent sent and received again; they were dropped whenever a heartbeat's state snapshot was in the capture window (#609).
- A failed send names its cause: an exception with no message reports its type instead of a blank `Tool execution error:`, and a refused message always gives a reason (#609).
- Connect's join code shows why it could not be made when the network's discovery origin is not on port 443 (`Enrollment needs port 443, but this network's origin uses port <port>.`), instead of a reason-less "could not create a code". Enrollment still requires port 443 (#693).
- ACP admissions that reuse a caller request ID keep their own history parent and completion ownership, so a reply is no longer recorded under the later input's row (#597). A rejected admission cancels only itself, not an earlier queued admission with the same ID.
- ACP admissions that reuse a caller request ID also keep their own mic-turn voice metadata: the voice-reply dictionary was keyed by bare request ID, so a later admission overwrote the earlier one's voice and the reply was spoken with the wrong voice or not at all (#597).
- Mentiko attaches to an existing live hub session without spawning a second daemon or duplicating its system-prompt history (#708).
- Input the agent's queue refuses is reported as rejected instead of queued: a full queue after its block timeout, a drop-oldest race for the freed slot, and a Stop that sweeps it while it waits. A drop_newest refusal also no longer ends its stream four times through hook retries (#589).
- A tool result or agent update whose long text pushes it over the engine's 16 MB frame limit is now cut to fit and still reaches the chat, instead of being dropped with its reply marked incomplete. An update that is over the limit because of many small items is still dropped (#544).
- A request for an agent that has exited no longer reaches a new agent that took over its socket under the same name: the engine reads the agent's record fresh before it uses that socket, so the request fails instead of returning the new agent's output, including when the agent restarted in place (#566).
- A live hub agent keeps its presence record and socket when its heartbeat is over ten minutes old and its socket briefly does not answer; peers now remove them only once the agent's process has exited or its process ID has been reused by another process (#575)
- An accepted peer observation is no longer dropped when its ACP history row cannot be written: the retry queue keeps it until the row lands, and when the queue is full the new message is refused instead of acknowledged. A refused message stays in the mailbox or relay queue until the queue takes it, and a resend does not show, log or mirror it a second time. An ACP agent now reads its mailbox without the per-poll replay cap and delivers each message on its own, so a long outage no longer drops or coalesces refused ones (#581).

## [0.19.1] - 2026-11-03

### Changed
- Release publishing runs from a reviewed controller on `main`, resolves immutable tagged source, limits the existing repository PyPI token to upload steps, and verifies GitHub release assets.

### Fixed
- Installed voice workers use their managed runtime dependencies without importing packages from Kollab's main interpreter, fixing startup failures caused by cross-version dependency imports.

## [0.19.0] - 2026-11-03

### Fixed
- Web UI source archives exclude local TypeScript build metadata, keeping generated compiler state out of published packages.
- PhoneLink chat reuses unchanged polling snapshots so typing and scrolling stay responsive. Completed voice turns remain visible until saved history replaces them.
- A just-sent turn no longer stays rendered twice in the Web UI until a manual reload: when the daemon's cached history mirror is stale, history refresh now raises instead of silently returning stale rows, the assistant turn completes without publishing a synced watermark, and the client drops transient turn rows that duplicate freshly replayed history (#666).
- Stop hooks now accept 'block' as a synonym for 'deny' (docs/features/config-hooks.md:200).
- Detached daemon SIGTERM cancels its top-level async task so application cleanup
  completes without injecting `KeyboardInterrupt` into child-task cleanup (#667).
- Coordinator task assignments survive restarts in a durable dispatch ledger,
  suppress re-routing delivered work, and keep completion reports unverified
  until the original assigner verifies a worktree or commit reference (#636).
- An agent whose code changed on disk after it started no longer fails every turn with an opaque 500: the daemon flags the mismatch, the Engine names the agent and says to restart it (`<agent> could not run the turn: <error>. Its code changed on disk after it started. Restart it.`), and voice turns carry the same explanation to the speaker (#571).
- The hub no longer permanently exhausts a conversation transport's peer request slots when the relay rejects a request for capacity: rejected slots are released, so other peers can keep talking after a capacity reject (#627).
- The hub no longer replays stale pre-reboot inbox messages as current instructions: ordinary messages written before the last restart are dropped at the boot boundary (visible in the offline inbox summary), while durable task controls are still delivered for TaskLedger classification (#639).
- The hub's crystal summary token cache now scales with the live vault (a power of two of at least twice its entries, minimum 8) instead of a fixed floor of 8,192, so its size tracks the live memories (#567).
- Agent-facing crystal writes reject bodies over 2,000 characters; crystal-store saves are atomic and verified, and failed writes surface errors without retaining partial mutations (#638).
- The web UI no longer serves beyond this machine without saying so: whenever it binds an address other than 127.0.0.1, whether from KOLLAB_WEBUI_HOSTS or the new `--web-ui-hosts` flag, startup prints a warning that the page is exposed and that anyone who can open it gets the engine token. `kollab --web-ui --web-ui-hosts IP[,IP]` is the explicit per-launch opt-in and overrides the shell's KOLLAB_WEBUI_HOSTS; an explicitly empty value forces localhost-only, and the desktop app forwards its own `--web-ui-hosts` argument to kollab, showing the exposure warning in its window before opening the UI (#674).
- The desktop exposure interstitial now recognizes IPv4-mapped IPv6 addresses
  whose embedded IPv4 is private or link-local (#674).

- The web UI labels a hub broadcast note as addressed to All instead of naming
  the observing window's own agent as the recipient; notes delivered straight to
  the window keep addressing it (#671).

### Added
- PhoneLink carries microphone input and spoken replies through the phone while the computer's LiveKit signaling and media stay on loopback (#440).
- The Web UI Agents sidebar shows a small type glyph after local-session and offline names (coder `▸`, research `◈`, default `●`); rows without type metadata and all remote rows stay unmarked (#655).
- Hub messages addressed to the operator are delivered through ntfy as well as the terminal, so operator pings reach you even when no session is watching (#626).
- Team launches now support member selection or exclusions across the CLI,
  TUI and Web UI. The launch sheet sets the workspace, profile, lead and
  mission, validates the effective reporting tree, and saves choices per team
  and workspace folder.
- Hub tests now cover short AF_UNIX hub-state socket paths, so long
  socket paths cannot silently regress the hub state client (#582).
- Hub status flags an idle agent that still holds an open task as
  stalled after 15 minutes (#533).
- Windows: a halt taken on a Windows machine now reaches the other machines of its network; the relay owner runs on Windows over local IPC (#439).
- Windows: agent commands run in Git Bash when Git for Windows is installed,
  else in PowerShell (never cmd.exe); `KOLLAB_SHELL` picks another shell.
- PhoneLink works from every engine on the computer: an engine that does not hold PhoneLink forwards the call to the one that does, and the "managing PhoneLink" message names that engine's port, process, start time and folder (#443).
- Windows: every release ships the desktop installer
  (`kollab-desktop-windows-x86_64-X.Y.Z-setup.exe` and its `.sha256`), and a
  release fails if the Windows runtime cannot start an agent. It is unsigned,
  so SmartScreen asks once: More info, then Run anyway (#268).
- Windows: the desktop app quits gracefully. Quit closes the runtime's stdin,
  and `kollab --web-ui` stops its UI server and engine with Ctrl+Break, so the
  engine shuts down cleanly; `taskkill` is only the fallback after 10 s. A
  second launch with `--quit` quits the running app, and the installer smoke
  uses it to check a clean Quit (#268).
- Windows: stopping a background process ends everything it started, the
  ChatGPT sign-in token store takes a real file lock, opening an agent on
  another device uses local IPC, and a bare `kollab` runs in-process instead
  of trying to fork. A tool shell liveness check no longer ends the process
  it checks (#268).
- Windows: the attached window, the hub client, the MCP hub calls, presence
  checks and Deep Thought's child streams connect over local IPC instead of Unix
  sockets, and a Windows CI job runs their tests (#268).
- Windows: the engine behind the web UI and the desktop app opens a chat. It
  starts the session's agent in its own process group, connects to it over
  local IPC and checks that it runs without sending it Ctrl+C. Closing the chat
  asks the agent to shut down, then ends anything it left running. A Windows CI
  job opens a session, gets its state and closes it, leaving no process behind
  (#268).
- Windows: `kollab --detached` starts an agent with no fork, and the hub's
  agent sockets run over local IPC there, so `kollab --hub status` shows the
  agent online and `kollab --hub stop` stops it. A Windows CI job runs this
  agent smoke on pull requests that change the code, and imports every module
  whose optional packages are installed (#268).
- Windows groundwork: `kollabor_config` gains `private_fs`, `proc_ctl` and
  `local_ipc`, cross-platform helpers for owner-only files, process control and
  local sockets. On Windows they use DACL checks, Job Objects and loopback TCP with
  an HMAC handshake. Nothing uses them yet; call sites move in later changes (#268).
- Phone app link screen: the Kollab phone app (iOS and Android) opens on a link
  screen, where Scan QR Code reads the code from Settings → PhoneLink on
  your computer and Paste Link Instead takes the copied link. It opens only a
  fresh PhoneLink invite and remembers the directory, so later launches go
  straight to your computer. Inside the app, the PhoneLink error screen adds
  Scan QR Code to link again (#369).
- Voice Prompt settings: Settings → Voice → Voice Prompt (and `/voice config`
  in the terminal) edits the instructions added to every spoken reply, and
  picks a Personality (Max Gen Z, Neutral or Professional) and a Reasoning
  level (Off or Low). Every agent without a voice prompt of its own speaks
  with these; clearing Instructions goes back to the default. Settings panels
  gain a multi-line `textarea` field (#295).
- `KOLLAB_WEBUI_NO_BROWSER=1` starts the web UI without opening a browser tab.
  The desktop app sets it in place of `BROWSER=true`, which does nothing on
  Windows (#268).
- Voice: words said while the agent is working get a spoken answer within
  2.5 s from the Quick Model, read from what the agent's tools are doing (a
  tool's name and how long it has run, never its command or paths), and the
  running turn keeps going. Asking it to do something says one line at once
  and queues the words for their own turn. With no Quick Model, or none that
  answers in time, the newest tool's state is said instead (#388).
- Voice: a reply that goes quiet for 3 s while the agent works hands the floor
  back. The turn keeps running, and what it says next is spoken once nobody
  is talking. Words said in that quiet get the Quick Model's answer and never
  stop the work. Talking over the agent's voice still stops its turn, and
  "stop" or "cancel" stops it with no model call (#388).
- Voice Quick Model: Settings → Voice → Quick Model (`/voice config` in the
  terminal) picks the model that answers out loud from any configured
  provider's models — the `/llm` list, so a fast OpenRouter model works while
  the chat stays on its own provider, using that provider's connection. Same
  as Chat keeps the chat's model; typed messages always use the chat's model
  (#260).
- Network kill switch: `kollab --hub halt` stops every agent on every device
  of your network; resume and network-wide revoke need two machines that count
  (`kollab --hub resume --confirm`). Also `/connect halt|resume` and Settings →
  Network → Halt and Resume. Agents and skills are never touched
  (`docs/features/network-kill-switch.md`, #349).
- Web UI Settings: long forms (Configuration, Voice) are a split view on wide
  screens, the section list and search on the left and the picked section on
  the right; the desktop dialog has a liquid-metal border and the Prompts
  tab's panes are rounded with margins (#371).
- Gems: births draw from six friendly eye styles (pill, kawaii and the new
  gleam, bean, smile and drowsy; the other nine stay pickable), plus 10 new
  hats (sailor, chef, cowboy, bucket, boater, graduate, aviator, flower, halo,
  propeller), 10 hair styles and four fur lengths; the curly styles coil into
  locks. A browser that cannot draw gems (no WebGL) shows each gem's saved
  headshot, a PNG taken by a browser that can, instead of a plain blob (#380).

### Changed
- Gems are born furry 85% of the time (hair 10%, bare 5%), the same on every
  device, and fur color is drawn too. Gems recorded bare are dressed once at
  the new odds; your own picks never change (#373).

### Security
- PhoneLink: a phone's link is sealed when the browser can save it (WebCrypto
  Ed25519 and X25519, and IndexedDB): its private keys become non-extractable
  WebCrypto keys and its seed leaves browser storage, so script on the page
  can no longer copy them out. A link saved with its seed is sealed at the
  first launch that can save it, with no new pairing; until then, and in
  other browsers, the seed stays, as before (#368).
- PhoneLink: an approved phone reaches only the engine roots its app calls;
  `models`, which no route served, is gone from the list. The phone guide
  lists what a phone can reach and the parts only the computer has (#368).
- PhoneLink: the phone app's version is now the release number, so an older
  build with fresh file times no longer passes the phone's downgrade check;
  expired, unapproved invitations are pruned from the saved phones instead
  of counting toward the eight-phone limit. A phone that loaded this release
  refuses an older one, so roll back by upgrading, not downgrading (#368).
- Hub capture (`/hub capture`, `kollab --hub capture`, the `hub_capture` tool)
  redacts private keys, `NAME=secret` lines and auth headers; only `--raw`
  shows them. The `hub_capture` tool asks permission (#340).
- Capture works across devices: `agent@device` on one of this network's
  devices is captured through the network attach, as that device's trust
  allows. A contact's agents (a knock) are never capturable.
  `plugins.hub.disallow_cross_device_capture` (off by default) turns
  cross-device capture off on this device (#340).
- A capture is a read: the device running the captured agent no longer posts
  "opened ... from the network" and "closed ..." lines for it (it logs the
  capture instead). Opening an agent as a chat still posts them (#340).

### Fixed
- Network: withdrawing access stops queued remote-agent input and output before
  network submission; bytes already sent may still arrive (#524).
- Learn: Hub messaging now teaches operators `/hub agents`, `/hub status`,
  `/hub msg <agent> <message>` and `/hub broadcast <message>` instead of
  internal agent message-tool syntax (#622).
- Gem Studio keeps preview activity choices on one scrollable row with touch-sized targets and visible keyboard focus, makes Save the primary action, and keeps footer actions and save errors usable with enlarged text and long names (#465).
- ACP: switching a session's profile or loadout now reports the resolved
  provider profile with the harness's model and effort in session state and
  the engine API, instead of a blank model/effort readout and an unresolved
  loadout name (#605).
- Hub membership updates now send to every peer in a tick together, so one
  slow or failing peer no longer delays the peers listed after it (#603).
- Membership fan-out now stays inside the relay's pending budget: surplus
  sends wait on a semaphore instead of being rejected for capacity, a relay
  capacity reject is backpressure rather than a peer failure — the reject is
  now typed ("capacity") and the typed signal survives the secure conversation
  transport, so the live relay path honors backpressure too — retry backoff
  saturates instead of overflowing after ~1024 consecutive failures (both
  membership and config sync), and a peer's send bookkeeping is pruned when
  it leaves the list (#603).
- ACP: attaching with `--llm` no longer closes the running harness before the
  name lookup finishes. An unknown profile or loadout name reports its error
  and leaves the harness untouched; a valid loadout name switches the harness
  to the loadout's provider profile, with the loadout's model and effort (#594).
- The enrollment pending-request test fails fast with the issuer task's
  outcome when the task has stopped, instead of burning a 5-second generic
  timeout; a suppressed task error still reports as a clean exit, and the
  original CI failure remains under investigation (#574).
- ACP restart, resume and web history clear no longer report success while a
  competing profile change leaves the old harness conversation active.
- ACP profile and loadout changes no longer replace a harness while another
  startup or rollback owns it. Competing changes can be retried after it ends.
- ACP startup loadouts now stop with an error when the harness does not confirm
  the requested model or effort, or when native-only temperature or max-token
  settings are supplied.
- ACP Session tab: effort set with Apply now sticks. Apply max, then switch
  model, and the effort stays max (before, it could drop back to xhigh). A
  model that does not offer the effort uses the highest level it offers and
  shows a notice saying so.
- ACP: a model change keeps the effort you picked, falls back to the highest
  effort the new model offers, or shows a notice saying why it could not.
  Behavior change: a restart into another ACP profile no longer keeps the
  previous profile's model and effort picks; a restart of the same profile
  still restores its saved picks, except where an explicit loadout sets the
  value, and the explicit loadout wins.
- CLI: `--llm` loadout names no longer emit a misleading profile-not-found error during profile probing before loadout resolution (#563).
- ACP: Codex multi-tool turns now report prompt token usage matching the harness
  ledger. Reconciled prompt-response totals settle once into session stats and
  appear in the status line. Coverage depends on the adapter: Claude's prompt
  usage excludes subagent and sidechain costs. When a usable total is absent,
  the last-request context sample is labeled "· last req". An existing managed
  Codex 2.1.1 remains usable; install the managed 2.5.0 adapter to get its
  verified prompt totals. Known npm Windows launchers retain their adapter
  identity and saved sessions; unknown wrappers remain unverified. Completed
  turn accounting no longer retains a key for every turn (#495).
- A hub agent that is busy for a while keeps its socket: peers no longer delete a live agent's presence
  and socket after a 15 s late heartbeat, which cut every connection to it; they wait 10 min (#545).
- History: expanding an old slimmed history entry loads its full metadata
  again, so tool runs and agent replies from earlier pages show their
  output instead of rendering empty (#522).
- Detached agents no longer idle after a first turn that ends without work:
  if the reply stops on an unfinished tool tag or announces the next step but
  makes no tool call, one automatic continue is queued telling the agent what
  to finish. The nudge applies only to unattended daemon runs and never
  re-arms itself (#453).
- Hub: a peer message to a busy ACP agent is held instead of refused. A full
  ACP prompt queue now parks the message and retries the head at each turn
  boundary, admitting parked messages while freed slots last; each still-full
  boundary ages every parked entry (up to 64 parked, 8 boundaries), and turns
  end busy at budget exhaustion, the five-minute park TTL, or agent shutdown,
  or unavailable when the asking peer departs, and the hub shows ACP agents as
  working while a harness turn runs, from the same display lifecycle a native
  turn uses (#483).
- Web UI: a message sent while a native agent is busy streams its own reply.
  Its stream used to end on the completion of the turn already running, and
  the reply never streamed. The engine now sends a request id with every chat
  message, and the agent names it on every event of the turn that answers it
  (#551); the running turn's text, tool cards and permission prompts stay out
  of it, while an answer to a permission card still closes the card, whichever
  message showed it. A message still waiting when you press Stop ends at once,
  asking you to send it again, and one that fails before its turn starts ends
  with that error.
- An agent whose socket directory in /tmp was deleted makes it again on its next heartbeat; before, it stayed unreachable until another agent started (#542).
- A chat with a live agent no longer stays stuck on "daemon unreachable: client closed" after the agent drops the engine: the engine keeps trying to attach again for as long as the agent runs (quick tries, then every 5 s) instead of giving up after 10 s (#541).
- After it attaches again, a chat gets each update once and in order, a reply ends only on its own turn's completion, and an update too big for the engine shows as an error instead of vanishing (#541).
- A hub agent no longer freezes for about two minutes after each dreaming
  cycle. Its memory dedup compared every pair of entries on the agent's event
  loop (105 s for 2,608 entries), so it answered nothing and peers deleted its
  socket as dead. The pass now compares only entries that share a word or
  keyword, after a write only those with an entry it changed, and gives the
  loop back every few milliseconds (#546).
- ACP: an oversized agent reply no longer breaks history paging with a
  413 error. A page that is too large slims its message metadata so the
  older messages still load, and the original message is preserved
  unchanged outside the page view (#482).
- PhoneLink: the phone link no longer falls into a reconnect loop on every
  relay blip. The engine now rejects malformed peers and error frames without
  dropping its relay socket (only the requests they concern fail), the phone
  tolerates a host that re-registers with a new relay session or briefly
  vanishes from the roster (a 15 s grace window before the link is lost), and
  `KOLLAB_RELAY_DEBUG=1` on the relay traces every room-member row deletion
  and peer disconnect by key, room and reason.
- Web UI: scrolling up in a long chat keeps loading older messages. A cursor
  the engine rejects (409 history changed, 400 invalid cursor) now rebuilds the
  visible window from a fresh fetch instead of a retry banner that can never
  recover, a byte-capped refresh page that skips past the cached window is
  served contiguously instead of stranding a stale one, the byte-cap trim no
  longer strands paging past the older cursor or the truncated offline window,
  a merged window too large for the history cache is skipped from the cache,
  not the screen, and the load-failure banner uses the standard error styling
  (#471).
- Web UI: Trajectory's detail title no longer repeats the tool output, and the
  active tab in Trajectory, the Agent Library and Gem Studio is underlined in
  the accent color like every other tab bar (#459).
- Web UI: below 1024px wide (tablets) both sidebars open as drawers, so the chat
  and Trajectory get the full width (#458).
- Agents: a detached agent no longer stops when different commands fail the same
  way (for example several searches that find nothing); only the same failing
  call three turns in a row counts as stuck (#452).
- Agents: a provider timeout no longer ends a detached agent's turn in
  silence. The identical request is retried once (partial output is never
  committed on that failure), and a turn that still fails reports
  stop_reason "error" instead of a normal end turn (#452).
- Windows: voice setup and the voice service restart check whether a process
  is still running without sending it a signal (#460).
- Web UI: chat history and Trajectory load again for chats with a very large
  file edit, where they failed with 413. In the chat a tool's full output
  loads when you expand the tool, so long chats open fast (#456).
- Conversation and raw API logs stamp times in UTC: a stamp marked Z held
  local time before, hours off from real UTC (#454).
- /llm: a custom or local endpoint's section lists only what that endpoint
  really serves. The bundled generic "custom" placeholders (grok-4.7 and
  friends) no longer appear when the live /models catalog is cold or the
  fetch fails; an empty section shows the existing "no models" note with
  the retry hint instead (#447).
- Phone app: a link to a computer the phone cannot reach goes back to the paste
  screen and says so, instead of doing nothing; that link is no longer saved (#442).
- Windows: the network kill switch runs. `kollab --hub halt` stops this
  machine's agents, a launch during a halt waits, and a resume starts it
  again. Its liveness checks no longer send Ctrl+C: `os.kill(pid, 0)` does
  that on Windows (#268).
- Windows: stdio MCP servers start when their command is a `.cmd` launcher such as
  `npx`, and backslashes in a Windows path in an MCP command are kept (#428).
- Windows: saving voice settings no longer fails on the Unix-only `fcntl`
  module. The voice package locks through its own copy of the shared lock
  helper, since its runtime does not install `kollabor-config` (#268).
- Settings → Voice: the path under **Save for This Device** names the file each
  changed row is saved to, so Quick Model, Personality, Reasoning and
  Instructions no longer show `preferences.json` (#412).
- Voice: a voice model that runs out of memory now shows Low On Resources with the reason, instead of a general error, refs #295
- Windows: device records and keys, enrollment recovery, enrollment
  delegations and provisioned state work there: no `os.getuid` or folder
  fsync, and their folders and files are checked through `private_fs`
  (owner and access list, no links or junctions) where POSIX checks modes.
  Secure sessions, the local agent directory and the relay clients are
  still POSIX-only (#268).
- Goals: `/resume` keeps a conversation's goal. The resumed chat used to get a new conversation id, so `/goal` answered "no active goal" and the goal was never driven or paused again, refs #400
- Goals: a goal whose last turn was cut off by an agent that stopped mid-turn is paused with the reason, instead of staying active with nothing driving it; `/goal resume` continues it, refs #397
- Context compaction: a reply that hit the length limit and was continued no longer counts its prompt twice. The doubled count could trip the hard cap and cut a long reply to 8,000 characters, refs #396
- Voice: a spoken yes can no longer run a recursive or forced `git rm` in any spelling, abbreviations such as `--f` included (`--cached` before any `--` still works), or `kollab --hub halt`, and `gh -R <repo> pr merge`, `kollab --hub=stop` and `--restart=...` are refused like their plain forms, refs #295
- Goals: an active `/goal` whose loop stopped (the provider was down, or a `/resume` into its conversation) is picked up again within a minute once no turn is running, refs #389
- Context compaction: a round keeps fewer recent messages verbatim, down to 2, when they would fill more than a quarter of the compaction threshold, so a few large messages or tool results are summarized instead of kept, refs #390
- Context compaction: an agent over its context budget now compacts once it has
  older messages to summarize, even before 6 human turns, when the provider
  reports its token count, so a hub agent that works from one brief no longer
  rides over budget until the hard cap (#390).
- Web UI: a message that reaches a busy Claude Code (ACP) agent shows in its
  chat when it arrives, as it does for other agents, instead of only after
  the running turn ends; the agent still reads the batch once the turn is
  done (#266).
- PhoneLink: a phone diagnostic the computer can never accept is answered
  instead of failed, so the phone drops it rather than resending it ahead of
  every later connection report; revoke and an unknown-phone revoke are tested
  with their actor and cause (#366).
- Save paths under the Settings save buttons no longer break mid-word: the
  home folder reads as `~` and a long path shows its last folders, with the
  full path on hover (#371).
- Web UI help is a hover, not a link: the "Learn about profiles", "Learn more
  about workspaces" and PhoneLink "How It Works" links are gone. Hovering
  Manage Profiles, the workspace picker's Use button or PhoneLink's connection
  line shows a small info icon, and after a moment a card says what it does.
  On a touch screen the icon is always shown and a tap on it opens the card.
  The cards open below their control so they never cover the text they explain.
  The sidebar's Learn button still opens the Learn topics.
- Voice in the web UI with no speech model yet no longer says to look in
  Settings: it says "Voice needs a speech model on this computer." as a plain
  notice, with an "Install speech model (2.5 GB, one time)" button that selects
  Parakeet v3 for this device and starts voice again, which downloads it. On a
  Mac without Apple silicon it says voice needs an Apple silicon Mac.
- With an ACP profile, input from agent and skill generation and other
  internal callers goes through ACP admission instead of the native queue; an
  unavailable ACP is refused. Agent and skill generation, which need the
  native tools, say so and keep the form open (#340).
- Windows: checking whether an agent still runs no longer sends it Ctrl+C.
  The presence sweep, the hub feed and console, the coordinator check,
  attach, `kollab service` and goal turns use `pid_alive`, so the hub keeps
  live agents. On every platform an exited agent that was never reaped now
  counts as stopped (#268).

### Known limitations
- PhoneLink voice passed recorded-input Android emulator testing. Final iPhone playback and transcript-persistence testing remains pending (#440).

## [0.18.5] - 2026-10-26

### Fixed
- A Web UI voice room whose page was closed now ends after a minute without
  it: its worker stops and gives the voice service back. A reload within that
  minute rejoins the same room (#336).
- A voice start replaces an idle voice service that still runs an older
  Kollab's code, so a release that changes voice takes effect without
  stopping the service by hand. `/voice status` shows the service's code
  (#336).
- The Engine asks its own LiveKit server who is in a room directly, never
  through `HTTP_PROXY` or the system proxy, which could keep a closed room
  alive or end one still in use (#336).

## [0.18.4] - 2026-10-26

### Fixed
- Voice in the Web UI connects after the chat's agent restarts. It stayed on
  "Starting" until the Web UI was restarted: an earlier voice room still held
  the voice service, which then reported itself as starting, so the new room
  waited for 20 minutes and gave up (#333).

## [0.18.3] - 2026-10-26

### Fixed
- Voice in Trust All runs tools as a typed turn does. It asked for a spoken yes
  before each command and refused anything off the voice list, though Trust All
  means no approvals (#331).
- Voice: a yes in your own words counts, such as "Yes, run it." or "Okay, you
  don't have to ask, just do it". Only a bare "yes" did, so the agent kept asking.
  "Thanks" is still no yes, and a yes with a new request is a normal turn (#331).
- Voice: a recursive `grep` inside the project (`grep -rn`, `--include=`) runs
  as a read-only command instead of being refused (#331).

## [0.18.2] - 2026-10-25

### Fixed
- Kollab.app opened from the Dock or Finder runs with your login shell's PATH.
  Voice in the Web UI said `livekit-server` was not installed when Homebrew had
  it, and agents' shell commands missed your tools (#329).

## [0.18.1] - 2026-10-25

### Changed
- Voice: Parakeet v3 is the default transcription engine on Apple silicon Macs,
  since voice in the Web UI transcribes only with it. Whisper Base stays the
  default elsewhere and transcribes while Parakeet downloads (2.5 GB, once). A
  saved choice is kept.

### Fixed
- Voice: turning voice on in the Web UI now sets voice up when it is not installed
  yet, as `/voice on` does in the terminal. The first start installs voice support
  and starts the voice service, and the voice bar shows each step. It used to stop
  with "Voice support is not set up yet", pointing to a Settings control that did
  not exist. A voice service left running by an older Kollab is replaced unless a
  chat is using it, Stop works while voice starts, and Settings > Voice opens on
  whether voice is installed.
- Voice: when voice cannot start in the Web UI, the voice bar gives the reason,
  such as Whisper being the chosen transcription engine, instead of "Voice worker
  exited before joining."

## [0.18.0] - 2026-10-25

### Added
- Web: PhoneLink has its own Settings tab, expiring QR invitations, local phone
  approval and per-phone revocation over the existing `/connect` transport.
  The directory now includes a same-origin browser portal; its deployment is
  checked before the app offers a QR.
- Web: Learn opens as a compact modal with ten reference topics, plain navigation, and an X to close. What's New has its own page and sidebar action.
- Engine: Web UI-created agents survive engine and Web UI restarts, restoring the same conversation; use `/quit` or Web UI Delete to stop them. A Delete that stops an agent but cannot update its saved record keeps the agent listed with a retry hint instead of vanishing or stopping it twice; unreadable approval mode reports as unknown with a warning instead of guessing, and both the session panel and the delete error say what to do.
- Profiles can be copied with `/model copy` or from the Web UI; ACP command and runtime settings persist. Profile cards show provider and a sanitized endpoint or ACP adapter.
- Invalid profiles are reported individually without blocking valid profiles; missing active/default selections warn at startup.
- Docs: add a product-ready checklist and PR template requiring evidence or a
  reasoned N/A for every change.
- Web: Profiles has a Reasoning Effort picker; effort appears in each row and
  Model Default clears it. Unsupported values are rejected before a copied
  profile is saved. Copy uses the
  stored source profile server-side, preserving saved credentials and hidden
  settings (including ACP runtime fields). Environment-backed keys are not
  copied; set the target profile's key variable or `KOLLAB_API_KEY` before
  copying. System-keyring references remain shared. OAuth and provisioned
  profiles cannot be copied; the form explains these rules before Create.
- Web: Add a System Prompts settings tab to browse prompt bundles, edit per-user
  section overrides, and preview the assembled prompt.
- Web: Confirm before removing an override and show progress while saving or
  removing it.
- Web: Sidebar agents are grouped by workspace and can be manually ordered within local and remote workspace groups.
- PhoneLink: the connection service no longer supplies the phone app. A small
  loader fetches it from your computer over the encrypted session and runs it
  only after the computer's signature on the app files checks out against the
  host key in the QR; a tampered or mismatched app is refused. Both screens show
  the computer's fingerprint beside a longer 12-character pairing code, each
  phone shows when it was last seen, and Revoke removes a phone in one tap.
  The loader is installable to the Home Screen and opens its verified copy.
- Build: `kollab --version` shows the source branch and short SHA before the
  version line. The Web UI and signed PhoneLink app show the same identity;
  Python wheels and binaries embed the full SHA.
- Web: PhoneLink shows Open on This Phone and Copy Link under the QR code, so a phone can link itself with the same invitation (five minutes, still approved on the computer).
- Hub: the idle supervisor now proves its wakes work. Wakes that produce no
  completed coordinator turn are counted; once enough land while the
  coordinator is stalled, an alert names the blocker (including the last turn
  error) in `/hub status`, the log, attached web clients, and the configured
  notifier channel. Undelivered worker nudges surface there too instead of
  vanishing. Spec: `docs/specs/hub-idle-supervisor.md`.
- Hub: a task handed to an agent with a task id stays on the ledger as
  "handoff awaiting ack" in `/hub status` until the agent acknowledges it;
  unacknowledged after two minutes it is resent once, then alerted. Failed
  sends are listed in `/hub status`, and a message that fell back to the
  mailbox reports "queued for" instead of "delivered to".
- Hub: email wake. New mail in one IMAP inbox becomes a direct hub message
  that wakes the configured agent (read-only, IDLE). Guide:
  `docs/guides/email-wake-setup.md`.
- Web: hub supervisor alerts show as a dismissible banner above the chat.

### Changed
- Hub: Dream Model selects a provider-supported model for dreaming. A blank
  override uses the shared fast model, then the active session model.
- Hub capture commands show a bounded readable transcript by default; `--raw`
  keeps the previous terminal output.
- Voice: the voice package no longer imports `kollabor_ai`, which its Python 3.12 runtime cannot
  install. The host-side helper that shows stored voice turns as screens draw them
  (`turn_display_texts`) now lives in `kollabor_ai.response_channels`, and a voice-package
  test fails if a service module imports a host package. Fixes #301.
- Web: PhoneLink starts with the newest 50 conversation messages, caches bounded
  history pages locally, loads older messages on scroll, and fetches full tool
  output only after Show more. Negotiated compressed PhoneLink frames carry the
  150 KB first-page budget within the three-round-trip synthetic relay check.
- Web: Sidebar agents use smaller avatars, clearer names and status text, consistent group spacing, and neutral selection colors shared with the rest of the app.

### Fixed
- Web: disconnecting or revoking a phone closes buffered assistant streams without leaving event subscriptions running. Explicit Stop still cancels the agent turn.
- Build: one selected frontend is reused by CLI, desktop, service and Python packages. Invalid selections and failed source builds stop instead of silently serving older UI.
- Network: attached clients show the owning connection's Knocks address.
- ACP profile switching now uses the ACP harness instead of native provider construction. Missing native providers raise a profile-specific actionable error.
- Environment-backed API keys are not copied into config; configure the target profile's environment variable first. Keyring references remain shared.
- Profile API responses, state snapshots, and CLI summaries omit URL userinfo/query/fragment, credential-like path segments, header values, ACP command arguments, and local runtime paths; unchanged redacted endpoint edits preserve server-side configuration.
- Updating a model-less ACP profile to a native provider now requires a native model; invalid combinations return an actionable validation error without mutating the profile.
- Web: a long profile name or model no longer widens the Profiles dialog past a phone screen and hides its buttons.
- Web: Sidebar order is engine-persisted and revision-checked across clients. Unreadable order data is preserved with a recovery warning; a missing first-run file is normal.
- Web: agent guidance covers sidebar workspace grouping and drag ordering. Learn no longer tracks completion or shows a progress counter. The Voice topic documents the Hub Dream Model control: it sets a cheaper model for background agent dreaming only and does not change voice replies.
- Web: the main pane shares the sidebar's rounded inset frame; footer actions stay on one row or form two balanced rows. Wrapped changelog entries retain their full text.
- Engine: model-requested context compaction stages the new history before
  resuming the same turn, rather than ending before the follow-up response.
- Bound automatic compaction to recent live hub tasks, expose its pause/recovery state in the TUI and Web UI (terminal states are re-announced at the start of the next turn so a banner is never missed), add a Learn topic, and use OAuth model context-window metadata when available instead of an unrelated generic model limit.
- Web: the open chat shows messages from other agents or windows while a turn
  is running and re-syncs after every reconnect; a tool card shown mid-turn
  picks up its result when the turn finishes.
- Web: a stopped turn no longer leaves the agent's gem acting out a dead tool
  call.
- Web: a window watching an ACP agent's turn that started elsewhere streams its
  reply and tools live, keeps a stopped reply on screen until the stored one
  replaces it, and streams a turn queued right behind it. Prose the agent sends
  after a cancel is neither shown nor stored. The reply shows no stray "2 / 2"
  branch picker once it is stored, and it no longer blanks out and retypes, or
  shows twice, when rows land before it.
- Hub: the Telegram bridge wakes its target agent, and disconnecting the email
  bridge no longer waits out an IMAP IDLE.
- Context-compaction emergency recovery prioritizes the latest human request,
  excludes non-intended, group, and other-agent hub notices plus standalone HUD
  and stale assignments, preserves direct-to-agent requests without TaskLedger
  IDs, and caps the wrapped recovery message at 8,000 characters.
- Web: PhoneLink QR codes scale to fit their panel without cutting off the corner markers, so phone cameras can recognize the complete code.
- Voice: a spoken reply no longer pauses about a second between sentences; each
  sentence's silent lead-in is cut to a short breath.
- Chat: a reply you stop keeps the text shown so far, also when you stop it
  while its tools run.
- Voice: talking over a reply keeps only the part that was played, marked
  interrupted, and the voice room stays up while the chat reloads to show it.
  A reply that ran tools is cut where you stopped it and the unheard rest is
  dropped, a reply you talked over before it was heard goes, the saved
  conversation keeps the cut, and a typed reply is never touched.
- Voice: talking over a reply while its tool waits on your approval or runs a
  long command no longer stalls the agent's connection: the stop, the approval
  answer and the next turn all still get through.
- Chat: a resumed conversation sends a saved reply that only ran tools as
  nothing, not as an empty message, which the Anthropic API rejects.
- Voice: a reply after a round of hub messages alone is spoken again; with a
  provider that does not stream it stayed silent.
- Voice: every reply speaks its last sentence, which was dropped, so a short
  reply such as the answer after a talk-over is heard. The latency line keeps
  Hear, Think and Speak when the reply's Total arrives.
- Voice: while the voice room is on, the chat follows the conversation to the
  latest turn. The greeting shows as a message of its own instead of running
  into the reply before it, and the latency line wraps rather than being cut
  off on a phone or a narrow window.

### Removed
- ACP: the retired Gemini CLI is gone: the built-in `gemini-cli` profile and
  its Apps catalog entry are removed.

### Security
- Web UI: its API and engine routes answer only clients on the private
  subnets of the interfaces it binds, from the same origin; a request with an
  unknown Host or any forwarded-client header is refused.

## [0.17.0] - 2026-10-19

### Added
- Web: Settings has a Versions section: the kollab, engine, web UI server and agent bundle versions this computer runs.
- Web: Random Look in the Gem Studio rolls hair or fur too, at the odds a gem is born with them.
- Voice: Fine-Tuned Qwen3 0.6B is a second local classifier on Apple silicon Macs. Pick it under Classifier in `/voice config` or with `/voice classifier qwen`; Laya stays the default and nothing changes until you do. One model decides whether speech is for the agent, what your reply to "Sorry, was that for me?" means and whether a reply reads as natural speech. On a day of real household speech it decided 70 lines right, 18 wrong and asked about 13, against Laya's 45, 20 and 36, read 59 of 60 synthetic replies to the question right (word rules: 44) and 11 of 12 real ones, and peaked at 1.75 GB of memory against Laya's 3.87 GB. Its mistakes are mostly the TV or the room waking it, where Laya's are mostly misses. It runs in its own process from 645 MB of weights checked against a pinned SHA-256; they have no download source yet, so selecting it names the folder they belong in.
- Voice: Parakeet v3 is a second transcription engine on Apple silicon Macs. Pick it under Transcription Engine in `/voice config`; Whisper Base stays the default. It downloads 2.5 GB once, checked against a pinned SHA-256, and runs on the GPU in its own process: on an M2 Max it transcribed an utterance in a median 69 ms against Whisper Base's 562 ms. Whisper transcribes while Parakeet prepares and whenever it stops, and `/voice status` names the engine that is live. Parakeet cannot be told the agent names, so "Kollab" comes out as "Colab".
- Voice: the lines voice says itself (acknowledgements, "Sorry, was that for me?", still-working lines) are kept on disk in `~/.kollab/voice/cache/speech/`, so a line it has said before plays at once instead of being synthesized again. A file is deleted three days after it last played; agent replies are never kept.
- Voice: two filters in front of transcription, both off until you turn them on under Echo and Speaker in `/voice config`. Echo Cancellation removes voice's own speech from the microphone with WebRTC's echo canceller, fed what the speaker plays: in a simulated room voice's words vanished from the transcript, but talking over voice is heard less reliably. Speaker Gate passes only your voice to the classifier: `/voice enroll` saves a voiceprint from 30 seconds of your speech (`/voice enroll forget` deletes it), and other voices stay in the transcript as context and never reach the agent. On recorded speech it rejected 1.6% of a speaker's own lines and let through 0.5% of other people's and 0.01% of a TV film's. The speaker model (3D-Speaker ERes2Net, 26.5 MB) downloads once, checked against a pinned SHA-256. The voice runtime gains two small packages, so the first `/voice on` after updating prepares it again.

### Changed
- Kollab is licensed under Apache 2.0 (was MIT).
- Claude Code and other ACP agents speak their replies to mic turns, like a native agent.
- ACP: the model or effort you pick for a harness is kept for its profile and set again whenever the harness starts. The status bar shows the harness's own model.
- Gems born before hair existed get one hair or fur roll; a gem born bare stays bare for good.
- Terminal: assistant replies start with ◆.
- Kollab needs Python 3.14 or later. CI no longer tests 3.12. The voice service keeps its own Python 3.12 or 3.13 runtime for its speech models.
- Web: Session Controls is a panel at the chat's right edge, open by default, instead of a popover. It holds the session's name, the Chat and Trajectory views and every control that sat in the chat header, so on a computer the chat has no header bar and the sidebar no hide button. Hide the panel to a slim rail; the browser remembers. On a phone the Session button opens it as a sheet.
- Web: the sidebar's footer (Hidden Agents, Apps, Agents, Gem Studio, Settings) is one row of icons.
- Web: the sidebar and Session Controls float as rounded cards with a margin around them, and Session Controls ends at its last control instead of running to the bottom of the window. The sidebar's edge shows a line on hover: drag it, or focus it and use the arrow keys, to resize the sidebar.
- Voice: a mic check ("can you hear me?"), thanks or a bare name is answered by voice at once and still reaches the agent with that answer, so the agent can add more or hold off with a lone period. No still-working lines follow a turn voice already answered.
- Voice: after "Sorry, was that for me?", a no stops these questions for two minutes (was ten) and no answer stops them for 30 seconds (was two minutes).
- Voice: a spoken reply is no longer rewritten for its length. One or two sentences are preferred, but a longer reply is still spoken, and a reply still unsuitable after its one rewrite is spoken with code, links and paths taken out instead of skipped.
- Voice: the classifier reads the chat's last three exchanges (was the last two messages) and drops the oldest text first when that runs over Laya's context. Whisper is told the agent's names, so it writes "Aquamarine" instead of a near miss.
- Voice: speech more than 30 seconds old by the time voice can decide is kept as context and never sent; `/voice retry` no longer sends it.

### Fixed
- Web: a chat reconnects on its own when its agent's socket restarts, instead of failing every save with a 502.
- Hub: the startup socket sweep no longer deletes a socket a live agent still answers on, so a test or tmux spec with its own HOME cannot cut off running agents.
- ACP: tool calls show as tool rows, not "completed" info lines, and the voice rules sent with a mic turn no longer show as your message.
- ACP: a chat with the hub off (pipe mode, `KOLLAB_NO_HUB`) starts its harness instead of failing with "Hub startup was not scheduled".
- Web: messages between agents were drawn in larger type than the chat's own messages on a computer.
- Voice: every voice turn left the previous input box and status rows on the terminal screen, and the next message printed under them.
- Voice recovers on its own instead of waiting for `/voice retry`. When the voice service dies, its lease expires, setup fails or capture stops, the chat starts voice again after 5 seconds, waiting longer each time up to two minutes; the status row reads `starting` until the microphone is live. A late answer from a busy voice service no longer turns voice off, and no message tells you to run `/voice retry`.
- Voice: a VibeVoice worker that timed out or exited left every later reply silent. The speech engine is prepared again on the next sentence.
- Voice: talking over voice's own speech merged both into one line. The words voice was saying are cut, and only yours are judged and sent.
- Voice: replies no longer go quiet between sentences. VibeVoice streams audio as it generates, and the next sentence is synthesized while one plays.
- Voice: packaged builds (wheel, release binary, Kollab.app) shipped without Laya's classifier heads, so `/voice` stopped with "Laya setup failed".
- Voice: stopping the microphone no longer deadlocks CoreAudio, a recorder start or stop that hangs restarts the voice service instead of freezing every later `/voice`, and a slow first bind right after the daemon starts no longer turns voice off.
- Voice: `/voice on` right after a session starts no longer stops with "voice.bind timed out after 2s". The first bind gets more time and retries, and a failed bind keeps voice running on this computer. A stuck microphone start or stop no longer wedges the voice service, and a stop now says why.
- Two sessions started in the same minute could draw the same id, and resuming or branching one then overwrote the other's saved transcript. Session ids now end in a short random token (2610180756-quantum-spark-7k2x); the status bar, /resume, the conversation browsers and the web UI still show only the two words.

## [0.16.8] - 2026-10-18

### Added
- Web: gems can grow hair or fur. Properties and the Gem Studio have a Hair tab: Short, Long, Spiky or Mohawk hair on the head and Short or Shaggy fur all over, alone or together, each in the gem's own color, a natural shade or any color you pick. They are thousands of 3D strands that sway as the gem moves and still read as a coat in the sidebar. Every knob of a style (length, how flat it lies, fall, clump, sway, bangs, hairline, sheen and the rest) can be set for each gem. A hat sits snug on the head over the hair: one that covers the crown presses it flat and the rest hangs from under the band. Some gems are born with hair or fur, and a Person shape gives hair a head to grow on.
- Web: an Aura tab dresses a gem in a glow, flames, orbiting orbs and sparkles, mixed as you like, in one color you pick. Auras are quiet while the agent idles, stronger while it works and gone while it is offline. Sparkles moved here, and can now be turned off or up.

### Fixed
- Web: a shape picked in the Gem Studio shows on its gem right away.

## [0.16.7] - 2026-10-18

### Added
- Web: every agent's Properties has an Avatar tab: keep what its roster drew, or make it a gem, its initials, an emoji or a picture you upload (cropped square and shrunk in the browser). Roster personas such as Omar Haddad can now be dressed like gems: pick Gem and the Shape, Eyes, Hat and Color tabs appear. The pick shows wherever the agent does, in every browser.
- Web: a Shape tab picks a gem's body (Brilliant, Cushion, Heart, Hex, Cloud and ten more) over the one its name draws, in Properties and the Gem Studio. Reset puts the shape, avatar and colors back.

### Fixed
- Kollab.app: its web UI and engine no longer load packages from `~/.local` (the user site), so a `pip install --user` of another kollab can't replace the app's own code, and the agent shells it starts don't inherit the setting. (#232)

## [0.16.6] - 2026-10-18

### Added
- Rosters and teams: an agent's name is no longer tied to gems. A roster is a set of personas (a name, a picture, an agent bundle, a role, a prompt, skills) and a team puts personas in a reporting chain; both are plain JSON in `bundles/`, `~/.kollab/` or a project's `.kollab/`. `kollab --as maya` starts a persona from any roster (`roster/name` when two share a name), `plugins.hub.roster` (the Roster dropdown in `/config`) picks the roster a folder draws its names from, and `kollab --hub org marketing` or `/hub org marketing` launches a team. A persona's skills attach on every launch path, and the engine serves it all at `GET /rosters`, `GET /teams` and `POST /teams/<name>/launch`. See `docs/features/rosters-and-teams.md`.
- Web: New Session's Agent field lists the folder's roster first, then every other roster's personas, each with its picture and job title, and fills in its Type (the field called Agent before, now Type here and in Session settings). The sidebar's Agents button shows every roster and team, with the files that failed to load, and launches a team into a folder. Rows, the chat header, Who Is Online and Session settings call a persona by its display name, an offline row keeps its persona's picture, and a persona's Properties show that picture with the Hub switch and no gem to dress.
- Hub: `plugins.hub.arrival_wake` says who wakes when an agent comes online: `all` (default), `koordinator` (only the folder's coordinator) or `none`. Set it with Wake on Agent Arrival (All, Koordinator or None) in `/config` or the web Settings; saved to a project, it applies to that folder only and overrides the global file.

### Fixed
- Web: hiding an agent in the sidebar hides it in Kollab.app, every browser and the phone, not only the window you clicked in. The engine keeps the list. An agent you launch later under the same name shows even when an older one in that folder was hidden. Agents hidden earlier in one browser are shown again.
- Web: an agent is in use only in the folder it runs in. New Session in a project starts a koordinator while another one runs in the home folder, and lists what the chosen folder can start; starting an agent that already runs in that folder says where it runs. With project-scoped hubs turned off, every folder shares one hub and one set of names.
- Web: an agent started from the terminal and opened in the web UI no longer shows its system prompt as the first chat message, and its sidebar row reads model and folder like one the web UI started. Agents publish their running model in presence and keep it current on every heartbeat.
- Web: a chat started with Workspace left on Default reports the folder its agent runs in, so its row reads model and folder like the rest.
- Web: a sidebar row's working state is its own agent's. A koordinator busy in one folder no longer shows the koordinators of other folders as working.
- Web: opening a running agent shows its saved conversation at once and switches to the live one as soon as the agent answers, and a window that opens it while it answers shows the message being answered, whichever window or terminal sent it. Before, the chat could stay on an older copy until the answer landed.
- Web: New Session's Type list is the chosen folder's, so a project's own agents are offered there and not in folders that cannot start them. Agent types read in Title Case (Coder, Creative Writer) wherever they show; the engine still gets the id.
- A chat started in a project uses that project's own agents (`.kollab/agents`) wherever the engine runs; Kollab.app's engine runs in the home folder, so a project-local agent answered "not found". On a computer where the terminal app has never run, the web UI starts the built-in agents (coder, research, default and the rest) and teams, and the default prompt, hub protocol and session-context prompt parts fall back to the built-in copies. A folder that holds only `agent.json` no longer hides the built-in agent of that name.
- A chat or team member that names no profile starts on the active profile, and Launch Team in the Agents view uses the Model New Session has chosen. Before, team members started on the auto-detect `default` profile (coder seats always did) and answered "LLM provider not available".
- `kollab --hub org <team>` and `/hub org <team>` no longer freeze the window while a team starts. Each member comes online before the next starts, members already online are skipped and named instead of reported as launched, and a member that never comes online stops the launch and says which one (`kollab --hub org` exits 1); the same command again launches the rest. A web team launch no longer fails a member, about 2 times in 100, when two members draw the same session name.
- The engine, `/hub org` and the agent orchestrators start the kollab they run from, never the first `kollab` on PATH, so a development engine no longer starts an installed release's agents.
- Settings and `/config` show dropdown options by name: Roster reads Gems and Marketing Crew, Wake on Agent Arrival reads All, Koordinator and None; the saved value is still the id. `/config` reopened after a save shows the saved values, not the ones it first opened with. Scrolled settings no longer show between the Settings header and the search box.
- Web: the @ list, Who Is Online and the sidebar name an agent's state the same way (Idle, Working, Online), and a persona's details show the handle people type (@maya).
- The engine's `/prompts` API lists the default prompt once, reads agents from the project, the home folder and the built-in set, and previews them with their Available Agents list instead of "[No agent manager available]". `/agent` marks a built-in agent `B`, and `/skills` shows a built-in agent's default skills.
- The web UI no longer warns about a duplicate operation id when it starts, and agents no longer warn about a missing AltView on every start.

## [0.16.5] - 2026-10-17

### Removed
- The unused Mentiko spawn adapter (`kollabor_agent.mentiko_adapter`). The engine's daemon pool starts agents. (#225)

### Fixed
- The web UI opens a new chat on the agent in its own folder. When the same gem ran in another folder (each project runs its own koordinator), the engine could attach the chat to that folder's agent, and a chat that failed to start could stop it. (#229)
- Errors that were silently ignored are logged: a tool grant, tool revoke or MCP connect notice that cannot reach the agent logs a warning, and process-kill and fallback paths log at debug level. (#226)

## [0.16.4] - 2026-10-17

### Fixed
- `kollab --version` and `kollab --help` name the program `kollab` again. On Python 3.14 they showed `python /path/to/kollab`.

## [0.16.3] - 2026-10-17

### Added
- Hub: work no longer sits idle. The koordinator keeps a durable queue of unassigned tasks that survives restarts, agents claim them first-come, and an idle supervisor wakes idle agents for open work and requeues stalled tasks. (#215)
- Prompt overrides: replace any section of an agent's system prompt with your own file in `~/.kollab/prompt-overrides/<agent>/<section>.md`, and the engine has an API to list, read and edit them. Overrides apply in the real prompt and survive upgrades. (#209)

### Changed
- Kollab runs on Python 3.14. The release binaries and the macOS app carry CPython 3.14.8, CI tests 3.14, and the Docker image is built on 3.14 (3.12 is still the minimum for pip installs). The new Python asks for Keychain access once on each Mac. (#221)
- The system prompt is stable from turn to turn, so providers can cache it. The project tree, AGENTS.md and skill aliases are sent only when they change, and MCP tool summaries come last. (#216)
- `kollab --hub capture` and the `hub_capture` tool return plain text by default; raw terminal output is opt-in. (#208)

### Fixed
- Hub agents keep running when the engine restarts, instead of shutting down with it. (#219)
- A tool loaded mid-session can be called right away, and tools removed from an agent's scope stop being callable when the agent or session changes. (#212)
- `kollab --update` upgrades a user-site pip install (`pip --user`), so the running engine actually gets the new version, and it names any other kollab copies it left untouched. (#218)
- An approval-mode change that cannot reach agents is logged instead of failing silently. (#213)
- The web UI bundle reports the same version as the rest of the release. (#217)

## [0.16.2] - 2026-10-16

### Added
- Desktop: Kollab.app updates itself on macOS. It asks when a newer release is out (and from Check for Updates… in the menu bar), checks the download's SHA-256 and signature, swaps the app in one step and reopens it. The web UI's update banner inside the app hands the update to the app.

### Changed
- Desktop: the title bar blends into the web UI's dark background, so it reads as part of the app while keeping native dragging.
- Web: the gems read as a cast. Each one has its own silhouette, finish and temperament, hats sit on each gem's crown, and faces stay clear at 28px. Idle gems breathe and blink on their own rhythm, each work state has its own pose and prop, transitions ease, and a long turn ends with a short dance: four bounces, a sway, one spin and a jigging hat. Gem Studio's Dance preview loops it, and a booting gem whirls and winds round to face front. A page of many gems stays smooth, and reduced-motion and offline gems hold still.
- Web: Gem Studio, Settings, the chat header and Trajectory use underline tabs and toggles instead of pills.
- Web: no lines anywhere. Sections separate by shade instead of borders (sidebar, headers, Trajectory, dialogs, popovers, the composer palette, code blocks and tables), badges are plain colored labels, and text fields show focus by shade instead of an outline.
- Terminal: Apps moved into `/mcp`. `/mcp browse`, `/mcp search`, `/mcp add` and `/mcp remove` replace `/apps`, and the `/mcp` manager screen lists the Apps catalog's MCP servers, so `a` adds Context7, Linear, Sentry and the rest from there.

### Fixed
- Web: gems in messages and online notices wear the same seasonal costume as everywhere else.
- Web: "came online" and "going offline" notices fold into small chips that stack together, including ones that arrive inside an agent's HUD, instead of full message cards.
- Web: the version-mismatch banner no longer shows twice.
- Web: the update check no longer fails with a server error, and it reports a newer release when there is one.
- `/upgrade` in a binary install no longer fails with "signal only works in main thread", and its download progress no longer prints over the app's screen.
- Web: `kollab --web-ui` in a source checkout rebuilds the web UI when its source changed since the last build, even with the UI already running, and the browser always revalidates the page, so a change no longer looks reverted.
- Web: `kollab --web-ui` no longer attaches to an engine that runs from another kollab install, such as the desktop app's or a test build's. It leaves that engine running and starts its own on the next port.
- A delegation to Claude Code or Codex over ACP no longer echoes back into the sender's chat as "<you> → Koordinator". An agent that takes a peer's message as its input stopped rebroadcasting it to every agent as if you had typed it.

## [0.16.1] - 2026-10-15

### Added
- Web: each agent and session shows a badge for the CLI it runs on (Claude, Codex or Gemini), and the session UI leads with the agent's name. (#188)
- Web: the desktop sidebar is resizable. Drag its edge or use the keyboard, and the browser remembers the width. (#188)
- Web: hide agents from the sidebar. The choice is kept in this browser. (#189)
- Web: Hub and ACP messages between agents render as compact cards with the sender's name and device, instead of looking like your own messages. Online notices fold into small chips you can expand, and an agent's reply shows as "Replied to <agent>". (#189)

### Changed
- Web: the chat header folds its session controls into one menu, the active chat gem docks beside the input, and the README uses the new dark screenshots and product description. (#188, #189)
- Web: when a harness diff already shows an edit, the raw tool arguments are hidden instead of shown twice, ACP context token counts are compact, and ACP peer observations are no longer shown twice. (#188)

### Fixed
- Web: opening a busy agent shows its history right away and never times out. History loads from disk without waiting on the agent, refreshes in the background, and the client open timeout is gone. Signature checks no longer block the event loop. (#183, #190)
- Hub: a remote sender's name and device resolve from the local and remote rosters, and thread ids and reply instructions stay out of the visible message while the model still sees them. (#189)
- Resumed sessions keep their initialization provenance. (#189)

### macOS desktop app
- The Kollab desktop app (`desktop/`, built with Tauri) is not code-signed or notarized yet, so macOS blocks it the first time with a message that it cannot be opened or verified. To open it, right-click (or Control-click) Kollab.app in Finder and choose Open, then choose Open again. Or try to open it once, then go to System Settings > Privacy & Security, scroll to Security, and click Open Anyway next to the Kollab message. You only need to do this once.

## [0.16.0] - 2026-10-14

### Added
- Expose Kollab to ACP clients with `kollab acp`, with owned and attached sessions, shared permissions, tool notifications and cancellation.
- Add native macOS desktop-wrapper source with a window, menu-bar controls, launch at login and owned runtime startup/shutdown.

### Fixed
- ACP harnesses now finish startup before accepting work and preserve provider refusal details instead of reporting a generic unavailable error.
- Hub requests to ACP agents retain authenticated ownership, queue independently and deliver correlated replies and final outcomes to their requester.
- Permission choices retain the vendor's exact option IDs across terminal and web clients. Stop remains available while an owned permission is pending, including after reload.
- Cancellation, timeout and shutdown settle their owned work without consuming another turn's output; attached sessions retain their external runtime.
- Saved conversations retain merged tool cards, file changes, metadata and original timestamps through resume. Harness identity, usage and cost stay visible in the roster and session header.
- Terminal ACP output no longer overwrites active input or diagnostic rows. Long permission choices wrap inside their cards.
- Web gem hats and seasonal effects fit inside avatar rows, and harness costs use the terminal's currency formatting.

### Qualification limits
- Gemini's positive model/tool/permission/cancel checks still require supported authentication. Consumer Google OAuth is not a supported route; no Gemini API key or ready Vertex setup was configured in the checked environment.
- The user-runtime restore retained local conversation data, but Claude vendor IDs rotated; exact vendor-session continuity remains unverified. See `docs/specs/acp-bridge-phase1.md` for the recorded provider and client evidence.

## [0.15.7] - 2026-10-13

### Added
- Apps: /apps marketplace to browse and install apps; bundled skill seed copies are retired on startup (moved, never deleted).
- ACP: phase-one outbound Agent Client Protocol bridge with orchestrator, cancellation lifecycle, and profile integration.
- Voice: selectable VibeVoice speech backend; unified voice settings shared across the terminal and the web UI.

### Changed
- Web: composer input typed during an active turn is queued instead of dropped.
- Hub: capture output is normalized and structured with bounded pagination.

### Fixed
- Opening a busy agent no longer times out: history refresh is bounded, session open has a 2-second timeout, and permission reads no longer wait on history. (#179, #180)



## [0.15.6] - 2026-10-13

### Added
- Web: fold a sidebar group away by clicking its name (This Computer, each network, Contacts). A folded group keeps its count, and the browser remembers what you folded. (#173)

### Fixed
- Web: agents on your other computers fill the sidebar's width again. The network section nested its rows two levels deep, which left each name a few letters wide and clipped the device name and its count. (#173)
- Web: the sidebar shows every network this computer is on. With folders on different networks it asked only the first agent that answered, so the other networks' agents were missing, and the ones it did show could sit under another network's name. Every agent here is asked now, all at once, and each network lists its own computers and keeps its own offline roster; opening an agent on a network no agent here carries starts one in that network's folder first.
- Web: opening a busy agent, or one on another computer, no longer fails with "rpc call 'state.get_permission_state' timed out". Its replies queue behind its live events, so the engine stops asking it on the way in: pending approvals come from the prompts the agent already pushed, and its profile and approval mode are read in the background.

### Changed
- Web: on a mouse-and-keyboard screen the UI is a step denser (90%), the chat text one size smaller, and tool calls start collapsed ("2 tool calls"; click to open). Touch screens keep their size. (#173)

## [0.15.5] - 2026-10-12

### Fixed
- The update check no longer treats a version cache holding the version you are already running as fresh for a full day: a cache that shows the current or an older version is refetched within the hour, so a release you just installed is announced instead of staying hidden until the next day. (#169, #170)
- `kollab --update` now shows download progress (bytes and percent) on stderr, fails loudly after 30 seconds of no data and retries once — resuming from where the server allows, and restarting cleanly when it does not — sweeps stale `.kollab-upgrade-*` temp files older than an hour at startup, and unlinks its in-flight temp file on Ctrl-C or SIGTERM instead of leaving it behind. (#171, #172)


## [0.15.4] - 2026-10-12

### Added
- A device can hold several network memberships at once. Each folder keeps its own membership keys while moving to the new device record, so peer approvals and conversations keep validating without re-joins, and the device record's primary choice owns the managed-config entry: joins never clobber it, and a stale entry is cleared only when no live workspace on the machine still claims it. (#158, #162, #164)
- `/connect status` lists every membership with the primary marked, `/connect join` no longer leaves your current network first, `/connect leave` asks which network when you hold several, and the new `/connect primary <network>` sets the device's choice. (#166)
- The relay runs one membership runtime per folder and network (up to eight), each with its own inbound approval checks. (#162)
- The web UI sidebar groups agents Networks > Devices > Workspaces > Agents across every network the device is on, plus a contacts section built from knocks you accepted. (#163)

### Fixed
- `/connect start-network` no longer dies with a generic "could not submit the join request" when the domain resolves to a non-global address (a DNS or egress proxy like 198.18.0.0/15): the reason travels end to end, `address_denied` names the host, the IP and the config line to change, and the Connect screen offers to approve the range and retry, with a caution to only approve a DNS or proxy you trust. (#155, #159)
- The join code field shows one `*` per character typed and backspace removes one, instead of filling every star on the first keypress. (#159)
- The web UI folds a live network answer into the right network block: an exact-name match now runs before the substring fallback, so an answer for "acme" no longer lands in "acme-lab-net". (#165)
- The device record tolerates and normalizes the flat `primary_network` spelling, so a record written by an older layout no longer breaks the validator. (#167)

### Changed
- Web: the gems are soft now. Each is a smooth, breathing blob in its own color that changes shape, with pill eyes and a mouth that morph too, and its face turns with the body toward your cursor. Every agent is born with one of three motions that sticks: Mood Morph (its shape shows what it is doing), Jelly (it wobbles as it moves) or Shape Cycle (it cycles through shapes while idle).

## [0.15.3] - 2026-10-11

### Added
- The web UI sidebar keeps every agent it knows. Agents that ran in this folder and are not running show as offline with when they last ran; a click starts one as itself. Agents on your other computers stay listed when no agent here is on the network (the last roster seen, kept a month) or after they leave it (offline, with when they were last seen); opening one with no agent here on the network starts this folder's koordinator to carry it.
- The New Session gem list says when each gem last ran in this folder ("Ran 3d Ago").
- New Session's workspace is a folder picker: the engine's folder, recent folders with their live agents, a folder browser, or a typed path.

### Fixed
- The web UI's New Session offers koordinator first, as a terminal does for the first agent in a folder. It was missing from the gem list, so a first web session started as lapis.
- Starting several kollab windows at once could wipe `config.json`, profiles and API keys included: a window that read the file while another was writing it started from a blank config and saved that. Config files are now replaced whole (mode 0600), and one that cannot be read is copied to `config.json.corrupt` before a fresh one takes its place.
- A first launch with no LLM provider opens the setup wizard by itself, as intended. The check looked for a fullscreen `setup` plugin that no longer exists, so a new install landed on a provider error instead. It now opens what `/setup` opens; Esc leaves it.
- With the keyring off (`KOLLAB_NO_KEYRING`, the tmux test harness), a provider whose key is kept in the keyring no longer opens the setup wizard at launch: the key just can't be read there.
- The `/conversations` preview shows an assistant turn's tool calls (`[tool: name] {input}`) instead of dropping them, including turns that were only tool calls. A message of several lines now gets a row per line there; the rows after the first were drawn over by the row below.
- `/resume` brings back every text block of an assistant turn; it kept only the first, so a turn that opened with a tool call came back empty.
- `/matrix` runs the AltView version, which pauses the render loop so it does not flicker, and any key leaves it. `/example` stays the fullscreen showcase; the AltView plugin reference moved to `/altview-example`.
- Provider errors in the log name the exception. A timeout or a cancelled call logged a bare `Anthropic call failed:` with no reason.

### Changed
- The log warns when a fullscreen plugin hides an AltView with the same command name. It used to skip it silently at debug level.
- The clean and modern renderers share one copy of their tool-row helpers (`kollabor_tui/_tool_detail.py`). Output is unchanged.

## [0.15.2] - 2026-10-10

### Fixed
- Opening another chat in the web UI while an agent was answering cancelled that agent's turn (its terminal showed "Request cancelled"). Leaving a chat, closing the tab or losing the connection now leaves the turn running; only Stop cancels it.
- Cancelling a turn (Esc, or Stop in the web UI) closed every MCP server, even ones the turn never called. It now stops only a server that is starting or still answering a call.

### Changed
- Web UI frontend packages updated: Vite 8, TypeScript 7, React 19.3, assistant-ui 0.15.27, Radix Dialog 1.2 and lucide-react 1.55.

## [0.15.1] - 2026-10-09

### Added
- Kollab ships as a single-file binary for macOS (11 and later) and Linux (glibc 2.28 and later) on x86_64 and arm64, attached to every GitHub release. The install script installs it, with no Python needed, and falls back to uv, pipx or pip elsewhere. In the binary, `/upgrade` and `kollab --update` download the latest release's binary, check its SHA-256 and that it starts, then swap it in and restart.
- With automatic updates on (`/config` → Auto Update Kollab), launching kollab installs a newer release before anything starts, then restarts as the new version with the same arguments.

### Fixed
- With automatic updates on, a launch installed the same update twice at once, in the window and in its agent's daemon. Only the window you launch installs now; daemons report the release.
- The install script reported success when uv, pipx or pip failed to install Kollab.
- The web UI showed a voice reply's raw `<display_text>` and `<spoken_text>` fields, and the voice rules ahead of what you said. It now shows what you said, the reply's display text, and nothing for a reply that stayed silent (a lone "."), as the terminal does. `/resume` shows them the same way.

## [0.15.0] - 2026-10-09

### Added
- `kollab --web-ui --restart` stops the web UI running on its port, and the engine its launcher started, then starts both again (after an update, say). A second plain `kollab --web-ui` no longer crashes with "Address already in use": it prints the running UI's address.
- `/voicemode classifier` opens a log of voice classifier decisions. Each call is on the left; on the right, what was heard, what the classifier read (transcript history, recent conversation, the agent's own speech), each pass's answer, the decision and what reached the agent. It updates while open. `/voicemode classifier laya|provider` still switches classifiers.
- The status bar's mic shows what the classifier did with your last words: `laya sent`, `ignored`, `unsure`, `deciding` or `stopped`, and how many lines wait.

### Changed
- The voice rules reach the model once per voice session instead of with every voice message (about 290 words each time). Later voice messages carry `[voice mode on: the user said this aloud]`, plus `[intent unsure]` when the classifier was unsure. The rules are sent again when voice mode is turned back on or compaction removes them.
- Laya decides on whichever pass is sure: the words alone, or the words with recent transcript history. History no longer turns clear speech into "unsure" ("Hello, can you hear me?" scored 0.71 with history and 0.99 alone, and the agent answered "."). The agent decides only when no pass is sure or the sure passes disagree. A Laya worker started before this update keeps the old rule until it restarts.

### Fixed
- A bare `kollab` could exit with "agent 'koordinator' not found" while listing koordinator as online: the window looked the new agent up before its presence record listed its socket. The agent now lists its socket before it reports ready, and the window attaches to the socket it was handed.
- The web UI's engine stored the ChatGPT login token in the OS keyring (Keychain on macOS) as if it were an API key, every few seconds. Login tokens never go to the keyring, and a plaintext API key is moved there once per process.
- The microphone's recording of the agent's own spoken reply came back as your words ("Yes, I can hear you."). A line that repeats the agent's overlapping speech is now dropped before the classifier and never reaches the agent.
- After one slow Laya call, `/voicemode retry` left voice stuck on "Laya request stopped" with speech pending; only a second retry woke it.

## [0.14.2] - 2026-10-09

### Changed
- Opening an agent on another computer follows that computer's trust, as messages do: under `open` (the default) every computer of your network opens its agents, and can approve their tools, with no command; under `agents` only the agents it may message, under `manual` none. `/connect attach allow|deny` is gone, and so is its list; `/connect revoke <device>` cuts one computer off. On a network shared with other people, use `trust agents` there.

### Fixed
- In the web UI every koordinator wore the same look, and dressing one dressed them all: an agent's look was keyed by its name alone. Each agent now has its own. One in another folder or on another computer is born with its own eyes, hat and color (a pool gem keeps the pool's color), and its chat's Properties dress it alone. Agents in the folder the web UI runs in keep the looks they had.
- Opening an agent on another computer from the web UI sat on "Opening…" for a minute, then blamed the other computer, when the agent running this folder's network had started before network attach existed. It now names that agent and says to restart it. An agent asked for anything it does not know answers at once instead of leaving the asker to wait out its timeout.
- After the web UI restarted, or the agent it was chatting with did, the agents on your other computers were missing from the sidebar until a chat was opened here, and opening one failed with "open one first". The web UI now asks any agent on this computer that is on the network, this folder's first, read-only over its hub socket, for both the list and the opening. While the relay connection is down, neither the web UI nor `kollab --hub status` lists those agents: the directory then is the cached one, not who is online.

## [0.14.1] - 2026-10-09

### Added
- The web UI opens the agents on your other computers as full chats, through your network: history, live turns, sending and permission prompts. The computer running the agent decides: run `/connect attach allow <this computer>` there (`/connect attach` lists who may; `deny` closes what is open). Never under trust manual, and under trust agents only the agents that computer may message. Until it allows yours, a click shows its answer and the command to run. An open agent closes as soon as that computer's rules no longer allow it.

### Removed
- `kollabor_agent.tool_timeline`: a tool timeline module that nothing called; only its own test used it (#83).

### Fixed
- `/resume` and `/branch`: Esc, or a chat that failed to load, left the terminal without its input box and status bar.
- The engine's `GET /status` answered 500 whenever a chat was open.
- In a folder where another window runs the network (a second terminal, or a web chat beside a terminal), New Join Code failed with "connect offer could not be created", and joining with a code failed too.
- Web UI errors read as sentences: no leading HTTP status ("503: could not open this agent" is now "Could not open this agent").
- The web sidebar greyed out every agent the web UI had not started (a `kollab` in a terminal, a detached daemon, another folder's agent): each one now opens as a full chat, with its history, live turns and permission prompts. The web UI attaches to it and only detaches when it closes, so it offers no Delete and never stops it. Agents with the same name in different folders are separate rows, named after the conversation their terminal shows.
- A permission prompt answered in one window (the web UI, the terminal, a second `kollab --attach`) stayed open in the others: the terminal sat on it, still "Working". Every attached window now closes it. A `kollab --no-daemon` session answers its own prompts in its terminal, even while the web UI watches it.
- The web UI showed an agent's XML tool calls as raw text (`<terminal>…</terminal>`), live and after a reload. They show as tool cards with their results, like native tool calls; the model still gets its own calls back as it wrote them.
- A web chat still starting showed for a moment as a second agent in the sidebar, and opening that row attached a second session to the same agent.
- After New Session, or a click on another chat, the open chat's message box stayed live for the seconds the switch took: a message typed there went to the chat being left, or was lost. The box now waits, and says what it is waiting for.
- A message from an open-trust device to a manual-trust device that allowed it (`/connect allow`) gets its answer back. Before, the request ran but the answer never left. The answer goes only to that message's thread, and only while the allow stands.
- A tool call the model wrote into its reply as text instead of making it (`<functions.hub_msg>{...}</functions.hub_msg>`, seen from gpt-5.6-luna) did nothing, while the reply said it was done. It now runs as the tool it names, through the same permission check, and shows as a tool card. So does a `<tool_call>{"name": ...}` naming a built-in or plugin tool (it went to MCP and failed) or holding backticks in its arguments (misread). A call that cannot be read answers with what failed. A block written beside the model's native calls only echoes them, so it never runs and nothing runs twice; a `<tool_call>` that names no tool says so instead of running as a tool named "unknown".
- An agent answering another device's request with `hub_msg` was told only "relay answer requires its exact target, thread_id, and question reply_to", tried again, and stopped on "Stuck loop detected". It is now told before it starts that its normal reply goes back to the sender.
- A message to an agent on another computer (`koordinator@box`) could fail as "unknown agent@device" for up to 15 seconds after that agent came online. The name now asks the other computers again before it gives up.
- A reply in which one generated image failed was lost whole, with "image generation completed without image data". The failed image now shows as a note and the rest of the reply stays.
- An agent answering another device's message showed "unknown agent@device" when its `hub_msg` reply misspelled the asker's long device name, or "relay answer requires its exact target…" when it marked the reply `kind="answer"`. Both now reach the asker as the reply.

### Security
- Another agent's message could end the block of agent notes the model reads before your turn: a `</agent_hud>` in its text closed the block early, so the words after it read as yours, to the model and in the web UI, where they showed as a message you sent. That covered any peer, including one on another computer. Agent tags inside a note are now escaped, and the web UI still shows the message as written.
- A relay takes up to 64 connections from one address (was 16), so a team behind one office IP fits, and up to 4,096 per worker (was 512), so a flood needs far more addresses. The nginx config from `--print nginx` caps connections per address too; Caddy has no such limit and says so.
- A relay on the same computer as nginx can listen on a unix socket (`--unix-socket`), so no other program on that computer can pose as the proxy.
- When two of your computers claim the same direct-connection name, the one you approved first keeps it, even while it is offline; the name never moves to the other computer.
- Direct connections never dial loopback or link-local addresses.
- An agent you accepted from outside your network can no longer carry or forward traffic inside it.
- Removing a device also drops its direct connection for good; approved again, it connects through the relay.
- Member lists are dated, so an old copy replayed later cannot remove devices you added since. Devices on 0.13 and 0.14 keep working; their lists stay undated until they update.
- A new device refuses a settings bundle older than its join, and settings sync never writes through a symlink. A `config.json` or `mcp_settings.json` that is itself a symlink is no longer synced (it was replaced by a plain file).
- Discovery keeps at most 8 addresses per computer, so one computer cannot crowd out the rest.
- A remote agent's failure text prints as its own message, with control characters removed, instead of as your command's error. Agent messages with C1 control characters are refused.

## [0.14.0] - 2026-10-08

### Changed
- The @ menu (terminal and web) has three broadcasts: `@broadcast` reaches every agent in this project, `@local-broadcast` every agent on this computer, in every project folder (it reached only this folder), and `@global-broadcast` every agent on every computer in your network. Broadcast rows in the web menu no longer show an "online" dot.

### Fixed
- `@broadcast` in the terminal answered "agent 'broadcast' is not online"; it reaches every agent in this project, as in the web.
- The web sidebar writes computer names as they are (`laptop-a-1`, not "Laptop A 1"), the way an `agent@device` address spells them.
- `kollab --hub status` names the network (`network: <name> via <directory> (trust: ...)`) and, on its own line, this device. It printed this device's name as the network.
- Web gem avatars no longer show a thin line at the edge of the gem: each gem is copied out of the shared renderer on whole pixels, so the copy stops blending in a sliver of another gem.
- `scripts/relay/autoupdate.sh` waits up to 10 minutes for PyPI's index to serve a new release; right after a release it stopped with "No matching distribution" and tried again only on the next timer run.
- Web Settings → Network was read-only, with no actions, in every chat but the one whose agent runs the network. Every chat in the folder now shows the full tab, Knocks and New Join Code included.

## [0.13.1] - 2026-10-08

### Added
- The @ menu, in the terminal and the web, opens with @local-broadcast (every agent in this folder) and @global-broadcast (those plus every agent on your network), and lists agents on your other computers as agent@device. A broadcast's reply says when no other computer was reached, and why.
- A relay run with `kollab relay run` can keep itself on the newest release: `scripts/relay/autoupdate.sh` (with `kollab-relay-update.timer`) installs a newer kollab from PyPI beside the running one, switches to it and rolls back if health fails. kollabor.ai runs it, so a release reaches the directory within about 20 minutes.

### Fixed
- The web @ menu offers only the live agents in the chat's project folder; an agent in another folder never heard a message sent from it. A message from another computer keeps its agent@device address in the model's context, so a reply reaches it, and the web shows the sender as "Koordinator on devbox".
- A self-hosted or kollabor.ai relay's public `/relay/v1/health` lists the protocol versions it serves under `protocols`; only each worker's own health did.

### Removed

- The eight bundled skills copied from Anthropic's skills repo: docx, pdf, pptx, xlsx, frontend-design, mcp-builder, skill-creator and webapp-testing. Four are proprietary and the rest shipped without their license. Put any skill you want in ~/.kollab/skills/ or .kollab/skills/.

## [0.13.0] - 2026-10-08

### Added
- Open an agent that runs on another computer right from your terminal: `kollab --attach lapis@devbox`. It works with any computer you can already log in to with ssh and that has kollab installed. Detaching leaves the agent running there.
- Web UI: the Kollabor K logo heads the sidebar and is the browser tab icon.
- Web UI: `KOLLAB_WEBUI_HOSTS` (comma-separated) serves the web UI on more addresses than 127.0.0.1, such as a VPN address, so a phone on the VPN can open it. A page opened from another machine reaches the engine through the web UI's own `/engine` proxy, since the engine stays on 127.0.0.1; an address that cannot bind is skipped. Anyone who can open the page gets the engine token, so list private addresses only.
- Web: agents are born with a random look that sticks. The first time the engine sees a gem alive it rolls its eyes and hat and keeps them for good (a seasonal costume covers the hat while the season lasts; the gem keeps its own color). Gem Studio (sidebar footer) dresses any gem over that look (eyes, hat, color) and sets the season for all (Auto, None, Halloween, Christmas) on a live stage; Random Look rolls a new outfit and Reset goes back to the born look. The engine keeps the looks (`GET`/`PUT /agents/appearance`, stored in `~/.kollab/hub/appearance.json`), so every browser shows the same gems.
- Web: messages between agents show in the chat, as in the terminal. Another agent's hub message appears as a message from that gem ("Aquamarine → Lapis") before the reply it wakes; one the agent only overheard is dimmed. What an agent sends shows in its own chat the same way, with its own gem, instead of a "delivered to lapis" tool row. A turn the page did not run (a hub message that woke the agent, a turn typed in the terminal) appears in the open thread without a reload, and the composer keeps what you are typing.
- Web: a session's Properties. Right-click its row in the sidebar (long-press on a phone) for Properties or Delete Session, or double-click its gem (in the row or greeting on an empty chat): Gem Studio opens on that one gem to dress it in place. Its Chat tab takes the agent off the hub, so your other agents stop seeing and messaging it while your own chat keeps working, or puts it back, with no restart; `/hub leave` and `/hub join` do the same in the terminal.
- Web: the sidebar lists every agent under the computer it runs on. This computer comes first, with its chats and the agents running in a terminal; then each of your other computers with its agents, shown while a chat runs here and this computer is connected to your network (open those from their own computer).

### Changed
- Plain words replace insider terms on the screens people use: the web UI says kollab instead of engine and daemon, the setup wizard asks for a server address instead of an endpoint, and `kollab --help` explains --attach, --web-ui and --daemon in everyday terms.
- The Connect and Knocks screens in the terminal stand out: a branded title bar that says what the screen is for, the join code highlighted so it is easy to read out, quiet labels with bright values, and the keys you can press in color.
- Joining a computer with a code is much faster. The request shows up on your other computer in about 10 seconds (it could take over a minute), and the join finishes a few seconds after you press Accept. Making a new code also cancels the old ones nobody used.
- Knocks are calls (#123). A knock rings the device behind a contact route for 5 minutes and the directory keeps nothing: the seven-day contact mailbox and its `/relay/v1/contact/*` routes are gone, so a flood of knocks costs the directory frames, never storage. Only an accept is answered; a reject, a block or a full missed list rings out like an unanswered knock, and every outcome but accept reads `unavailable` to the knocker, whose device redials for an hour (`plugins.hub.knock_redial_minutes`). `/connect knocks` is now the knock screen (ringing knocks, the knocks you placed, missed knocks kept on this device, blocked routes, contacts, who may knock), the same under Settings → Network → Knocks; `/connect knocks everyone|contacts|nobody [for 2h]`, `/connect expect`, `block` and `unblock` set who may knock. Older kollab versions are never rung, and cannot knock until they update.
- Web UI: the session header is one slim row on desktop (two on phones) with borderless controls: the model, the approval mode (an amber open shield for Trust All), MCP and online counts, and Settings and Clear as icons with tooltips. The sidebar header is one row (the logo, then New Session and its options as icon buttons), rows show bigger gems with smaller text and drop the message count, and the session count sits beside "Sessions".
- Web: with no session open, the next free gem greets you with the model it will run and a Start Session button; inside a session the composer reads "Message Lapis…". Shell tool rows say what ran ("List Files", "Run · make build" instead of "Run ls" / "Run make"). The model picker dims the profile beside the model and shows the model alone below 1280px, so the header stays one row on a laptop with the sidebar open. Trajectory's header is a single row of counts and controls (the tab above already names it), and on phones its controls share one row. Its labels are in Title Case ("Collapse Tools", "Record Details", "Load Earlier").
- Web: Who Is Online shows each agent's gem and its name in Title Case; model lists read like the header (the profile dimmed, cut with an ellipsis instead of mid-word); MCP Servers drops its "No description" filler; every confirmation (delete session, delete profile, delete MCP server, clear history) has a Title Case question and a red action button; Settings' status lines are cased ("Engine connected", "Hub Sapphire · Idle").
- Web: the agents' terminal checklists ("[x] done", "[ ] next", also "todo: [x] item" on one line) render as checklists, and a turn with a single tool call shows just that call's row (no "1 tool call" header above it).
- Web: the page sets `writingsuggestions="false"`, the switch browsers give pages to turn off system typing suggestions in its inputs (macOS 27 floats a Siri button at the cursor that covered the composer's attach button).
- Web: the gems move between states smoothly. The thought bubble grows and fades instead of popping, the hunch, typing bounce and hands follow the turn to the laptop, and a gem thinking between two tool calls stays at its laptop instead of flipping to a thought bubble and back.
- Updates no longer break the computers already out there. The relay and every device ignore fields and messages a newer version adds, the relay connection names its protocol version, and a mismatch says which side to update (`this version of kollab is too old for kollabor.ai; run kollab --upgrade`) instead of failing to connect. The rules are in `docs/specs/agent-public-beacon.md#versioning`.
- Join requests and knocks show the other computer's "device ID" instead of a "fingerprint", and Settings → Network says Connection: Connected instead of Relay: Online.

### Fixed
- The web sidebar lists every running agent, including the koordinator and numbered gems like lapis-2; before, only agents with a built-in gem name showed.
- Apps that start a chat through kollab's engine with their own API key get a working agent; it used to wait 45 seconds and fail because the agent never received the key.
- The bundled `default` agent's description said it fixes linting errors; it now describes the general assistant it is.
- Shell commands report exit code 0 when they succeed; every success was reported as exit 1 next to `success: true`.
- Web: New Session's Agent field shows the agent the session will run (the gem's pool agent until you pick one) and pins the one you pick; it said "default" while the hub swapped the gem to `coder`. The agent list no longer appends each bundle's unused profile ("coder · default").
- Web: a session reloaded in a background tab shows in about a second instead of up to 20 (the history gate polled with timers the browser throttles).
- Web: Trajectory keeps a tool's name readable beside long output ("Run ls" showed "R…"); a tool result's multi-line output no longer ends in a stray comma; the sidebar shows gem names in Title Case.
- Web: sidebar rows no longer clip the gems' hats and props.
- Web: on a phone, opening a session, starting one or opening Settings from the sidebar closes the sidebar; it stayed over the chat.
- Web: a session deleted elsewhere (another tab, the CLI, a daemon that died) closes within a few seconds; its event streams retried every second for as long as the tab stayed open.
- Web: opening the sidebar on a phone no longer pops the New Session tooltip; the first Escape closed that tooltip instead of the sidebar.
- Web: a reply's time ("14.0s" under it) stays after a reload. The live clock lives in the tab, so a reloaded turn is timed by the history's own timestamps, from your message to the final reply.
- `kollab --web-ui` no longer reuses an engine of another version that is still running on port 7433 (a 0.12 web UI was served by a 0.10 engine left over from an older install). It leaves that engine running for whoever uses it and starts its own on the next free port.
- Web: a turn that fails says why. With a broken provider the reply stayed blank; the error now shows in full under your message (it was cut to two lines) and stays after a reload (`GET /sessions/{id}/history` returns `last_turn_error`).
- Web: a send the agent refuses because a turn is already running no longer cancels that turn.
- An agent past the 24th on one computer (lapis-2, sapphire-2 and on) runs `coder` like every other gem; it ran `default`.
- Two folders with the same name on one computer (two checkouts of one repo) no longer get the same device name: the second adds its parent folder, like `laptop-feature-app` next to `laptop-app`. The name is saved the first time, so it stays put; a device already on a network keeps its name.

## [0.12.0] - 2026-10-07

### Changed
- A paste shorter than `input.paste_min_chars` (default 500, in `/config` under Input Settings) goes into the input as text, line breaks kept and not submitted. Only longer pastes collapse to `[Pasted #N ...]`; before, anything over 10 characters did. Ctrl+V clipboard text follows the same rule instead of always going in flattened to one line. Text with a character the input cannot hold still collapses, so nothing is lost.
- Sliders with a whole-number step show whole numbers in `/config` (`History Limit: 100`, not `100.0`).
- The first Ctrl+C in a window that started its agent says what each key does next: "Press Ctrl+C again to stop koordinator, or Ctrl+Z to detach". The hint wraps on narrow terminals.
- After Ctrl+Z on the coordinator, the notice says `reattach: kollab`: a bare `kollab` in the same folder picks it back up. Other agents still show `kollab --attach <name>`.
- Tool durations no longer count the time spent waiting on a permission prompt, in the terminal and the web UI.
- The web UI's Computer panel is gone; `GET /hub/agents/{id}/output` now returns the agent's output lines.

### Added
- `kollab service install` keeps the folder's agent running: a systemd unit on Linux that runs as you and starts at boot (sudo writes it), or a LaunchAgent on macOS that starts at login, restarted 5 s after it stops either way. `kollab` in the folder attaches to it and closing that window leaves it running; `kollab --hub stop` says it will come back. `kollab service status` shows the unit, its pid and whether the agent answers; `kollab service uninstall` removes it. `install` refuses while another agent runs in the folder.
- `kollab relay serve --domain <domain> --install` installs the directory as the systemd unit `--print systemd` shows, after creating its state directory, then enables and starts it; `--uninstall` removes it.
- The README and `docs/architecture/agent-network.md` show the agent network: who connects to whom, the join step by step, the tunnel's layers, how `/connect` uses a domain's DNS record, staying online and running your own directory. `scripts/build_network_diagrams.py` draws them.
- `kollab --web-ui` has a new look. The sidebar shows each session's gem as a live 3D avatar that acts out what its agent is doing (thinking, typing, searching, messaging, an error), and an empty chat greets you as that gem. New Session starts a session in one click; the options button next to it picks the agent, gem, model and workspace.
- The web chat composer is a pill with attachments, a `/voicemode` mic and a send/stop button. The mic reads the daemon's voice state, so it is right after a reload or when voice mode was started in the terminal. Attachments are hidden for models that cannot read images.
- Replies in the web chat stream in as the model writes them, and a turn that goes text, tool, text keeps that order. Tool calls show while they run, then their real duration; a group of calls shows its total, and a failed call is red with its error line.
- The web Trajectory tab has a Waterfall view next to the Table: one block per turn, each tool call under the model request that made it, timed with the daemon's measured run times.
- The README opens with a recording of kollab running.

### Fixed
- Agents no longer call `task_complete` with a task id they made up. Its description and example now ask for the ledger id from the work queue (the example used a slug, `phase-b`), and calling it for an unknown task says so: "no open task <id> on your ledger".
- A native tool call whose first argument holds the rest of the documented XML tag (GLM 5.3 sends `{"name": "coder\" task=\"..."}`) no longer fails with "task required". kollab splits out the parameters the tool declares, so `hub_spawn`, `hub_cron_add` and the other tag tools run on the first try.
- `kollab --hub stop` run from another shell no longer reports an agent that stopped as "pid survived SIGKILL". The agent had exited, but its window had not reaped it yet, and the check counted that as still running.
- A joined computer no longer lists an MCP server the other computer switched off as "Skipped MCP servers not installed here". It is still skipped when its command is missing, but nothing was missed.
- `python main.py` exits with the command's status. It always exited 0, so a failed `kollab relay serve` or `kollab service status` looked like success when run from a checkout.
- A second `kollab` in the same workspace starts the next agent again instead of joining the session another terminal still has open. A bare relaunch only reattaches to a daemon with no window (one left by Ctrl+Z or a closed terminal); the agent's status now reports how many windows it has.
- Pasting an image no longer closes `kollab`. The daemon read each client message with a 64 KB cap, so an image dropped the connection and the window exited as if the agent had died.
- The hub coordinator now saves work it takes back from a dead agent, so the work is reassigned. It used to log the same reassignment every 5 seconds and never save it.
- `KeyPress` hooks, plugin or config, run once per key instead of twice, and a hook that returns `prevent_default` now stops the key's normal handling. Ctrl+Z printed its detach notice twice because of it.
- An agent answers a message from another machine, a greeting included. A new `agent@device` message got the hub rule "if it is only an acknowledgement, do not respond", so a "hello" woke the agent, it replied with nothing, and the sender saw silence. The agent is now told the sender is waiting and to reply once.
- Agents on one machine no longer spend the same ChatGPT refresh token twice: every write of the login file holds a lock and replaces the file atomically, and a refresh reuses a login another process just wrote.
- Approving a permission prompt in the web UI finishes the tool's row (result and duration) in the same turn, and the row no longer shows a second Allow/Deny bar that the engine rejected.
- The web UI's Clear history, and a typed `/clear`, `/new` or `/restart`, reset the open thread instead of leaving old turns on screen, and the Trajectory tab stays open.
- Spaces typed in the web composer are kept, and the web UI no longer starts with a 401 before it has loaded its engine token.
- After a reload, web chat messages no longer show the agent status (vault, hub) the daemon adds to a turn, and the Trajectory names such a turn by what you typed.
- Saving an edited profile from the web UI works again (a 500 that showed as "Failed to fetch"). The editor keeps a profile's streaming, tools, temperature and base URL, lists every provider the engine runs, and asks before deleting.
- Web Session Settings shows the live effort after Apply, and lists the agent and the gem separately.
- Web MCP rows offer Edit and Delete only for servers in the global MCP config, Delete asks first, and the dialog fits a phone screen. An MCP result flagged `isError` counts as a failure instead of a green check, and MCP file tools name the file they touch.
- Creating a web session right after deleting one or restarting the engine no longer fails with "daemon failed to start: Connection refused", and an agent whose process has exited drops out of the Online count at once instead of after a minute.
- Engine errors reach the browser as JSON with CORS headers, so the web UI shows the real error instead of "Failed to fetch".
- Web session names read as words, the header shows the session's live model, the `@` menu lists only online agents, and links in replies open in a new tab.

## [0.11.3] - 2026-10-05

### Changed
- `--llm` with a name that is neither a profile nor a loadout stops with exit status 2 and the closest names, instead of running the default model.
- Claude models that think by default (Opus and Sonnet 5.x, Fable, Mythos) are asked for summarized thinking, so their reasoning shows in the thinking display instead of arriving empty.

### Added
- Agent bundles can set `"hub": false`. The engine then runs that session's daemon solo: the engine still attaches to it, but it never sees, messages, broadcasts to or receives from other agents, never becomes coordinator or joins the network, and its prompt has no hub instructions. Embedded assistants (one web session per user) use it so one user's input is not broadcast into every other session.
- A hub agent's online announcement names its active profile, provider, model and configured reasoning effort (`default` when none is set).

### Fixed
- Engine sessions pass `MENTIKO_SESSION_ID` and the caller's `MENTIKO_SESSION_TOKEN` to their daemon, and through it to MCP servers. Without them a Mentiko MCP server could not authenticate as the user and sent UI actions (such as page navigation) to no session.
- A process with the hub disabled by environment (`KOLLAB_HUB_DISABLED`, `KOLLAB_NO_HUB`) no longer gets the hub collaboration instructions in its system prompt.
- The prompt cache holds across new user and hub messages. Context blocks (session, hub status, `[env]` events) stay on the message they were first sent with; moving them to each new message rewrote history, so ChatGPT/Codex sessions fell back to the cached system prompt at every message.
- ChatGPT/Codex requests send session headers and pass encrypted reasoning back, so the conversation stays cached and reasoning carries across turns and `/resume`.
- Anthropic, OpenRouter (Anthropic routes) and Gemini requests keep their prompt cache across turns and send signed thinking or thought signatures back. Gemini tool calls and results are no longer dropped.
- OpenAI-compatible providers report cache reads for DeepSeek, Kimi, Qwen, xAI and Z.AI, Azure streams report usage, and DeepSeek V4, GLM and Kimi get their reasoning back during tool loops.
- Cost estimates no longer charge Anthropic and Gemini cache reads at full price on top of the cache discount.

## [0.11.2] - 2026-10-03

### Added
- The web UI has a Settings dialog with six tabs: Session, Configuration, Loadouts, Model, Setup and Network. They cover what the terminal's `/config`, `/llm`, `/model`, `/setup` and `/connect` screens do, and typing one of those commands in the web chat opens its tab. Secret values are not sent back to the browser, and join codes are redacted from logs and saved conversations. See `docs/features/web-settings-panels.md`.
- The model registry adds GPT-6, Claude 5.5/Fable 5.1, Gemini 3.7/3.8 Flash, and Grok 4.6/4.7 entries with context, capability, and pricing metadata.
- Context compaction can ask the model what to preserve before summarizing; `/compact now`, `/compact status`, and `/compact preview` provide manual controls. Automatic compaction thresholds are capped at 272K tokens.

- A model with no entry in the model registry logs one warning naming the default context window it falls back to.

### Changed
- Requests are no longer trimmed to fit the context window. A pre-send guard silently dropped the oldest messages from every request without telling the model, so agents could lose their place mid-task. Large tool output is already capped where it is produced, compaction shrinks the history, and a real overflow now shows a visible error instead.
- The `kollabor.llm.max_history` setting is gone. Every request sends the whole conversation instead of the last N messages, and compaction is what keeps it inside the model's window. The Max History slider is removed from `/config`.
- The question gate is removed. A `<question>` tag no longer pauses a reply's tool calls until you answer, and agents are no longer told to use it. Tools in a reply are no longer paused by the gate, though normal permission checks still apply.
- `kollabor.llm.context_overhead_tokens` defaults to 48,000 instead of 60,000. Measured on 169 real first turns, the system prompt and tool schemas take 34K tokens at the median and 45K at most, so the old guess took room from tool output.

### Fixed
- Typing `/config`, `/llm`, `/model`, `/setup`, `/connect` or `/matrix` in the web chat no longer hangs the turn: the web opens the matching Settings tab (or says the command needs the terminal) and the turn ends. Fullscreen views now refuse to open in a process with no terminal instead of waiting for keys nobody can send.
- A running daemon sees config saves made by another process. It polls the config files once a second; the file watcher it used before was not installed there.
- Context compaction no longer re-fires every turn. The trigger compared a rough character estimate (about 2.3x too high, and counting text compaction can't remove) instead of the prompt size the API reported, so one compaction never got under the threshold and every turn summarized the summary again. It now uses the reported count, and the estimate only when no usage was reported.
- Truncated replies now auto-continue on Anthropic, Gemini, ChatGPT/Codex (OpenAI Responses) and custom-provider streams: each reports a max-output-tokens stop as `length`. Responses streams no longer drop `response.incomplete` (it carried the final usage), and custom streams keep `finish_reason` past a trailing usage-only chunk or a server that omits usage.
- Auto-compaction pauses with a visible warning when a round can't get the prompt under the threshold, and retries once the prompt has grown, instead of re-summarizing the summary every turn. A compaction deferred for in-flight hub coordination now runs after 3 deferrals, only the newest task reminder survives a round, and the summarizer retries rate limits and server errors.
- A restarted hub agent's rebirth context lists its active TaskLedger cards, or says it has none, so it no longer asks its peers for its own assignments.
- Hub wake chains stop after 3 identical tool errors in a row instead of running up to 500 turns. They share the queue drain's breaker, which now trips at 3 as its log line always said.
- The hub's background (dreaming) LLM call retries rate limits and server errors.
- ChatGPT sign-in sessions survive an expired access token: a 401 refreshes the token, rebuilds the provider and replays the request once.
- Responses streams report the server's own error on `response.failed`, `error` and malformed final events instead of "Stream ended without response.completed".
- Tool-call stops are reported as `tool_calls` on Anthropic and Responses streams, including the ChatGPT/Codex backend, which sends its calls only as stream items, so the inconsistent-stop warning can fire. Codex calls made through the non-streaming path keep their tool calls.
- OpenAI chat and OpenRouter streams keep each tool call's real id and read every call in a chunk; tool calls with no arguments are no longer dropped; Gemini and Responses requests keep every system message.
- A reply that is still cut off after auto-continue, or whose continuation comes back empty, now says so instead of ending mid-word.
- A direct hub message addressed to an agent is no longer dropped while the user is typing or the ESC cooldown is active; it waits and wakes the agent once it can run.
- Starting an agent with a launch task no longer broadcasts that private prompt to every peer as a user message.
- Hub tool results retain a token budget even when stored conversation history fills the budget, so agents receive results instead of repeatedly rereading spill pointers.
- In voice mode, a response consisting only of `.` stays silent in the conversation display, matching the voice instruction.

- The raw request log rotates to a new file at `raw_log_max_file_mb` instead of dropping interactions.
- A plugin that initializes twice (startups with a plugin CLI argument such as `kollab --hub status`) no longer logs "Command name conflict" for its own commands.
- The API-format error points at the profile's real `provider` and `base_url` settings and `/setup` instead of a `tool_format` setting that doesn't exist.

### Removed
- Unused code: the `kollabor_ai.adapters` package, `ProfileManager.get_adapter_for_profile`, `LLMService._call_llm`, `AgentLifecycle.BLOCKED`, the never-set `force_continue` flag on `LLM_RESPONSE`, the Responses and Gemini `_format_tool_result` helpers, and the `previous_response_id` / `prompt_cache_*` pass-through.

## [0.11.1] - 2026-10-01

### Added
- The status bar shows the microphone: `mic off`, `mic starting`, `mic listening` or `mic error`, and while it listens, the last thing it heard, cut to fit. New layouts have it on row 2 after the status; an existing layout gets it once, on row 2 or its first visible row, without moving anything else.

### Fixed
- A workspace that issued join codes before 0.11 can join a network again. Its private directory file was still pinned to its own key, so the join failed right after the other device accepted it: the form said only "the join request did not complete" and nothing was logged. Once the join may go ahead, the old file is set aside as `private-directory.<time>.replaced` (kept, not deleted) and a fresh one is pinned to the new network. A join that does fail now says why on the form and in one log line, never with the code or a key.
- `/hub stop all` typed in the attached window no longer says "stop timed out (pid survived SIGKILL)" for an agent that did stop. The window is the daemon's parent and now reaps it before checking whether it is still alive.

## [0.11.0] - 2026-10-01

### Added
- Guided setup on the first launch of 0.11.0. Once per machine kollab shows "New: connect your agents across computers. Enter sets it up now; Esc for later (/connect any time)." Enter on a computer with no network offers "Start a new network on kollabor.ai" (it creates the network, then opens the Connect screen with the join code and an "On your other computer" box: upgrade, run kollab and press Enter on the same notice, choose Join with a code) or "Join with a code"; on a computer already on a network Enter opens the Connect screen. After a join one line says settings arrive sealed from the computer that issued the code and that a ChatGPT login does not travel: run `/login`. Enter and Esc both answer and write the marker `~/.kollab/connect-guide-seen`; pipe mode, detached and spawned agents and launches without a terminal never see it.
- The guided setup counts a computer alone on a network as not set up. kollab 0.10.7 made a network of one on every launch, so every upgraded computer went straight to the Connect screen and never saw Join with a code; now Enter offers the two choices there. Start a new network keeps the computer's own network (named if it has none) and opens the Connect screen with the code and the steps for the other computer; Join with a code replaces it. A network with another computer on it is never replaced, and Enter on one still opens the Connect screen.
- The line after a join names the computer that issued the code as soon as this computer knows its name (the generic wording only after about 30 seconds without one), and it shows in the main pane as well as on the Connect form, so closing the form early no longer loses it. The "Skipped MCP servers not installed here" and "Settings sync is off in this workspace" lines are said once per change instead of once per launch: the network state keeps what was last said.
- Every device on a network approves every other, so the mesh routes in networks of three or more devices. After a join by code each device sends the members it approved a signed list of the devices a person on it accepted (by code, or by joining through them) and of the ones it revoked; a member approves a device that a member it already approves names, on the same network, and drops a revoked one along with any device only that one named. Accepted strangers never vouch and are never named, and approval grants nothing: under `agents` and `manual` trust the per-message grants stay as they are. A designation claimed by two members goes to the first one approved, so a later claim cannot block its direct link.
- The mesh is on. Devices of one network now reach each other directly first (a signed locator names a device's TLS endpoint and the session it runs under; approved devices dial it and fall back to the directory when the dial fails) and forward for each other: a device with no relay connection, such as a second device on the same host, is reachable through any network member that can reach it, and the message stays sealed end to end so the forwarding device never reads it. Forwarding is bounded at 120 frames a minute per peer, 600 in total and 16 at once. `plugins.hub.peer_direct_enabled` and `plugins.hub.peer_forward_enabled` default to `true` and are the two off switches; neither opens a socket, because the TLS endpoint, LAN discovery and private addresses stay opt-in. Roster names and commands are unchanged. Proof: `tests/live/m3/`.
- An accepted knock now reaches its agents. The stranger stays in its own network; the relay routes between the two device keys across rooms (`POST /relay/v1/contact/links`) only while each key has signed a declaration naming the other: the knocking device declares when it knocks, yours when you accept, and `/connect revoke` or `/connect leave` withdraws it. The stranger sees only the agents you `/connect allow`, as `agent@device`, and those agents can answer the agent that knocked; `/connect deny` refuses at once. A stranger gets no mesh records and is left out of `hub_broadcast scope="network"`. The relay must be upgraded for delivery: an older relay still takes the knock and the accept but delivers nothing between the two networks. The wire contract is in `docs/specs/agent-public-beacon.md`.
- `kollab relay serve --domain <domain>` runs a whole directory in one process: the relay, the signed discovery document (renewed every minute, naming the relay only while the relay is ready) and the key file at `/.well-known/agent-keys.json`, on one local port (`--bind`, `--port`, default `127.0.0.1:9078`). It creates or loads its signing key under `~/.kollab/relay/<domain>` (`--state-dir`), so a restart publishes the same identity and joined devices reconnect on their own, and it prints what is left to do: the one `_agent.<domain>` TXT record and the five routes a TLS proxy forwards. `--print nginx`, `--print caddy` and `--print systemd` print the proxy config or a service unit for the same settings and exit; nothing is installed for you. A state directory that already runs the standalone publisher is adopted as it is, and an office behind one address raises `--max-connections-per-source`. `kollab relay run --config` (several workers, shared backend) and the bare worker `kollab relay serve --origin` are unchanged.
- Sealed config sync. The device that issued a join code keeps every device it accepted in step with it: the overrides in `~/.kollab/config.json` (loadouts, models, API keys), MCP servers, `agents/` and `skills/` travel signed by the primary and sealed to each device's key over the network's secure conversation path, so the directory only carries ciphertext. They go out on accept, within about ten seconds of a change (a loadout switch is one small request) and on reconnect. OAuth logins, project `.kollab/`, vaults, conversations and machine-local settings (`kollabor.updates`, `kollabor.permissions`, `plugins.hub`, `plugins.voice`) never travel. On the receiving device each synced setting is read-only in `/config` with `managed by <primary>` (a secret shows `set`), a Loadout and a Model row lead LLM Settings on every device, the accept line says `sealed config queued: settings, agents, skills, mcp, api keys; not oauth logins`, and the Connect screen gets a `config` row. `/connect leave` keeps the received values as the device's own; `/connect revoke` and `/connect rotate` stop the updates. A network joined before this build has no recipients, so join once more. Joining still copies the issuer's active API-key profile once as `kollab-…`, so a duplicate loadout can show.

### Changed
- `/connect` is thirteen commands: `code` shows an eight-character `XXXX-XXXX` join code on a private screen (never in scrollback or logs), `accept`/`reject` take a device name, `status` lists devices and agents as `agent@device`, plus `name`, `trust open|agents|manual`, `knock`/`knocks`, `allow`/`deny`/`revoke`, `leave` and `help`. The task-envelope commands (`authorize`, `send`, `withdraw`, `answer`, `task`, `cancel`) work only under `manual` trust and appear in `/connect help all`. Old names print where to go.
- Hub messages reach remote agents: `<hub_msg to="agent@device">`, `<hub_broadcast scope="network">`, `kollab --hub msg agent@device "text"` (waits for the reply), and a network section in `kollab --hub status`. Every device has a human name (`<hostname>-<folder>` by default) and one trust level per network; `open` is the default and needs no approvals.
- Bare `/connect` on a device that is on a network opens the Connect screen: network, this device, a join code that counts down (`c` makes a new one), join requests you accept or reject with `a` and `r`, waiting knocks and the online agents, refreshed every two seconds. `/connect code` shows just the code, on a private screen. With no network, `/connect` still opens the private code form, now titled Connect with `network      none` above the code field, and a pending request no longer prints a receipt id.
- A network is named after the device that starts it, `<first device name>-net` (for example `laptop-kollab-net`). A device that joins takes the name from the signed decision that admits it, so the Connect screen, `/connect status`, the accept line, the joined line and the hub context show it instead of the directory's name. `/connect leave` forgets it. No command renames it yet.
- Join codes are looked up by a keyed tag (`POST /relay/v1/enrollment/lookup`) and an offer burns after five failed proofs. The joining device sends its name with the request, and the accept line shows the name and key fingerprint.
- Config sync skips MCP servers whose command is not installed on the receiving device (a bare name that is not on `PATH`, or a path that is missing or not executable) instead of writing one that cannot start. A local server of the same name is never removed because of it, URL servers always sync, and the device shows one line, `Skipped MCP servers not installed here: a, b`, once per distinct set, refs #121

### Removed
- The stale Codex live-acceptance script under `scripts/relay/` and its unit test are gone; manual trust (Story 7) gets a short live proof instead, refs #121

### Fixed
- A request that runs as a task no longer writes its sender's relay address, which holds a device key, to the log: the wake line names the sender as agent@device.
- The guided setup's Start on a half-set-up network of one (a 0.10.7 room with no domain and networking off) leaves it and starts fresh on kollabor.ai, as Join already did, instead of saying it could not start a network.
- A request from a device on manual trust now runs as a task on a device set to open. The sender marks its first message as a task (`task` on the wire) and the receiver runs it as a remote task turn, answers it as the task's result, and takes `/connect task` and `/connect cancel` for it, with no receiving grant while it stays open; before, the open device ran it as a plain hub turn whose reply the manual device refused, so no result ever came back and cancel had nothing to stop.
- A message queued under open trust no longer goes out after `/connect trust manual`: raising the trust level revokes it, so the outbox retry cannot deliver it with no human grant.
- A relaunch in a workspace that already has a live daemon now attaches to it instead of starting a second one next to it. The second daemon took another agent name (lapis instead of koordinator) while the first kept running with no window, so what was sent to the first agent was never seen. A launch that names an agent (`--agent`, `--as`, `--project`) or carries a first message still starts its own daemon.
- A `hub_msg` to an `agent@device` that the peer reports as unavailable now fails with "that agent is not online: run /connect status to see who is" instead of saying it was sent and that its reply arrives by itself.
- A keyring that unlocks after launch is picked up by sealed config sync: the primary reads the keyring again for the API keys it could not read, once each time a device reconnects (a peer's new relay session, or this device's own relay link coming back), instead of leaving them out until `config.json` changes. The keys already read are not read again, so a missing macOS Keychain entry still prompts at most once per reconnect, refs #121
- A remote request whose chain dies no longer stays open: a queue drain, hub continuation or goal turn that raises, is cancelled or is healed by the watchdog now ends the request with a failed end frame at once, and a request no turn ever handled gets the failed frame at the 600 s ceiling instead of being dropped, so `kollab --hub msg` exits 1 instead of waiting for nothing, refs #121
- A restart no longer announces every pending join request and knock again: the ids already announced are kept in the network state, pruned to what is still pending
- A knock nobody answers no longer leaves its approval, trust, link and reply grant behind: the knocking device records when it knocked and drops them after seven days, unless the other device accepted (its link is live, or it already reached this device)
- A knock the other device rejects now clears its approval, trust, link and reply grant at once instead of after seven days: the directory answers `POST /relay/v1/contact/status` only to the device that sent the knock (an unknown id and someone else's id read the same, for the knock's 24 hours), and the knocking device asks once a minute while it is online; an older directory without the route leaves the seven-day expiry in charge, silently
- `kollab --hub msg` no longer exits with "finished without a reply" while the remote agent is still answering: a remote request's turn now ends when the queue processor finishes the whole chain (no tool result left to go back to the model, nothing queued, no other turn running) instead of after the model looked idle for a second, and the end frame still follows every reply and the forwarded plain-text answer, refs #121
- A remote request whose turn answers in plain text instead of `hub_msg` now gets that text back: when the turn sent no reply on the request's thread, the runtime sends its final assistant text as the reply (hub XML and thinking stripped), so `kollab --hub msg` and cron jobs always get their answer.
- `/connect knock` and `/connect knocks` work in the default launch (a daemon plus an attached window), so a stranger can knock. The daemon owns the relay: the window hands it the knock and prints its answer (`knock sent to <route>` or its refusal), and the knock review lists the daemon's waiting knocks with `a` and `r` deciding on the daemon, then `/connect allow <device> <agent>` as before. Both used to print `attached daemon does not support private contact requests`. A daemon older than this build still gets that plain refusal.
- Two network members that each run a direct endpoint reach each other again after their secure sessions lapse: the handshake no longer rides a peer link that outlived its sessions, and a dropped responder error now logs its class.
- A join request or a knock that arrives while no Connect screen is open now shows one line in the main pane, `<device> wants to join <network>. /connect to review` or `<device> knocked. /connect knocks to review`, once per request and never while the Connect or knock screen is open. It names the device only, never a code, key, fingerprint or `relay:` address, and reaches an attached window through the daemon's usual system-message path.
- Under manual trust, `/connect authorize`, `send`, `withdraw`, `answer`, `task` and `cancel` print and take short per-network numbers (`request 3`, `question 4`) instead of 32-hex ids, a remote question ends with `(answer with /connect answer 4 <text>)`, and a manual-trust relay event shows `agent@device` as its sender instead of a `relay:` address.
- The Connect screen opens in the default launch (daemon plus attached window): its requests and roster come from the daemon and `a`/`r` go to it, instead of printing status text. The joining device's code form now says `request sent to <network>; waiting for approval on another device` as soon as the relay has the request, then shows `joined <network> as <device>. trust: <level>` or the rejected line when the other device decides, and never reports a slow approval as a failed submission. A join code that a decision has used no longer stays on the accepting device's screen: the line reads `used   press c for a new code`.
- Trust, the device name and peer names no longer revert when the client saves stale state on `/connect leave`, `/connect rotate` or a reconnect.
- `/connect leave` forgets the network, so the device can join another by code; `/connect leave <domain>` refuses a domain it is not on. `/connect knocks` reads the joined directory.
- Bare `/connect` in a second window of the same workspace (no daemon) opens the Connect screen instead of printing status text. Only the first window can make a code, list requests or decide them, so the second shows the network and this device, says `another window in this workspace runs the network; use /connect there`, and offers no code or keys. `/connect code` there says the same line, and a workspace with no network shows `network none` instead of a code form whose submit could only fail. An attached window whose daemon lost the workspace to a single-process window gets the same screen from the daemon instead of the daemon's status text.
- `/connect accept` and `/connect reject` name the device (`accepted ana-laptop. it is now a trusted device on home-net.`) and never print a receipt; two requests with one name are told apart by the start of the fingerprint. `/connect allow` and `deny` print device names, and say they have no effect under `open` trust.
- The knock review has a selection (up/down) and `a`/`r` act on the marked row; a held key cannot decide the next knock or request unseen. One malformed knock no longer hides the others.
- The code form starts a network on the directory when the code is left empty (first device), prints `joined <network> as <device>. trust: <level>` after an approved join, and keeps a pasted hyphenated or eight-letter domain out of the masked code field. Accepting a join no longer offers an OAuth login; each device runs its own `/login`.
- Offline devices are not listed while the relay is unreachable or for peers the relay shows online; an accepted stranger is listed like any device once it has a name. `hub_capture`, `hub_spawn` and `hub_stop` refuse an `agent@device` target with a hint to message it.
- Accepting a knock or a join from a key that already has a name is refused (`could not accept <name>: this device is already on your network as <old-name>`) instead of renaming it, and a name held by this device, a peer or any device in the live roster is refused. A failed accept puts approvals, names and trust back exactly as they were. The joining device now records the issuer's name too.
- Knock and join-request rows fit 60, 80 and 120 columns whatever name or introduction a sender chooses: a device name (up to 63 characters) shows whole and is cut with `…` only when its row is wider than the terminal, keeping `wants to join`; tabs are dropped, wide characters are measured by their width and the `[a]ccept [r]eject` hint is never cut. The joined line on the joining device is cut by width with `…` too, not silently.
- `/connect authorize`, `send`, `task` and `cancel` take and print `agent@device`, not a relay address. A full approval table says so instead of "try again". The relay's contact route index sets its expiry atomically and no longer unlists a device that just reconnected. `repr()` of a request, offer or outcome never shows a key, receipt id or join code.
- A `hub_msg` to an `agent@device` on the roster reports `sent to <agent@device>` instead of `warning: ... is not online`, so the agent no longer tells the human the peer is offline or resends. A target off the roster reports `unknown agent@device: run /connect status to see who is online`, a refusal by the receiving device is reported as a refusal, and a repeated identical send says it was not sent again. `/hub msg`, `@agent@device` and `/hub wake` follow the same rules.
- One `<hub_msg>` tag in a model response runs once. The LLM core registered every registry tool's tag with the response parser before plugins started, so a plugin's own tag for the same name stacked on the generic one: one tag parsed into two tools and `hub_msg` ran twice (`sent to ...`, then `not sent again: ...`, then a warning from the model). A tag name registered again now replaces the earlier entry. `hub_broadcast`, `vault_write` and the other hub tags shared the same doubling.
- A `hub_msg` that starts a request to an `agent@device` now says in its result that the reply arrives by itself as a hub message and that the agent should end its turn unless it has other local work, with no status check, capture or second message. An answer on a request the agent received still reports `sent to <agent@device>`. The asking agent no longer polls and resends, which made the answering device run the task twice.
- `kollab --hub msg agent@device "text"` prints the answer to its own request. The request's thread id travels in the relay payload and the answering agent echoes it, so an older or duplicate answer from the same agent is never printed as the reply to a newer request.
- The `ContactReviewAltView: missing 3 required positional arguments` error at every launch is gone; the knock review builds without callbacks like the Connect screen does.
- Hub XML tags take their attributes in any order and either quote style: `<hub_msg wait="true" to="lapis">` runs and is hidden instead of staying on screen as raw text, and `<hub_broadcast scope="network">` parses.
- `wait="true"` on `hub_msg` / `hub_reply` (and the idle phrases that set it) ends the sender's turn once the send succeeds; a rejected send, a send to nobody, or a failed tool in the same reply keeps the turn going.
- `hub_cron_add` can target another machine: `to="agent@device"` on the tag, `to` on the native tool, sent through the same network path as `hub_msg` (leaving `to` out still means the sender itself, and the tag's old `target` attribute, which nothing read, now counts as `to`). A malformed target is refused when the job is added, an offline device is accepted, a fire that is not delivered is logged with its reason and shows as `last fire failed` in `hub_cron_list`, and a job whose device is not on the network is dropped with a logged reason instead of failing on every interval.
- A reply belongs to the request whose turn sent it, not the oldest request from that agent. When a remote request starts an agent turn, every `hub_msg` from that turn to the requester goes on that request's thread, so an interim "on it" and the answer both land there and two overlapping requests never cross, whatever order the agent handles them in; the relay hands the model one request at a time, and when the turn ends the runtime (never the model) sends the requester an end-of-turn frame that no screen shows. `kollab --hub msg agent@device "text"` prints every reply on its own thread as it arrives and exits 0 when that turn ends (1 with the error if the turn failed, or after its 600 s wait), and a reply to a shell request no longer wakes the asking agent's model. Both devices need this build.
- `hub_cron_add` reports `bad interval: ...` and `usage: ...` as a failure with that wording instead of a success. A `hub_msg` sent to a relay address draws `sapphire -> infra@home-server` in the outgoing box (`a remote agent` when the roster has no such agent), never the address. `/connect authorize` prints `expires at 14:05` in local time instead of a unix epoch.
- Agent network config sync and knocks: leaving after a room rotate now ends the old primary's hold on this device's settings, a knock from a device that already joined with a code is refused instead of rebinding it, keyring keys the primary cannot read are kept on secondaries instead of deleted, and a file whose only change is its exec bit now syncs.
- Mesh links between network members stay valid across refreshes and renewals. One device of a pair, the one with the lower peer id, writes the link on the secure session it opened, with a fresh timestamp at each renewal and revisions that only move forward; the other accepts it on the session it arrived on, and every device checks a link by whether the session it names is still open. A gossiped or forwarded record or link older than the one a device holds is skipped instead of failing the exchange, a transit hop forwards the links it was handed, and a request whose mesh route fails falls back to the relay when the peer is on it. Links used to break about a minute after they formed ("peer link proposal does not match the live session", "invalid lifetime", "revision rollback", "peer route delivery failed").
- A reply always goes on the thread of the request its turn is handling, and a send to an agent that is no longer listed says `unknown agent@device`.
- A cron job aimed at `agent@device` now draws one dim line per fire (`cron <id> -> infra@home-server`) instead of a message box every time it runs, refs #121
- A workspace whose settings sync was taken over by another workspace on the same machine (the latest join owns the machine's managed-config record) now says so once, `Settings sync is off in this workspace: another workspace on this machine joined a different network last.`, instead of refusing every bundle silently, refs #121

## [0.10.7] - 2026-09-28

### Fixed

- Relay conversations no longer fill the transcript with errors and filler. A
  receiving agent that tries to send its answer with `hub_msg` gets an
  actionable error (its final reply returns automatically; only one
  `kind='question'` is allowed). Progress events are shown to the human without
  starting a sender model turn, and turns started by relay events no longer
  offer tools they would refuse.

## [0.10.6] - 2026-09-28

### Fixed

- An attach client that cannot reach its daemon at startup (a stale socket
  after the daemon died) now explains how to start the agent and exits, instead
  of leaving a window with no agent behind it.
## [0.10.5] - 2026-09-28

### Fixed

- `/upgrade` in the default daemon mode now stops and reaps its daemon and
  relaunches the command you started Kollab with, so the restarted window gets
  a fresh daemon on the new version. Before, it re-attached to the daemon it
  had just stopped and left a window that could not reach its agent. `/connect`
  in such a window now says it has no daemon connection.

## [0.10.4] - 2026-09-28

### Added

- Added `/quit` (alias `/exit`), which exits Kollab the same way a second
  Ctrl+C does.

### Fixed

- The session prompt reads the host name with `uname -n`, so hosts without a
  `hostname` binary (Arch Linux) no longer log an error on every prompt render.

## [0.10.3] - 2026-09-28

### Fixed

- Enrollment codes are redacted from every log line, and a code typed into any
  `/connect` subcommand is refused with a pointer to the private form. Unknown
  `/connect` words report "unknown subcommand" (with a suggestion) instead of a
  DNS error, the private code form says how to get a code, `/connect <domain>`
  points to `/connect offer`, and `/connect help` lists every subcommand with
  its description.
- `/upgrade`, `kollab --upgrade` and `kollab --update` now upgrade the install
  that is running (uv tool, pipx, Homebrew, or the current environment's pip,
  falling back to `uv pip` when pip is missing) instead of whichever installer
  is on PATH. `/upgrade` no longer crashes after updating, and says "already
  up to date" instead of restarting when nothing changed.
- The command menu now lists every `/connect` subcommand with its arguments;
  typing `/conn` previously showed only the bare command. `/connect answer`
  and `/connect networks <extra>` are routed instead of being rejected with the
  enrollment-form message.

## [0.10.2] - 2026-09-28

### Added

- Added voice mode (`/voicemode`, aliases `/vm` and `/voice`) on macOS: local
  transcription, spoken and display response channels, and a local classifier
  deciding what to speak. Voice starts only on an explicit command; the audio
  runtime and models install on demand and add nothing to the base install.
  Echo cancellation is not implemented and the compact status row is still
  being repaired.
- Web UI: pick an agent bundle and workspace when starting a session, manage
  profiles, and manage MCP servers from the toolbar. The engine applies the MCP
  servers requested for a new session.

### Fixed

- `/connect accept` explains when a relay restart or reconnect ended the relay
  session a code was issued under, instead of reporting "unauthorized". The
  relay keeps no durable state, so a restart ends in-flight enrollments; create
  a new code (#94).
- `kollab relay run` workers stop themselves when their supervisor dies without
  a clean stop, and startup waits out a previous owner's lease instead of giving
  up after 45 seconds (#97).
- Goals: pasted text expands in command mode, `goal_report` accepts multi-line
  evidence references and reports detail when no turn is in flight, and pausing
  discards held completions.
- Tool output budgets never return an empty result, input typed during startup
  is re-queued instead of dropped, compaction keeps coordination state across a
  restart, and the command executor shows handler errors instead of only
  logging them.

### Documentation

- Exact walkthroughs for hosting kollabor.ai, self-hosting, enrollment by code,
  discovering agents, approving contact, conversing and revoking access.

## [0.10.1] - 2026-09-28

### Fixed

- Any agent connected to a relay can create enrollment codes for its own private
  network. The new device verifies the issuer's key through the code exchange
  instead of trusting only the discovery domain's publisher, so codes are no
  longer limited to the kollabor.ai operator (#89).
- The device-code screen says what to check when a code cannot be created.
- A code typed or pasted into the domain field of the private `/connect` form
  moves to the masked code field instead of showing in clear text.

## [0.10.0] - 2026-09-28

### Added

- Added agent conversations over the relay. `/connect send` delivers one exact,
  human-authorized request to a connected agent in another workspace. The
  receiving agent runs it through its normal model and tool pipeline in its own
  workspace and replies on the same thread. Follow-ups, questions and answers,
  progress, deadlines and `/connect cancel` are supported.
- Added `/connect allow` and `/connect deny` for incoming authority per local
  agent, `/connect grants`, `/connect authorize` and `/connect withdraw` for human
  sending grants, and `/connect agents` and `/connect task` for inspection.
- Added private device enrollment by code. `/connect offer` creates a one-device,
  five-minute code; the new device enters it with bare `/connect`; the issuer
  decides with `/connect requests`, `/connect accept` or `/connect reject`. An
  accepted device receives a scoped conversation credential, a room invitation
  and, when a supported provider profile is active, its settings and one provider
  credential in a device-sealed bundle.
- Added an opt-in peer mesh runtime: LAN locator discovery, direct TLS peer links
  and signed, bounded forwarding with per-hop consent. It is off by default.
- Added `scripts/relay/verify_agent_conversation.py`, a live two-host acceptance
  harness for relay conversations.

### Security

- Receivers reject unauthorized, revoked, replayed and wrong-workspace requests.
- Turns started by an incoming relay reply, result or question cannot run tools.
  A remote agent's question waits for the human instead of being answered by the
  model.
- Enrollment grants no workspace or tool permission. Network revocation does not
  revoke a copied provider credential at its provider.

### Networking scope

- A live two-host run (macOS and Linux through kollabor.ai) passed conversations,
  follow-ups, questions and answers, cancel, reconnect and the receiver
  rejections. Live code enrollment and the peer mesh's direct, LAN and multi-hop
  paths are not yet proven across hosts.
- Only the agent holding the discovery domain's coordinator key can create
  enrollment codes. On kollabor.ai that is the beacon operator. Issuing codes from
  any trusted agent for its own private network is not implemented yet.

## [0.9.0] - 2026-09-27

### Added

- Added `/connect` with signed domain discovery, persistent publisher pins, private
  invitation files, explicit peer approval, and encrypted cross-network ping/pong.
  Attached clients use the daemon's connection and identity.
- Added `kollab relay run` and `kollab relay serve` to the app. The managed runtime
  supervises workers and an optional Valkey sidecar, with shared admission limits,
  expiring presence, ciphertext routing, bounded queues, and readiness reporting.
  Client and relay Python dependencies are included in `pip install kollab`.
- Added optional A2A workspace read/create receivers with signed device membership,
  scoped grants, local permission checks, and authenticated task results.
- Added the Kollab development skill and relay maintenance guide to the bundled
  maintainer agent.

- Added the `/goal` command: durable session goals with bounded continuation,
  a SQLite-backed goal store with crash recovery, model-declared completion
  gated on runtime-recorded evidence via the `goal_report` tool, and
  conversation identity that survives `/resume`.
- Made context compaction observable: the compacted-history summary carries a
  durable metadata marker, and the terminal transcript and Web UI history and
  trajectory views render compaction events with round and message counts.

### Fixed

- Explain invitation file, ownership/permission, publisher verification, and
  self-invitation failures without displaying invitation contents. Quoted paths
  work, and joining your own invitation no longer closes the existing connection.
- Keep public discovery identities separate from workspace coordinator elections
  and local message-routing records. Discovery does not grant workspace access.
- Use exclusive file creation so a concurrent writer cannot be overwritten after
  the existing-file check.

- Opened the goal HUD drain gate on fresh conversations so goal turns render
  when no prior turn has completed.

### Networking scope

- Relay clients exchange approved encrypted presence responses. General agent
  conversations and remote model/tool execution over the relay are not implemented.
- Private invitations must be transferred to the receiving computer. The receiving
  file must be owned by its user and have private permissions. Device keys and
  existing discovery pins are preserved across app updates.

### Documentation

- Documented the release flow and tag/publish consistency guard in `CLAUDE.md`.

## [0.8.1] - 2026-09-18

### Fixed

- Backported the OAuth login fixes missed in v0.8.0: OpenAI device-code polling
  now respects its configured timeout and reports progress while authorization
  is pending.
- Default OpenAI API and ChatGPT OAuth profiles to `gpt-5.6-luna` (v0.8.0
  shipped with the older Sol default).
- Keep missing-model profile lookups quiet during repeated status-bar renders.

## [0.8.0] - 2026-09-18

### Added

- Added multimodal image input for the terminal and Web UI, with explicit model
  capability checks and provider-aware request translation.
- Added hosted image generation for supported models, including streamed image
  reconciliation, persisted session-scoped artifacts, and `/artifact open
  <media_id>` actions that open generated images through daemon-owned state.
- Added Hub model lifecycle announcements and startup status messages for clearer
  agent coordination.

### Changed

- Routed pasted slash commands locally and expanded attach-mode artifact actions
  through daemon state.
- Changed the default permission mode to `trust_all`; use `/permissions default`
  or `/permissions confirm_all` for approval-gated execution.

### Fixed

- Hardened generated-image streaming with bounded SSE payloads, raw image-content
  redaction, and success reporting only after an artifact is persisted.
- Fixed Web UI live session refresh/discovery, polling timer cleanup, default
  loadout startup overrides, and session deletion fallback.

### Documentation

- Documented the provider-neutral goal command/harness contract and the separate
  capability boundaries for image input and generation.

## [0.7.3] - 2026-08-25

### Added

- Added a Web UI trajectory view and richer session workflows, including model-aware
  session navigation, command palettes, and improved tool-call presentation.
- Added Hub agent mentions in terminal and Web UI composers, routing operator messages
  directly to selected agents through the daemon-owned state service.

### Changed

- Made the system-prompt prefix byte-stable while moving per-turn volatile context to a
  separate rail, improving prompt-cache reuse without losing live context.

### Fixed

- Fixed setup onboarding to run when providers are unavailable, attach-mode MCP widgets
  to read daemon state, provider-facing error messages, custom-provider empty choices,
  and OpenAI OAuth origin handling.

## [0.7.2] - 2026-08-22

### Fixed

- Corrected token usage accounting for streamed responses, covering OpenRouter
  usage chunks, the API communication service tally, and provider transformers.
- Fixed remote widget state synchronization in attach mode so status widgets
  reflect the daemon's live state (state refresher, snapshots, and local state).

## [0.7.1] - 2026-08-21

### Changed

- Aligned root and workspace package metadata and minimum dependency constraints
  before tagging the release.
- Updated the default status layout to show stats, deep-thought, and MCP widgets
  in the fourth row.

### Added

- Added `--model` and `--effort` launch flags, which layer over whatever `--llm`
  selected and also work on their own against the already-active profile. Both
  apply in memory only and cross the client-daemon boundary in attach mode.

### Changed

- **Breaking:** replaced `--profile` with `--llm`. The old flag is removed, not
  aliased; using it now names its replacement instead of failing obscurely as an
  unknown CLI command.
- Merged live provider catalogs into `/llm`, so models a provider only reports
  at runtime (OpenRouter, any OpenAI-compatible endpoint) appear in the picker.
  Providers with no rows now say why instead of vanishing from the list.
- Added aggregate tool-output budgeting with lossless managed `.output` artifacts,
  bounded previews, history packing, and non-empty request recovery.
- Normalized legacy `git` tool requests to the supported `terminal` execution
  path and documented wildcard tool access for bundled agent profiles.
- Corrected ChatGPT OAuth Responses handling so unsupported output-token
  overrides are omitted while reasoning effort remains available.

### Fixed

- Fixed the Gemini provider rejecting every tool-calling request. Tool schemas
  were sent as raw JSON Schema; Gemini validates a restricted OpenAPI 3.0
  subset and 400'd on `additionalProperties`.
- Fixed streamed Gemini tool calls being dropped before execution — they were
  emitted without an id and with a Python dict repr in place of JSON arguments.
- Fixed Gemini token counts and cost always reading zero, caused by usage being
  read only after the branch that returns on the chunk carrying it.
- Fixed provider error bodies being discarded, which reduced every 4xx to a
  bare status line and left the context-length check unreachable.

## [0.6.1] - 2026-08-02

### Added

- Added `kollab --web-ui`, which launches or reuses the local engine and serves
  the assistant-ui browser client on port 8080.
- Added the assistant transport, session-owned engine state, profile/MCP/hub
  routes, and browser permission flow for the local web runtime.
- Added the model registry with context, pricing, capability, sampling, and
  reasoning-effort metadata, plus `/llm` loadouts.
- Added on-demand `tool-search` and `tool-load` discovery for built-in and MCP
  tools, web search/fetch tools, and workspace/MCP reload tools.
- Added actionable task checkpoint nudges and `task_snooze` for quieting
  reminders without hiding active work.

### Changed

- Attach mode now routes state through the daemon-owned state service and supports
  the current multi-context/engine workflow.
- Bundled hub coder identities expose the full registered tool set by default.

### Fixed

- Preserved assistant transport state across web UI turns and cleaned up child
  engine/UI processes on exit.
- Fixed profile timeout units, orphaned tool results, retry cancellation, and hub
  wake-cache ordering.

## [0.5.22] - 2026-07-21

### Added

- Added the `/setup` onboarding wizard, with `/onboard` and `/wizard` aliases,
  to guide new users through provider and profile configuration.
- Added engineering-discipline guidance to the bundled agent base prompt.

### Changed

- Updated README, FAQ, and profile documentation to describe wizard-created
  profiles and the current built-in profile behavior.

## [0.5.20] - 2026-07-03

### Added

- Added remote hub endpoint hardening, trust/DNS documentation, and test
  coverage for off-box hub message delivery.
- Added a stability review audit covering startup, shutdown, plugin lifecycle,
  event hooks, terminal cleanup, MCP policy, config reload, hub background work,
  and subprocess cleanup.

### Changed

- Refined bundled agent operating guidance for code review, dirty worktrees,
  tool workflow, resource use, final reminders, and session-log handling.
- Timer-gated scratchpad injection to reduce repeated background context
  overhead during long hub sessions.

### Fixed

- Fixed hub endpoint advertising so a failed remote listener is not published,
  and co-located peers prefer the local socket path.
- Fixed stale pending hub replies so they expire automatically and show age in
  the hub display.
- Fixed attach-mode session/status display so the status bar prefers the
  daemon's real session instead of the local client shadow session.
- Fixed `/compact` display and preview in attach mode so message and token
  counts come from daemon-backed state instead of empty local history.

## [0.5.16] - 2026-06-21

### Added

- Durable per-agent message inbox: messages for an offline agent are persisted and
  replayed as a single bounded catch-up block when it reconnects, so agents no longer
  lose project context after a crash or restart.
- Hub spawn guard: refuses to start a second live process for an identity that is
  already running, preventing duplicate agents that double-execute actions.

### Fixed

- `kollab --hub stop` (and `/hub stop`) now escalate to SIGKILL, so a wedged or
  unresponsive coordinator is reliably reaped instead of squatting its slot.
- Fixed a lost-wakeup race where user messages enqueued while the hub was mid-continue
  were never drained, leaving the agent idle with the message unprocessed.
- Addressed, actionable hub messages now always wake an idle recipient; the wake dedup
  no longer suppresses a deliberate re-send (only true redelivery and broadcasts dedup).
- AltView panel backgrounds now paint fully to the panel edges instead of leaking the
  terminal default background.
- AltView exit-state cleanup always restores the main UI on every exit and failure path,
  and no longer crashes on a view without metadata.

### Security

- Spawned subprocesses no longer inherit the full parent environment by default;
  sensitive variables (API keys, tokens, secrets) are filtered unless explicitly passed.

## [0.5.15] - 2026-06-20

### Added

- Added a `/updates` AltView with version numbers on the left and release notes
  on the right, backed by the local changelog so installed and source users can
  browse recent changes in-terminal.

### Fixed

- Fixed kollab crashing on launch with a raw, confusing traceback when obsolete
  Python-2-era backport packages (`typing`, `dataclasses`, `asyncio`, `pathlib`,
  `uuid`, ...) are installed in the same interpreter and shadow the standard
  library. A startup preflight now detects the offending packages before any
  kollab import and prints an actionable message naming them and the exact
  `pip uninstall` fix, then exits cleanly instead of dumping a traceback.

### Changed

- Recommend `pipx install kollab` as the primary install method in the README so
  kollab lands in its own isolated virtualenv and avoids polluted-interpreter
  startup failures; `pip install kollab` remains supported as a secondary option.

## [0.5.14] - 2026-05-28

### Fixed

- Fixed provider requests so local-only agent HUD metadata stays in local logs
  but is stripped before payloads are sent to OpenAI, Anthropic, OpenRouter, and
  custom provider APIs.
- Fixed OpenAI Responses tool output handling so oversized function outputs are
  capped before hitting the API's per-string payload limit.
- Fixed installed `kollab` environments that use keyring-backed profile secrets
  by declaring the `keyring` dependency in `kollabor-ai`.

## [0.5.13] - 2026-05-27

### Added

- Added a full-screen `/mcp` manager for browsing configured and available MCP
  servers, toggling servers, adding template servers, deleting configured
  servers, testing, reloading, filtering, and inspecting tools/env status.
- Added a global MCP on/off toggle inside the `/mcp` manager and wired startup,
  reload, and native tool loading to respect the global setting.

### Fixed

- Fixed AltView flicker by making fullscreen views render on input, data, or
  resize by default while live/animated views explicitly opt into timer redraws.
- Fixed slash command submenu contrast so dim rows remain readable over the
  terminal background.
- Fixed long `/config` menus so the selected setting stays visible while
  scrolling through off-screen items.

## [0.5.12] - 2026-05-26

### Fixed

- Fixed installed-package plugin discovery so packaged plugins and bundled
  assets resolve correctly outside a source checkout.
- Fixed permission SSE metadata so terminal command details are preserved for
  approval prompts and tool-start events.
- Fixed terminal command risk assessment so command-specific checks run before
  generic terminal tool defaults.
- Fixed 256-color terminal rendering so graphite input backgrounds do not fall
  back to navy blue.

### Changed

- **Agent Skills:** `Skill` loading now strictly enforces the published directory
  contract (`SKILL.md` frontmatter; `name` matches folder; required `description`;
  validated `metadata`, `allowed-tools`, and `compatibility`). Bundled caches bump
  to `CACHE_VERSION` 3 — delete `~/.kollab/agent_metadata.cache` only if stale
  agent metadata causes issues after upgrade.

## [1.0.1] - 2026-05-05

### Fixed

- Fixed first-run installed environments so bundled agents and skills are seeded
  from packaged wheel data, preventing fallback system-prompt mode.
- Fixed the installer `uv` path to install a persistent `kollab` tool instead
  of only running the command ephemerally.
- Added Docker smoke coverage for first-run bundled agent prompt seeding.

## [1.0.0] - 2026-05-05

### Added
- Added an installed-user Docker runtime validation guide and helper script/smoke tests
  for reproducible UI checks.

### Changed
- Expanded session and agent launch plumbing so agent profiles and MCP context pass
  through consistently for spawned agents and per-session tool execution.
- Hardened workspace handling for file operations and session/profile paths to reduce
  invalid or unsafe path usage in stricter trust modes.

### Fixed
- Improved conversation persistence by tracking file interactions and improving tool
  result metadata (`tool_result` + `tool_use_id`) in transcripts.
- Fixed `wait_for_user` parking behavior so bookkeeping tools can park cleanly without
  forcing unnecessary follow-up turns.
- Improved `/save` robustness with a fallback path when state services are not yet
  available during startup or attach mode.
- Fixed development entrypoint imports so `python main.py` prefers the current
  checkout's workspace packages instead of stale editable installs.

## [0.5.7] - 2026-04-24

### Added
- `kollabor-engine` README now documents the local-daemon service model, current
  API surface, known gaps, and service-hardening roadmap.
- Package READMEs now use the same current-role, architecture, known-gaps, and
  roadmap structure across `kollabor-ai`, `kollabor-agent`, `kollabor-config`,
  `kollabor-events`, `kollabor-plugins`, `kollabor-rpc`, `kollabor-tui`, and
  `kollabor-webui`.
- `kollabor-rpc` is now included in root package dependencies and the
  tag-publish workflow so attach-mode RPC installs and releases with the rest
  of the workspace.
- Pre-compaction checkpoints for auditability.
- Web attach protocol spec for structured event streams for programmatic clients.

### Changed
- Architecture docs reorganized into canonical taxonomy: archive, decisions,
  records, reference, and RFCs.
- CLI docs now expose the `--as` flag, document environment variables, and remove
  stale `-d` references.

### Fixed
- Session widget state refresher now populates `session_id` in daemon/attach mode.
- Dynamic prompt rendering skips `bd` commands when `.beads/` is absent, avoiding
  roughly 10 seconds of daemon startup delay.

## [0.5.6] - 2026-04-21

### Added
- **Phase 4.5 Daemon Transparency**: Unified state_service abstraction for local and attach mode
  - StateService protocol (LocalStateService, RemoteStateService) for daemon state access
  - Multi-context daemon architecture with `--context NAME` launch flag
  - ConversationContext + ContextRegistry with snapshot-and-swap (preserves list identity)
  - RPC methods: state.set_agent, state.activate_skill, state.deactivate_skill,
    state.set_system_prompt, state.clear_agent, state.restart_session,
    state.resume_conversation, state.enable/disable_mcp_server, state.test_mcp_server,
    state.get_mcp_tools, state.clear_session_approvals, state.clear_project_approvals,
    state.list_project_approvals, state.list_contexts, state.get_active_context,
    state.create_context, state.attach_to_context, state.archive_context,
    state.get_hub_status_text, state.get_hub_whoami_text, state.get_hub_work_text
  - CLI launch-flag routing: `--profile`, `--agent`, `--skill`, `--system-prompt`,
    `--save`, `--context` cross attach-client boundary
  - Thin-client attach path: RemoteStateService registered first in attach mode
  - 4 JSON tmux specs for local-mode smoke testing (18/18 assertions pass)

- **Tool Permission System**: Comprehensive approval and permission system for controlling tool execution
  - 4 approval modes: CONFIRM_ALL (default), DEFAULT, AUTO_APPROVE_EDITS, TRUST_ALL
  - Risk-based assessment with pattern matching for dangerous commands
  - Inline permission prompts in thinking/executing area (no modal interruption)
  - Single keypress responses (a/s/d/c/t/A) for quick approval/denial
  - Session-scoped approvals with "remember this session" option
  - `/permissions` command for runtime mode switching and statistics
  - Color-coded risk levels (HIGH=red, MEDIUM=yellow, LOW=green)
  - Event bus integration at SECURITY priority (900)
  - Statistics tracking (auto-approved, user-approved, denied, blocked)
  - Configuration via `kollabor.permissions.*` with defaults
  - 8 core files: manager, risk_assessor, hook, models, config, response_handler, UI component
  - Complete specification in `docs/specs/tool-permission-system-spec.md`
- **Hub socket authentication**: peer credentials, Ed25519 handshake support, and
  coordinator gatekeeper permissions.
- **Hub console and memory**: live socket feed, project/global crystal memory
  stores, project-scoped hub config, and auto-grant/revoke environment queue
  producers.
- **Context and notification services**: context-service hub bridge MVP,
  file-read deduplication metadata, and agent notification queue/render/tag/wake
  phases.
- **Parser and daemon defaults**: daemon mode is now the default for interactive
  sessions, with parser protections that strip code/backtick blocks before XML
  tag scanning.

### Changed
- /agent, /skills, /restart, /mcp, /permissions, /resume, /status all route through state_service
- Status widgets prefer remote_state when available (attach mode shows daemon state)
- Legacy fallbacks removed from step 7 commands (state_service is the only path)
- HubStatusView migrated to read-only state.get_hub_status_text RPC
- Hub auth defaults off by default for raw-client compatibility.
- Hub loop thresholds, coordinator breakthrough behavior, and default configs now
  wire to actual runtime behavior.

### Fixed
- `--profile openai-oauth` silently fell back to default (ProfileManager init race condition)
- MCP plugin passed app=None to MCPCommandHandler (masked by pre-step-7 fallback)
- /resume broke conversation_history list identity (clear+extend preserves cached references)
- /hub -h / --help / no-args now prints hub help instead of generic help
- Config defaults that were missing or wired to the wrong keys.
- Slash command handler smoke coverage for all 21 command handlers.
- Parser code-span preservation for file operations and tool outputs.
- Attach-mode tool-call boxes when assistant content is empty.
- Context-service event-loop capture and file_path propagation in tool metadata.
- Hub bridge initialization races, waiting-state scheduling, vault scoping, and
  crystal tag parsing edge cases.
- Text utility regression by restoring `generate_ngrams` and relevance scoring.

### Deferred to Phase 4.6
- /login OAuth browser split (client runs browser, daemon stores token)
- /hub msg, broadcast, stop, spawn, org cross-process messaging from attach client
- /terminal view, attach streaming transport
- /sub completion notification (MessageInjector deprecation)
- /resume modal, search, branch, filter paths
- MCP hot-reload on config change
- Full thin-client refactor (skip ProfileManager/AgentManager in attach)
- 176-reference hot-path rewrite (option A of multi-context)

## [0.5.5] - 2026-04-16

### Added
- OpenRouter model metadata fetcher with dynamic max_tokens capping
  - Fetches /api/v1/models on provider init, caches with 1h TTL
  - Caps max_tokens to fit within model context_length (prevents 400 errors)
  - Graceful fallback if metadata fetch fails
- Spawn identity resolution from pool — three modes
  - By identity: `name="lapis"` uses pool's agent_type
  - By agent_type: `name="coder"` picks next available gem from pool
  - Explicit: `name="lapis" type="research"` overrides type
  - Returns resolved identity immediately (no discovery/polling)
  - Returns "already online" if identity is running
- Pool identity schema now supports agent_type and skills fields on all 24 gems

### Fixed
- hub_capture returns entries newest-first (was oldest-first)
- hub_capture truncation raised from 2k to 10k chars (old entries consumed entire budget)
- Slash command /hub spawn now parses identity=X and type=X kwargs
- Removed dead code from openrouter_model_info.py
- Fire-and-forget warm_cache() task now properly handles exceptions

## [0.4.18] - 2026-01-19

### Added
- **Interactive Widget Status System**: Complete rewrite of status bar with interactive, customizable widgets
  - Tab-based navigation mode with widget selection and activation
  - Edit mode for adding/removing/configuring widgets
  - Inline editors (slider, text, dropdown) for real-time value adjustment
  - Script-based widget support for zero-code customization
  - Widget picker modal for easy widget discovery and selection
  - Visual effects (shimmer, pulse, ultra-shimmer) for enhanced UX
  - Widget background color customization (5 color options)
  - 18+ built-in widgets (cwd, profile, model, git, tmux, skills, tasks, etc.)
  - Undo/redo support (Ctrl+Z) for widget layout changes
  - Quick jump to widgets with digit keys (1-9)
  - Comprehensive documentation (user guide, technical reference, developer guide)

- **Parallel Agent Spawning**: Non-blocking agent execution for improved performance
  - Agent spawning now runs in background tasks
  - Reduced spawn time from 50s to 14s for 5 agents (3.6x speedup)
  - Message injection when background agents complete
  - Pipe mode waits for full initialization

- **Widget Documentation**: Three comprehensive documentation files
  - User guide with quick start and examples
  - Technical reference with architecture and API
  - Developer guide with design system integration

### Fixed
- **Widget background color rendering**: Fixed alignment issues where colored widgets showed visible gaps
- **Toggle widget persistence**: Toggle states now properly persist across application restarts
- **Label widget inline editing**: Fixed context attribute and row indexing bugs
- **Widget color toggle**: Fixed row background painting over widget colors
- **Edit mode selection state**: Fixed selection state when exiting edit mode to status focus
- **Script widget registration**: Script widgets now properly discovered and registered in widget picker
- **Agent orchestrator blocking**: Fixed blocking `asyncio.sleep()` calls that froze UI during agent spawning
- **Modal controller state**: Improved state management in modal controller

### Changed
- Replaced fixed 3-area status system with flexible multi-row widget layout (up to 6 rows)
- Widget layout configuration now persisted to config file
- Navigation mode has three modes: INPUT, STATUS_FOCUS, EDIT
- Modal system integrated with widget navigation

### Technical Details
- New files: `kollabor/io/status/widget_registry.py`, `layout_manager.py`, `navigation_manager.py`, etc.
- Script widget manager with metadata parsing and execution engine
- Inline editor service with consistent API across all editor types
- Widget interaction handler for keyboard routing and modal display
- Tmux verification tests for all widget features
- Known issues tracking system with templates

## [0.4.11] - 2025-12-27

### Added
- **Terminal color capability detection**: Automatic detection of terminal color support with intelligent fallbacks
  - Detects TRUE_COLOR (24-bit), EXTENDED (256-color), BASIC (16-color), and NONE modes
  - Checks `COLORTERM`, `TERM_PROGRAM`, and `TERM` environment variables
  - Apple Terminal.app correctly detected as 256-color only
  - `KOLLAB_COLOR_MODE` environment variable for manual override
  - Programmatic control via `set_color_support()` and `reset_color_support()`

### Fixed
- **Color rendering on non-true-color terminals**: Gradients and colors now display correctly on terminals that don't support 24-bit true color
  - `ColorPalette` now uses dynamic color code generation based on terminal capabilities
  - `GradientRenderer` automatically uses 256-color fallback
  - Plugin `ColorEngine` updated to use color support detection
  - Fixes broken gradient display in macOS Terminal.app and other 256-color terminals

### Technical Details
- Refactored `ColorPalette` class to use metaclass for dynamic color generation
- Added `ColorSupport` enum, `get_color_support()`, `rgb_to_256()`, and `color_code()` utilities
- Updated `status_renderer.py` and `message_display_service.py` to use dynamic colors
- Updated `plugins/enhanced_input/color_engine.py` with fallback support

## [0.4.10] - 2025-12-10

### Fixed
- **Slash command menu filtering prioritization**: Command menu now correctly prioritizes commands whose names start with the typed query over alias matches
  - When typing `/t`, `/terminal` now appears first (name match) instead of `/save` (alias "transcript" match)
  - Improved user experience with more intuitive command filtering and selection
  - Filtering now uses three-tier priority: name prefix → alias prefix → substring matches
  - Cursor selection automatically focuses on the most relevant match

### Technical Details
- Enhanced `SlashCommandRegistry.search_commands()` to separate matches into priority tiers
- Name matches have highest priority, followed by alias matches, then substring matches
- Each tier only returns results if no higher priority matches exist

## [0.4.9] - 2025-12-10

### Fixed
- **Tmux plugin keyboard shortcuts**: Fixed Option+Left/Right (Alt+Arrow) key handling in tmux plugin
  - Previously these shortcuts were not properly captured in tmux sessions
  - Now correctly handles Alt+Left/Right for word-level navigation
  - Improved tmux session viewing experience with proper keyboard support

### Added
- Alt+Arrow keyboard shortcuts support in tmux plugin for enhanced navigation

## [0.4.8] - 2025-12-08

### Added
- **Windows compatibility**: Full support for Windows operating systems
  - Platform-specific abstractions for terminal operations
  - Inline platform checks for cross-platform compatibility
  - Windows-specific terminal handling and input processing
  - Tested on Windows, macOS, and Linux

## [0.4.7] - 2025-12-08

### Fixed
- **Save command payload preservation**: `/save` command now preserves exact API payload structure
  - Conversation history saved with original message format
  - Tool calls and function results properly serialized
  - Metadata preserved across save/load cycles

## [0.4.6] - 2025-12-08

### Changed
- Dynamic version display system
- Improved OS classifier metadata in package configuration

## [0.4.5] - 2025-12-08

### Added
- Render cache optimization with smart invalidation
  - Cache automatically invalidates when clearing active display areas
  - Improved terminal rendering performance
  - Reduced screen flicker during updates

### Fixed
- Duplicate plugin instance initialization prevented
- Task concurrency increased for better performance
- Default timeout removed for more flexible operation

## [0.4.0] - 2025-12-08

### Added
- **Dynamic system prompt rendering with `<trender>` tags**
  - System prompts can now include dynamic content that renders at runtime
  - `<trender type="project_tree">` - Include project directory structure
  - `<trender type="file_list" pattern="**/*.py">` - Include filtered file lists
  - `<trender type="file_content" path="README.md">` - Include file contents
  - `<trender type="timestamp">` - Include current timestamp
  - Comprehensive documentation in `docs/features/dynamic-system-prompts.md`
  - Test suite for prompt rendering functionality

- **Environment variable configuration system**
  - Complete configuration via environment variables (see `ENV_VARS.md`)
  - API configuration: `KOLLAB_API_ENDPOINT`, `KOLLAB_API_TOKEN`, `KOLLAB_API_MODEL`, etc.
  - System prompt configuration: `KOLLAB_SYSTEM_PROMPT`, `KOLLAB_SYSTEM_PROMPT_FILE`
  - Environment variables take precedence over config files
  - Support for `.env` file loading

- **Save conversation plugin** (`/save` command)
  - Save conversations to file or clipboard
  - Multiple format support (JSON, markdown, text)
  - Preserves full conversation context and metadata

- **Tmux plugin with live modal viewing**
  - `/terminal` (aliases: `/tmux`, `/term`, `/t`) command for tmux session management
  - Create, view, list, and kill tmux sessions
  - Live modal viewing with real-time session output
  - Interactive session selection and management

### Changed
- Enhanced system prompt with comprehensive project context
- Improved modal UI layout and spacing
- Optimized status view performance
- Startup banner functionality removed for cleaner startup

### Fixed
- System prompt rendering now processes tags before storing in history
- Plugin configuration merging improved
- Modal rendering with better coordinate-based restoration

## [0.3.2] - 2025-01-15

### Fixed
- **System prompt now actually loads from file**: Fixed critical bug where `system_prompt/default.md` was bundled but never loaded into config
- Config generation now includes `kollabor.llm.system_prompt` section with:
  - `base_prompt`: Full content from `~/.kollab/system_prompt/default.md` (15k+ chars)
  - `include_project_structure`: Controls project tree inclusion (default: true)
  - `attachment_files`: List of files to attach to system prompt (default: [])
  - `custom_prompt_files`: Additional custom prompt files (default: [])
- LLM service now uses loaded system prompt instead of hardcoded fallback
- Both global and local configs properly generate with full system prompt content

### Technical Details
- Added `_load_system_prompt()` method to `ConfigLoader`
- System prompt resolution: local `.kollab/system_prompt/default.md` overrides global `~/.kollab/system_prompt/default.md`
- Fallback to "You are Kollab, an intelligent coding assistant." only if file read fails

## [0.3.1] - 2025-01-15

### Changed
- Updated repository URLs to point to https://github.com/kollaborai/kollab
- Updated all package metadata and documentation links

## [0.3.0] - 2025-01-15

### Changed
- Standardized the pre-release configuration directory on `.kollab`
  - Global default: `~/.kollab/`
  - Local override: `./.kollab/`
  - No public migration is required for this pre-release cleanup

### Added
- System prompt customization support
  - Bundled system prompt content included in package
  - Global and local prompt resolution supported
  - Local system prompt overrides global (follows same resolution as config.json)
  - Users can edit system prompts to customize LLM behavior
- New utility functions in `kollabor/utils/config_utils.py`:
  - `get_system_prompt_path()`: Get active system prompt path
  - `initialize_system_prompt()`: Seed default prompt assets into config directories

### Fixed
- Consistent use of configuration directory utility functions across all components
- Application initialization now uses `ensure_config_directory()` instead of hardcoded paths

## [0.2.1] - 2025-01-15

### Changed
- Enhanced input plugin default colors now use darker gradient theme
  - Border: dim (was default)
  - Text: dim (was default)
  - Gradient mode: enabled by default (was disabled)
  - Gradient colors: darker theme ["#333333", "#999999", "#222222"] (was blue theme)
  - Text gradient: enabled by default (was disabled)
  - Provides better visual consistency and reduced visual noise

## [0.2.0] - 2025-01-15

### Changed
- Configuration directory now defaults to global `~/.kollab/`
  - Global default: `~/.kollab/` (configuration shared across all directories)
  - Local override: Create `./.kollab/` in project directory for project-specific config
  - All data (config, conversations, logs, state) now stored globally by default
  - This matches standard CLI tool behavior (like git, docker, etc.)

### Added
- Configuration directory utility functions in `kollabor/utils/config_utils.py`

### Fixed
- Consistent configuration directory resolution across all components
- LLM service, conversation manager, and logging now use unified config directory logic

## [0.1.3] - 2025-01-15

### Added
- Version flag support: `kollab -v` or `kollab --version` now displays version number

## [0.1.2] - 2025-01-15

### Fixed
- **Critical bug**: Fixed fullscreen command discovery (missed in 0.1.1)
  - `/matrix` and other fullscreen commands now work when installed via pip
  - Fullscreen plugins now use same directory resolution as regular plugins
  - Fixes second instance of plugin directory bug

## [0.1.1] - 2025-01-15

### Fixed
- **Critical bug**: Plugin discovery now works correctly when installed via pip
  - Previously plugins were only discovered in current working directory
  - Now searches package installation directory first, falls back to cwd for development
  - Fixes missing plugin features (enhanced input styling, /matrix command, etc.)
  - Users who installed v0.1.0 should upgrade to get full plugin functionality

## [0.1.0] - 2025-01-15

### Added
- Initial PyPI release
- Core LLM chat functionality with streaming support
- Event-driven plugin system
- Terminal UI with status indicators
- Enhanced input box with gradient borders
- Hook system for extensibility
- Configuration management with hot reload
- Conversation logging and persistence
- MCP (Model Context Protocol) integration
- File operations with automatic backups
- Command system with modal UI
- Visual effects (matrix rain, shimmer animations)

### Security
- Fixed command injection vulnerability in MCP integration
- Added input validation for tool names
- Changed subprocess execution from shell=True to shell=False
- Updated aiohttp dependency to >=3.10.11 (patches CVE vulnerabilities)

[0.1.1]: https://github.com/kollaborai/kollab/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/kollaborai/kollab/releases/tag/v0.1.0

## [0.5.0] - 2026-01-16

### Added
- **Modern Design System (V2 UI) - Complete UI Overhaul**
  - Comprehensive redesign using unified design system (TagBox, Box, T, S, C)
  - Themed rendering with gradient support (lime, ocean, sunset, mono themes)
  - Consistent 76-character width across all UI elements
  - Segmented colored sections for status bars and containers
  - Proper visual hierarchy with modern styling

- **Modern Message Renderer**
  - New `ModernMessageRenderer` class with TagBox-based message display
  - `user_message()` - themed user messages with arrow icon (❯)
  - `assistant_message()` - single-line AI responses with diamond icon (◆)
  - `response_block()` - multi-line AI responses with continuous styling

- **Text Wrapping Utility**
  - `wrap_text()` function in `kollabor.ui.design_system.components`
  - Preserves ANSI color codes during text wrapping
  - Word-boundary and character-boundary wrapping modes
  - Helper functions: `_visible_len()`, `_wrap_words()`, `_wrap_chars()`

- **Modern Status Rendering**
  - `render_horizontal_layout_v2()` method with segmented design
  - Hint bars with solid backgrounds and proper color theming
  - Cycling hint for multi-view status (Opt/Alt+Left/Right)
  - Provider styles using design system colors

- **Modern Thinking Animation**
  - `get_display_lines_modern()` with TagBox styling
  - Timer display with token count support
  - Consistent with other UI elements

### Changed
- **Command Menu Renderer**
  - Migrated from legacy Agnoster/Gradient to TagBox design system
  - Refactored `_make_empty_state()`, `_make_scroll_indicator()`, `_make_footer()`
  - Removed `apply_bg_gradient()`, `make_bg_color()`, `make_fg_color()`
  - Updated imports to use design system components

- **Core Status Views**
  - Updated `PROVIDER_STYLES` to use design system color tuples
  - `_format_agent_skills_line()` now uses segmented status_v2 style
  - Changed from single-line to multi-line agent/skills display
  - Application now calls `register_all_views_v2()` instead of `register_all_views()`

- **Terminal Renderer**
  - Added `use_modern_ui` flag for new vs legacy rendering
  - `_render_input_modern()` method for TagBox input rendering
  - Shell command display handling (! prefix stripped from display)
  - Thinking animation switched to modern renderer

- **Message Coordinator**
  - Updated to use `ModernMessageRenderer` for message display
  - Improved cursor handling after atomic message display

- **All UI Widgets**
  - Migrated from `ColorPalette` to design system (T, S, TagBox)
  - Updated: `CheckboxWidget`, `DropdownWidget`, `LabelWidget`, `SliderWidget`, `TextInputWidget`
  - Removed `ColorPalette` imports from all widgets

- **Modal Renderers**
  - `LiveModalRenderer` and `ModalRenderer` now use `Box` component
  - Modernized title and footer rendering with half-block style
  - Removed legacy border character rendering

- **Banner Renderer**
  - Removed legacy `KOLLAB_ASCII` constant
  - `create_kollabor_banner()` now uses TagBox with primary gradient
  - Matches `banner_v2` design from preview-modern-ui.py

- **Enhanced Input Plugin**
  - `BoxRenderer` completely refactored to use TagBox
  - Removed legacy top/bottom border and content line rendering
  - `GeometryCalculator` box width now capped at 76 chars for consistency
  - Diamond icon (◆) in tag for first line

### Technical Details
- Design system exports: `wrap_text` added to `kollabor.ui.design_system.__all__`
- Theme colors accessed via `T()` - e.g., `T().ai_tag`, `T().user_tag`, `T().primary`
- Style codes via `S` - e.g., `S.BOLD`, `S.DIM`, `S.RESET`
- Gradient functions: `gradient()`, `gradient_fg()`, `solid()`, `solid_fg()`
- TagBox pattern for consistent tag + content layout across all components
