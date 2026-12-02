---
title: "Pipe Mode"
created: 2026-02-24
modified: 2026-02-24
status: active
---
# Pipe Mode

Pipe mode allows Kollab to process input from stdin and exit immediately after generating a response. This enables scripting, automation, and integration with other tools.

## Usage

### Basic Pipe Mode

```bash
# Pipe input to kollabor
echo "what is 2+2?" | kollab -p

# Use with query argument
echo "The code has bugs" | kollab "fix these issues" -p

# Process file content
cat file.py | kollab "explain this code" -p

# Git diff integration
git diff | kollab "write a commit message" -p
```

### JSON result

Add `--json` to emit one JSON object on stdout instead of reply text:

```bash
echo "say ok" | kollab -p --json
```

`result` contains the final reply, `status` is `finished`, `timeout`,
`max_turns`, `budget`, or `error`, and `error` is failure text or null.
`tool_calls` lists each tool's
`name` and `success`. `usage` contains `input_tokens`, `output_tokens`, and
`cost_usd`; unavailable totals are null, including when any turn has unknown
usage or pricing. `session` is the conversation session ID or null. Usage uses
the usage ledger's pricing and honors `plugins.usage_ledger.price_table` even
when persistent ledger recording is disabled. The default text output is unchanged.
Consumers should allow additional stop reasons such as `max_turns` and `budget`.

### Limit model requests

Use `--max-turns N` to cap the number of model requests in one pipe run. Each
request after a tool result counts as another turn:

```bash
git diff | kollab -p --max-turns 5 "review this diff"
```

When the cap is reached, Kollab prints the last reply, writes
`stopped at the turn limit (N)` to stderr, and exits with code 125. In JSON
mode, the result status is `max_turns` and usage includes completed requests.
Timeout retry attempts also count toward the cap; if the cap leaves no request
for a retry, Kollab stops at the cap without retrying. The option requires pipe
mode and N must be a positive integer. With no cap, the existing timeout
remains the only run limit.

### With Timeout

```bash
# Custom timeout (default: 2min)
echo "long task" | kollab -p --timeout 5min
echo "query" | kollab -p --timeout 30s
cat large.txt | kollab "summarize" -p --timeout 1h
```

### Timeout Formats

- `30s` or `30sec` - 30 seconds
- `5min` or `5m` - 5 minutes
- `1h` or `1hour` - 1 hour

## Input Handling

When both stdin and a query argument are provided, they're combined:

```
stdin content + query argument → combined input
```

The stdin content is treated as context/data, and the query argument provides the instruction.

```bash
# stdin = context, query = instruction
cat code.py | kollab "find bugs" -p
# Result: "Here are the bugs in [code.py content]..."
```

## CLI Arguments

| Argument | Description | Default |
|----------|-------------|---------|
| `-p, --pipe` | Enable pipe mode | Off |
| `--approval MODE` | Choose `confirm_all`, `default`, `auto_approve_edits`, or `trust_all` for this pipe run; does not change saved configuration | Configured mode |
| `--tools NAMES` | Limit this run to comma-separated registered tool names (for example, `file-read,terminal`). This only narrows the active agent's tool list; `*` keeps the bundle's full list. | All tools allowed by the active agent |
| `--timeout` | Timeout duration | 2min |
| `--max-tokens N` | Stop after ledger input plus output tokens reach N | No limit |
| `--max-cost USD` | Stop after known ledger cost reaches USD | No limit |
| `--max-turns N` | Stop after N model requests, including tool follow-ups | Unlimited |
| `--json` | Emit one JSON result in pipe mode | Off |

Both budgets are positive values scoped to one pipe invocation. Token and cost
totals use the usage-ledger turn records for that run. A model with no known
price cannot be used with `--max-cost`; Kollab reports the unknown price before
making a request. A budget stop returns the last reply, JSON status `budget`,
and exit code 3. Without a budget flag, pipe output and exit behavior are
unchanged.

When a pipe tool call needs approval under the selected mode, Kollab returns a
tool result saying it needs approval instead of waiting for an interactive
confirmation. For example, `kollab -p --approval confirm_all` requires approval
for every tool call. This option only applies to pipe runs; voice and web
sessions keep their existing approval behavior.

Unknown tool names are rejected during CLI argument parsing, before a model
request. The option applies only to pipe mode. For example, `cat review.txt |
kollab -p --tools file-read` keeps write tools out of the model's tool list and
rejects any write-tool call.

## Exit Behavior

Pipe mode exits after:
1. LLM response is complete
2. Timeout is reached
3. The `--max-turns` limit is reached
4. A token or cost budget is reached after a response
5. Error occurs

Exit code 0 on success, 124 on timeout, 125 at the model turn limit, 3 on a
budget stop, and non-zero on errors. On timeout,
JSON `result` contains any reply text streamed so far. Each usage count is
`null` if any contributing request did not report that count; cost is `null`
when either count or pricing is unknown. Provider-omitted counts remain `null`
even when Kollab estimates usage for its status display.

## Configuration

No special configuration needed. Pipe mode is automatically activated when:
- `-p/--pipe` flag is used, OR
- stdin is not a tty (redirected/piped)

## Examples

### Commit Message Generation

```bash
git diff | kollab "write a concise commit message" -p
```

### Code Review

```bash
git diff main | kollab "review this diff for issues" -p --timeout 5min
```

### Documentation

```bash
cat script.sh | kollab "write documentation for this script" -p
```

### Automation

```bash
# In a script
#!/bin/bash
output=$(cat "$1" | kollab "summarize" -p)
echo "$output" > summary.txt
```

## Implementation

Located in `kollabor/cli.py`. Pipe mode is detected in `async_main()` and processed via `app.start_pipe_mode()`.
