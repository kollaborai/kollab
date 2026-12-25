import type {
  AgentBundleEntry,
  AgentDefinition,
  AgentPoolResponse,
  AgentTool,
  EngineConfig,
  GemAppearance,
  HistoryMessage,
  HistoryPage,
  Loadout,
  McpServerConfig,
  MediaEntry,
  ModelChoice,
  Profile,
  RostersResponse,
  Session,
  SessionContext,
  SessionMcp,
  SessionState,
} from "@/api";
import type { ChatRow, ChatStreamEvent } from "@/chat-stream";
import type { TerminalEnvReport } from "@/components/terminal/terminal-env";
import type { GitBranchListResult, GitStashListResult, GitStatusResult } from "@/components/code/git/git-types";

export type DemoFileNode = {
  name: string;
  path: string;
  type: "file" | "dir";
  children?: DemoFileNode[];
};

const workspace = "/demo/workspace";
const sessionId = "demo-session";
const turnId = "demo-turn-1";

const rows: ChatRow[] = [
  {
    id: "demo-input-1",
    seq: 1,
    kind: "input",
    role: "user",
    turn_id: turnId,
    status: "completed",
    created_at: "2026-11-18T10:14:02Z",
    parts: [{ type: "text", text: "Please check the config reload path and run its focused tests." }],
  },
  {
    id: "demo-reply-1",
    seq: 2,
    kind: "reply",
    role: "assistant",
    turn_id: turnId,
    status: "completed",
    created_at: "2026-11-18T10:14:39Z",
    parts: [
      { type: "text", text: "I traced the reload path, checked the focused tests, and reviewed the final diff." },
      {
        type: "tool-call",
        tool_call_id: "demo-call-read",
        tool_name: "file-read",
        args: { path: "src/reload.py" },
        result: { content: "Reload now validates the replacement before swapping it in." },
      },
      {
        type: "tool-call",
        tool_call_id: "demo-call-tests",
        tool_name: "terminal",
        args: { command: "pytest -q tests/unit/test_reload.py" },
        result: { exit_code: 0, output: "3 passed in 0.28s" },
      },
      {
        type: "tool-call",
        tool_call_id: "demo-call-diff",
        tool_name: "git",
        args: { action: "diff", path: "src/reload.py" },
        result: { summary: "The validation path is covered; no unrelated files changed." },
      },
      { type: "text", text: "The focused tests pass. Invalid settings leave the last working configuration in place." },
    ],
  },
];

const history: HistoryMessage[] = [
  {
    role: "user",
    content: "Please check the config reload path and run its focused tests.",
    timestamp: "2026-11-18T10:14:02Z",
    metadata: { id: "demo-history-user-1" },
  },
  {
    role: "assistant",
    content: "",
    timestamp: "2026-11-18T10:14:19Z",
    metadata: {
      id: "demo-history-assistant-1",
      tool_calls: [
        { id: "demo-call-read", function: { name: "file-read", arguments: "{\"path\":\"src/reload.py\"}" } },
        { id: "demo-call-tests", function: { name: "terminal", arguments: "{\"command\":\"pytest -q tests/unit/test_reload.py\"}" } },
        { id: "demo-call-diff", function: { name: "git", arguments: "{\"action\":\"diff\",\"path\":\"src/reload.py\"}" } },
      ],
    },
  },
  {
    role: "tool",
    content: "Reload validates the replacement before swapping it in.",
    timestamp: "2026-11-18T10:14:20Z",
    metadata: { id: "demo-history-tool-read", tool_call_id: "demo-call-read", tool_name: "file-read", tool_execution_time: 0.02 },
  },
  {
    role: "tool",
    content: "3 passed in 0.28s",
    timestamp: "2026-11-18T10:14:28Z",
    metadata: { id: "demo-history-tool-tests", tool_call_id: "demo-call-tests", tool_name: "terminal", tool_execution_time: 0.31 },
  },
  {
    role: "tool",
    content: "The validation path is covered; no unrelated files changed.",
    timestamp: "2026-11-18T10:14:32Z",
    metadata: { id: "demo-history-tool-diff", tool_call_id: "demo-call-diff", tool_name: "git", tool_execution_time: 0.01 },
  },
  {
    role: "assistant",
    content: "The focused tests pass. Invalid settings leave the last working configuration in place.",
    timestamp: "2026-11-18T10:14:39Z",
    metadata: { id: "demo-history-assistant-2" },
  },
];

const fileTree: DemoFileNode[] = [
  { name: "README.md", path: `${workspace}/README.md`, type: "file" },
  {
    name: "src",
    path: `${workspace}/src`,
    type: "dir",
    children: [{ name: "reload.py", path: `${workspace}/src/reload.py`, type: "file" }],
  },
  {
    name: "tests",
    path: `${workspace}/tests`,
    type: "dir",
    children: [{ name: "test_reload.py", path: `${workspace}/tests/test_reload.py`, type: "file" }],
  },
];

const agentPool: AgentPoolResponse = {
  agents: [
    { name: "builder", display_name: "Builder", agent: "default", agent_type: "default", available: true, active: true, state: "idle", current_task: "", project: workspace, pool: true },
    { name: "reviewer", display_name: "Reviewer", agent: "research", agent_type: "research", available: true, active: false, state: "idle", current_task: "", project: workspace, pool: true },
  ],
  available: ["builder", "reviewer"],
  active: ["builder"],
  live: [{ name: "builder", agent_id: "demo-builder", state: "idle", current_task: "", solo: true, project: workspace, version: __APP_VERSION__ }],
  restart_agents: false,
};

const session: Session = {
  session_id: sessionId,
  conversation_id: "demo-conversation",
  name: "Safer configuration reloads",
  profile: "sample",
  model: "sample-model",
  agent: "default",
  identity: "builder",
  workspace,
  active: false,
  history_length: history.length,
  total_turns: 1,
  total_input_tokens: 512,
  total_output_tokens: 184,
};

const chatEvent: Extract<ChatStreamEvent, { type: "snapshot" }> = {
  type: "snapshot",
  seq: 1,
  conversation_uid: "demo-conversation",
  generation: "demo-generation-1",
  data: {
    rows,
    next_seq: 3,
    older: null,
    turns: [{ turn_id: turnId, state: "ended", input_ids: ["demo-input-1"] }],
    inputs: [{ id: "demo-input-1", state: "ended", turn_id: turnId, outcome: "completed" }],
  },
};

const historyPage: HistoryPage = {
  history,
  conversation_uid: "demo-conversation",
  start_index: 0,
  end_index: history.length,
  has_more_older: false,
  older_cursor: null,
  has_more_newer: false,
  newer_cursor: null,
  source: "disk",
  stale: false,
};

const profiles: Profile[] = [
  { name: "sample", provider: "sample", model: "sample-model", description: "Bundled sample profile", api_key_set: false, supports_tools: true, supports_vision: false },
];

const loadouts: Loadout[] = [
  { name: "sample", provider_profile: "sample", model: "sample-model", effort: "medium", description: "Sample workspace" },
];

const boot = {
  profileChoices: { choices: [] as ModelChoice[] },
  agentAppearance: {} satisfies GemAppearance,
  rosters: { workspace, default: "", rosters: [], problems: [] } satisfies RostersResponse,
  sessionMcp: { session_id: sessionId, servers: {}, total_tools: 0 } satisfies SessionMcp,
  mcpServers: { servers: {} as Record<string, McpServerConfig> },
  media: { session_id: sessionId, media: [] as MediaEntry[] },
  sessionState: {} satisfies SessionState,
  sessionContext: {
    used: 0,
    window: null,
    hard_cap: null,
    threshold: null,
    threshold_source: null,
    enabled: null,
    estimated: null,
    status: "ready",
    source: "daemon",
  } satisfies SessionContext,
};

const agentBundles: AgentBundleEntry[] = [
  { name: "default", description: "General purpose developer agent", profile: "sample", skills: [] },
  { name: "research", description: "Research and review agent", profile: "sample", skills: [] },
];

/** The sample agent's own page in Agent Settings: a bundled agent without an assigned type. */
const agentDefinition: AgentDefinition = {
  name: "default",
  description: "General purpose developer agent",
  system_prompt: "You are Builder. Work in small steps, run the tests, and say what changed.",
  tools: null,
  skills: [],
  layer: "bundled",
  type: null,
  sections: null,
};

const agentTools: AgentTool[] = [
  { name: "terminal", description: "Run a command in the workspace.", category: "terminal" },
  { name: "file-read", description: "Read a file.", category: "file_ops" },
  { name: "file-edit", description: "Change part of a file.", category: "file_ops" },
];

/** What the Git page reads, by request: the sample change in reload.py, no other branch, stash or commit. */
const git = {
  status: {
    branch: "sample", upstream: null, ahead: 0, behind: 0,
    files: [{ path: "src/reload.py", name: "reload.py", staged: false, unstaged: true, untracked: false, statusCode: " M" }],
  } satisfies GitStatusResult,
  show: {
    content: "from pathlib import Path\n\n\ndef reload_config(path: Path) -> bool:\n    replace_active_config(read_config(path))\n    return True\n",
  },
  log: { entries: [] },
  list_branches: { branches: [{ name: "sample", isCurrent: true, isRemote: false }], current: "sample" } satisfies GitBranchListResult,
  list_stashes: { ok: true, stashes: [] } satisfies GitStashListResult,
};

const terminal: { sessionId: string; transcript: string; env: TerminalEnvReport } = {
  sessionId: "demo-terminal-1",
  transcript: "$ pytest -q tests/unit/test_reload.py\r\n3 passed in 0.28s\r\n$ git status --short\r\n M src/reload.py\r\n",
  env: { count: 0, shell: "/bin/sh", hidden: { secret: [], kollab: [], denied: [] } },
};

export const demoFixture = {
  config: { engine_version: __APP_VERSION__ } satisfies EngineConfig,
  sessions: {
    sessions: [session],
    offline: [],
    network: { device: "", remote: [] },
    hidden: [],
    order: [sessionId],
    order_revision: 1,
    order_warning: null,
  },
  session,
  agentPool,
  agentBundles: { bundles: agentBundles, count: agentBundles.length },
  agentDefinition,
  agentTools: { tools: agentTools, count: agentTools.length },
  boot,
  profiles: { profiles, active: "sample", default_loadout: null },
  loadouts: { loadouts, count: loadouts.length },
  chatEvent,
  historyPage,
  files: {
    workspace,
    tree: fileTree,
    entries: [
      { name: "README.md", path: `${workspace}/README.md`, type: "file" as const },
      { name: "src", path: `${workspace}/src`, type: "dir" as const },
      { name: "tests", path: `${workspace}/tests`, type: "dir" as const },
    ],
    sourceEntries: [{ name: "reload.py", path: `${workspace}/src/reload.py`, type: "file" as const }],
    content: "from pathlib import Path\n\n\ndef reload_config(path: Path) -> bool:\n    candidate = read_config(path)\n    if not candidate.valid:\n        return False\n    replace_active_config(candidate)\n    return True\n",
  },
  git,
  terminal,
} as const;
