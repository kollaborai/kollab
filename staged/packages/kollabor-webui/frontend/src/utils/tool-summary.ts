function parseArgs(argsText?: string): Record<string, unknown> {
  if (!argsText) return {};
  try {
    const value = JSON.parse(argsText) as unknown;
    return value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

function compactPath(value: string, keepSegments = 2): string {
  const normalized = value.replaceAll("\\", "/").replace(/^['"]|['"]$/g, "");
  const segments = normalized.split("/").filter(Boolean);
  if (segments.length <= keepSegments) return normalized;
  return `…/${segments.slice(-keepSegments).join("/")}`;
}

function basename(value: string): string {
  const normalized = value.replaceAll("\\", "/").replace(/^['"]|['"]$/g, "");
  return normalized.split("/").filter(Boolean).at(-1) ?? normalized;
}

function truncate(value: string, maxLength = 48): string {
  const normalized = value.replace(/\s+/g, " ").trim();
  if (normalized.length <= maxLength) return normalized;
  return `${normalized.slice(0, maxLength - 1).trimEnd()}…`;
}

function commandSteps(command: string): string[] {
  const normalized = command.replace(/\s+/g, " ").trim();
  if (!normalized) return [];
  return normalized.split(/&&|\|\||;|(?<!\|)\|(?!\|)/g).filter(Boolean);
}

function withStepCount(label: string, count: number): string {
  return count > 1 ? `${label} · ${count} steps` : label;
}

function pathArgument(command: string): string | undefined {
  const tokens = command.match(/(?:"[^"]*"|'[^']*'|\S+)/g) ?? [];
  // A redirect (2>/dev/null, > out.txt) names where output goes, not what the command works on.
  const redirect = /^\d*[<>]/;
  const candidates = tokens
    .filter((token, index) => !redirect.test(token) && !/^\d*[<>]+&?$/.test(tokens[index - 1] ?? ""))
    .map((token) => token.replace(/^['"]|['"]$/g, ""))
    .filter(
      (token) =>
        !token.startsWith("-") &&
        !token.startsWith("%") &&
        (token.includes("/") || /\.[a-z0-9]{1,8}$/i.test(token)),
    );
  return candidates.at(-1);
}

function isShellPreamble(step: string): boolean {
  return /^(?:cd|export|unset|set\s+-[a-zA-Z]+)\b/.test(step.trim());
}

function summarizeTerminalCommand(command: string): string {
  const steps = commandSteps(command);
  if (!steps.length) return "Run Command";

  // Compound commands routinely open with `cd /repo && ...`; summarize the first real action instead of "Change Directory".
  const first = steps.find((step) => !isShellPreamble(step)) ?? steps[0] ?? command;
  const count = steps.length;
  const normalized = first.trim();

  const searchMatch = normalized.match(/\b(?:rg|grep)\b[\s\S]*?["']([^"']+)["']/);
  if (/^(?:rg|grep)\b/.test(normalized)) {
    const searchTarget =
      searchMatch?.[1] ??
      normalized.replace(/^(?:rg|grep)\b(?:\s+--?\S+)*\s+/, "");
    return withStepCount(
      searchTarget
        ? `Search · ${truncate(searchTarget.replace(/^['"]|['"]$/g, ""))}`
        : "Search",
      count,
    );
  }

  if (/\bfind\b/.test(normalized)) {
    const target = pathArgument(normalized);
    return withStepCount(
      target ? `Find Files · ${compactPath(target, 3)}` : "Find Files",
      count,
    );
  }

  if (/^(?:sed|nl|cat|head|tail|less|more)\b/.test(normalized)) {
    const target = pathArgument(normalized);
    return withStepCount(
      target ? `Read File · ${basename(target)}` : "Read File",
      count,
    );
  }

  const gitMatch = normalized.match(/^git\s+([a-z-]+)/i);
  if (gitMatch?.[1]) {
    const action = gitMatch[1].toLowerCase();
    const labels: Record<string, string> = {
      add: "Git Add",
      branch: "Git Branches",
      checkout: "Git Checkout",
      commit: "Git Commit",
      diff: "Git Diff",
      log: "Git History",
      pull: "Git Pull",
      push: "Git Push",
      show: "Git Show",
      status: "Git Status",
    };
    const label = labels[action] ?? `Git ${action.charAt(0).toUpperCase()}${action.slice(1)}`;
    const target = action === "diff" || action === "show" ? pathArgument(normalized) : undefined;
    return withStepCount(
      target ? `${label} · ${basename(target)}` : label,
      count,
    );
  }

  if (/^(?:python(?:3)?|pytest)\b.*\bpytest\b/.test(normalized)) {
    const target = pathArgument(normalized);
    return withStepCount(
      target ? `Run Tests · ${compactPath(target)}` : "Run Tests",
      count,
    );
  }

  if (/^ls\b/.test(normalized)) {
    const target = pathArgument(normalized);
    return withStepCount(
      target ? `List Files · ${basename(target)}` : "List Files",
      count,
    );
  }

  const executable = normalized.match(/^(?:sudo\s+)?([^\s]+)/)?.[1];
  const labels: Record<string, string> = {
    cd: "Change Directory",
    echo: "Print Output",
    node: "Run Node",
    pwd: "Show Directory",
    python: "Run Python",
    python3: "Run Python",
  };
  // Anything else shows the command itself: "Run ls" hid what actually ran.
  return withStepCount(
    (executable && labels[executable]) ||
      (executable ? `Run · ${truncate(normalized)}` : "Run Command"),
    count,
  );
}

export function normalizeHubMcpToolName(toolName: string): string {
  const trimmed = toolName.trim();
  const hubToolMatch = trimmed.match(
    /^mcp__kollab-hub__(hub_msg|hub_reply|hub_broadcast)$/,
  );
  return hubToolMatch?.[1] ?? trimmed;
}

export function humanizeToolName(toolName: string): string {
  const knownLabels: Record<string, string> = {
    hub_msg: "Hub Message",
    hub_reply: "Hub Reply",
    hub_work: "Hub Work",
    file_read: "Read File",
    read_file: "Read File",
    file_write: "Write File",
    write_file: "Write File",
    file_edit: "Edit File",
    edit_file: "Edit File",
    terminal: "Run Command",
    terminal_read: "Run Command",
    shell: "Run Command",
    run_shell: "Run Command",
    bash: "Run Command",
  };
  const normalized = normalizeHubMcpToolName(toolName) || "tool";
  const identifier = normalized.replaceAll("-", "_");
  const knownLabel = knownLabels[normalized] ?? knownLabels[identifier];
  if (knownLabel) return knownLabel;
  if (/\s|[/\\]/.test(normalized)) return toolName;

  const leaf = normalized.split(/[:./]/).at(-1) ?? normalized;
  return leaf
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

/**
 * Live names are the daemon's display names ("terminal: ls", "web-search: q");
 * history carries the bare native name. Reduce both to the native name.
 */
export function nativeToolName(toolName: string): string {
  return toolName.match(/^([\w-]+):(?:\s|$)/)?.[1] ?? toolName.trim();
}

/** Keep tool rows scannable while leaving the full request in the detail panel. */
export function summarizeToolCall(toolName: string, argsText?: string): string {
  const args = parseArgs(argsText);
  const toolTitle = normalizeHubMcpToolName(nativeToolName(toolName)) || "tool";
  if (/\s|[/\\]/.test(toolTitle)) return toolTitle;
  const normalizedName = toolTitle.replaceAll("-", "_");

  if (
    (normalizedName === "terminal" ||
      normalizedName === "terminal_read" ||
      normalizedName === "shell" ||
      normalizedName === "run_shell" ||
      normalizedName === "bash") &&
    typeof args.command === "string"
  ) {
    return summarizeTerminalCommand(args.command);
  }

  if (normalizedName === "hub_reply" || (normalizedName === "hub_msg" && (args.reply_to || args.replyTo || args.is_reply))) {
    const to = [args.to, args.target, args.recipient, args.agent].find(
      (value): value is string => typeof value === "string" && value.trim() !== "",
    );
    return to ? `Replied to ${to.trim()}` : "Replied to agent";
  }

  // Native file tools name the target `file`; MCP filesystem tools use `path`.
  const target = [args.file, args.path, args.file_path].find(
    (value): value is string => typeof value === "string" && value !== "",
  );
  if (target) {
    return `${humanizeToolName(toolTitle)} · ${basename(target)}`;
  }

  return humanizeToolName(toolTitle);
}

/**
 * The agent may not run this call unasked, so it asked for the user's OK in its
 * reply instead (NEEDS_YES in kollabor_agent/yes_approval.py). Not a failure.
 */
export function askedForOk(errorLine: string | undefined): boolean {
  return errorLine?.startsWith("Not run yet: this needs the user's OK") === true;
}
