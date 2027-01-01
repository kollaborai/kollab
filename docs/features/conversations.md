---
title: "Conversations and Storage"
created: 2026-02-24
modified: 2026-12-25
status: active
---
# Conversations and Storage

Kollab automatically logs every conversation and supports resuming previous sessions.

## How It Works

Every message (user, assistant, system, tool calls) is saved as structured JSONL in a project-specific directory:

```
~/.kollab/projects/<encoded-path>/conversations/
```

The path is encoded from your working directory. For example, `/Users/dev/myproject` becomes `Users_dev_myproject`.

Each conversation gets a unique session ID and timestamped filename.
When Kollab lists saved conversations, it skips malformed JSON lines and valid
JSON values that are not objects, preserving metadata from the other readable
records in the file.

If a session is reset while an interrupted voice reply is being trimmed, the
cut finishes in the original conversation. Later messages in that conversation
remain threaded past any reply that was removed.

## Storage Structure

```
~/.kollab/projects/<encoded-path>/
  conversations/
    2026-02-24_session-name.jsonl     # Main conversation log
    raw/                               # Raw API request/response logs
    memory/                            # Intelligence cache (learned patterns)
    snapshots/                         # Conversation snapshots
```

Raw API logs share the `kollabor.llm.raw_log_max_total_mb` limit across all
project data folders (1,024 MB by default). When the limit is exceeded, the
oldest raw session files are removed first, including files for worktrees that
are no longer active. Raw API records use schema version 2. Within a session,
later records store only new conversation messages when the previous history
is an exact prefix; `conversation_local_previous_turn_id` identifies the base
record. The provider request's `messages`, `contents`, or `input` history uses
the same delta rule, with `wire_request_previous_turn_id` identifying its base.
A non-matching history or a record after file rotation is stored in full.

## Resuming Conversations

Use the `/resume` command to pick up where you left off:

```
/resume           # Shows recent conversations to choose from
/resume <id>      # Resume a saved conversation directly
/sessions         # Browse saved conversations (/history is an alias)
/sessions search <query>
```

Selecting a conversation in `/sessions` resumes it. The resume system restores the
full message history so the LLM has context from the previous session. Use
`/branch <session_id> <message_index>` to create a new session from a saved
conversation at a specific message.

Session previews include assistant text from all text blocks, including text
following tool calls, with longer previews shortened to 100 characters.

### Reading History in the Web UI

While reading a long conversation, loading older pages and reconciling compacted history preserves the visible messages and their scroll position.
If a history refresh fails while saved messages remain visible, the status explains that the saved conversation is shown and offers Retry.

When history cannot load, the error banner's Retry action has a 44px-high hit area on touch screens.

In the Web UI, long assistant and user messages are restored in full when the
chat reloads. Long tool results keep a preview and load the full result when
expanded. Collapsed tool groups show completed successful steps separately from
failed steps; running calls are not counted as successful. Expand the group to
inspect each step.

When a chat opens, its history can appear from the local conversation log while
the live agent is still catching up. The engine keeps the full seeded history
even when a request asks for only the newest rows, and a later authoritative
refresh replaces the seed. If that refresh confirms the conversation is empty,
a slower disk read cannot restore older messages afterward.

The Web UI keeps a small browser-side copy of settled chat rows so a reopened
conversation can appear while its live stream reconnects. Live stream data
remains authoritative, and cached rows are refreshed as the conversation
changes.

Opening a remote agent can take time while its network becomes available. If
you select another chat while it is opening, the newer selection stays active;
a late remote-open result or error does not replace it.

## Branching Conversations

Use `/branch <session_id> <message_index>` to start a separate conversation from a saved session. The branch
includes the selected message and the messages before it. `/branch current <message_index>` first saves the full
live conversation under its current session ID, then uses the same saved-session branch path. The original remains
loadable and the new branch becomes active. Structured content such as images is kept in the branch. Connected
clients receive the conversation reset for the replacement history.

For the live conversation, the index is the zero-based number shown in the selector. Hidden and system messages
are omitted from the selector, but visible rows keep their live-history numbers. Kollab confirms each live message
against the saved transcript before branching; if it cannot establish a unique match, it refuses without replacing
the live conversation. Branching is refused while a turn is running. Hidden messages, including voice instructions,
are omitted from branch previews and displayed history.

## Saving Conversations

If saving a user message or assistant reply fails, Kollab keeps processing the
turn and shows a notice in the terminal and web UI so the unsaved message is
clear.

Use `/save` to export a conversation in different formats:

```
/save             # Interactive format picker
/save markdown    # Export as readable markdown
/save jsonl       # Export raw JSONL
/save clipboard   # Copy to clipboard
/save local       # Save to current directory
```

## What Gets Logged

- User messages with timestamps
- Assistant responses (full content + metadata)
- Tool calls and their results
- System messages
- Session metadata (model, provider, version)
- Conversation start/end events

## Session Naming

Sessions are automatically named using a combination of timestamp and a generated descriptive name based on the conversation content.

## Per-Project Isolation

Conversations are isolated by working directory. Running `kollab` from `/Users/dev/project-a` stores conversations separately from `/Users/dev/project-b`. This keeps context organized across different projects.

## Configuration

Conversation logging is automatic and cannot be disabled. Storage location follows the project data directory pattern:

```
~/.kollab/projects/<encoded-working-directory>/conversations/
```

The global config at `~/.kollab/config.json` can customize conversation-related settings through dot notation:

```json
{
  "kollabor": {
    "llm": {
      "save_conversations": true
    }
  }
}
```

`save_conversations` turns conversation logging on or off. Conversation history is not trimmed by a fixed message count. Automatic compaction
summarizes older history and keeps a recent working window as the prompt approaches
the model's context window.

Automatic compaction keeps a bounded set of the latest assignments that are still
active in the Task Ledger; completed or stale hub tasks are summarized instead of
being copied back into the prompt. If compaction cannot reduce the prompt enough,
the status reports that automatic compaction is paused until a later successful turn
reports enough new context for another check.
A provider context-limit error triggers one background compaction attempt even while
paused. The failed request is never sent again automatically: wait until the status
says compaction is ready, then retry your turn. The TUI status widget and Web UI banner
show whether compaction is paused, running, ready to retry, or failed, with a next
step. Use `/compact now` for an explicit manual attempt.
