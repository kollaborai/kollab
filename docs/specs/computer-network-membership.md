# Computer and folder network membership

Issue: #1844 (design source: #158 sections 4a and 6; related: #1663)  
Status: Approved and built: one-click join, wording, grouping under the computer  
Owner: Hub networking

## Problem

A computer is on a network, but a new folder on it is not. Open an agent in a
second folder and Settings > Network says "This computer is not on a network
yet" and offers only Start a New Network or Join With a Code. Joining means
making a code in the first folder and typing it into the second, on the same
machine, by the same person.

#158 settled the model: a device is a computer, a workspace is a folder, and a
folder on a networked computer should offer "Use this device's network" with no
code. Its slices built the device record (`~/.kollab/device/`), the workspace
layout (`~/.kollab/workspaces/<digest>/networks/<slug>/`), the device-owned
primary and the web UI's Network > Device > Workspace > Agent tree, but not the
join itself, and no hub fills the tree's workspace level. Evidence:

- `default_workspace_state_dir()` (`plugins/hub/relay_state.py`) gives a new
  folder blank state.
- The connect panel (`kollabor/panels/connect.py`) offers only `new_network`
  and `join` when the folder has no network.
- `network_aggregate.py` groups remote rows by `device` name and reads an
  optional `workspace` that no hub sends, so every folder of another computer
  shows as a separate device.
- The specs still said the folder is the device
  (`agent-network-simple-flow.md` section 3, `docs/architecture/agent-network.md`).

## Goal and non-goals

Goal:

1. A folder with no network joins its computer's network in one click, with no
   code typed or shown.
2. Other computers show that folder's agents under its computer:
   Network > Computer > Folder > Agents.
3. Every screen says "folder" where it means the folder.

Non-goals:

- No relay, enrollment or member-list wire change. The relay refuses one key
  twice in a room (`tests/unit/test_hub_relay_double_key.py`), so each folder
  keeps its own key per network, as today.
- The addressing grammar `agent/folder@device@network` (#158 section 8) stays
  in the backlog.
- Joining a folder automatically, without a click. A folder joins only when a
  person asks.

## What people see

Web UI, Settings > Network, in a folder with no network, when another folder
on this computer can admit it to a network that this engine runs:

```
This folder is not on a network yet. This computer is on laptop-net.

[Use This Computer's Network]  [Start a New Network]  [Join With a Code]
```

- With two or more networks on this computer the first button becomes one per
  network: `Use laptop-net`, `Use work-net`. Networks with the same name show
  their directory in the action label, for example `Use shared (relay-a.example)`.
- The action appears only when its owner machine currently counts as allowed
  to admit. If one folder cannot admit, another folder running the same network
  can still provide the action when that machine counts.
- If local network folders exist but none can admit, no one-click action is
  shown; Start a New Network and Join With a Code remain available.
- Clicking it shows the busy state, then the panel refreshes to the joined
  network with the message `Joined laptop-net.`
- When no folder on this computer runs a network, the screen is unchanged
  except the wording: `This folder is not on a network yet.`

Terminal (`/connect` guided setup): the same wording,
`This folder is not on a network yet.` The terminal has no engine to drive
both folders; it keeps Join With a Code (see Open questions).

Another computer's sidebar, under the network:

```
laptop
  ~            koordinator
  kollab       lapis, onyx
```

The computer row is named for the device that brought the folder in; each
folder row is the folder's name.

## Contract

### One-click join (engine)

Owner: `packages/kollabor-engine/src/kollabor_engine/routes/panels.py`.

- Computer networks for a session S: every other live engine session on this
  computer (no `device`), in a different folder, whose `connect` panel has a
  network and is not read-only, and whose `HaltContext.hub_halt_snapshot`
  reports `counts: true`. A missing or failed snapshot is not admission
  authority.
  One entry per network label (network name and directory), first eligible
  session wins. Same-name networks on different directories remain separate
  and their labels include the directory. An ineligible session does not hide
  a later eligible session running the same network.
- `GET /api/sessions/{id}/panels/connect`: when S's panel has no network and
  the list is not empty, the engine prepends one toolbar action per network
  and extends the notice. Action id: `use_computer_network:<owner session id>`.
  Label: `Use This Computer's Network` for one network, `Use <name>` for each
  of several.
- `POST /api/sessions/{id}/panels/connect/actions/use_computer_network:<owner>`
  runs, all in the engine process:
  1. `owner.state.hub_enrollment_offer(domain)`: a one-device offer on the
     folder that holds the network.
  2. `S.state.hub_enroll(domain, code)`: the joining folder's relay owner
     submits it. If S is another chat in the folder, its daemon forwards the
     start through the same-user Connect socket. The owner returns a pending
     receipt as soon as the relay holds the request. The code stays in memory
     and only crosses private local calls.
  3. Poll `owner.state.hub_connect_snapshot()` (0.5 s, 20 s at most) for the
     request whose `offer_id` equals the offer's, then
     `owner.state.hub_connect_decide(enrollment_id, "accept")`.
  4. Poll `S.state.hub_enroll_status(receipt)` (0.5 s, 30 s at most) until
     `approved`, then answer with the refreshed panel. A sibling daemon
     reads the receipt from the relay owner as well.
- The person's click in this folder is the human acceptance the pairing spec
  requires (`agent-device-pairing.md`): same person, same machine. The offer is
  the panel's ordinary one-device offer (no profile, no credential).

### Exact request match

Owner: `plugins/hub/enrollment_client.py`, `plugins/hub/relay_commands.py`.

- `EnrollmentApprovalRequest.offer_id`: the live request's offer id, "" when
  no live request matches. Not rendered, not in `repr`.
- `JoinRequestRow.offer_id` and the snapshot's request rows on the wire carry
  it, like `enrollment_id`. An older daemon sends none; the engine then finds
  no match and says so (failure 4).

### Grouping under the computer (hub and engine)

Owners: `plugins/hub/device_record.py` (`computer_keys`),
`plugins/hub/relay_agent.py` (directory reply, receiver, `remote_agents`),
`packages/kollabor-engine/src/kollabor_engine/network_aggregate.py`.

- This computer's keys: the public keys of every network key file under
  `~/.kollab/` (`workspaces/*/networks/*/device.key`, `network/*/device.key`,
  `device/networks/*/key`), read only; a bad file is skipped.
- Sender: a directory reply to a member (never a stranger) adds to each row
  `computer` = this folder's inviter's public key and `folder` = this folder's
  name (last path part, 1-63 printable characters), only when the inviter is
  one of this computer's keys and not this folder's own. No opt-in: a receiver
  that does not know the fields keeps only the fields it knows.
- Receiver: honors `computer: K` from device D only when K is 64 hex, not its
  own key, an approved member, and K vouched for D (`vouched_by[D]` has K). A
  member lists only devices it accepted itself, so K is the folder that
  brought D in. Then D's rows carry `computer` = this device's name for K
  (`peer_devices[K]`) and `workspace` = `folder`. The key never enters a row.
  A claim that fails is dropped and D shows as its own device. `device` stays
  D's own name, so handles and opening an agent do not change.
- Engine: `network_aggregate` filters a local mirror only when the saved local
  machine ID and the row's valid machine ID match. Device names are labels and
  never suppress a peer. Rows with missing or malformed machine IDs remain
  visible; valid IDs also filter offline mirrors from the cached roster.
  Remaining rows with `computer` are grouped under that device row, in folder
  row `workspace`.

## Scenarios

- If folder B has no network and folder A on this computer is on laptop-net in
  this engine, then B's Network panel offers Use This Computer's Network; one
  click makes B a member of laptop-net, approved by A.
- If B joins, then A's next member list names B, so every member that approved
  A approves B (existing vouch rule). Trust is the network's, unchanged.
- If B joins through A, then B takes its settings from A like any joined
  device (Config From names A). Both read the same config file, so nothing
  in it changes (seen live: no write after the join).
- If B joined through A and computer R approved A, then R's sidebar shows B's
  agents under A's computer row, in folder row `B`.
- If B joined by a code made on another computer, then B sends no `computer`
  and R shows B as its own device.
- If A is not running in this engine (a terminal-only daemon), then B sees no
  Use button and keeps Join With a Code.
- If B is already on a network, then nothing changes: the button is only for a
  folder with no network.
- If A leaves the network after B joined, then B stays a member (it is
  approved in its own right); R shows B as its own device once A's vouch is
  gone.

## Failure modes

1. The offer fails (A offline from the relay, rate limit): answer
   `Could not create a join code on <folder>: <reason>.`; nothing was sent.
2. B's submit fails: answer `This folder could not send its join request.`; A's
   offer expires by itself in five minutes.
3. The request never reaches A within 20 s: answer
   `<network> did not receive this folder's request. Try again, or use a join
   code.`; nothing was accepted.
4. A runs a kollab without `offer_id`: same as 3, plus `Update kollab in that
   folder.`; never accept an unmatched request.
5. A rejects or the decide call fails: answer `Could not accept this folder on
   <folder>: <reason>.`
6. Approval does not arrive within 30 s: answer
   `Accepted on <folder>. This folder is still connecting; reopen Network in a
   moment.` (the join finishes on its own).
7. A forged `computer` claim from a member: fails the vouch check, dropped;
   that device shows as itself.
8. Two clicks in the same folder at once: while a join runs, the engine
   returns `This folder is already joining a network.` to the second click,
   even if it came from another chat.
9. If the approval was sent and the receipt can no longer be read, answer
   `Could not check whether this folder connected. Reopen Network for its
   current status.` A new join requires a fresh click.

## Decisions

- The engine drives the join through both folders' sessions, and the joining
  folder's relay owner tracks submission and approval. A chat in that folder
  reaches the relay owner through its existing local Connect socket (#3888).
- Reuse the code join instead of sharing a key: the relay refuses a key twice
  in one room, and a member list already spreads approval. No wire change.
- Match by `offer_id`, not device name or short fingerprint: a name or a
  32-bit fingerprint can be chosen by someone else holding another code.
- Verify the computer claim with existing state (`vouched_by`, `inviter`)
  instead of a new signature: the folder that brought B in is the voucher.
- Folder names travel to members of the network, the same members that may
  already open those agents under `open` trust. Decided by the owner.

## Test plan

Red-first, new files named for the issue:

- `tests/unit/test_issue_1844_offer_id.py`: pending requests and connect
  snapshot rows carry `offer_id`; it never renders.
- `packages/kollabor-engine/tests/test_issue_1844_computer_network.py`: the
  action is offered only with no network and a networked sibling; the join
  accepts only the matching request; every failure above answers its message;
  the code appears in no response.
- `packages/kollabor-engine/tests/test_issue_3888_folder_join_relay_owner.py`
  and `tests/live/computer-network/proof.sh`: join from a second chat with a
  separate daemon, accept only the matching request, and show both chats
  connected.
- `tests/unit/test_issue_1844_computer_grouping.py`: the directory reply adds
  `computer` only for a same-computer inviter; a receiver honors a vouched
  claim and drops a forged or malformed one; the engine groups the row under
  the computer.
- `tests/tmux/specs/network-guided-setup-*.json` keep passing with the new
  wording.
- Live: `tests/live/computer-network/proof.sh` (Linux namespace, real
  kollabor.ai relay): folder A starts a network, folder B clicks Use This
  Computer's Network, gets `Joined <network>.` in about 12 s, each folder sees
  the other's agent, a second computer that joined by code lists B's agents
  under A's computer in folder row B, and no log holds a code.

Sweep: the terminal guided setup and Connect screen wording, the web UI
Network panel overview, `docs/specs/agent-network-simple-flow.md`,
`docs/architecture/agent-network.md`.

## Docs and changelog fragment

- This spec; `agent-network-simple-flow.md` section 3 and the first-launch
  screen; `docs/architecture/agent-network.md` Staying Online.
- `changes/1844.added.md`.

## Open questions

- Terminal one-click join: needs the terminal to reach another folder's daemon
  without the engine (#1848). Until then the terminal keeps Join With a Code.
