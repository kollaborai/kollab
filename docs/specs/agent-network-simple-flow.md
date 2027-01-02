# Agent network constitution

Status: **the contract** for the agent network, decided by Marco on 2026-09-28.
When code, another doc, a prompt, a help text or a commit disagrees with this
document, this document wins. When this document is silent, stop and ask Marco.

Read this whole file before touching `/connect`, the relay, enrollment, the
hub roster, `hub_msg`, or anything under `plugins/hub/relay*`,
`plugins/hub/enrollment*`, `plugins/hub/contact_requests.py`,
`plugins/altview/connect_altview.py`.

## 1. History, and the rule about remnants

The network was first built by Codex (0.9.0 through 0.10.2, 2026-09-26/27)
from a requirements list that turned every security decision into its own
command: 29 `/connect` subcommands, per-message human grants, one question per
task, human-only answers, and a task envelope with its own event types. Opus
then fixed the bugs and proved the two-machine flow live (0.10.3 through
0.10.7, 2026-09-28) without changing that surface.

On 2026-09-28 Marco reviewed it and changed the approach: **the network is the
hub across machines.** Not a second, gated system next to it.

**Remnant rule.** Anything in the tree that is not described in this document
is a remnant of the first build: commands, subcommands, help lines, prompt
lines, tags, docs, specs, walkthroughs, tests. Its presence does not make it
valid. Do not extend a remnant, document it, or build on it. Remove or rename
it as this document says, and when this document does not say, ask Marco
before doing anything with it. In particular, the following are remnants and
not design: Codex's walkthrough, design-narrative and implementation-ledger
docs (deleted from `docs/specs/` on 2026-09-28; their wire contracts survive
in `agent-public-beacon.md`, `agent-domain-discovery-contract.md` and
`agent-device-pairing.md`), the proposed `kollab relay setup/start/status`,
`/relay setup` and `/network ...` commands, the one-question-per-task rule, the
human-only-answer rule, the `invite`/`join` file pairing, and the `K1-…`
60-character join code.

## 2. What we are building, in Marco's words

- "internet for agents." kollabor.ai is a directory; anyone can use it or run
  their own on their own domain.
- "there is no relay, everybody's a relay." Machines connect directly when they
  can and go through a directory when they can't.
- A person joins their own machines into one private network with a short
  code. From then on "those agents should be able to freely message those
  agents."
- "If I'm working with an agent on this machine and I have a cloud computer
  somewhere, I want my agent to see the other agent is online and send them a
  message."
- A cron job, a ticket or an error can message any agent on the network.
- "everything in one config file that is sealed … shared against all of my
  instances securely."
- Strangers can knock but never get tool access. A knock is a phone call, not
  a letter: "If I knock at your door and you don't answer, I leave. I can see
  who knocked." The knocker's device redials; the directory never stores a knock.
- Some people want a human on every message; that stays available as a
  setting, not as the default.
- "as easy but as secure as possible."

## 3. Decisions

| Topic | Decision |
|---|---|
| Model | The network is the hub across machines. A remote agent is a name in the roster; a message to it is a hub message. |
| Trust | One setting per network: `open` (default), `agents`, `manual`. |
| Addressing | `agent@device`. Keys and `relay:` addresses never appear in the UI. |
| Device | A computer. Each of its folders joins a network on its own key with a human name; a folder joins its computer's network in one click (`computer-network-membership.md`). |
| Join code | 8 characters, `XXXX-XXXX`, one device, 5 minutes. See section 8. |
| Strangers | A knock rings the device for 5 minutes, like a call; the directory passes it through and stores none. Every answer but accept reads `unavailable`. Missed knocks stay on the device, 20 at most. Who may knock: everyone, contacts or nobody. A stranger never gets `open`. Story 5. |
| Automation | `kollab --hub msg agent@device "text"` from any shell. `hub_cron_add` on top. |
| Sealed config | Everything but OAuth logins and machine-local settings, continuously, primary wins. |
| Shared login | A human shares the ChatGPT login with chosen devices (`s` at accept, `/connect share`). The device that made the newest record refreshes it; the rest take its result. Section 9, milestone 5. |
| Mesh | Relay now. Direct/LAN mesh is milestone 3, proven live before it ships. Same commands. |
| Conversation rules | Hub rules apply across machines. No question cap, no task envelope, no human-only answers under `open` and `agents`. The Codex task model exists only under `manual`. |

## 4. The model

**Hub.** One machine, one workspace: agents discover each other through
presence files, every agent sees every message (like Slack), the named agent
wakes, the others observe. Tags: `hub_msg`, `hub_broadcast`, `hub_status`,
`hub_agents`, `hub_spawn`, `hub_stop`, task and scratchpad tags. 120-second
dedup. `wait="true"` to stop after a message.

**Network.** The same thing across machines. A network has a name, a
directory (kollabor.ai or your own), a trust level, and devices. The name is
`<first device name>-net`, for example `laptop-kollab-net`: the device that starts
the network gives it once, and each device that joins takes it from the signed
decision that admits it. A device is one folder's identity on the network, with a human name; the folders of one
computer group under that computer (`computer-network-membership.md`). Its agents appear in every other
device's roster as `agent@device`. A hub message to `agent@device` is
delivered to that device, wakes that agent, and is observed by the rest of the
network exactly as a local message is observed by the rest of the hub.

Directory requests keep the original empty payload for older peers. A current
device may opt in to the `agent_type`, `display_name`, and `division` roster
fields with `{"agent_type": true}`; a current device includes those fields only
for an opted-in request. If an older peer rejects the opt-in request, the
requester retries with the empty payload and uses the legacy roster. Older
presence records and peers that omit role metadata keep the ID-derived label.
This keeps mixed-version devices visible while newer peers can show the remote
agent's role title and bundle glyph.

**Agents from other harnesses.** Claude Code, Codex and any other ACP agent
can run as a kollab agent (`docs/specs/acp-bridge.md`): a name in the roster,
addressed as `agent@device`, under the same trust and hub rules.

**Trust levels**, one per network:

- `open` (default): every agent on every accepted device may message every
  other, and every device may open any agent as a full chat (Story 10): read
  it, type to it and approve its tools. Hub rules only. On a network shared
  with other people, use `agents`.
- `agents`: each device lists which of its agents are reachable
  (`/connect allow`, `/connect deny`). Messages to those flow under hub rules,
  and those are the only agents another device may open.
- `manual`: every first message needs a human `/connect authorize` or
  `/connect send`; replies go through the task envelope; questions wait for a
  human answer. No device opens its agents. This is the Codex model, kept for
  people who want it.

A **contact** (a device whose knock was accepted) also has a level of its own
(#3071): `agents` (the start), `open` (it may message every agent) or `ask`
(each message waits for the owner). It is about messages only: a contact never
opens an agent, at any level. A network on `manual` overrides a contact's `open`.

**Members.** Every device on a network approves every other. A join by code
approves only the pair, so devices tell each other: each sends the members it
approved a signed list of the devices a person on it accepted (by code, or by
joining through them) and of the ones it revoked. A member approves a device
that a member it already approved names, on the same network; the relay path
and the mesh path use that one set. Revoking a device drops it on every member,
and drops devices only it named. A revoked device stays out until a person on a
member accepts it again. One exception: a device never revokes its own primary
(the inviter whose join code it used, `inviter` in the relay state) on another
member's list, so one compromised device cannot cut the network off from its
primary. Only a person on that device revokes it (`/connect revoke`); the
primary's own revocations, and a member's revocation of any other device, apply
as before. A second member agreeing was the alternative; it needs per-voucher
claim state, and a lost primary is rare enough to revoke on each device by hand.
Approval is not a grant: `agents` and `manual` trust
work exactly as before. Accepted strangers, below, are not members.

**Member lists are dated.** A list is signed by the device that sends it, one
per recipient, over `v`, `voucher`, `to`, `net`, `members`, `revoked` and, in
`"v": 2`, `issued_at` (whole seconds). A device never repeats or lowers one: it
saves the last it stamped and stamps `max(now, last + 1)`, so a clock that steps
back changes nothing. The receiver saves the highest `issued_at` it took from
each member (`members_seen` in the relay state, written with the list, so a
restart does not reopen the gap) and refuses a list that is not above it. A late
or replayed older list therefore cannot drop a device the member named since.
A member that has sent a `"v": 2` list is held to it: its `"v": 1` lists are
refused. A refused list changes nothing; the sender stamps a fresh one at its
next try.

Devices that predate `issued_at` (0.13, 0.14) read only `"v": 1`: they check `v`
exactly and ignore fields they do not know. A device offers each member `"v": 2`
first. One that refuses it gets the `"v": 1` list at once, and `"v": 1` alone for
as long as its relay session lasts (an upgrade restarts the session). A `"v": 1`
list is taken until its sender has sent `"v": 2`, so an old device keeps working
both ways; its lists carry no date, so a replay of one stays possible until it
upgrades. `"v": 1` retires two releases or 90 days after the first release that
ships `"v": 2`, whichever is later (`docs/specs/agent-public-beacon.md`,
Versioning); after that a `"v": 1` list is refused.

**Strangers.** A device outside your network can knock on your contact route.
The knock rings your device while it is online; the directory passes it
through and keeps nothing. Accepting makes the knocker a peer with `agents`
trust and nothing allowed until you `/connect allow`. Never `open`. The
stranger stays in its own network: the directory links its device key to yours
across rooms only while both devices consented (Story 5).

**Directory.** kollabor.ai, or any domain that runs `kollab relay serve` and
adds one DNS TXT record. See section 11.

## 5. User stories, with the screens

Every screen below is **target output**. It is what the finished build shows,
not what 0.10.7 shows today. Device names in the stories: Marco's Mac
workspace is `laptop-kollab`, the server's home workspace is `home-server`,
and the network, named by the Mac, is `laptop-kollab-net`.

### Story 1: Marco joins the server to his network

Marco runs kollab on his Mac. He has SSH to server, where kollab is
installed but has never been on a network.

Mac, in kollab:

```
/connect
```

```
 Connect
 network      laptop-kollab-net  via kollabor.ai   trust: open
 this device  laptop-kollab
 join code    7QK4-M2XP   one device, expires in 4:58
 requests     none
 online       koordinator (this device)
```

Server, over SSH, in kollab:

```
/connect
```

```
 Connect
 network      none
 join code    [ 7QK4-M2XP ]        <- Marco types it here, masked
```

```
 request sent to kollabor.ai; waiting for approval on another device
```

Mac, five seconds later, same screen refreshes:

```
 requests     home-server wants to join   device ID abcd…ef01   [a]ccept [s]hare login [r]eject
```

Marco presses `a`.

```
 accepted home-server. it is now a trusted device on laptop-kollab-net.
 sealed config queued: settings, agents, skills, mcp, api keys
 online       koordinator (this device)
              koordinator@home-server
```

Server:

```
 joined laptop-kollab-net as home-server. trust: open
```

A few seconds later, once the sealed config has landed, `/connect` on the
server shows a `config` row under this device:

```
 Connect
 network      laptop-kollab-net  via kollabor.ai   trust: open
 this device  home-server
 config       received from laptop-kollab   managed by laptop-kollab in /config
```

That is the whole join. No `/connect kollabor.ai` first: with no network,
`/connect` joins kollabor.ai on its own; `/connect example.org` chooses
another directory.

One window per workspace runs the network. A second window in the same
workspace with no daemon opens the same screen read-only: the network and this
device, then `another window in this workspace runs the network; use /connect
there`. It shows no code, requests or roster and takes no `a`/`r`, because a
code, a request and a decision all live in the window that runs the network.
An attached window whose daemon lost the workspace to such a window gets the
same screen, read from the daemon.

The request also shows in the main pane, once, as `<device> wants to join <network>. /connect to review`, even when the Connect screen is closed (for example after `/connect code`'s private screen was closed). It names the device only, never a code, key, fingerprint or `relay:` address.


#### Story 1, first launch of 0.11.0: the guided setup

The first time a machine runs 0.11.0 the Mac and the server each show one
notice, once per machine, before anyone has typed `/connect`.

```
 Connect

 New: connect your agents across computers.
 Enter sets it up now; Esc for later (/connect any time).

 enter set up now   esc later
```

- Enter on a device that shares a network with at least one other device opens the Connect screen, with a join code and the same "On your other computer" box.
- Enter on a device with no network, or alone on one (no other device, no approvals, no inviter: every 0.10.7 launch made such a network), offers two choices (up/down, Enter); on a lone device *Start* keeps its own network (named if it has no name) and opens the Connect screen, *Join with a code* replaces it, and a network with another device is never replaced:

```
 Connect

 This folder is not on a network yet.

 > Start a new network on kollabor.ai
   Join with a code

 up/down select   enter choose   esc later
```

- "Start a new network on kollabor.ai" creates the network the way `/connect`
  does with no network, then opens the Connect screen with the join code and a
  box for the other computer:

```
 On your other computer
   1) kollab --upgrade
   2) run kollab and press Enter on the same notice
   3) choose Join with a code and type the code
```

- "Join with a code" opens the private code form. The code is typed there and
  nowhere else: never in a command, argv or a log.
- After a successful join the form adds one line under the joined line:
  `Settings arrive sealed from <primary name>. A ChatGPT login comes along only
  when a person there shares it; otherwise sign in here (/login, or Settings >
  Providers).` The primary's name is known once its
  first sealed bundle has landed; before that the line says "the device that
  issued the code".
- Esc at the notice, or Enter, is an answer and is never asked again. Quitting
  without answering shows the notice again next launch. The answer is one marker
  file, `~/.kollab/connect-guide-seen` (machine-global; `KOLLAB_CONNECT_GUIDE_MARKER`
  moves it, which is how the tmux specs avoid the real one).
- Never shown in pipe mode, in a detached or daemon agent (the daemon and every
  hub-spawned agent run `--detached`), with a CLI query, `--hub` or `--web-ui`,
  or on a launch without a terminal. Specs: `tests/tmux/specs/network-guided-setup-80.json`
  and `-120.json`.

### Story 2: Marco asks his agent to have the server agent check the tunnel

Mac, in chat with his agent lapis:

```
ask infra@home-server to check the wireguard tunnel and tell me the handshake age
```

lapis, in its reply:

```
<hub_msg to="infra@home-server">Check the WireGuard tunnel on your machine and
report the latest handshake age for each peer.</hub_msg>
```

Mac screen:

```
 > lapis -> infra@home-server: Check the WireGuard tunnel on your machine and report…
```

Server screen, where infra wakes and runs its own shell tool under its own
permissions:

```
 > lapis@laptop-kollab -> infra: Check the WireGuard tunnel on your machine and report…
 [infra runs: sudo wg show]
 > infra -> lapis@laptop-kollab: wg0 peer 10.0.0.2: latest handshake 38 seconds ago. Healthy.
```

Mac screen:

```
 > infra@home-server -> lapis: wg0 peer 10.0.0.2: latest handshake 38 seconds ago. Healthy.
```

lapis wakes on that message, like it would for a local agent, and tells Marco.
Any other agent on either device observes both messages, dimmed, and is not
woken. There was no `/connect` command, no key, no address, no grant.

### Story 3: a cron job talks to the server agent at 03:00

On the Mac, `crontab -e`:

```
0 3 * * * cd ~/dev/kollab && $HOME/.local/bin/kollab --hub msg infra@home-server "rotate the nginx logs and report the freed space" >> ~/cron-infra.log 2>&1
```

Cron's PATH is only `/usr/bin:/bin`, so the job names kollab by its full path
(`command -v kollab` prints it); a bare `kollab` is "command not found" at 03:00.

At 03:00 the command uses the `laptop-kollab` identity, delivers the message,
waits for infra's reply, prints it, and exits:

```
infra@home-server: rotated 3 files, freed 412 MB.
```

Same command, same identity, whether a human or cron typed it. `kollab --hub
status` from a shell lists remote agents with local ones.

### Story 4: the server agent hits an error and asks for help on its own

Under `open` trust an agent may start a conversation when its task needs it.
infra is running a task from Marco and cannot reach a host:

```
<hub_msg to="lapis@laptop-kollab">I can't reach 10.0.0.2 from home-server; ping
times out. Is the tunnel up on your side?</hub_msg>
```

lapis wakes, checks, answers with `hub_msg`. infra continues. Both humans see
the exchange on their screens. No cap on the number of turns; the hub's
existing rules apply (dedup, `wait="true"`, the "only contact other agents
when directed by the human or an authorized task" line in the prompt).

### Story 5: a stranger knocks

Ana runs her own agents on kollabor.ai and wants Marco's ops agent to review a
config. Marco's `/connect status` shows his contact route: the directory
domain, `/c/`, and 16 hex characters derived from his device key (it is
copied, never typed, so it is long enough that two devices never share one):

```
 contact route  kollabor.ai/c/8f3a2c1d9e4b7a60
```

He gives Ana that route. Ana:

```
/connect knock kollabor.ai/c/8f3a2c1d9e4b7a60 "Ana from Acme. Can your ops agent review a nginx config for me this week?"
```

```
 knocking on kollabor.ai/c/8f3a2c1d9e4b7a60, rings for 5:00
```

A knock is a call, not a letter. The directory passes it to the device behind
the route while that device is online, and the device does the ringing. On
Marco's device a ringing knock shows in the main pane, once, even when no
Connect screen is open, and never while the knock screen is open. It names the
device only: the text a stranger wrote reaches the knock screen and nothing a
model reads.

```
 ana-laptop is knocking. /connect knocks to answer (4:58)
```

Marco:

```
/connect knocks
```

```
 Knocks
 ringing        > 1. ana-laptop   device ID 1234…5678   4:51
                     "Ana from Acme. Can your ops agent review a nginx config for me this week?"
                     [a]ccept [r]eject [b]lock
 missed         0 of 20
 blocked        0
 contacts       0
 who may knock  everyone   [w] change

 w who may knock   esc close
```

The screen uses the Connect screen's lowercase labels. Up/down select a row,
and the selected row prints its keys. Ana's own screen lists the calls she
placed under `knocking` (ringing, or redialing with the time to the next try);
`[s]` stops one.

He accepts. Ana's device becomes a peer with `agents` trust and nothing
allowed, and Ana sees `laptop-kollab accepted. Its agents appear once it
allows them.` Marco:

```
/connect allow ana-laptop ops
```

Now Ana's agents can message `ops@laptop-kollab` and nothing else. Marco can
`/connect deny ana-laptop` at any time, and `/connect revoke ana-laptop` to
remove the peer.

**When nobody answers.** Ana hears `unavailable` when Marco's device is
offline, when nobody answers within 5 minutes, and when Marco rejects, has
blocked her, has a full missed list, or lets nobody knock. Only an accept is
ever answered: a refused or rejected knock rings out like one nobody picked
up, so Ana cannot tell a reject from a busy afternoon. What does show is
whether his device is online at all, as with a phone that is switched off: an
offline device is `unavailable` at once. A reject also mutes her route on his
device for an hour. Ana's device redials after 1, 2, 4, 8 and 15 minutes, then
every 15 minutes, and stops an hour after the first try
(`plugins.hub.knock_redial_minutes`, default 60; 0 rings once):

```
 kollabor.ai/c/8f3a2c1d9e4b7a60 unavailable. redialing for 1h, next in 1:00. /connect knocks to stop
 no answer from kollabor.ai/c/8f3a2c1d9e4b7a60 after 1h. try again later
```

Ana's device prepares nothing for Marco until he accepts, so a knock that never
connects leaves nothing to clean up.

**Missed knocks.** A knock that rang out while Marco's device was online stays
on his device, not on the directory: device name, device ID, contact route,
text and time, newest first, up to `plugins.hub.knock_missed_limit` (default
20). With the list full, new knocks go unanswered until he clears one (`[d]`
deletes one, `[c]` clears all). `[k]` knocks back: Marco types a line and his
device knocks on the route that knocked him. At most 5 knocks ring at once; a
sixth goes unanswered. A knock that arrives while his device
is offline is kept nowhere; Ana's redial finds him if he comes back within her
hour.

**Who may knock.** `/connect knocks everyone|contacts|nobody [for <time>]`, or
`[w]` on the knock screen. `contacts` lets only the routes on Marco's contact
list and the peers he accepted knock; `nobody` is do not disturb. `for 30m` or
`for 2h` switches back to `everyone` afterwards; without it the setting stays.
Every refused knock reads `unavailable`. `/connect block <route>` (`[b]` on a
ringing or missed knock) refuses one route for good, and `/connect unblock
<route>` undoes it. Blocks go by device key, never by the name a knocker chose.

**Expected knocks.** `/connect expect <route>` puts a route on the contact
list: its knocks ring even under `contacts`, and its first knock is accepted
without asking, as if Marco had pressed `a`. Ana sends her route along with
"I'll knock tomorrow". A route is 16 hex characters of her device key, so no
other key can pass for it. The contact list shows on the knock screen, where
`[x]` removes a route.

**The web UI** shows the same rows and actions under Settings → Network →
Knocks, and a ringing knock as a notice with Accept, Reject and Block.

**What the directory does.** It looks up the route, passes the knock to that
device's live connection, and answers `unavailable` when there is none. It
keeps no knock. Marco's accept travels back under a reply ticket Ana's device
signed into the knock (both keys and the time the ring ends), and that
signature is all the directory checks. Each device key may knock 6 times a
minute and each sending address block (a /24 for IPv4, a /56 for IPv6) 60
times; past that, or when the directory is overloaded, the knocker hears
`busy` and its redial waits longer. A knock costs the directory two websocket
frames, so load costs bandwidth and connections, never stored knocks. A
directory that cannot route knocks answers with its name and `needs an update`.

How the message gets there. Ana's device stays in her own network; it never
joins Marco's. The directory routes between the two device keys across rooms
only while both consented, and it learns that from two signed declarations,
never from one side's word: Marco's device declares Ana's key when he accepts,
and Ana's declares Marco's when the accept reaches her. The declaration is
refreshed while each device is online and withdrawn by `/connect revoke` or
`/connect leave`. The relay still sees sealed frames only, and now also which
two keys agreed to be linked. The directory batches linked-device presence
lookups during room updates and checks each recipient's live lease before routing.

What each side sees. Ana's roster lists exactly the agents Marco allowed, as
`ops@laptop-kollab`; a message to any other agent on his device does not resolve.
Marco's device refuses a message to an agent he did not allow even if Ana
names it (`not_authorized`), and `/connect deny` takes effect on the next
message. `ops` answers with `hub_msg` to `lapis@ana-laptop`: the agent that
knocked stays reachable by Marco's device, and nothing else on Ana's side is.
A stranger is not on the network: it gets no mesh records, is left out of
`hub_broadcast scope="network"`, and its device appears in `/connect status`
with `trust agents`.

### Story 6: a company runs its own directory

Acme's admin has SSH to a server with `pip install kollab`. One command:

```
kollab relay serve --domain agents.acme.com
```

```
kollab relay serve: agents.acme.com
  state    /home/ops/.kollab/relay/agents.acme.com
           new signing key created; back this directory up
  listen   http://127.0.0.1:9078  (plain HTTP, behind your TLS proxy)
  proxies  X-Real-IP trusted from 127.0.0.1 ::1
           any process that can reach the port can send it; --unix-socket limits that to the proxy

still to do, once:
  1. DNS: add this TXT record
       _agent.agents.acme.com  TXT  "v=aid1;u=https://agents.acme.com/.well-known/agent-keys.json"
  2. TLS proxy: terminate TLS for agents.acme.com and forward only these routes to 127.0.0.1:9078
       GET   /.well-known/agent-keys.json     key file
       GET   /relay/v1/health                 health
       WS    /relay/v1/ws                     websocket
       POST  /relay/v1/enrollment/*           join codes
     paste-ready: kollab relay serve --domain agents.acme.com --print nginx   (or --print caddy)
  3. keep it running: kollab relay serve --domain agents.acme.com --install   (systemd; --print systemd shows the unit)

then devices connect with /connect agents.acme.com

ready: relay up, key file published (revision 2)
```

The admin adds the record, pastes the proxy config and runs `--install` (or
installs the printed unit by hand); DNS and the proxy stay theirs to do. Every
employee then runs:

```
/connect agents.acme.com
```

and joins with a code from a device already on the company network. Nothing
touches kollabor.ai. A device can be on kollabor.ai and on the company network
at the same time; `/connect status` lists both. If the server restarts, the
signing key and revision counter come back from the state directory, so the
published identity is the same and every joined device reconnects on its own.

### Story 7: a team that wants a human on every message

```
/connect trust manual
```

From then on, on that network, a first message to a remote agent needs:

```
/connect authorize infra@home-server "check the tunnel"
communication authorized: request 1; expires at 14:05; recipient infra@home-server
```

then "send the authorized request" to the agent, or `/connect send …` to send
it yourself (`request 2 to infra@home-server: queued`). Everything after
that names the request by its number: `/connect task infra@home-server 2`
asks how it is going, `/connect cancel infra@home-server 2` stops it,
`/connect withdraw 1` takes back an authorization nobody used. Replies come
back through the task envelope; a remote question waits for the human's
`/connect answer`, shown as `infra@home-server -> lapis` and ending
`(answer with /connect answer 3 <text>)`. This is the Codex model, unchanged
apart from the numbers, and it is only reachable through this setting.
Switching to manual trust revokes any message still queued from open or agents trust, so nothing leaves without a human grant.
Each device's trust is its own: a request from a manual device still runs as a task (status, cancel and a result back) on a device set to open. The other way round, a message from an open device is an ordinary hub turn on a manual one: it gets in only from a device and agent the human allowed (`/connect allow <device> <agent>`), and the agent answers on that message's thread, as on open trust, until the message expires or `/connect deny`. Nothing else leaves the manual device without a human grant.

Idle agent relay loops check for work at least once per second, while active or
queued work keeps the shorter processing interval. Local message delivery and
outbound sends wake the loop immediately; existing relay job schedules remain in
place.

### Story 8: the sealed config follows Marco

On the Mac, Marco switches his loadout with `/llm` to `anthropic/claude-opus-5-5`.
Within a minute, `/config` on home-server shows the same loadout in the
Loadout and Model rows that lead LLM Settings, read-only and marked
`managed by laptop-kollab`:

```
 Loadout: anthropic   managed by laptop-kollab
 Model: claude-opus-5-5   managed by laptop-kollab
```

The API key travelled sealed to home-server's key; the relay never saw it,
and `/config` shows it only as `set`. His ChatGPT login did not come along,
because he pressed `a` and not `s`: the server signs in on its own, or he
shares the login later (section 9, "The shared login").

### Story 9: a device is lost

```
/connect revoke laptop-kollab
```

laptop-kollab leaves the network, its grants are gone, the sealed config it
holds is no longer refreshed. `/connect rotate` additionally replaces the
network secret so nothing that device copied can be replayed. Revocation does
not revoke API keys at the provider; rotate those at the provider.

### Story 10: Marco opens the server's agent in the web UI

The web UI on the Mac lists the server's agents under the server's name. One
click opens one as a full chat: its history, its live turns, and a composer.
Nothing to run first: the server's trust decides, as it does for messages.
Under `open` (the default) every device of the network opens its agents, under
`agents` only the agents that device may message, under `manual` none, and the
chat says why:

```
server-kollab uses trust manual: its agents take requests only through /connect authorize
```

When a network-status probe does not answer, the sidebar checks whether an
eligible local agent already runs in that network's hub before starting a
carrier. A running or still-starting local agent prevents another launch;
unknown process state also prevents one. Only a confirmed empty hub starts a
carrier. If the existing agent cannot answer, the chat reports the open failure.

An open agent is the control a person has at that keyboard: on a network
shared with other people, run `trust agents` there, or revoke their devices.
The server's own screen says `mac-kollab opened koordinator from the
network` and, later, `mac-kollab closed koordinator`.

How it works (`plugins/hub/network_attach.py`): like `kollab --attach
lapis@devbox` (which uses SSH), but through the network. The Mac's network owner asks the server over the
sealed device channel (`attach_open`), the server checks the permission and
connects to the agent's own socket, and both sides carry that socket's bytes
in `attach_data` requests (compressed, about 200 ms batches, paced under the
relay's per-device frame budget, with sequence numbers so completed retries
are acknowledged once). If cancellation or a drain timeout leaves it uncertain
whether a socket write completed, the receiver retires that channel instead of
replaying the frame into the stream. The secure
transport completes an in-flight data request before serving another request,
but gives other secure operations priority over queued attach data. Each
channel's frames remain ordered. The Mac hands the engine a one-shot private
socket that it attaches on like any local agent's. Rules on the server: a member device, by trust as above, never a
stranger, at most four open agents per device. The server asks these rules
again while an agent stays open: a `/connect` command that withdraws it
(`trust manual`, a `deny` of that agent under `trust agents`, `revoke`) closes
the local channel and waits for its blocked output send to stop before the
command completes. The peer-close notice is best effort. Bytes already
submitted to the network before withdrawal may still arrive; they cannot be
recalled. If the owner observes a permission being withdrawn and it is then
restored while a frame or open is waiting, that old operation remains withdrawn;
a permitted connection can be opened again. For rule changes outside a
`/connect` command, the owner checks on input delivery, after pacing, after
securing the peer session, and immediately
before each relay or direct-peer network write; an idle channel checks at
least every five seconds. A device enforces its own rules once it learns a
change; an offline peer cannot enforce changes it has not yet received.

## 6. Commands: keep, rename, remove

Shown in the palette and in `/connect help`:

| Command | Does | From Codex |
|---|---|---|
| `/connect` | The screen: network, this device, join code, requests, online agents. With no network, joins kollabor.ai. | fold of bare `/connect`, `enroll`, `offer`, `requests`, `status`, `peers`, `agents`, `networks` |
| `/connect <domain>` | Join another directory | kept |
| `/connect code` | Show a join code alone on a private screen (small terminals); it never reaches scrollback or logs | renamed from `offer` |
| `/connect accept <device>`, `reject <device>` | Decide a join request by name | kept; argument was a 32-hex receipt |
| `/connect status` | Text: networks, this device, contact route, online `agent@device`, trust | kept, output redesigned |
| `/connect name <name>` | Name this device | new |
| `/connect trust open\|agents\|manual` | Trust level for this network | new |
| `/connect knock <route> "text"` | Ring a stranger's contact route; redials for an hour while it hears `unavailable` | renamed from `contact` |
| `/connect knocks [everyone\|contacts\|nobody] [for <time>]` | The knock screen: ringing, missed, blocked, contacts. With an argument, who may knock | renamed from `contacts` |
| `/connect expect <route>`, `block <route>`, `unblock <route>` | Put a route on the contact list (its first knock is accepted); refuse or allow a route's knocks | new |
| `/connect allow <device> <agent>`, `deny <device> [agent]` | Under `agents` trust or for accepted strangers; under `open` they say they have no effect | kept; argument was a 64-hex key |
| `/connect revoke <device>` | Remove a device or peer | kept; argument was a 64-hex key |
| `/connect share <device>` | Share this computer's ChatGPT login with a device on the network (section 9) | new |
| `/connect leave [domain]` | Disconnect, forget the network and stop reconnecting; the device can then join another by code | renamed from `disconnect` |
| `/connect help [all]` | This list; `all` adds the manual-trust and reset commands | kept |

`/connect help all` only:

| Command | Only when | From Codex |
|---|---|---|
| `/connect authorize <agent@device> "text"`, `send`, `withdraw <number>`, `answer <number> "text"` | trust is `manual` | kept; argument was a 32-hex id |
| `/connect task <agent@device> <number>`, `cancel <agent@device> <number>` | trust is `manual` | kept; argument was a 32-hex id |
| `/connect rotate` | after a lost device | kept |

Under `manual` trust a human never types or reads a 32-hex id. `authorize` and
`send` print `request 3`; `withdraw 3`, `task <agent@device> 3` and `cancel
<agent@device> 3` take it. A remote question shows its sender as `agent@device`
and ends with `(answer with /connect answer 4 <text>)`; `answer 4 "text"` takes
it. Numbers count up per network (one count for requests and questions), stay
the same while the item lives and are never reused; the newest 2048 stay
resolvable. A number the network never issued, or one of the other kind, is
refused (`no request numbered 9 on this network`), as is anything that is not a
number. The real ids stay inside: the model still gets them in its exact
`hub_msg` arguments (section 7). A manual-trust relay event shows `agent@device`
as its sender on a screen, never a `relay:` address.

Removed, with the message the router prints for one release:

| Removed | Message |
|---|---|
| `enroll` | `use /connect` |
| `offer` | `use /connect code` |
| `requests`, `peers`, `agents`, `networks` | `use /connect or /connect status` |
| `approve`, `ping` | `accepting a device approves it; presence is on /connect` |
| `contact-point` | `your contact route is in /connect status` |
| `contact`, `contacts` | `use /connect knock, /connect knocks` |
| `invite`, `join` | `file pairing is gone; use a join code` |
| `disconnect` | `use /connect leave` |
| `grants` | `use /connect status` |

Count: 29 today. 14 kept (7 shown, 7 advanced), 4 renamed, 11 removed, 6 new
(`name`, `trust`, `share` from milestone 5, and `expect`, `block`, `unblock`
for knocks). 24 subcommands after, 17 of them shown. The `kollab --hub`
CLI gains `status` rows and `msg` targets for remote agents; it gains no
`--connect` family.

## 7. What the agent gets

The hub plugin already injects a "hub context" block as the first system
message every turn (`_inject_roster_context`, `plugins/hub/plugin.py`). It
gains the network line, this device's name, and remote agents in the same
list:

```
--- hub context ---
you are "lapis" on the kollabor hub.
network: laptop-kollab-net via kollabor.ai (trust: open)
this device: laptop-kollab
active agents:
  koordinator (coordinator) - idle
  infra@home-server - idle
  ops@home-server - working: rotating logs (3m)
offline devices: laptop-kollab
Only contact other agents when directed by the human or an authorized task.
to message an agent, ALWAYS use this exact format:
<hub_msg to="identity">your message</hub_msg>
remote agents use the same tag with their full name:
<hub_msg to="infra@home-server">your message</hub_msg>
a remote agent runs your message with its own tools on its own machine
and answers with the same tag.
```

Under `open` and `agents` there are no relay-specific lines. Under `manual`
the Codex lines stay: contact grants with exact `hub_msg` arguments, the
active-task envelope, one question, human-supplied answers, no tools in
relay-event turns.

The `<trender type="hub_roster" />` and `hub_peers` tags render the same
merged list. `bundles/agents/_base/sections/protocols/communication.md` gets
one paragraph: remote agents look like `agent@device`, the tag is the same,
the receiving machine's permissions apply, and peer content is untrusted task
data.

Tools. No new tool names. XML tag and native tool go through one handler each:

| Tool | Today | After |
|---|---|---|
| `hub_msg to= message=` | local name, or `relay:` address with a human grant | `to` accepts `agent@device`. Under `open`/`agents` the runtime delivers it as a hub message. Under `manual` the Codex `kind`/`thread_id`/grant rules apply. |
| `hub_agents`, `hub_status` | local roster | plus remote agents as `agent@device`, device online state, current task, offline devices |
| `hub_broadcast` | all local agents | local by default; `scope="network"` reaches every reachable agent on the network under `open`, never an accepted stranger's |
| `hub_cron_add`, `hub_cron_list`, `hub_cron_delete` | local reminders | the reminder message may target `agent@device` |
| `hub_capture`, `hub_spawn`, `hub_stop`, `hub_restart` | local | stay local; a remote target returns `not allowed on a remote device; ask <agent@device> to do it` |
| task, scratchpad, vault, state tags | local | unchanged |

Human only, never tools, never in the model's reach: join, code, accept,
reject, trust, name, knock, knocks, expect, block, unblock, allow, deny,
revoke, rotate, leave. An agent
cannot enrol a device or widen trust.

Receiving side, `open` and `agents`: a remote message is a normal hub turn for
the named agent, with its own tools under its own workspace permissions. It
answers with `hub_msg` like a local agent. Peer content is untrusted task
data; secrets and permission overrides are refused as they are locally.

What the sender is told. The `hub_msg` result for an `agent@device` reports what
the network did, never local presence: `sent to <agent@device>` when the network
took it, plus, for a new request, that the reply arrives by itself as a hub message
and the agent should end its turn unless it has other local work (no status check,
no capture, no second message); an answer on a request the agent received stays
plain `sent to <agent@device>`; `unknown agent@device: run /connect status to see who is online` when
the roster does not list it; the receiving device's own reason when it refuses;
`not sent again: ...` for an identical resend within two minutes on the same
thread. It never says a rostered peer is offline, so the model has no reason to
resend.

Which request a reply answers. The message's thread id travels in the relay
payload. A reply belongs to the request that woke the turn that sends it: when a
delivered request starts an agent turn, the runtime binds that request to the
turn, and every `hub_msg` from the turn to the requester goes on that request's
thread (the model never sees or types a thread id). The request stays open until
the turn ends, so an interim message ("on it") and the answer both land on its
thread. The relay hands the model one request at a time, in arrival order, so a
turn never holds two and two overlapping requests from one requester never cross.
The request's wake header tells the model the requester is waiting and to reply
once, even to a greeting: only a pure acknowledgement starts no turn, so a model
that stays silent leaves the sender looking at nothing.
A turn that ends without failing and sent nothing on the thread has its final assistant text sent as the reply first (hub XML and thinking stripped, at most 16000 bytes), so a plain-text answer is never lost and the frame counts it.
When the turn ends the runtime, never the model, sends the requester an
end-of-turn frame on the thread: how many replies the turn sent and whether it
failed. No screen shows the frame and no model receives it. `kollab --hub msg`
prints every message on its own request's thread as it arrives, in order, and
exits 0 once the frame arrives and every reply it counts has come; it exits 1
when the turn failed (the far agent's own words, cleaned of control
characters, print as its reply; the error line is `<handle> reported that its
turn failed`), and after its 600 s wait with `no reply
from <agent@device> within 600 s` (or `did not finish within 600 s` if replies
had come). A request that starts no turn (an acknowledgement) ends at once
with no reply. An older, later or duplicate answer from the same agent is never
printed as the answer to a newer request, and a reply to a shell request does
not wake the asking agent's model.

## 8. The join code

Today: `K1-<32 hex offer id>-XXXX-XXXX-XXXX-XXXX-XXXX`, 60 characters, and the
offer id is inside the code. Remnant.

After: 8 characters from the same alphabet (`0-9 A-Z` without `I L O U`),
shown as `XXXX-XXXX`, typed in either case, dash optional. One device, five
minutes, single use.

How it stays secure with 40 bits:

- The joining device derives two values from the code: a lookup tag
  `scrypt(code, salt=sha256(lookup-domain || canonical relay origin))`, using
  the verifier's work parameters, and the verifier
  `scrypt(code, salt=offer id)` as today. The relay stores hashes of both,
  never the code. The lookup tag finds the offer; the verifier proves it.
- The relay burns an offer after 5 failed proofs from any source. A failed
  lookup names no offer, so lookups are bounded by the per-source rate limit
  and the 2^40 tag space inside the five-minute window.
- The issuing human sees the joining device's ID on the accept line
  and accepts by hand. A guessed code still needs a human to press `a`.
- The code never enters a command, chat, or a log; the private form keeps
  that guarantee. `/connect code` shows it on a private screen only. The
  command guard and the log redaction recognize the code as shown,
  `XXXX-XXXX` in upper case; the private form also accepts lower case and no
  dash.
- `K1-…` codes are not accepted by 0.11.0. Nobody but Marco ran 0.10.x, so
  there is no upgrade window to protect: upgrade every machine, then issue a
  new code. Code that parses, prints, guards or redacts the K1 form is a
  remnant and gets deleted, not kept behind a flag.
- The network secret and device keys are as today; the short code only opens
  the door once.

## 9. The sealed config

- Primary: the device that issued the join code. A device takes config only
  from the device whose code it joined with, so a network with one issuer has
  one primary. In a chain (A issues to B, B issues to C) B is C's primary and
  passes on what A sent it. A stranger accepted from a knock (Story 5) is never
  sent config. `/connect trust` and this are the network's only settings.
- Synced: global `~/.kollab/config.json` overrides (loadouts, models, profiles),
  MCP servers, API keys, `agents/`, `skills/`. A key that lives only in the
  primary's OS keyring is read from it and sent. The device stores it in its own
  `~/.kollab/config.json`, mode 0600. Every bundle is signed by the primary and
  sealed to the receiving device's key, and travels over the network's secure
  conversation path: the directory carries ciphertext and never reads it.
- Not synced:
  - OAuth logins. They are never part of a bundle. A ChatGPT login travels only
    when a person shares it, by its own rule, "The shared login" below.
  - Project `.kollab/`, vaults, conversations, scratchpads.
  - Machine-local settings, which a secondary also refuses from its primary:
    `kollabor.updates`, `kollabor.permissions` (approval mode), `plugins.hub`,
    `plugins.voice`, version stamps.
  - Symlinks and caches. A file over 512 KiB (30 KB compressed), and anything
    past 1500 files or 64 MiB in all, is skipped and counted.
- Primary wins. The secondary sets every key the primary sends, keeps its own
  keys the primary does not send, and deletes a key or file the primary
  dropped. It records what it manages in `~/.kollab/private/managed-config.json`.
- A write never follows a link. A path check races: a process of the same user
  can swap a folder for a symlink between the check and the write. So the
  secondary checks nothing by path. It opens `agents/` or `skills/` (the user
  may link that folder itself), or `~/.kollab` for `config.json` and
  `mcp/mcp_settings.json`, then each folder below it without following links,
  by descriptor. It writes a temp file in the last folder and renames it into
  place, so a link anywhere on the way is refused as `unsafe` at the moment of
  use. Deleting a dropped file works the same way, and so does the primary's
  read of a file for the manifest, so a file swapped for a link never travels.
  A `config.json` or `mcp_settings.json` that is itself a link is refused too
  (before, the link was replaced by a plain file).
- An MCP server whose command is not installed on a secondary (a bare name
  `shutil.which` cannot find, or a path that is missing or not executable) is
  skipped: it is never written and a local server of the same name stays. The
  secondary shows one line, `Skipped MCP servers not installed here: a, b`, once
  per distinct set; a server the primary switched off (`"enabled": false`) is
  skipped without being named. URL servers have no command and always sync.
- That skip is availability, not a sandbox: a synced server's command, args and
  env run on the secondary as this user, the moment the bundle lands. Joining a
  network means trusting its primary to run what it sends; `/connect revoke` is
  the remedy, and in a chain (A issues to B, B issues to C) B is C's primary.
- Several workspaces on one machine share the one managed-config record: the
  latest join takes it. A workspace whose primary is then refused shows one
  line, `Settings sync is off in this workspace: another workspace on this
  machine joined a different network last.`, once, instead of failing silently.
- On a secondary, `/config` shows each synced key as a read-only line
  `<label>: <value>   managed by <primary>`; a secret shows as `set`. The
  Loadout and Model rows lead LLM Settings on every device. They are read-only
  everywhere (change the loadout with `/llm`); on a secondary they name the
  primary. `/llm` on a secondary still switches locally until the primary next
  changes something or the device reconnects.
- Accepting a device prints `sealed config queued: settings, agents, skills,
  mcp, api keys`. The joined device's Connect screen gets a
  `config` row, `received from <primary>   managed by <primary> in /config`,
  once the first bundle has landed (Story 1).
- When: on accept, on every change on the primary while the device is online
  (the primary looks every 10 seconds; a loadout switch is one small request),
  and on reconnect. A failed push retries after 10 seconds, doubling up to 5
  minutes. The running app follows settings and MCP servers at once; agents and
  skills are read the next time they are used. Each bundle carries a revision:
  a device holding a newer one answers `stale` and the primary raises its own.
- The first bundle. A device that has not received one has no managed-config
  record to compare a revision with, so a bundle its primary signed earlier
  (good for 24 hours) could be replayed onto it before the first real one. The
  join decision therefore carries the primary's config revision as `config_revision`,
  and `config_digest` once the primary has stamped a snapshot: two optional
  fields under the owner signature, which already covers a decision exactly as
  sent. The device keeps them as the join floor in
  `~/.kollab/private/join-floor.json` (0600, naming the primary) and answers
  `stale` to a first bundle below that revision, or at it with another digest.
  The floor is the lowest revision the primary's next bundle can carry, so the
  real first bundle always applies; it writes the managed-config record and
  removes the floor. A primary from before this sends neither field and the
  device behaves as it did. A floor another primary left is ignored, and like the
  record it is machine-global. The device checks the fields before keeping them:
  a revision that is an integer from 0 to 2^53 - 1 and a digest of 64 lowercase
  hex characters, or no digest. Anything else is logged as a warning and no floor
  is kept; the join never fails over it. The floor is written like every other
  sync file (never through a link, 0600 in the 0700 `private` folder) and is
  deleted when the first real bundle lands, after which the managed-config record
  governs. The join request carries no version or capability signal, so the two
  fields go to every joiner. A device from before 0.13.0 rejects extra decision
  fields (`agent-public-beacon.md`, Versioning) and must upgrade before it joins
  a primary on this release.
- Leaving. `/connect leave` on a secondary keeps the received values as its own
  and stops managing them. `/connect revoke <device>` on the primary ends the
  updates to that device; revoking the primary on a secondary does the same
  from that side. `/connect rotate` empties the list of devices the primary
  updates, so they join again. Revoking never revokes a key at the provider.
- A network joined before this milestone has no recipients: join once more.

### The shared login (milestone 5)

Decided by Marco on 2026-10-06 and hardened by an adversarial review the same
day. Built in issue #3085, which replaced "every device holding a login for the
same account takes part" with a list that a person starts: under the first rule
a member could claim the account id and be sent the login. This subsection is
the explicit sharing policy that `agent-device-pairing.md` requires before a
login leaves a device.

Why it needs its own rule. The ChatGPT access token is a bearer token, about
240 hours, not tied to a machine; OpenAI's own Codex docs copy `auth.json` to a
second machine. The refresh token is single-use: every refresh returns a new
pair and kills the old refresh token, and refreshing with a dead one fails with
`refresh_token_reused`. Agents on one machine share the login by reading one
file. Devices on a network can do the same if exactly one of them refreshes
and the rest take its result.

Who gets it:

- A human shares it. `s` on a join request (`home-server wants to join
  device ID abcd…ef01   [a]ccept [s]hare login [r]eject`) accepts the device
  and shares the login; `/connect share <device>` shares it with a device
  already on the network; `a` accepts without it. Never by vouch, link or
  knock, and never with a stranger accepted from one (Story 5). In a company
  network (Story 6) nobody gets a colleague's login unless that colleague
  shares it.
- Identity is the access token's `chatgpt_account_user_id` claim: one person
  in one ChatGPT account (a Team workspace's members share
  `chatgpt_account_id`, not this). Never a label or a fallback; a token
  without the claim is refused. The claim is read, not proven: a member can
  make up a token with any account id, so holding an id never earns a login.
- The list: a person's `s` or `/connect share` puts a device on it, and every
  record carries it, sealed, from device to device. Only a sealed record adds a
  device; an answer never does. A list has at most 32 devices; one that left
  the network counts until a person revokes it. Two devices that each ran
  `/login` for the same account do not share until a person shares.
- Where a login may go. One that came from the list may go to the whole list.
  One a person made on this device (`/login`) goes to the devices picked on this
  device; it goes to the rest of the list only when OpenAI has served or
  refreshed a login that came from it, which proves the list holds the account.
  Without this rule a member could put a made-up login on a device and wait
  there for the real one.
- Holders: the listed devices that answered with a version. A listed device with
  sharing off, or logged out, answers `off` and is not a holder.
- Only the network a computer connects to first shares its login. A second
  network on the same computer neither sends, takes nor drops it.
- Only a person shares: the command and the join decision refuse a caller that
  is an agent's tool shell, as `/connect revoke` does.

What travels, and where it lives:

- The ChatGPT login in `~/.kollab/oauth/openai.json`: access token, refresh
  token, account id, expiry. Profile-scoped logins under `~/.kollab/private/`
  and any other provider's OAuth never travel; a new OAuth provider joins only
  when this section names it.
- The file is per machine, so one process per machine shares it: the network
  connection owner of the first workspace that shares it writes `shared_by:
  <device key>` into the file when a person shares or a record lands, and never
  before. A workspace whose file is shared by another
  device takes no records, answers `off`, and says once `The ChatGPT login on
  this computer is shared by another network.` Every writer keeps `shared_by`; it
  is dropped when no listed device is left on the network, and on leave or
  rotate.
- A process that reads a login marked shared never refreshes it, on demand or
  after a 401; it re-reads the file. The sharer re-reads the file every 10
  seconds and shares a newer login another process wrote (a `/login` in
  another folder). A login not marked shared keeps today's 5-minute refresh.
- Every write of the file (refresh, `/login`, `kollab --login`, logout, an
  arriving record) holds `~/.kollab/oauth/openai.lock` and replaces the file
  atomically (temp file and `os.replace`). A refresh holds the lock from its
  re-read to its write and uses a newer login it finds there instead. This
  part ships before milestone 5: two hub agents on one machine can spend the
  same refresh token today.
- How: one login record, signed by the sending device and sealed to the
  receiving device's key, over the network's secure conversation path (a new
  method on it); the directory carries ciphertext. Three messages: the version
  question (saying whether the asker is about to refresh), its answer
  (identity, version and the list's digest, or `off`), and the record (tokens,
  maker, list). A record is under 8 KiB. No pane, log, event, tool result,
  model request, history, attach or daemon reply, or `/config` row shows a
  token; screens say `chatgpt login` and a device name.
- When: on a share, or as soon as a device shared with while joining is on the
  network; after every refresh or `/login`, to every listed device it can
  reach; and on every reconnect, when they compare versions and the older side
  takes the newer record. A failed send retries like the sealed
  config: 10 seconds, doubling to 5 minutes. A login that lands takes the path
  of a bundle that changed profiles: the ChatGPT profile registers and the
  synced loadout is applied again. Every process re-reads the file when its
  mtime changes.

Which record wins:

- Within one identity the version is the access token's `iat`; a tie goes to
  the larger SHA-256 of the access token. Time left is read from the token's
  `exp`, never from the file's `expires_at`, which the refreshing device's
  clock wrote. Device clocks must agree within 10 minutes.
- A record is refused when its access token is not a well-formed JWT, lacks
  the identity claim, has an `iat` more than 10 minutes ahead, an `exp` not
  after its `iat`, or more than 30 days between them. An older or replayed
  record is ignored.
- A device with no login takes a record from any device of its network that it
  trusts at the `open` level, and says which one: `The ChatGPT login arrived from
  <device>.` The person who shares picks the receiver; the receiver is not asked,
  because on `open` a member can already open its agents and approve their tools.
  On `agents` or `manual` it takes a first login only from its own primary. A
  device that already shares a login takes a newer record only from a device on
  its list.
- A device keeps the login a record replaced until the new access token has
  served one request. If OpenAI rejects the new one, the device goes back and
  ignores that version. A `/login` made on the device is never undone.
- A device whose own `/login` for the same identity is newer than the shared one
  keeps it; the person who shared is told so.
- A device takes a record for another identity only from its own primary, and
  only when its current login came from the network; that record wins
  whatever its version. So `/login` with another account on a primary moves
  the secondaries it shared with, and no other member can point a device at an
  account of its own.
- A device whose own `/login` is for another identity keeps it, shares nothing,
  and says once: `This computer is logged in to a different ChatGPT account. It
  keeps its own login and does not share the network's.`

Who refreshes:

- The refresher is the device that made the newest record, by its last
  refresh or its `/login`; `/login` on any holder makes that device the
  refresher. The window W is a tenth of the token's lifetime, from its `iat`
  and `exp` (24 hours today). Nothing refreshes a shared login with more than
  W left, and nothing refreshes it on demand.
- With less than W left, the refresher refreshes while its directory or mesh
  link is up. First it asks every holder it can reach and waits up to 10
  seconds. An answer with a newer version makes it wait up to 60 seconds for
  that record instead; after that the answer stops nothing. With no answer at
  all it refreshes only if every other holder is off the roster; a holder on
  the roster that does not answer blocks it, and it asks again every 10
  minutes.
- Fallback for a refresher that is gone: with less than W/2 left, the
  refresher off the roster (or answering `none`) since W began, and this
  device online that whole time, the online holder with the smallest device
  key takes the same steps and becomes the refresher.
- A device whose link was down at any time after W began refreshes only after
  a holder answered. This stops a returning refresher from spending a token
  the fallback already spent.
- A device about to refresh that learns, from a question or an answer, that a
  device with a smaller key is about to refresh holds off for 60 seconds.
- Refused means HTTP 400 or 401 whose `error` field (read alone, never
  logged) is `refresh_token_reused`, `invalid_grant` or
  `refresh_token_expired`: another device already refreshed or the login was
  ended, so the device asks every holder for a newer record. Anything else is
  no answer: it retries with the same refresh token after 60 seconds, then
  every 10 minutes while the access token works.
- A device whose own access token OpenAI rejects, with no newer record from
  any holder, shows `ChatGPT login was signed out. Sign in on any device
  (/login, or Settings > Providers); the others pick it up.` A device whose access token expired with no holder
  answering shows `ChatGPT login expired and no device on <network> answered.
  Sign in here (/login, or Settings > Providers), or bring another device online.` Its agents wait for a
  record or a `/login`.

Off, logout, leave, revoke:

- `plugins.hub.login_sync_enabled` (default `true`; machine-local like the rest
  of `plugins.hub`) turns sharing off on one machine: it neither sends nor
  takes the login, and its own `/login` stays its own. Only `/config` changes
  it.
- `/login logout` removes the login on this computer and writes
  `~/.kollab/oauth/openai.off`, so no record refills it; `/login` here removes
  only that marker. It says: `Logged out on this computer. The other devices
  keep the ChatGPT login; to end it everywhere, log out of all devices at
  chatgpt.com.` The second sentence shows only for a shared login.
- `/connect leave` by a holder first asks the holders it can reach whether they
  still have the login, then drops its copy unless it is the only holder (a
  device that was sent the login and never answered counts as one):
  `Left <network>. The ChatGPT login stays with the network; sign in here for
  one of your own (/login, or Settings > Providers).`
- `/connect revoke <device>` of a holder, and `/connect rotate`, stop sending
  the login and end with: `<device> still holds the ChatGPT login. Sign in here
  again (/login, or Settings > Providers) to move <network> to a new one. If <device> was lost or stolen, first
  log out of all devices at chatgpt.com.` The new login starts a new token
  chain that every holder takes; the old holder can only spend its own copy.
  Revoking never revokes the login at OpenAI. A device that was sent the login
  and never answered is named too: `<device> may still hold the ChatGPT login.`

Screens. Notices name both ways to sign in, because the web, desktop and phone
screens show them too:

- The join request line has `[s]hare login`; the web's Access tab has `Accept and
  Share ChatGPT Login`. After `a`, the accept line (Story 1 and the accept
  bullet above) is `sealed config queued: settings, agents, skills, mcp, api
  keys`; after `s` it adds `chatgpt login queued for <device>`. With no login to
  share, `s` accepts nobody and says why. A device that turns the login down
  after it joined (sharing off, logged out, or another account) is named in a
  notice with the reason.
- The web's Access tab shares with a device that already joined: `Share ChatGPT
  Login`, a device, `Apply`.
- Story 1's line under the joined line says a login comes along only when a
  person shares it. `The ChatGPT login arrived from <device>.` follows when it
  lands.
- The Connect screen's `login` row, in the terminal and in web Settings >
  Network (`kollabor/panels/connect.py`): `chatgpt (shared)`, `chatgpt, this
  computer only`, `chatgpt, shared by another network`, or `none`. A window that
  only reads the network shows no row.
- `/login status`: `chatgpt: shared, refreshed by <device>` in place of
  "expired (will auto-refresh on next use)".

Known limits, so nobody claims more:

- Two holders that cannot reach each other but both reach OpenAI can both
  refresh. One is then signed out, and every holder is if OpenAI ends the
  whole login on reuse, which has not been measured. Recovery is one `/login`
  on any holder.
- A refresh OpenAI processed but whose answer was lost (lid closed, Wi-Fi
  gone) spends the token with nobody holding the new pair: the holders are
  signed out until a `/login`.
- Every holder has a refresh token. A stolen holder is a working login until
  "log out of all devices" at chatgpt.com, and any holder can sign every
  holder out. Share only with devices you would hand your laptop to.
- W follows the token's own lifetime, so a change at OpenAI moves the window
  with it; a refusal ends in the signed-out line.

## 10. The mesh (#99)

Shipped in milestone 3 (`feac607`, from `e02e761` on branch `mesh-direct-bootstrap`).
Devices of one network that can reach each other directly talk without the
directory, and a device forwards for the ones that cannot. The roster shows the same
names either way and no command changed.

- **Direct first, relay second.** A device with a TLS endpoint signs a short-lived
  locator: its endpoint address, the session it runs under, both keys. Approved
  devices learn it from LAN discovery (a multicast datagram, when scanning is on). A
  message goes over the direct endpoint while the locator is live, and takes the relay
  path when the direct dial is refused, times out or answers garbage. Signed records
  and links spread by gossip through the peer exchange.
- **Forwarding.** B carries opaque frames for A and C. A seals to C end to end, so B
  never reads the text, and C applies its own trust to A exactly as through the
  directory. B forwards only along a signed route whose links allow it, only while its
  own switch is on, and it bounds what it carries for others: 120 frames a minute per
  peer, 600 in total, 16 at once. A frame delivered to B itself is not counted.
- **A device with no relay.** A device that is not registered with the relay runs under
  a per-process direct session that its locator or its signed record names. Two devices
  on one host work the same way: a discovery datagram from this host's own interface
  address is accepted (a cloud host's address is public); any other public source is not.
  Loopback (`127.0.0.0/8`, `::1`, also as `::ffff:127.x`) and link-local addresses are
  never dialed, whoever signed the locator: an endpoint naming one points the dialing
  device at its own services. Two devices on one host advertise the host's own address.
- **Endpoint names.** A locator vouches for its endpoint name only when an approved
  device's relay key signed it. The local registry can only deny: a name it holds under
  another key, or rejected, is never admitted. When two members claim one name with
  different keys, the member approved first keeps it, even while its locator has
  expired: the name is unreachable until that member is back and never moves to a later
  claimant. A claim is the last name a member signed, kept in the locator store (one row
  per member, never more rows than approvals). Revoking the member deletes its claim and
  the next member to claim the name takes it. "First" is the order of this device's own
  approvals, so a member revoked and approved again counts from its new approval, and an
  accepted stranger is not a member and claims nothing. A device admitted this way
  reaches the peer carrier (`peer_forward`, `peer_secure`) and nothing else: no Hub
  message, no ping.
- **Strangers** (Story 5) get no mesh records, links or forwarding, on the relay path
  and on the direct endpoint.
- **On by default, two off switches.** `plugins.hub.peer_direct_enabled` and
  `plugins.hub.peer_forward_enabled` both default to `true`. Neither opens a socket: the
  TLS endpoint (`endpoint_enabled`), LAN discovery (`peer_discovery_scan_enabled`,
  `peer_discovery_advertise_enabled`) and private addresses
  (`peer_allow_private_network`) stay off until set. A device without an endpoint
  identity keeps direct links off. A route needs forwarding on at every device on it,
  the two ends included, which is why every device defaults on.

Members: the mesh needs every device on a route to approve every other, so devices
spread approval (section 4, Members). A network of three or more routes once the
signed member lists have crossed. A designation two members claim stays with the one
approved first (Endpoint names, above).

Proof: `tests/unit/test_mesh_network.py` (three real bridges, A and B on one wire, C on
none) covers the route, the sealing, C's own trust, the session invariant, the limits,
the defaults, both switches and the locator pin. `tests/live/m3/` proves it on installed
packages: A (Mac) -> B (server) -> C (a second device on server with no relay,
reachable only through B), clean transcript. Written, not yet run live; the run order
and how C is made relay-less are in `tests/live/m3/README.md`.

## 11. Self-hosting a directory

`kollab relay serve --domain <domain>` is the whole setup (Story 6). One process
runs the relay, keeps the signed discovery document published and serves it as
the key file, all on one local port. What stays with the operator is one
`_agent.<domain>` TXT record and a TLS proxy for the service routes; the command
prints both. Operator detail is in
[kollabor-ai-discovery-publication.md](../operations/kollabor-ai-discovery-publication.md).

- **State.** `~/.kollab/relay/<domain>` (`--state-dir` moves it): the signing key
  (mode 0600, in a 0700 directory) and the revision counter, one process per
  directory. This is the published identity. Restarts reuse it; lose it and every
  device that pinned the old key refuses the new one, so it gets backed up. A
  directory that runs the standalone publisher today is adopted as it is.
- **What it prints.** The TXT record value and the service routes (key file, health,
  websocket, `enrollment/*`, and the PhoneLink browser/socket routes); knocks ride the websocket. `--print nginx|caddy` prints that
  proxy config and `--print systemd` a unit that runs the same command as the
  same user on the same state directory. `--install` writes that unit (sudo when
  not root), enables and starts it, after creating the state directory the unit
  is confined to; `--uninstall` removes it. Without them nothing is written.
- **Client addresses.** A proxy on the same machine is trusted for `X-Real-IP`, so
  per-address limits see the client and not the proxy. Over loopback any local
  process can send that header too; on a shared host give the proxy a unix socket
  instead (`--unix-socket <path> --unix-socket-group <proxy group>`): only that
  user and group can open it, and `X-Real-IP` is trusted there. A proxy elsewhere
  needs `--trusted-proxy <ip>`. The relay allows 64 connections per address (a
  team behind one office address); `--max-connections-per-source` changes it and
  `--print nginx` caps the same number with `limit_conn`.
- **Backend.** One worker on the in-memory backend. The managed Valkey sidecar
  never persisted either: a join code that is waiting at a restart ends, a knock
  is never on the directory to lose, and everything else is rebuilt as devices
  reconnect. Several workers or hosts keep
  `kollab relay run --config`, which is what kollabor.ai runs; it and the bare
  worker `kollab relay serve --origin` are unchanged.

## 12. Milestones and the proof bar

1. **Simple flow, 0.11.0.** Sections 4 to 8. Proven as a user on installed
   packages on the Mac and server: Story 1, Story 2 and Story 3 exactly as
   written, transcript clean on both sides, at 80 and 120 columns.
2. **Sealed config sync.** Section 9. Story 8. Proven on the Mac and server
   from installed packages, on the network the milestone 1 proof joins: the Mac
   switches its loadout and, within 60 seconds, `/config` on the server shows
   the same loadout marked `managed by <mac device>`; the API key exists on
   the server (same digest, mode 0600); no pane and no log on either host shows
   a key; the server's OAuth login and vaults are untouched; a skill made and
   deleted on the Mac appears and disappears on the server (`tests/live/m2`).
3. **Mesh.** Section 10.
4. **One-command self-host.** Section 11. Proven on selfhost.kollabor.ai
   (server) with the one command in place of the relay, the publisher and the
   static server: two devices join a network on that domain and exchange a
   message, a restart of the command keeps the published key and both devices
   come back, and nothing touches kollabor.ai (`tests/live/m4`).
5. **Shared login.** Section 9, "The shared login". Proven on three machines
   from installed packages (`tests/live/m5`: containers, called Mac, server
   and third below, with a stand-in for OpenAI whose refresh tokens work once)
   and the test-only `KOLLAB_LOGIN_LIFETIME_SECONDS` (a token counts as
   expiring at its `iat` plus this; W is a tenth of it):
   - `s` at accept and `/connect share`: the server, with no login of its own,
     runs a ChatGPT turn within 60 seconds, holding the same login digest at
     mode 0600; `a` alone shares nothing.
   - Exactly one refresh request per window, and every holder on the new
     version within 60 seconds.
   - Mac stopped: the fallback refreshes once, and the returning Mac takes its
     record without refreshing.
   - Directory stopped through the window: no refresh while it is down,
     exactly one after it returns.
   - The Mac comes back with an expired login while the others are
     unreachable: no refresh, and the one line.
   - Revoke an offline holder, then `/login` on the Mac: no sign-out over the
     next two windows.
   - Logout survives the next record, leave drops the copy, and a device
     logged in as another identity keeps its login and shares nothing.
   - Two processes forced to refresh at once on one machine make one refresh
     request.
   - No pane, log, conversation or other file on any machine or the relay holds
     a token, apart from the login files.

   Not proven yet: a holder reached only through the mesh, and OpenAI itself.
   Once, on a separate `/login` chain, reuse a spent refresh token and record
   whether the newer pair still refreshes. The answer goes into Known limits.

6. **Knocks as calls.** Story 5. Proven on the Mac and server from installed
   packages (`tests/live/m6`): a knock rings and is accepted; an offline device
   answers `unavailable` at once and the redial reaches it when it comes back
   within the hour; a knock left to ring out lands in Missed, the twenty-first
   goes unanswered, and `[k]` knocks back; a reject and a block ring out on the
   knocker's side like an unanswered knock; block, `contacts`, `nobody` with
   `for`, and an expected route accepted without asking; the same rows under
   Settings → Network → Knocks in the web UI. The relay's process memory stays flat
   through a load run of 2,000 knocks a second for 10 minutes against a test
   directory, reported with the artifact hash, workers, offered and completed
   knocks, latency and errors.

"Proven" means the live run, not unit tests. Every milestone updates this
document before it merges.

## 13. Rules for agents working on this

- This document wins. Update it in the same PR as any behaviour change.
- The remnant rule in section 1. If a name, tag, doc or code path is not here,
  it is not valid. Ask Marco before extending it.
- Do not add a `/connect` subcommand, a hub tag, or a config key that is not
  in this document.
- Do not change how the local hub works. The network adopts hub rules; the
  hub does not adopt network rules.
- Keys, `relay:` addresses and receipts never appear in a screen a human
  reads. Names do.
- No PR, issue or release without Marco's word.
- Live proof on both machines before "done". A clean transcript is the bar.
- Commits reference an issue. No attribution footers.

## 14. Glossary

- **hub**: agents on one machine and workspace, open channel.
- **network**: a hub across machines, with a name, a directory and a trust level.
- **directory**: kollabor.ai or a self-hosted domain: signed key file, relay, enrollment mailbox and knock routing.
- **relay**: the directory's forwarder for machines that cannot reach each other directly. It sees sealed frames only.
- **device**: one folder's identity on a network, with a human name. A computer's folders group under it.
- **agent@device**: how any agent on the network is addressed.
- **join code**: `XXXX-XXXX`, one device, five minutes.
- **trust**: `open`, `agents`, `manual`, per network.
- **knock**: a call from outside the network: it rings an online device for 5 minutes, and the directory stores none.
- **missed knock**: a knock that rang out while the device was online; kept on that device, 20 at most.
- **contact list**: routes whose knocks ring under `contacts` and whose first knock is accepted (`/connect expect`).
- **link**: the directory's record that two device keys in different rooms each signed a consent to reach the other; how an accepted stranger's messages cross rooms.
- **primary**: the device whose config the network follows.
- **shared login**: the ChatGPT login a human shared with chosen devices; the device that made the newest record refreshes it (section 9).
- **holder**: a device holding the shared login for one identity.

## 15. Open, ask Marco

- The join-time key copy. Accepting a join still copies the issuer's active
  API-key profile once, as a private profile `kollab-<16 hex>` on the joining
  device (the milestone 1 provisioning path). The sealed config carries that
  key now, so the copy is redundant and a duplicate loadout can show on the
  joined device. Removing it touches the delegation store, the recovery
  journal and the challenge scope, so it stays until Marco says remove it.

- Story 1's no-network screen. Joining Marco's network by code needs a code
  field on a device with no network, so bare `/connect` there opens the code
  form (domain prefilled `kollabor.ai`, code first). To make "`/connect` joins
  kollabor.ai on its own" true for a first device, an empty code plus Enter
  starts a network on that domain. Marco confirms, or wants it automatic.

- Editing the network's name. The first device gives it `<first device name>-net`
  (section 4) and no command changes it: none of the thirteen does, and a
  fourteenth needs Marco's word. Options: `/connect name` takes a network form,
  or the name stays as the first device chose it.
- Whether observed remote messages should be shown dimmed on every device in
  large networks, or only on the two devices involved. Hub behaviour says
  everyone; kept until it hurts.
- Ring time under load. Marco asked for a ring time that shrinks with load,
  never under 10 to 20 seconds. The directory keeps nothing per knock, so load
  costs it bandwidth and connections, not memory; an overloaded directory
  answers `busy` and redials wait longer. The shrinking ring time comes back if
  `busy` shows up in practice.
- A reputation score for knockers. A device key costs nothing, so a score per
  key starts clean with every new key; a score per address block or per
  network would hold. Not built; after launch.
- Blocks and the contact list are per device. The sealed config (section 9)
  could carry them to every device on the network.

## 16. PhoneLink (Marco, 2026-10-20)

A phone opens the same Kollab app through the `/connect` directory. The person
opens **Settings > PhoneLink**, chooses **Link a Phone**, scans an expiring QR
with the phone camera, compares the pairing codes and approves on the computer.
The phone can bookmark the opened app in the same browser. The computer stays awake and
online. No WireGuard app, personal server, key entry or router changes belong
to the flow, and there is no manual WireGuard option.

A phone is an app controller, not a joined agent-network device. It gets an
isolated private room and its own identity, local approval, and revocation.
It is not enrolled for the agent network's sealed configuration sync. Provider
calls and tools run on the computer, without credential setup on the phone.
The same engine supplies the roster and
remote chats already available on the computer. Its tool permissions still
apply. Removing the phone closes its requests immediately; restarting the engine
retains its approved identity. See [PhoneLink](../features/phone-access.md).

One engine exclusively owns the device-wide phone state and live rooms. Other
engines refuse phone management until that owner closes; they cannot report a
revocation while a different engine continues serving the phone. Saved local
approval pins restore transport approval after an interrupted write or restart.
An already-running standby claims ownership on its next local PhoneLink API
request, including panel polling; phone reconnect alone does not activate it.

The existing directory serves the browser app and transports opaque requests.
Native-client origin rules stay in place; a dedicated same-origin browser entry
uses the existing registration, backplane and capacity controls. Phone content
has a fresh ephemeral session inside the authenticated relay envelope. No
public engine listener or arbitrary destination proxy is introduced. Pairing
and revoke APIs are local-only. No new `/connect` command is added.

The app checks the directory's PhoneLink capability before offering a QR. Source
implementation, isolated encrypted-channel tests, public directory activation,
and a real phone scan are separate proof gates. Self-hosting a directory keeps
using the existing `kollab relay serve`/`run` lifecycle and the same app bundle.

### Sealed push forwarding (#3535)

Registered room members may send a `push` frame with a 32-character hex `id`,
`platform` (`ios` or `android`), a platform push `token`, base64 `sealed`, and
hexadecimal `replace` collapse identifier. The relay answers with `push_result`
and the same ID: `sent`, `gone`, `limited`, `unavailable`, or `failed`. Invalid
frames receive `invalid_frame`. The status endpoint lists configured platforms
under `push`, in iOS then Android order. A computer sends these frames for each
of its phones that has notifications switched on (#3534).

Each worker permits at most 100 pending deliveries. Shared backend limits are
20 per room and 300 per address block per ten-minute bucket. Deliveries time out
after ten seconds; provider response waits do not block subsequent frames. The
relay does not retain push addresses or sealed payloads; it counts outcomes.

Relay operators can provide `KOLLAB_RELAY_APNS_KEY_FILE`,
`KOLLAB_RELAY_APNS_KEY_ID`, and `KOLLAB_RELAY_APNS_TEAM_ID` for Apple, and
`KOLLAB_RELAY_FCM_FILE` for Google. These name private signing key files and
identifiers, not values to send to clients. With no keys the status list is empty.
The Apple key must be P-256 and the Firebase service account must contain its RSA
private key, project ID, client email and HTTPS token URI. An invalid configured
file or missing Apple identifier prevents startup.
