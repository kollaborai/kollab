import type { ChatStreamContentField, ChatStreamCursor, ChatStreamEvent } from "./chat-stream";

export type PhoneLinkState = {
  state: "ready" | "connect_needed" | "service_update" | "offline";
  message: string;
  network: string;
  device: string;
  phones: Array<{ id: string; name: string; linked: boolean; connected: boolean; expires_at: number; last_seen: number | null; fingerprint: string; pending: Array<{ key: string; code: string }> }>;
};
export type PhoneLinkOffer = { id: string; name: string; expires_at: number; fingerprint: string; link: string; qr_svg: string };

/** What the paired phone that asks is told, and the kinds of phone its relay can reach. */
export type PhoneNotifications = {
  platforms: string[];
  on: boolean;
  finished: boolean;
  approval: boolean;
  show_text: boolean;
};

const phoneLinkHeaders = (confirmationShown = false) => ({
  "X-Kollab-Client": "webui",
  ...(confirmationShown ? { "X-Kollab-Confirmation-Shown": "true" } : {}),
});

/** An agent's spend limit (#2168): whole dollars or null for none, and what its chat used of it. */
export type SpendLimit = { limit_usd: number | null; used_usd: number; price_known: boolean; paused: boolean };

export type Session = {
  /** Missing or null: an older agent, or one that brings its own harness. */
  spend_limit?: SpendLimit | null;
  /** A start that asked for the agent's last pick (#2312): the pick, and `error` when it did not apply. */
  /** Set by a pick that applied but could not be saved, so a restart would lose it (#2312). */
  pick_save_warning?: string;
  pick_restore?: { profile: string; model: string; effort: string; error?: string };
  /** Set while a plugin's agent run owns this session; the sidebar groups on it. */
  plugin?: string;
  /** A halt waiter's line ("Network halted by mac. Resume needs ..."): the chat runs no turn. */
  halted?: string;
  harness?: string;
  provider?: string;
  /** The negotiated ACP protocol for this live session, or unknown before initialization. */
  protocol?: string | null;
  acp_waiting?: boolean;
  acp_usage?: { used?: number; size?: number; cost?: { amount?: string | number; currency?: string } };
  acp_plan?: { entries?: Array<{ content: string; priority?: string; status?: string }> };
  session_id: string;
  last_activity?: number | null;
  conversation_id?: string;
  name?: string;
  profile?: string;
  model?: string;
  effort?: string;
  /** Environment variable that supplied the effective model, when one overrides the pick. */
  model_override_env?: string;
  /** Environment variable that supplied the effective effort, when one overrides the pick. */
  effort_override_env?: string;
  /** Whether the session's live model accepts image input. */
  supports_vision?: boolean;
  agent?: string;
  workspace?: string | null;
  approval_mode?: string | null;
  /** Why the approval mode could not be read (it reports as unknown meanwhile). */
  approval_mode_warning?: string | null;
  /** Why this agent's saved details could not be updated (restart may restore older state). */
  persistence_warning?: string | null;
  /** Delete stopped the agent but its owner record is still present; retry Delete to clear it. */
  deletion_pending?: boolean;
  deletion_warning?: string | null;
  history_length?: number;
  active?: boolean;
  total_turns?: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  identity?: string;
  daemon_pid?: number;
  /** The running agent itself: its daemon's hub presence agent id, new for every process and the same whichever way this engine met it. A relaunched agent has another; what hiding a row keys on. */
  instance?: string;
  /** Started outside this engine (a terminal, another engine): it opens on first use and Delete is not offered, since the engine only detaches from it. */
  external?: boolean;
  /** The computer an agent opened through the network runs on (its id is agent@device); empty for this one. */
  device?: string;
  /** The network the opening went through, once memberships carry it (#158). */
  network?: string;
};

/** One gem's Gem Studio picks; ids are gem-face.ts eye/hat styles. */
/** `avatar` replaces the roster's picture for that agent everywhere (a picture is an inline data URL). */
/** A coat or aura color: sRGB 0-255, or "gem" for the body's own. */
export type LookColor = number[] | "gem";
export type GemLook = {
  face?: string;
  hat?: string;
  cut?: string;
  color?: number[];
  avatar?: AvatarSpec;
  /** Per-character extension picks; null explicitly means no item in that slot. */
  partsByCharacter?: Record<string, Record<string, string | null>>;
  /** Hair and fur styles (gem-face.ts HAIR_STYLES, FUR_STYLES) or "none", and their colors. */
  hair?: string;
  hairColor?: LookColor;
  fur?: string;
  furColor?: LookColor;
  /** The user's settings of the hair's and fur's knobs (gem-face.ts COAT_KNOBS), over their styles' own. */
  hairKnobs?: Record<string, number>;
  furKnobs?: Record<string, number>;
  /** Auras worn (gem-face.ts AURAS), how much it sparkles, and their one color. */
  auras?: string[];
  sparkles?: string;
  auraColor?: LookColor;
};

/** The Gem Studio's saved looks (engine: ~/.kollab/hub/appearance.json). */
export type GemAppearance = {
  /** Engine-issued optimistic concurrency token for editable appearance fields. */
  revision?: string;
  /** "auto" follows the calendar (Halloween in October, Christmas in December). */
  season?: string;
  /** The random eyes and hat each pool gem got the first time it came alive in `home`; the engine rolls them. */
  born?: Record<string, Omit<GemLook, "color">>;
  /** What the user dressed each agent in, over its born look; keyed by gem-look.ts lookKey. */
  gems?: Record<string, GemLook>;
  /** The engine's own folder: a bare gem name is the agent there. */
  home?: string;
  /** Persona names of every roster but the gem pool: born furry, with contrasting hair and no hat. */
  crew?: string[];
};

export type UpdateRelease = { version: string; tag_name: string; name: string; url: string; is_prerelease: boolean };
export type UpdateCheckResponse = {
  current_version: string;
  available: boolean;
  status: "current" | "available" | "disabled" | "failed";
  release: UpdateRelease | null;
  checked_at: number | null;
  last_successful_check: number | null;
  retry_after_seconds: number | null;
  retry_at: number | null;
  retry_reason: "retry" | "rate_limit" | null;
  /** The release whose update notice the user closed on this computer, or null. */
  dismissed_version: string | null;
  /** The release the user put off for a day, while that time has not passed; otherwise null. */
  snoozed_version: string | null;
  /** The epoch second when the put-off release should show again, or null. */
  snoozed_until: number | null;
  notes: Array<{ version: string; date: string; sections: Array<{ title: string; items: string[] }> }>;
};
export type UpdateApplyResponse = { success: boolean; changed: boolean; message: string; method: string };


export type HistoryMessage = {
  role: "system" | "user" | "assistant" | string;
  content?: unknown;
  timestamp?: string | null;
  metadata?: Record<string, unknown>;
  thinking?: string | null;
  /** Stored copies of the images this row sent (#1088), in [imageN] order. */
  media?: Array<{ ref: string; mime: string }>;
};

/** The engine's stored copy of one image a session sent (#1088). */
export type MediaEntry = {
  ref: string;
  mime: string;
  /** A slot whose storage failed: binds nothing, renders as literal text. */
  failed?: boolean;
};

/** Why the session's last turn failed; it goes after `history_length` messages. */
export type TurnError = { message: string; history_length: number };


// import.meta.env exists only under Vite; node:test imports this module without it.
const configuredHistoryPageSize = Number(import.meta.env?.VITE_HISTORY_PAGE_SIZE);
const configuredHistoryPageBytes = Number(import.meta.env?.VITE_HISTORY_MAX_PAGE_BYTES);
export const HISTORY_MAX_PAGE_SIZE = 100;
export const HISTORY_PAGE_SIZE = Number.isInteger(configuredHistoryPageSize) && configuredHistoryPageSize > 0
  ? Math.min(configuredHistoryPageSize, HISTORY_MAX_PAGE_SIZE)
  : 50;
export const HISTORY_MAX_PAGE_BYTES = Number.isInteger(configuredHistoryPageBytes) && configuredHistoryPageBytes > 0
  ? Math.min(Math.max(configuredHistoryPageBytes, 1_024), 150_000)
  : 150_000;

export type HistoryPage = {
  history: HistoryMessage[];
  conversation_uid?: string | null;
  start_index: number;
  end_index: number;
  has_more_older: boolean;
  older_cursor: string | null;
  has_more_newer: boolean;
  newer_cursor: string | null;
  last_turn_error?: TurnError | null;
  source?: "mirror" | "disk";
  stale?: boolean;
};

export type HistoryPageOptions = {
  limit?: number;
  before?: string;
  after?: string;
  byteLimit?: number;
  signal?: AbortSignal;
  /** Tool output over 4 KB pages as a preview ("preview", the default) or whole. */
  toolOutput?: "preview" | "full";
};

export type ChatStreamToolOutputType = "text" | "json";

/** One bounded slice of a stored text, reasoning or tool-argument part. */
export type ChatStreamContentChunk = {
  row_id: string;
  part_index: number;
  field: ChatStreamContentField;
  output_revision: string;
  offset: number;
  next_offset: number;
  total_chars: number;
  output_type: ChatStreamToolOutputType;
  content: string;
  done: boolean;
};

/** One bounded count/byte page from a row whose part list needs paging. */
export type ChatStreamPartsPage = {
  row_id: string;
  offset: number;
  next_offset: number;
  total_parts: number;
  output_revision: string;
  parts: unknown[];
  done: boolean;
};

/** One bounded slice of a stored chat-stream tool result. Offsets count Unicode code points. */
export type ChatStreamToolOutputChunk = {
  row_id: string;
  tool_call_id: string;
  output_revision: string;
  offset: number;
  next_offset: number;
  total_chars: number;
  output_type: ChatStreamToolOutputType;
  content: string;
  done: boolean;
};

export const CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE = 32_768;
export const CHAT_STREAM_PART_PAGE_SIZE = 32;

export function historyContentToText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";

  let imageIndex = 0;
  return content
    .flatMap((rawPart) => {
      if (!rawPart || typeof rawPart !== "object") return [];
      const part = rawPart as Record<string, unknown>;
      if (part.type === "text" && typeof part.text === "string") {
        return [part.text];
      }
      if (part.type === "image") {
        imageIndex += 1;
        return [`[image${imageIndex}]`];
      }
      return [];
    })
    .join("\n");
}

export function isToolOutputBatch(
  message: Pick<HistoryMessage, "metadata">,
): boolean {
  const value = message.metadata?.tool_output_batch;
  return value === true || value === "true";
}

/**
 * The daemon prepends pending agent status (vault, hub) to a user turn as an
 * `<agent_hud>` block (kollabor/llm/agent_hud.py). That is model context, not
 * what the user typed; this returns the text after it.
 */
export function stripAgentHud(text: string): string {
  return text.replace(/^\s*<agent_hud>[\s\S]*?<\/agent_hud>\s*/, "");
}

export type PermissionPrompt = {
  type?: "permission_request";
  tool_id: string;
  permission_id?: string;
  request_id?: string;
  tool_name: string;
  tool_type?: string;
  input?: Record<string, unknown>;
  risk_level?: string;
  risk_reason?: string;
  details?: Record<string, unknown> & {
    source?: string;
    acp_options?: Array<{ optionId: string; name: string; kind: string }>;
  };
};

/** Reasoning effort levels (kollabor_ai EFFORT_LEVELS, cheapest first).
 * Empty/undefined means the model default (no effort is sent). */
export const EFFORT_LEVELS = [
  "none",
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
  "ultra",
] as const;
export type Effort = (typeof EFFORT_LEVELS)[number];

export type Profile = {
  name: string;
  /** Engine default or auto-detected profile; hidden from the added Providers list. */
  is_builtin?: boolean;
  /** True when the engine has credentials configured; never contains the key. */
  api_key_set?: boolean;
  /** False when this provider cannot start: no key, a sign-in that is gone, a missing address. Not about its model. */
  ready?: boolean;
  api_key_env?: string;
  provider?: string;
  /** Opaque hash of the ACP launch inputs that decide model discovery. */
  choices_fingerprint?: string;
  model?: string;
  description?: string;
  base_url?: string;
  base_url_has_hidden_data?: boolean;
  /** Safe display form of the ACP executable and arguments returned by the engine. */
  acp_command?: string[];
  acp_adapter?: string;
  /** Names of configured ACP environment variables; values remain engine-side. */
  env_keys?: string[];
  /** Current sign-in state when proven by a harness check or local OAuth state. */
  sign_in_status?: "signed_in" | "not_signed_in";
  extra_header_names?: string[];
  temperature?: number;
  effort?: string | null;
  /** The provider requests use: an "auto" profile resolved from its key, then its endpoint. */
  effort_provider?: string;
  streaming?: boolean;
  supports_tools?: boolean;
  supports_vision?: boolean;
  last_completed_turn?: {
    model: string;
    effort: string;
    completed_at: string;
  } | null;
  unavailable_models?: string[];
  /** Models switched off in Providers; the model pickers leave them out (#2343). */
  hidden_models?: string[];
};

/** One provider profile x model x effort a session can run on (`GET /profiles/choices`). */
export type ModelChoice = {
  profile: string;
  /** The profile's provider; "acp" is a harness (Codex CLI, Claude Code) that owns its model and effort. */
  provider: string;
  /** Empty: the profile's or harness's own model. */
  model: string;
  /** Empty: none sent, so the model's (or harness's current) effort applies. */
  effort: string;
};

/** The loadout the terminal starts on (`kollabor.llm.default_loadout`), as `GET /profiles` reports it. */
export type DefaultLoadout = {
  name: string;
  profile: string;
  provider: string;
  model: string;
  effort: string;
};

export type ProfileWrite = {
  name: string;
  /** Saved profile to use for credentials during an edit connection check. */
  profile_name?: string;
  provider?: string;
  model?: string;
  /** Copy an eligible stored profile by name; hidden fields remain server-side. */
  copy_from?: string;
  api_key?: string;
  api_key_env?: string;
  /** ACP executable and arguments. */
  command?: string[];
  /** ACP environment values; the engine returns names only. */
  env?: Record<string, string>;
  base_url?: string;
  temperature?: number;
  max_tokens?: number | null;
  description?: string;
  timeout?: number;
  top_p?: number | null;
  /** Reasoning effort pin; "" / undefined = model default. */
  effort?: string;
  streaming?: boolean;
  supports_tools?: boolean;
  extra_headers?: Record<string, string>;
  /** Models switched off; the model pickers leave them out (#2343). */
  hidden_models?: string[];
};

export type ProfileUpdate = Partial<Omit<ProfileWrite, "name" | "copy_from">> & {
  new_name?: string;
  /** Remove selected ACP environment variable names without exposing their saved values. */
  env_remove?: string[];
};

/** An explicit named model and effort used by one of the app's jobs. */
export type Loadout = {
  name: string;
  provider_profile: string;
  model: string;
  effort: string;
  temperature?: number | null;
  max_tokens?: number | null;
  compaction_threshold_k?: number | null;
  description?: string;
};
export type LoadoutWrite = Pick<Loadout, "name" | "provider_profile" | "model"> & Partial<Pick<Loadout, "effort" | "temperature" | "max_tokens" | "description" | "compaction_threshold_k">>;
export type LoadoutUpdate = Partial<Omit<LoadoutWrite, "name"> & { new_name: string }>;
export type JobName = "default" | "voice" | "utility";
export type JobAssignment = { use: string; fallback: string };
export type Jobs = Record<JobName, JobAssignment>;

/** How an agent is drawn: the 3D gem, or a flat tile (docs/specs/rosters-and-teams.md, Avatars). */
export type AvatarSpec =
  | { kind: "gem" }
  | { kind: "initials" }
  | { kind: "mascot"; id: string }
  | { kind: "emoji"; value: string }
  /** `url` is a path the engine serves (it needs the bearer token) or an https address. */
  | { kind: "image"; url: string };

export type AgentPoolEntry = {
  name: string;
  identity?: string;
  agent_type?: string;
  /** The agent bundle it runs (the same word as agent_type); empty is the default one. */
  agent?: string;
  /** The roster the name belongs to ("" for the koordinator). */
  roster?: string;
  /** What a UI calls it: "Maya Lindqvist"; a gem's is its name. */
  display_name?: string;
  avatar?: AvatarSpec;
  role_aliases?: string[];
  personality?: string;
  caste?: string;
  available?: boolean;
  active?: boolean;
  state?: string;
  current_task?: string;
  /** Pool gem color [r, g, b], shared with the TUI; null for an agent the pool does not name. */
  color?: number[] | null;
  /** Live hub agent id; empty when nothing runs this identity. */
  agent_id?: string;
  /** Live but off the hub mesh: peers do not see it (Properties → Chat). */
  solo?: boolean;
  /** The folder the live agent runs in, on this computer. */
  project?: string;
  /** When it last ran in the asked folder (epoch seconds, its vault stream); null if never. */
  last_ran?: number | null;
  /** False for a live agent the pool does not name (lapis-2): listed, never launched as. Koordinator is launchable (first in the list). */
  pool?: boolean;
};

/** A persona as GET /rosters and GET /teams send it. */
export type Persona = {
  name: string;
  roster: string;
  display_name: string;
  avatar: AvatarSpec;
  color: number[];
  /** The agent bundle it runs; empty is the default one. */
  agent: string;
  role: string;
  personality: string;
  skills: string[];
  profile: string;
  prompt: string;
  caste: string;
  role_aliases: string[];
};

export type Roster = {
  name: string;
  display_name: string;
  description: string;
  avatar: AvatarSpec;
  source: "bundled" | "user" | "project";
  path: string;
  personas: Persona[];
};

/** A roster or team file the engine could not use, and why. */
export type LibraryProblem = { file: string; message: string };

/** GET /rosters: every roster, and the one this folder draws its agent names from. */
export type RostersResponse = {
  workspace: string;
  default: string;
  rosters: Roster[];
  problems: LibraryProblem[];
};

export type TeamMember = {
  persona: Persona;
  role: string;
  agent: string;
  profile: string;
  /** The team's instructions for this seat. */
  prompt: string;
  reports_to: string | null;
};

export type Team = {
  name: string;
  description: string;
  roster: string;
  lead: string;
  source: "bundled" | "user" | "project";
  path: string;
  members: TeamMember[];
};

export type TeamsResponse = { teams: Team[]; problems: LibraryProblem[] };

/** POST /teams/{name}/launch: who started, who was already running in the folder, who failed. */
export type TeamLaunchResult = {
  team: string;
  workspace: string;
  started: string[];
  skipped: { persona: string; reason: string }[];
  failed: { persona: string; error: string }[];
  excluded?: string[];
  notes?: string[];
  sessions: Session[];
};

/** One running hub agent (a presence row). A name can run in several folders at once, so only `agent_id` tells two apart: it is a session's `instance`. */
export type LiveAgent = {
  name: string;
  agent_id: string;
  state: string;
  current_task: string;
  /** The tool it runs now (bare name and type, no arguments); null between tools. */
  current_tool?: { name: string; type: string } | null;
  /** Live but off the hub mesh: peers do not see it. */
  solo: boolean;
  /** The folder it runs in. */
  project: string;
  /** The Kollab version it runs; empty from an agent that started before agents published one. */
  version?: string;
  /** The commit of that build. */
  build?: string;
};

/** GET /agents: the pool, as one folder (or the whole computer) sees it. */
export type AgentPoolResponse = {
  /** One entry per name; where several folders run a name, this folder's agent speaks for it. */
  agents: AgentPoolEntry[];
  available?: string[];
  active?: string[];
  /** Every running agent in that scope, one per process (`agents` has one per name). */
  live?: LiveAgent[];
  /** The configured kollabor.updates.restart_agents value; user-requested restart is allowed either way. */
  restart_agents?: boolean;
};

export type AgentBundleEntry = {
  type?: string;
  name: string;
  description?: string;
  display_name?: string;
  division?: string;
  profile?: string | null;
  skills?: string[];
};

export type AgentDefinition = {
  name: string;
  system_prompt: string;
  description: string | null;
  tools: string[] | null;
  skills: string[];
  layer: "project" | "global" | "bundled";
  type?: string | null;
  sections?: string[] | null;
  effective_sections?: string[];
  type_missing?: boolean;
};

export type AgentDefinitionScope = "project" | "global";

export type AgentTypeSection = {
  id: string;
  title: string;
  text: string;
  provider_variants: { provider: string; text: string }[];
};
export type AgentType = {
  slug: string;
  name: string;
  description: string;
  version: number;
  updated_at: string;
  section_order: string[];
  enabled_sections: string[];
  tools: string[];
  skills: string[];
  sections: AgentTypeSection[];
};
export type AgentTypeEntry = Pick<AgentType, "slug" | "name" | "description" | "version" | "updated_at"> & { agents: number };
export type AgentTypeSave = Omit<AgentType, "slug" | "version" | "updated_at"> & { base_version: number };

export type AgentSkill = {
  name: string;
  description: string;
  layer: "project" | "global" | "bundled";
};

export type AgentTool = {
  name: string;
  description: string;
  category: string;
};


/** A gem on another computer in the agent network (the relay directory). */
export type NetworkAgent = {
  name: string;
  device: string;
  handle?: string;
  state?: string;
  is_coordinator?: boolean;
  /** The agent bundle it runs, as its device reports it; absent from a device that does not say. */
  agent_type?: string;
  /** The role title declared by the remote agent's bundle, when available. */
  display_name?: string;
  /** The role division declared by the remote agent's bundle, when available. */
  division?: string;
  harness?: string;
  acp_waiting?: boolean;
  /** The tool it runs now (bare name and type, no arguments), from its device's directory; null between tools. */
  current_tool?: { name: string; type: string } | null;
  /** The workspace (folder label) the agent runs in, once memberships carry it (#158). */
  workspace?: string;
  /** The network the agent runs on, once memberships carry it (#158). */
  network?: string;
  /** When the network last listed it (epoch seconds); state "offline" once it left. */
  last_seen?: number;
};

/** An accepted knock contact (#158): a peer device this one linked across rooms.
 * Nothing is permitted with one until an agent is allowed on the Knocks card,
 * which its sidebar row opens in `folder` (#3075). */
export type ContactPeer = { key: string; label: string; device?: string; trust?: string; folder?: string };

/** One workspace's agents on one device, one network (#158). */
export type NetworkWorkspaceGroup = { label: string; agents: NetworkAgent[] };

/** One device's workspaces on one network (#158). */
export type NetworkDeviceGroup = { device: string; workspaces: NetworkWorkspaceGroup[] };

/** One network this device belongs to (#158): its devices grouped by workspace.
 * `live: false` means no local agent answered the network probe; it does not
 * imply that no local agent is running. */
export type NetworkGroup = {
  id: string;
  name: string;
  trust?: string;
  live?: boolean;
  folder?: string;
  /** A non-solo local agent exists in this network's hub, or null if unknown. */
  local_agent_running?: boolean | null;
  devices: NetworkDeviceGroup[];
  /** Knocks on this device (#3037): who is ringing, how many were missed, recent call outcomes. Live only. */
  knocks?: KnockSummary;
};

/** What an agent here says about knocks on this device; names and this device's own lines, never a stranger's text. */
export type KnockSummary = {
  ringing: string[];
  missed: number;
  notices: { at: number; text: string }[];
  /** Devices with a message waiting, newest first; absent when none waits (#3071). */
  asks?: string[];
  /** How many messages wait; absent when none does (#3071). */
  waiting?: number;
};

/** This computer's relay name and the agents on other computers; `remote` is empty off a network.
 * `live: false`: no local agent answered the network probe, so `remote` is the last roster seen.
 * Multi-network (#158): `networks` groups those rows per membership
 * (NETWORKS > DEVICES > WORKSPACES > AGENTS) and `contacts` lists accepted
 * knock contacts; an engine without them falls back to the flat fields. */
export type AgentNetwork = {
  device: string;
  remote: NetworkAgent[];
  live?: boolean;
  folder?: string;
  local_agent_running?: boolean | null;
  networks?: NetworkGroup[];
  contacts?: ContactPeer[];
};

/** A folder a session can run in; `live` counts the agents running there. */
export type WorkspaceEntry = { path: string; name: string; live: number };

/** An agent that ran in the engine's folder and is not running: opening it starts it again. */
/** An agent that ran here and is not running. Its persona's look (name, picture, color) comes with it when it has one, whichever roster it is from. */
export type OfflineAgent = Pick<AgentPoolEntry, "display_name" | "avatar" | "color" | "caste"> & {
  identity: string;
  workspace: string;
  last_ran: number;
  last_activity?: number | null;
  conversation_id?: string;
};

/** A sidebar row the user hid, for every client of this engine (engine: hidden_agents.py). `key` is hidden-agents.ts's; a running agent's entry names its `instance` and lasts as long as that process. */
export type HiddenAgent = { key: string; label: string; detail: string; instance?: string };

export type SlashParameter = {
  name: string;
  type?: string;
  description?: string;
  required?: boolean;
  default?: unknown;
  choices?: string[];
};

export type SlashSubcommand = {
  name: string;
  args?: string;
  description?: string;
};

export type SlashCommand = {
  name: string;
  description?: string;
  aliases?: string[];
  category?: string;
  plugin?: string;
  icon?: string;
  mode?: string;
  /** Daemon panel this command opens (`config`, `llm`, ...), when it has one. */
  panel?: string;
  /** Where the command works. Older engines send nothing; read that as `both`. */
  surfaces?: "terminal" | "web" | "both";
  /** The screen a `web` command opens, as the palette shows it (`Settings › Providers`). */
  screen?: string;
  enabled?: boolean;
  parameters?: SlashParameter[];
  subcommands?: SlashSubcommand[];
};

// Compatibility catalog for older engines that return 404 for
// GET /sessions/{id}/commands. RuntimeShell uses it only for that unsupported
// endpoint response and labels it as a fallback; transport failures stay visible.
export const DEFAULT_SLASH_COMMANDS: SlashCommand[] = [
  {
    name: "help",
    description: "Show available commands and usage",
    aliases: ["h", "?"],
  },
  { name: "status", description: "Show session and runtime status" },
  {
    name: "permissions",
    description: "Manage tool execution permissions",
    aliases: ["perms", "security", "permission"],
    category: "system",
    subcommands: [
      { name: "show", description: "Show current permission settings" },
      {
        name: "default",
        description: "Use DEFAULT mode (HIGH risk only)",
      },
      {
        name: "strict",
        description: "Use CONFIRM_ALL mode (prompt everything)",
      },
      {
        name: "trust",
        description: "Use TRUST_ALL mode (approve everything)",
      },
      { name: "stats", description: "Show permission statistics" },
      { name: "clear", description: "Clear session approvals" },
    ],
  },
  {
    name: "mode",
    description: "Switch terminal contrast mode for dark or light backgrounds",
    aliases: ["contrast"],
    category: "ui",
    subcommands: [
      {
        name: "dark",
        description: "Use light text for dark terminal backgrounds",
      },
      {
        name: "light",
        description: "Use dark text for light terminal backgrounds",
      },
    ],
  },
  { name: "model", description: "Choose the active model" },
  { name: "agent", description: "Manage the active agent" },
  { name: "mcp", description: "Show MCP server status" },
  { name: "context", description: "Show context and prompt details" },
  { name: "skills", description: "List available agent skills" },
  { name: "config", description: "Open system configuration" },
  { name: "setup", description: "Open Providers to connect a model" },
  { name: "welcome", description: "Show the welcome guide again" },
  { name: "doctor", description: "Run a readiness check" },
  { name: "login", description: "Sign in to a provider" },
  { name: "connect", description: "Open this device's agent network" },
  { name: "llm", description: "Open Providers to choose a Profile" },
  { name: "save", description: "Save the current conversation" },
  { name: "resume", description: "Resume a saved conversation" },
  { name: "terminal", description: "Manage terminal sessions" },
  { name: "cd", description: "Change the working directory" },
  { name: "compact", description: "Compact the current context" },
  { name: "version", description: "Show the Kollab version" },
  { name: "new", description: "Clear conversation and start fresh session" },
  { name: "restart", description: "Restart this agent on the installed version" },
  { name: "upgrade", description: "Update Kollab to the latest release" },
];

export type McpServer = {
  status: "connected" | "disconnected" | string;
  tool_count?: number;
  tools?: unknown[];
  error?: string;
};

export type McpServerConfig = {
  type?: string;
  command?: string;
  enabled?: boolean;
  description?: string;
  env?: Record<string, string>;
};

export type SessionMcp = {
  session_id: string;
  servers: Record<string, McpServer>;
  total_tools?: number;
};

export type HubAgent = {
  id?: string;
  agent_id?: string;
  identity?: string;
  status?: string;
  agent_name?: string;
  state?: string;
  current_task?: string;
  profile_name?: string;
  pid?: number;
  alive?: boolean;
  [key: string]: unknown;
};

export type HubCronJob = {
  agent: string;
  id: string;
  target: string;
  message: string;
  interval_seconds: number;
  interval: string;
  next_fire: number;
  next_in_seconds: number;
  recurring: boolean;
  mode: "recurring" | "one-shot";
  created_at: number;
  last_error: string | null;
};

export type HubCronJobsView = {
  jobs: HubCronJob[];
  count: number;
  agents_responded: string[];
  agents_unavailable: string[];
  agents_errors: Record<string, string>;
};

/** One row of ~/.kollab/schedules.json plus its last run (#612). */
export type HubSchedule = {
  id: string;
  agents: string[];
  prompt: string;
  interval_seconds: number;
  anchor: number;
  active: boolean;
  when_busy: "queue" | "new_instance";
  skill: string;
  created_by: string;
  created_at: number;
  updated_at: number;
  revision: number;
  last_run?: {
    agent?: string;
    due?: number;
    fired_at?: number;
    result?: "ok" | "error";
    error?: string;
  } | null;
};

export type HubScheduleFields = Partial<
  Pick<HubSchedule, "agents" | "prompt" | "interval_seconds" | "active" | "when_busy" | "skill">
>;

export type SessionState = {
  profile?: Record<string, unknown> | null;
  agent?: Record<string, unknown> | null;
  system?: Record<string, unknown> | null;
  hub?: Record<string, unknown> | null;
  processing?: Record<string, unknown> | null;
};

export type SessionContext = {
  used: number | null;
  window: number | null;
  hard_cap: number | null;
  threshold: number | null;
  threshold_source: string | null;
  enabled: boolean | null;
  estimated: boolean | null;
  status: string | null;
  source: "daemon" | "acp";
};

export type CompactSessionResponse = { result: string };

export type EngineConfig = {
  engine_url?: string;
  token?: string;
  server_version?: string;
  engine_version?: string;
  kollab_version?: string;
};

export type SessionEvent = {
  type?: string;
  session_id?: string;
  tool_id?: string;
  permission_id?: string;
  request_id?: string;
  tool_name?: string;
  scope?: string;
  message?: string;
  [key: string]: unknown;
};

/** Panels: daemon-owned screens (spec docs/specs/webui-unified-config.md). */

export type PanelFieldType =
  | "checkbox"
  | "slider"
  | "spinbox"
  | "dropdown"
  | "text_input"
  | "textarea"
  | "label";

export type PanelAction = {
  id: string;
  label?: string | null;
  /** Save-style actions get one button per target (`local`, `global`). */
  targets?: string[] | null;
  /** Ask once more before sending (true, or the question to show). */
  confirm?: boolean | string | null;
  /** Row actions: payload key that carries the row id, besides `id`. */
  payload_key?: string | null;
};

/** One setting, as built by the daemon's `make_field`. */
export type PanelField = {
  /** Config path (forms) or payload key (wizards, picker controls). */
  path: string;
  type: PanelFieldType;
  label: string;
  help?: string | null;
  /** Always null for a secret; `is_set` says whether one exists. */
  value?: unknown;
  min_value?: number | null;
  max_value?: number | null;
  step?: number | null;
  options?: string[] | null;
  /** Dropdown only: option -> the text to show; the option is still what is saved. */
  option_labels?: Record<string, string> | null;
  save_path?: string | null;
  /** Named sub-area in long sections; omitted by older or simpler panels. */
  group?: string | null;
  placeholder?: string | null;
  editable: boolean;
  managed_by?: string | null;
  secret?: boolean;
  is_set?: boolean;
  /** Picker controls only: action to send on change (default: `path`). */
  action?: string | null;
  /** Label rows only: buttons that run at once and send no unsaved edits. */
  actions?: PanelAction[] | null;
  /** Label rows only: how far the running work is, 0 to 1. */
  progress?: number | null;
  /** Label rows only: a text to read, larger than the help text. */
  body?: string | null;
};

/** `open`: starts expanded even in a long form. */
export type PanelSection = { id: string; title: string; open?: boolean; fields: PanelField[] };

export type PanelRow = {
  id: string;
  label: string;
  detail?: string | null;
  group?: string | null;
  current?: boolean;
  badges?: string[] | null;
  /** If set, only these row action ids are offered for the row. */
  actions?: string[] | null;
  /** Per-row labels and confirmation copy for picker actions. */
  action_labels?: Record<string, string> | null;
  action_confirmations?: Record<string, string> | null;
};

type PanelBase = {
  panel: string;
  title: string;
  scope_note?: string | null;
  /** Read-only label/value rows above a picker. */
  summary?: unknown;
  /** Read-only text shown above a picker. */
  notice?: string | null;
  /** Opaque state the daemon wants back unchanged in every form action. */
  context?: Record<string, unknown> | null;
  /** Work is running: send this action, as an answer's own `poll` asks for. */
  poll?: PanelPoll | null;
};

export type PanelForm = PanelBase & {
  kind: "form";
  sections: PanelSection[];
  actions?: PanelAction[];
  save_targets?: Record<string, string | null> | null;
};

export type PanelPicker = PanelBase & {
  kind: "picker";
  rows: PanelRow[];
  row_actions?: PanelAction[];
  toolbar_actions?: PanelAction[];
  controls?: PanelField[];
  empty_groups?: {
    group: string;
    reason: string;
    id?: string;
    actions?: string[];
    action_labels?: Record<string, string>;
    action_confirmations?: Record<string, string>;
  }[];
};


export type AppRowState = "available" | "added" | "off" | "unavailable";

export type AppRow = PanelRow & {
  kind: "mcp" | "cli" | "skill" | "mascot";
  state: AppRowState;
  publisher?: string | null;
  homepage?: string | null;
  icon?: { path: string; hex: string } | null;
  tags?: string[] | null;
  note?: string | null;
  preview?: string | null;
  /** The button for a missing program that has an installer of its own ("Get Docker"). */
  get?: { label: string; url: string } | null;
};

export type AppsSection = { id: string; title: string; ids: string[] };

export type AppsPicker = Omit<PanelPicker, "rows"> & {
  rows: AppRow[];
  sections?: AppsSection[] | null;
};

export type AppsRegistryResult = AppsPicker & {
  query?: string | null;
  note?: string | null;
};

export type PanelWizardStep = {
  id: string;
  title: string;
  fields: PanelField[];
  actions?: PanelAction[];
};

export type PanelWizard = PanelBase & {
  kind: "wizard";
  steps: PanelWizardStep[];
  actions?: PanelAction[];
  context?: Record<string, unknown>;
};

export type PanelDescription = PanelForm | PanelPicker | PanelWizard;

/** A one-time secret (join code). Never stored; shown with a countdown. */
export type PanelReveal = {
  label: string;
  value: string;
  /** Epoch seconds. */
  expires_at?: number | null;
  status?: string | null;
};

/** Re-send `action` every `every_s` seconds until a response has no `poll`. */
export type PanelPoll = {
  action: string;
  payload?: Record<string, unknown>;
  every_s?: number;
};

export type PanelActionResult = {
  ok: boolean;
  message?: string;
  errors?: Record<string, string>;
  /** Fresh describe() of the panel the action ran on. */
  panel?: PanelDescription | null;
  /** Another panel's describe(): show it on top of this one. */
  open?: PanelDescription | null;
  reveal?: PanelReveal | null;
  poll?: PanelPoll | null;
};

/** A 400 with per-field `errors`, as a failed result (any body shape). */
function panelFailure(body: unknown): PanelActionResult | null {
  if (!body || typeof body !== "object") return null;
  const record = body as Record<string, unknown>;
  const detail =
    record.detail && typeof record.detail === "object"
      ? (record.detail as Record<string, unknown>)
      : null;
  const raw = record.errors ?? detail?.errors;
  if (!raw || typeof raw !== "object") return null;
  const errors = Object.fromEntries(
    Object.entries(raw).map(([path, text]) => [path, String(text)]),
  );
  const message = [record.message, detail?.message, record.detail].find(
    (value): value is string => typeof value === "string" && value !== "",
  );
  return { ok: false, message: message ?? "Some values were rejected.", errors };
}

/** Every non-2xx engine response; `body` is the parsed JSON, if any. */
export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/** The appearance route's stable stale-revision response. */
export function isAppearanceConflictError(error: unknown): error is ApiError {
  if (!(error instanceof ApiError) || error.status !== 409 || !error.body || typeof error.body !== "object") return false;
  const body = error.body as { code?: unknown; detail?: unknown };
  const detail = typeof body.detail === "string"
    ? body.detail
    : body.detail && typeof body.detail === "object"
      ? (body.detail as { code?: unknown }).code
      : undefined;
  return body.code === "appearance_conflict" || detail === "appearance_conflict";
}

/** A refused appearance save as a sentence for the Save row: what happened and what to do. */
export function appearanceErrorText(error: unknown): string {
  const detail = error instanceof ApiError && error.body && typeof error.body === "object"
    ? (error.body as { detail?: unknown }).detail
    : undefined;
  if (detail && typeof detail === "object") {
    const { code, field } = detail as { code?: unknown; field?: unknown };
    if (code === "appearance_too_large") {
      return "This look has too many picks to save. Remove some characters or hats, then Save again.";
    }
    if (code === "invalid_mascot_reference") {
      return "A character or hat in this look is no longer installed. Pick another one, then Save again.";
    }
    if (code === "appearance_unreadable") {
      const file = typeof field === "string" && field ? field : "appearance.json in Kollab's hub folder";
      return `Kollab can't read the file that keeps saved looks, so it won't save over it. Fix or move ${file}, then Save again.`;
    }
    if (code === "invalid_appearance") {
      // The engine's reason (a bad revision or data) means nothing here; a reload fetches the saved look again.
      return "This look could not be saved. Reload this page, then redo your picks and Save.";
    }
  }
  return errorText(error);
}

/** Build the only allowed mascot asset paths; manifests never supply a URL or filesystem path. */
export function mascotAssetPath(id: string, revision: string, role: "model" | "poster"): string {
  if (!id || !revision || (role !== "model" && role !== "poster")) throw new Error("Invalid mascot asset reference");
  return `/agents/mascots/${encodeURIComponent(id)}/${encodeURIComponent(revision)}/${role}`;
}

/** The engine's 409 for an agent that cannot restart itself: it started before Restart Agent existed (#968). */
export function isAgentTooOld(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && error.message.includes("too old to restart itself");
}

/** A failure as a sentence for the page: no HTTP status, capitalized. */
export function errorText(reason: unknown): string {
  if (
    reason instanceof TypeError &&
    ["Failed to fetch", "Load failed", "NetworkError when attempting to fetch resource."].includes(reason.message)
  ) {
    return "Kollab is not answering. Try again in a moment.";
  }
  const text = (reason instanceof Error ? reason.message : String(reason)).replace(/^\d{3}: /, "");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/**
 * Panels served with no engine session (spec "TUI and Web UI", R4-N7): a halted
 * machine runs no daemon, so these go to `/network/halt/{name}?folder=`.
 */
export const SESSIONLESS_PANELS = new Set(["connect-halt", "connect-halt-new"]);

/** The panels the engine serves with no session at all: first-run setup (#1114/#1115). */
export const SETUP_PANELS = new Set(["setup", "connect"]);

export type AgentSettingsApi = Pick<EngineApi,
  | "getAgentDefinition" | "updateAgentPrompt" | "updateAgentDefinition"
  | "listSkills" | "listTools" | "listProfiles" | "listAgentTypes" | "createAgentType"
  | "getAgentType" | "updateAgentType" | "listAgentTypeVersions" | "restoreAgentTypeVersion"
>;

export class EngineApi {
  /** The folder the session-less halt panels ask about (the open chat's, else the sidebar's). */
  haltFolder = "";
  private baseUrl: string;
  private token: string | null;
  private config: Promise<EngineConfig | null> | null = null;
  private tokenRefresh: Promise<boolean> | null = null;

  constructor(baseUrl = "http://127.0.0.1:7433") {
    this.baseUrl = baseUrl.replace(/\/$/, "");
    this.token = null;
  }

  setBaseUrl(baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/$/, "");
  }

  setToken(token: string | null) {
    this.token = token;
  }

  getToken() {
    return this.token;
  }

  /** A ws:// or wss:// URL on the engine for `path` (e.g. "/code/terminal"), after the engine URL/token are known. */
  async websocketUrl(path: string) {
    await this.loadConfig();
    return `${this.baseUrl.replace(/^http/, "ws")}${path}`;
  }

  assistantUrl(sessionId: string) {
    return `${this.baseUrl}/sessions/${encodeURIComponent(sessionId)}/assistant`;
  }

  private headers(extra: HeadersInit = {}): Headers {
    const headers = new Headers(extra);
    if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    if (this.token) headers.set("Authorization", `Bearer ${this.token}`);
    return headers;
  }

  refreshToken(): Promise<boolean> {
    if (!this.tokenRefresh) {
      const pending = this.refreshTokenOnce();
      const refresh = pending.finally(() => {
        if (this.tokenRefresh === refresh) this.tokenRefresh = null;
      });
      this.tokenRefresh = refresh;
    }
    return this.tokenRefresh;
  }

  private async refreshTokenOnce() {
    try {
      const response = await fetch("/api/config", { cache: "no-store" });
      if (response.status === 404) return false;
      if (!response.ok) {
        let detail = response.statusText || "WebUI authentication refresh failed.";
        let body: unknown;
        try {
          body = await response.json();
          const raw = (body as { detail?: unknown } | null)?.detail;
          if (typeof raw === "string" && raw) detail = raw;
        } catch {
          // Keep status text for non-JSON errors.
        }
        throw new ApiError(detail, response.status, body);
      }
      const config = (await response.json()) as EngineConfig;
      if (config.token && config.token !== this.token) {
        this.token = config.token;
        // A prior app version persisted this key. Remove it without making the
        // current token itself persistent in browser storage.
        try {
          localStorage.removeItem("kollabor_token");
        } catch {
          // Storage can be disabled in private browsing; the in-memory token is
          // still enough for this request and the next retry.
        }
        return true;
      }
    } catch (error) {
      if (error instanceof ApiError) throw error;
      // Standalone builds may not have the WebUI config proxy.
    }
    return false;
  }

  async request(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
    // Requests fired on mount (the session poll) would otherwise go to the
    // default URL without a token before the config arrives.
    await this.loadConfig();
    const usedToken = this.token;
    const response = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers: this.headers(init.headers),
    }).catch((error: unknown) => {
      if (error instanceof TypeError) {
        const message = errorText(error);
        if (message === "Kollab is not answering. Try again in a moment.") throw new TypeError(message);
      }
      throw error;
    });
    if (response.status === 401 && retry) {
      if (this.token !== usedToken || (await this.refreshToken())) {
        return this.request(path, init, false);
      }
    }
    if (!response.ok) {
      let detail = response.statusText || `HTTP ${response.status}`;
      let body: unknown;
      try {
        body = await response.json();
        const raw = (body as { detail?: unknown } | null)?.detail;
        if (typeof raw === "string" && raw) detail = raw;
      } catch {
        // Keep status text for non-JSON errors.
      }
      throw new ApiError(detail, response.status, body);
    }
    return response;
  }

  async json<T>(path: string, init: RequestInit = {}) {
    return (await (await this.request(path, init)).json()) as T;
  }

  /** Load the engine URL/token; report explicit WebUI access denials to the page. */
  loadConfig() {
    if (this.config) return this.config;
    const pending = (async () => {
      try {
        const response = await fetch("/api/config", { cache: "no-store" });
        if (response.status === 404) return null;
        if (!response.ok) {
          let detail = response.statusText || "WebUI configuration is unavailable.";
          let body: unknown;
          try {
            body = await response.json();
            const raw = (body as { detail?: unknown } | null)?.detail;
            if (typeof raw === "string" && raw) detail = raw;
          } catch {
            // Keep status text for non-JSON errors.
          }
          throw new ApiError(detail, response.status, body);
        }
        const config = (await response.json()) as EngineConfig;
        if (config.engine_url) this.setBaseUrl(config.engine_url);
        if (config.token) this.setToken(config.token);
        return config;
      } catch (error) {
        if (error instanceof ApiError) throw error;
        // Standalone builds may not have the WebUI config proxy.
        return null;
      }
    })();
    this.config = pending.catch((error) => {
      this.config = null;
      throw error;
    });
    return this.config;
  }

  remoteAgentSettingsAccess(sessionId: string) {
    return this.remoteAgentSettingsCall<{ remote_edits: boolean }>(sessionId, "access");
  }

  localRemoteEdits(allowed?: boolean) {
    return this.json<{ remote_edits: boolean }>("/device-settings/remote-edits", allowed === undefined ? {} : {
      method: "PUT",
      body: JSON.stringify({ remote_edits: allowed }),
    });
  }

  private remoteAgentSettingsCall<T>(sessionId: string, operation: string, data: object = {}) {
    return this.json<T>(`/sessions/${encodeURIComponent(sessionId)}/agent-settings/${operation}`, {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  remoteDeviceSettings(sessionId: string): EngineApi {
    const engine = this;
    const prefix = `/sessions/${encodeURIComponent(sessionId)}/agent-settings`;
    const panelsPrefix = `/sessions/${encodeURIComponent(sessionId)}/panels/`;
    return new class extends EngineApi {
      override async installAcpAdapter(adapter: string) {
        const deadline = Date.now() + 10 * 60 * 1000;
        const timeoutResult = {
          success: false as const,
          message: "The install is taking longer than expected. Press Install to check again.",
        };
        const call = (operation: string) => engine.remoteAgentSettingsCall<{ state: string; message: string }>(
          sessionId, operation, { adapter },
        );
        const callUntilDeadline = (operation: string) => {
          const remaining = deadline - Date.now();
          if (remaining <= 0) return Promise.resolve(null);
          let timer: ReturnType<typeof setTimeout> | undefined;
          return Promise.race([
            call(operation).then((value) => ({ value })),
            new Promise<null>((resolve) => {
              timer = setTimeout(() => resolve(null), remaining);
            }),
          ]).finally(() => {
            if (timer !== undefined) clearTimeout(timer);
          });
        };
        const started = await callUntilDeadline("adapter_install");
        if (!started) return timeoutResult;
        let result = started.value;
        while (result.state === "installing") {
          const remaining = deadline - Date.now();
          if (remaining <= 0) return timeoutResult;
          await new Promise((resolve) => setTimeout(resolve, Math.min(2000, remaining)));
          const next = await callUntilDeadline("adapter_install_state");
          if (!next) return timeoutResult;
          result = next.value;
        }
        return { success: result.state === "done", message: result.state === "done" ? "" : result.message };
      }

      override request(path: string, init: RequestInit = {}) {
        const method = (init.method ?? "GET").toUpperCase();
        const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
        if (path.startsWith(panelsPrefix)) {
          const [panel, , action] = path.slice(panelsPrefix.length).split("?", 1)[0].split("/");
          const operation = method === "GET" ? "read_panel" : "save_panel";
          return engine.request(`${prefix}/${operation}`, {
            method: "POST", body: JSON.stringify({ panel, action, body }), signal: init.signal,
          });
        }
        return engine.request(`${prefix}/resource`, {
          method: "POST",
          body: JSON.stringify({ method, resource: path, body }),
          signal: init.signal,
        });
      }
    }();
  }

  remoteAgentSettings(sessionId: string): AgentSettingsApi {
    const call = <K extends keyof AgentSettingsApi>(_method: K, operation: string, data?: object) =>
      this.remoteAgentSettingsCall<Awaited<ReturnType<AgentSettingsApi[K]>>>(sessionId, operation, data);
    return {
      getAgentDefinition: () => call("getAgentDefinition", "definition"),
      updateAgentPrompt: (_name, body) => call("updateAgentPrompt", "save_prompt", { body }),
      updateAgentDefinition: (_name, body) => call("updateAgentDefinition", "save_definition", { body }),
      listSkills: () => call("listSkills", "skills"),
      listTools: () => call("listTools", "tools"),
      listProfiles: () => call("listProfiles", "profiles"),
      listAgentTypes: () => call("listAgentTypes", "types"),
      createAgentType: (body) => call("createAgentType", "create_type", { body }),
      getAgentType: (slug) => call("getAgentType", "type", { slug }),
      listAgentTypeVersions: (slug) => call("listAgentTypeVersions", "type_versions", { slug }),
      updateAgentType: (slug, body) => call("updateAgentType", "save_type", { slug, body }),
      restoreAgentTypeVersion: (slug, version, body) =>
        call("restoreAgentTypeVersion", "restore_type", { slug, version, body }),
    };
  }

  listSessions(signal?: AbortSignal) {
    return this.json<{
      sessions: Session[];
      offline?: OfflineAgent[];
      network?: AgentNetwork;
      hidden?: HiddenAgent[];
      order?: string[];
      order_revision?: number;
      order_warning?: string | null;
      dock_revision?: number | null;
    }>("/sessions", signal ? { signal } : undefined);
  }

  phoneLinkState(refresh = false) {
    return this.json<PhoneLinkState>(
      refresh ? "/phonelink/refresh" : "/phonelink",
      {
        method: refresh ? "POST" : "GET",
        headers: phoneLinkHeaders(),
        cache: "no-store",
      },
    );
  }

  linkPhone(name: string) {
    return this.json<PhoneLinkOffer>("/phonelink/phones", {
      method: "POST",
      headers: phoneLinkHeaders(),
      body: JSON.stringify({ name }),
      cache: "no-store",
    });
  }

  approvePhoneLink(id: string, key: string, confirmationShown = false) {
    return this.json<PhoneLinkState>(
      `/phonelink/phones/${encodeURIComponent(id)}/approve`,
      {
        method: "POST",
        headers: phoneLinkHeaders(confirmationShown),
        body: JSON.stringify({ key }),
        cache: "no-store",
      },
    );
  }

  revokePhoneLink(id: string, confirmationShown = false) {
    return this.json<PhoneLinkState>(
      `/phonelink/phones/${encodeURIComponent(id)}`,
      {
        method: "DELETE",
        headers: phoneLinkHeaders(confirmationShown),
        cache: "no-store",
      },
    );
  }

  phoneNotifications() {
    return this.json<PhoneNotifications>("/phonelink/notifications", {
      headers: phoneLinkHeaders(),
      cache: "no-store",
    });
  }

  /** Tell this phone from now on; null stops it. */
  savePhoneNotifications(
    entry: (Omit<PhoneNotifications, "platforms" | "on"> & { platform: string; token: string; key: string }) | null,
  ) {
    return this.json<{ on: boolean }>("/phonelink/notifications", {
      method: entry ? "PUT" : "DELETE",
      headers: phoneLinkHeaders(),
      body: entry && JSON.stringify(entry),
      cache: "no-store",
    });
  }

  /** Hide a sidebar row for every client of this engine; resolves to the rows hidden now. */
  hideAgent(entry: HiddenAgent) {
    return this.json<{ hidden: HiddenAgent[] }>("/sidebar/hide", { method: "POST", body: JSON.stringify(entry) });
  }

  /** Read the engine-owned sidebar order and any recovery warning. */
  getSidebarOrder() {
    return this.json<{ order: string[]; revision: number; warning: string | null }>("/sidebar/order");
  }

  /** Save an order only when the engine revision still matches this client. */
  saveSidebarOrder(order: string[], revision: number) {
    return this.json<{ order: string[]; revision: number; warning: string | null }>("/sidebar/order", {
      method: "POST",
      body: JSON.stringify({ order, revision }),
    });
  }

  /** Show a hidden row again. */
  showAgent(key: string) {
    return this.json<{ hidden: HiddenAgent[] }>("/sidebar/unhide", { method: "POST", body: JSON.stringify({ key }) });
  }

  showAllAgents() {
    return this.json<{ hidden: HiddenAgent[] }>("/sidebar/unhide", { method: "POST", body: JSON.stringify({ all: true }) });
  }


  // Update routes are engine routes, so a paired phone reaches them through the relay (#3048).
  checkForUpdate(refresh = false) {
    return this.json<UpdateCheckResponse>(`/update/check${refresh ? "?refresh=true" : ""}`, { cache: "no-store" });
  }

  dismissUpdate(version: string) {
    return this.json<{ dismissed_version: string }>("/update/dismiss", {
      method: "POST",
      body: JSON.stringify({ version }),
    });
  }

  remindUpdateLater(version: string) {
    return this.json<{ snoozed_version: string }>("/update/remind-later", {
      method: "POST",
      body: JSON.stringify({ version }),
    });
  }

  applyUpdate() {
    return this.json<UpdateApplyResponse>("/update/apply", { method: "POST" });
  }

  getSession(sessionId: string) {
    return this.json<Session>(`/sessions/${encodeURIComponent(sessionId)}`);
  }

  getSessionState(sessionId: string) {
    return this.json<SessionState>(
      `/sessions/${encodeURIComponent(sessionId)}/state`,
    );
  }

  getSessionContext(sessionId: string) {
    return this.json<SessionContext>(
      `/sessions/${encodeURIComponent(sessionId)}/context`,
    );
  }

  setContextThreshold(sessionId: string, tokens: number | null, scope: "session" | "loadout") {
    return this.json<SessionContext>(
      `/sessions/${encodeURIComponent(sessionId)}/context/threshold`,
      { method: "PUT", body: JSON.stringify({ tokens, scope }) },
    );
  }

  compactSession(sessionId: string) {
    return this.json<CompactSessionResponse>(
      `/sessions/${encodeURIComponent(sessionId)}/compact`,
      { method: "POST" },
    );
  }

  listCommands(sessionId: string) {
    return this.json<{ session_id: string; commands: SlashCommand[] }>(
      `/sessions/${encodeURIComponent(sessionId)}/commands`,
    );
  }

  /** One panel's current screen. Query params carry non-sensitive filters only. */
  getPanel(
    sessionId: string,
    name: string,
    params: Record<string, string> = {},
    signal?: AbortSignal,
  ) {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, value]) => value !== ""),
    ).toString();
    const queryless = SESSIONLESS_PANELS.has(name) || (sessionId === "" && SETUP_PANELS.has(name));
    return this.json<PanelDescription>(
      queryless
        ? this.panelPath(sessionId, name) // the halt and setup panels take no filters
        : `${this.panelPath(sessionId, name)}${query ? `?${query}` : ""}`,
      { signal },
    );
  }

  /**
   * `/network/halt/{name}?folder=` for SESSIONLESS_PANELS, `/setup/panels/{name}`
   * for the setup family with no session (#1114/#1115), and
   * `/sessions/{id}/panels/{name}` for the rest.
   */
  panelPath(sessionId: string, name: string, suffix = ""): string {
    if (SESSIONLESS_PANELS.has(name)) {
      return `/network/halt/${encodeURIComponent(name)}${suffix}?folder=${encodeURIComponent(this.haltFolder)}`;
    }
    if (sessionId === "" && SETUP_PANELS.has(name)) {
      return `/setup/panels/${encodeURIComponent(name)}${suffix}`;
    }
    return `/sessions/${encodeURIComponent(sessionId)}/panels/${encodeURIComponent(name)}${suffix}`;
  }

  /** The halt screen for one folder with no chat open (the sidebar's halted line). */
  haltPanel(folder: string, signal?: AbortSignal) {
    return this.json<PanelDescription>(
      `/network/halt/connect-halt?folder=${encodeURIComponent(folder)}`,
      { signal },
    );
  }

  /**
   * Run one panel action. Every payload goes in the POST body (secrets and
   * join codes never reach a URL). A 400 with per-field `errors` comes back as
   * `{ ok: false, errors }`; every other failure throws.
   */
  async panelAction(
    sessionId: string,
    name: string,
    action: string,
    payload: Record<string, unknown> = {},
    signal?: AbortSignal,
  ): Promise<PanelActionResult> {
    try {
      return await this.json<PanelActionResult>(
        this.panelPath(sessionId, name, `/actions/${encodeURIComponent(action)}`),
        { method: "POST", body: JSON.stringify(payload), signal },
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        const failure = panelFailure(error.body);
        if (failure) return failure;
      }
      throw error;
    }
  }

  createSession(body: Record<string, unknown> = {}) {
    return this.json<Session>("/sessions", {
      method: "POST",
      body: JSON.stringify(body),
      headers: { "X-Kollab-Session-Source": "webui" },
    });
  }

  setSessionProfile(
    sessionId: string,
    name: string,
    model?: string,
    effort?: string,
    remember = true, // false: a default or a retry, not a choice the agent should keep (#2312)
  ) {
    return this.json<Session>(
      `/sessions/${encodeURIComponent(sessionId)}/profile`,
      {
        method: "POST",
        body: JSON.stringify({ name, model, effort, ...(remember ? {} : { remember: false }) }),
      },
    );
  }

  deleteSession(sessionId: string) {
    return this.json<{ ok: boolean }>(`/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    });
  }

  /** The session's stored sent images, oldest first (#1088). */
  listMedia(sessionId: string) {
    return this.json<{ session_id: string; media: MediaEntry[] }>(
      `/media?session_id=${encodeURIComponent(sessionId)}`,
    );
  }

  /** The engine path that serves one stored image; the request adds the bearer token. */
  mediaPath(ref: string) {
    return `/media/${encodeURIComponent(ref)}`;
  }

  /** The session's spilled tool outputs (its Gallery artifacts), newest first. */
  listArtifacts(sessionId: string) {
    return this.json<{ session_id: string; artifacts: Array<{ ref: string; name: string; bytes: number; modified: string }> }>(
      `/sessions/${encodeURIComponent(sessionId)}/artifacts`,
    );
  }

  /** One spilled tool output's text (capped by the engine). */
  readArtifact(sessionId: string, ref: string) {
    return this.json<{ session_id: string; ref: string; truncated: boolean; content: string }>(
      `/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(ref)}`,
    );
  }

  getHistoryPage(sessionId: string, options: HistoryPageOptions = {}) {
    const query = new URLSearchParams();
    if (options.limit !== undefined) query.set("limit", String(options.limit));
    if (options.before) query.set("before", options.before);
    if (options.after) query.set("after", options.after);
    query.set("tool_output", options.toolOutput ?? "preview");
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return this.json<HistoryPage>(
      `/sessions/${encodeURIComponent(sessionId)}/history${suffix}`,
      options.signal ? { signal: options.signal } : undefined,
    );
  }

  getHistoryOutput(sessionId: string, reference: string) {
    const query = new URLSearchParams({ ref: reference });
    return this.json<{ session_id: string; content: unknown }>(
      `/sessions/${encodeURIComponent(sessionId)}/history/output?${query}`,
    );
  }

  getChatStreamToolOutput(
    sessionId: string,
    rowId: string,
    toolCallId: string,
    outputRevision: string,
    options: { offset: number; limit?: number } = { offset: 0 },
  ) {
    if (!/^[0-9a-f]{64}$/.test(outputRevision)) {
      throw new RangeError("Tool output revision must be a SHA-256 hex digest.");
    }
    const offset = options.offset;
    if (!Number.isSafeInteger(offset) || offset < 0) {
      throw new RangeError("Tool output offset must be a non-negative integer.");
    }
    const requestedLimit = options.limit ?? CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE;
    if (!Number.isSafeInteger(requestedLimit) || requestedLimit < 1) {
      throw new RangeError("Tool output limit must be a positive integer.");
    }
    const limit = Math.min(requestedLimit, CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE);
    const query = new URLSearchParams({
      tool_call_id: toolCallId,
      output_revision: outputRevision,
      offset: String(offset),
      limit: String(limit),
    });
    return this.json<ChatStreamToolOutputChunk>(
      `/sessions/${encodeURIComponent(sessionId)}/chat-stream/rows/${encodeURIComponent(rowId)}/tool-output?${query}`,
    );
  }

  getChatStreamContent(
    sessionId: string,
    rowId: string,
    partIndex: number,
    field: ChatStreamContentField,
    outputRevision: string,
    options: { offset: number; limit?: number } = { offset: 0 },
  ) {
    if (!Number.isSafeInteger(partIndex) || partIndex < 0) {
      throw new RangeError("Chat stream content part index must be a non-negative integer.");
    }
    if (field !== "text" && field !== "reasoning" && field !== "args" && field !== "part") {
      throw new RangeError("Chat stream content field is invalid.");
    }
    if (!/^[0-9a-f]{64}$/.test(outputRevision)) {
      throw new RangeError("Chat stream content revision must be a SHA-256 hex digest.");
    }
    const offset = options.offset;
    if (!Number.isSafeInteger(offset) || offset < 0) {
      throw new RangeError("Chat stream content offset must be a non-negative integer.");
    }
    const requestedLimit = options.limit ?? CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE;
    if (!Number.isSafeInteger(requestedLimit) || requestedLimit < 1) {
      throw new RangeError("Chat stream content limit must be a positive integer.");
    }
    const limit = Math.min(requestedLimit, CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE);
    const query = new URLSearchParams({
      part_index: String(partIndex),
      field,
      output_revision: outputRevision,
      offset: String(offset),
      limit: String(limit),
    });
    return this.json<ChatStreamContentChunk>(
      `/sessions/${encodeURIComponent(sessionId)}/chat-stream/rows/${encodeURIComponent(rowId)}/content?${query}`,
    );
  }

  getChatStreamParts(
    sessionId: string,
    rowId: string,
    outputRevision: string,
    options: { offset: number; limit?: number } = { offset: 0 },
  ) {
    if (!/^[0-9a-f]{64}$/.test(outputRevision)) {
      throw new RangeError("Chat stream parts revision must be a SHA-256 hex digest.");
    }
    const offset = options.offset;
    if (!Number.isSafeInteger(offset) || offset < 0) {
      throw new RangeError("Chat stream parts offset must be a non-negative integer.");
    }
    const requestedLimit = options.limit ?? CHAT_STREAM_PART_PAGE_SIZE;
    if (!Number.isSafeInteger(requestedLimit) || requestedLimit < 1) {
      throw new RangeError("Chat stream parts limit must be a positive integer.");
    }
    const limit = Math.min(requestedLimit, CHAT_STREAM_PART_PAGE_SIZE);
    const query = new URLSearchParams({
      output_revision: outputRevision,
      offset: String(offset),
      limit: String(limit),
    });
    return this.json<ChatStreamPartsPage>(
      `/sessions/${encodeURIComponent(sessionId)}/chat-stream/rows/${encodeURIComponent(rowId)}/parts?${query}`,
    );
  }

  getHistoryMetadata(sessionId: string, reference: string) {
    const query = new URLSearchParams({ ref: reference });
    return this.json<{ session_id: string; metadata: Record<string, unknown> }>(
      `/sessions/${encodeURIComponent(sessionId)}/history/metadata?${query}`,
    );
  }

  /** Preserve the existing full/limited history consumer contract. */
  async getHistory(sessionId: string, limit?: number, signal?: AbortSignal) {
    const targetCount = limit && Number.isFinite(limit) && limit > 0
      ? Math.floor(limit)
      : Number.POSITIVE_INFINITY;
    const firstLimit = Number.isFinite(targetCount)
      ? Math.min(HISTORY_MAX_PAGE_SIZE, targetCount)
      : HISTORY_MAX_PAGE_SIZE;
    // Trajectory and voice mode read whole tool output, so they page in full.
    const first = await this.getHistoryPage(sessionId, {
      limit: firstLimit,
      toolOutput: "full",
      signal,
    });
    let page = first;
    let history = [...page.history];
    let startIndex = page.start_index;
    let lastTurnError = page.last_turn_error ?? null;
    let lastTurnErrorIndex = lastTurnError
      ? page.start_index + lastTurnError.history_length
      : null;

    while (
      history.length < targetCount &&
      page.has_more_older &&
      page.older_cursor
    ) {
      const nextLimit = Number.isFinite(targetCount)
        ? Math.min(HISTORY_MAX_PAGE_SIZE, targetCount - history.length)
        : HISTORY_MAX_PAGE_SIZE;
      page = await this.getHistoryPage(sessionId, {
        limit: nextLimit,
        before: page.older_cursor,
        toolOutput: "full",
        signal,
      });
      history = [...page.history, ...history];
      startIndex = page.start_index;
      if (!lastTurnError && page.last_turn_error) {
        lastTurnError = page.last_turn_error;
        lastTurnErrorIndex = page.start_index + page.last_turn_error.history_length;
      }
    }

    return {
      history,
      last_turn_error: lastTurnError && lastTurnErrorIndex !== null
        ? { ...lastTurnError, history_length: lastTurnErrorIndex - startIndex }
        : null,
      source: first.source,
      stale: first.stale,
    };
  }

  /** Restart one chat's detached agent on the installed code, keeping its conversation. */
  restartAgent(sessionId: string) {
    return this.json<{ ok: boolean; session_id: string; restarting: boolean; waiting_for_turn: boolean }>(
      `/sessions/${encodeURIComponent(sessionId)}/restart-agent`,
      { method: "POST" },
    );
  }

  clearHistory(sessionId: string) {
    return this.json<{ ok: boolean }>(
      `/sessions/${encodeURIComponent(sessionId)}/history`,
      { method: "DELETE" },
    );
  }

  getPermissions(sessionId: string) {
    return this.json<{
      pending_prompts: PermissionPrompt[];
      approval_mode?: string;
    }>(`/sessions/${encodeURIComponent(sessionId)}/permissions`);
  }

  /**
   * Follow the daemon's session after a browser reload. The endpoint is SSE
   * and runs across turns (a queued turn's first events follow the last
   * turn_complete at once); it ends after the engine's idle timeout or a
   * daemon exit. Callers provide an AbortSignal so a session switch can stop
   * the reconnect without leaking a subscription.
   * onOpen runs once the engine holds the subscription (it subscribes before
   * it answers): an event that fired earlier is gone, so a caller that may
   * have missed one reloads then.
   */
  streamEvents(
    sessionId: string,
    signal?: AbortSignal,
    onEvent?: (event: SessionEvent) => void,
    onOpen?: () => void,
  ): Promise<void> {
    return this.streamSse<SessionEvent>(`/sessions/${encodeURIComponent(sessionId)}/events`, signal, onEvent, onOpen);
  }

  /** Follow the daemon-owned ordered transcript, resuming only with a full cursor. */
  streamChatEvents(
    sessionId: string,
    cursor: ChatStreamCursor | null,
    signal?: AbortSignal,
    onEvent?: (event: ChatStreamEvent) => void,
    onOpen?: () => void,
    onMalformedData?: () => void,
  ): Promise<void> {
    const query = new URLSearchParams();
    if (cursor !== null) {
      query.set("after", String(cursor.after));
      query.set("conversation_uid", cursor.conversation_uid);
      query.set("generation", cursor.generation);
    }
    const encoded = query.toString();
    const suffix = encoded ? `?${encoded}` : "";
    return this.streamSse<ChatStreamEvent>(
      `/sessions/${encodeURIComponent(sessionId)}/stream${suffix}`,
      signal,
      onEvent,
      onOpen,
      onMalformedData,
    );
  }

  /**
   * Reads an engine SSE stream (`path`), calling `onEvent` with each frame's JSON `data`; resolves when the
   * stream ends. Shared by the session stream above and the plugin streams (`GET /plugins/events`,
   * `GET /plugins/{id}/events`). onOpen runs once the engine answered, after it holds the subscription.
   */
  async streamSse<T = unknown>(
    path: string,
    signal?: AbortSignal,
    onEvent?: (event: T) => void,
    onOpen?: () => void,
    onMalformedData?: () => void,
  ): Promise<void> {
    const response = await this.request(path, { method: "GET", signal });
    if (!response.body) throw new Error("event stream response has no body");
    onOpen?.();
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let streamEnded = false;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          streamEnded = true;
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() || "";
        for (const frame of frames) {
          const data = frame
            .split(/\r?\n/)
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5).trimStart())
            .join("\n");
          if (!data) continue;
          try {
            onEvent?.(JSON.parse(data) as T);
          } catch {
            if (onMalformedData) { onMalformedData(); return; }
            // Other stream consumers ignore non-JSON frames.
          }
        }
      }
      buffer += decoder.decode();
      if (buffer.trim()) {
        const data = buffer
          .split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart())
          .join("\n");
        if (data) {
          try {
            onEvent?.(JSON.parse(data) as T);
          } catch {
            if (onMalformedData) onMalformedData();
            // Other stream consumers ignore a partial trailing frame.
          }
        }
      }
    } finally {
      if (!streamEnded) void reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  respondPermission(
    sessionId: string,
    toolId: string,
    permissionId: string,
    decision: "approve" | "deny",
    scope = "once",
  ) {
    return this.json<{ ok: boolean }>(
      `/sessions/${encodeURIComponent(sessionId)}/permission`,
      {
        method: "POST",
        body: JSON.stringify({ tool_id: toolId, permission_id: permissionId, decision, scope }),
      },
    );
  }

  setSpendLimit(sessionId: string, limitUsd: number | null) {
    return this.json<SpendLimit>(`/sessions/${encodeURIComponent(sessionId)}/spend-limit`, {
      method: "PUT",
      body: JSON.stringify({ limit_usd: limitUsd }),
    });
  }

  setApprovalMode(sessionId: string, mode: string) {
    return this.json<{ ok: boolean; mode?: string }>(
      `/sessions/${encodeURIComponent(sessionId)}/permissions/mode`,
      { method: "POST", body: JSON.stringify({ mode }) },
    );
  }

  /** Puts the session's agent on the hub mesh, or takes it off, live. */
  setSessionHub(sessionId: string, enabled: boolean) {
    return this.json<{ ok: boolean; hub?: boolean }>(`/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: JSON.stringify({ hub: enabled }),
    });
  }

  cancel(sessionId: string) {
    return this.json<{ ok: boolean }>(
      `/sessions/${encodeURIComponent(sessionId)}/cancel`,
      { method: "POST" },
    );
  }

  cancelOwned(sessionId: string, requestId: string) {
    return this.json<{ ok: boolean; cancelled: boolean }>(
      `/sessions/${encodeURIComponent(sessionId)}/cancel-owned`,
      { method: "POST", body: JSON.stringify({ request_id: requestId }) },
    );
  }

  /**
   * Choices for `workspace`'s own profiles and loadouts (empty: the engine's folder). `refresh` is the picker's
   * Retry: the engine probes the harnesses whose list is incomplete again. `session` is an agent on another
   * computer: its own daemon lists the choices (#2296).
   */
  listModelChoices(workspace = "", refresh = false, session = "") {
    const query = [
      workspace ? `workspace=${encodeURIComponent(workspace)}` : "",
      refresh ? "refresh=true" : "",
      session ? `session=${encodeURIComponent(session)}` : "",
    ]
      .filter(Boolean)
      .join("&");
    return this.json<{
      choices: ModelChoice[];
      discovery?: Record<string, { status: "ready" | "partial" | "unavailable"; message?: string; more?: boolean }>;
    }>(query ? `/profiles/choices?${query}` : "/profiles/choices");
  }

  /** The profiles, and the default loadout of `workspace` (empty: the engine's own folder). `session` names an
   * agent on another computer: its daemon lists its own profiles (#2304). */
  listProfiles(workspace = "", session = "") {
    const query = session
      ? `?session=${encodeURIComponent(session)}`
      : workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<{
      profiles: Profile[];
      active?: string;
      /** Every provider the engine can run, for the profile editor. */
      providers?: string[];
      /** Invalid user profiles skipped while loading; names map to safe diagnostics. */
      invalid_profiles?: Record<string, string>;
      /** What New Session starts on; null when no default loadout is set. */
      default_loadout?: DefaultLoadout | null;
    }>(`/profiles${query}`);
  }

  listLoadouts() {
    return this.json<{ loadouts: Loadout[]; count: number }>("/loadouts");
  }

  createLoadout(body: LoadoutWrite) {
    return this.json<Loadout>("/loadouts", { method: "POST", body: JSON.stringify(body) });
  }

  updateLoadout(name: string, body: LoadoutUpdate) {
    return this.json<Loadout>(`/loadouts/${encodeURIComponent(name)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  deleteLoadout(name: string) {
    return this.json<{ deleted: string; cleared: string[] }>(`/loadouts/${encodeURIComponent(name)}`, {
      method: "DELETE",
    });
  }

  getJobs() {
    return this.json<Jobs>("/jobs");
  }

  putJobs(body: Partial<Record<JobName, Partial<JobAssignment>>>) {
    return this.json<Jobs>("/jobs", { method: "PUT", body: JSON.stringify(body) });
  }

  createProfile(body: ProfileWrite) {
    return this.json<Profile & { created?: boolean; folder_kept_old?: string }>("/profiles", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  updateProfile(name: string, body: ProfileUpdate) {
    return this.json<Profile & { updated?: boolean; folder_kept_old?: string }>(
      `/profiles/${encodeURIComponent(name)}`,
      { method: "PUT", body: JSON.stringify(body) },
    );
  }

  deleteProfile(name: string) {
    return this.json<{ deleted: boolean }>(
      `/profiles/${encodeURIComponent(name)}`,
      { method: "DELETE" },
    );
  }

  testProfile(name: string) {
    return this.json<{
      success: boolean;
      message?: string;
      error?: string;
      latency_ms?: number;
      warning?: string;
      installable?: string;
    }>(`/profiles/${encodeURIComponent(name)}/test`, { method: "POST" });
  }

  checkProvider(body: ProfileWrite) {
    return this.json<{ success: boolean; message: string; models: string[]; error?: string; install_command?: string; installable?: string }>("/profiles/check", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  /** Availability is device-local. Unknown must never be treated as missing (#3885). */
  listAcpAvailability(signal?: AbortSignal) {
    return this.json<{ harnesses?: Record<string, "available" | "missing" | "unknown"> }>(
      "/profiles/acp/availability", signal ? { signal } : undefined,
    );
  }

  /** Install one of Kollab's own ACP adapters; the engine picks the package, never this call. */
  installAcpAdapter(adapter: string) {
    return this.json<{ success: boolean; message: string; path?: string; error?: string }>("/profiles/acp/install", {
      method: "POST",
      body: JSON.stringify({ adapter }),
    });
  }

  /** Every gem's live state on this computer, whatever folder it runs in: the sidebar's view. */
  listAgentPool(refresh = false, signal?: AbortSignal) {
    return this.json<AgentPoolResponse>(`/agents?scope=computer${refresh ? "&refresh=true" : ""}`, signal ? { signal } : undefined);
  }

  /** What New Session may start in one folder (empty: the engine's own).
   * `available` / `active` are that folder's only: a gem running in another folder is free here. */
  listLaunchPool(workspace = "", signal?: AbortSignal, refresh = true) {
    const query = new URLSearchParams(refresh ? { refresh: "true" } : {});
    if (workspace) query.set("workspace", workspace);
    return this.json<AgentPoolResponse>(`/agents?${query}`, signal ? { signal } : undefined);
  }

  /** Both lists for the background poll, as the engine has them: it reads the computer's agents again every few seconds.
   * What a person does asks for new lists instead: with `refresh`, or with the two calls above. */
  pollAgents(workspace = "", signal?: AbortSignal, refresh = false) {
    return Promise.all([this.listAgentPool(refresh, signal), this.listLaunchPool(workspace, signal, refresh)]);
  }

  /** Every roster the folder can draw from (its own project rosters included), and files that failed to load. */
  listRosters(workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<RostersResponse>(`/rosters${query}`);
  }

  listTeams(workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<TeamsResponse>(`/teams${query}`);
  }

  /** Start the selected team members in launch order; omitted selection fields preserve full-team behavior. */
  launchTeam(
    name: string,
    workspace: string,
    profile?: string,
    selection?: {
      members?: string[];
      memberProfiles?: Record<string, string>;
      memberFolders?: Record<string, string>;
      exclude?: string[];
      lead?: string;
      mission?: string;
    },
  ) {
    return this.json<TeamLaunchResult>(`/teams/${encodeURIComponent(name)}/launch`, {
      method: "POST",
      body: JSON.stringify({
        workspace,
        ...(profile ? { profile } : {}),
        ...(selection?.members !== undefined ? { members: selection.members } : {}),
        ...(selection?.memberProfiles !== undefined ? { member_profiles: selection.memberProfiles } : {}),
        ...(selection?.memberFolders !== undefined ? { member_folders: selection.memberFolders } : {}),
        ...(selection?.exclude !== undefined ? { exclude: selection.exclude } : {}),
        ...(selection?.lead ? { lead: selection.lead } : {}),
        ...(selection?.mission !== undefined ? { mission: selection.mission } : {}),
      }),
    });
  }

  getGemAppearance() {
    return this.json<GemAppearance>("/agents/appearance");
  }

  getMascotCatalog<T>() {
    return this.json<T>("/agents/mascots");
  }

  async getMascotAsset(id: string, revision: string, role: "model" | "poster") {
    return (await this.request(mascotAssetPath(id, revision, role))).blob();
  }

  async getGemHeadshot(key: string) {
    return (await this.request(`/agents/headshot?key=${encodeURIComponent(key)}`)).blob();
  }

  async saveGemHeadshot(key: string, png: Blob) {
    await this.request(`/agents/headshot?key=${encodeURIComponent(key)}`, {
      method: "PUT", headers: { "Content-Type": "image/png" }, body: png,
    });
  }

  saveGemAppearance(appearance: GemAppearance) {
    return this.json<GemAppearance>("/agents/appearance", {
      method: "PUT",
      body: JSON.stringify(appearance),
    });
  }

  /** The engine's folder (New Session's default) and the recent ones, with their live agents. */
  listWorkspaces() {
    return this.json<{ home: WorkspaceEntry; recent: WorkspaceEntry[] }>("/workspaces");
  }

  /** A folder's subfolders (empty path: the home folder). */
  browseWorkspace(path = "") {
    return this.json<{ path: string; name: string; parent: string | null; dirs: string[] }>(
      `/workspaces/browse?path=${encodeURIComponent(path)}`,
    );
  }

  /**
   * Agent bundles (`--agent <name>` in the CLI): the prompt+metadata tier,
   * distinct from the gem identity pool. Any of these can be passed as the
   * `agent` field when creating a session in the same folder: `workspace`
   * (empty: the engine's own) adds that folder's own `.kollab/agents`.
   */
  listAgentBundles(workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<{ bundles: AgentBundleEntry[]; count?: number }>(
      `/agents/bundles${query}`,
    );
  }

  getAgentDefinition(name: string, workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<AgentDefinition>(
      `/agents/bundles/${encodeURIComponent(name)}${query}`,
    );
  }

  updateAgentPrompt(
    name: string,
    body: { text: string; scope: AgentDefinitionScope; workspace?: string },
  ) {
    return this.json<{ name: string; system_prompt: string; layer: AgentDefinitionScope }>(
      `/agents/bundles/${encodeURIComponent(name)}/prompt`,
      { method: "PUT", body: JSON.stringify(body) },
    );
  }

  updateAgentDefinition(
    name: string,
    body: {
      description?: string;
      tools?: string[];
      skills?: string[];
      type?: string | null;
      sections?: string[] | null;
      scope: AgentDefinitionScope;
      workspace?: string;
    },
  ) {
    return this.json<{
      name: string;
      description?: string;
      tools?: string[];
      skills?: string[];
      type?: string | null;
      type_missing?: boolean;
      effective_sections?: string[];
      layer: AgentDefinitionScope;
    }>(
      `/agents/bundles/${encodeURIComponent(name)}/definition`,
      { method: "PUT", body: JSON.stringify(body) },
    );
  }

  listSkills(workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<{ skills: AgentSkill[]; count: number }>(`/skills${query}`);
  }

  listTools() {
    return this.json<{ tools: AgentTool[]; count: number }>("/tools");
  }

  listAgentTypes(workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<{ types: AgentTypeEntry[]; count: number }>(`/agent-types${query}`);
  }

  createAgentType(body: { name: string; description: string; copy_from?: string; section_order?: string[]; enabled_sections?: string[]; tools?: string[]; skills?: string[]; sections?: AgentTypeSection[] }) {
    return this.json<AgentType>("/agent-types", { method: "POST", body: JSON.stringify(body) });
  }

  getAgentType(slug: string, workspace = "") {
    const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
    return this.json<AgentType>(`/agent-types/${encodeURIComponent(slug)}${query}`);
  }

  updateAgentType(slug: string, body: AgentTypeSave) {
    return this.json<AgentType>(`/agent-types/${encodeURIComponent(slug)}`, { method: "PUT", body: JSON.stringify(body) });
  }

  listAgentTypeVersions(slug: string) {
    return this.json<{ versions: { version: number; updated_at: string }[]; count: number }>(`/agent-types/${encodeURIComponent(slug)}/versions`);
  }

  restoreAgentTypeVersion(slug: string, version: number, body: { base_version: number }) {
    return this.json<AgentType>(`/agent-types/${encodeURIComponent(slug)}/versions/${version}/restore`, { method: "POST", body: JSON.stringify(body) });
  }


  createMcpServer(body: McpServerConfig & { name: string }) {
    return this.json<McpServerConfig>("/mcp/servers", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  updateMcpServer(name: string, body: Partial<McpServerConfig>) {
    return this.json<McpServerConfig>(`/mcp/servers/${encodeURIComponent(name)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  deleteMcpServer(name: string) {
    return this.json<{ deleted: boolean }>(
      `/mcp/servers/${encodeURIComponent(name)}`,
      { method: "DELETE" },
    );
  }

  listMcpServers() {
    return this.json<{ servers: Record<string, McpServerConfig> }>(
      "/mcp/servers",
    );
  }

  getSessionMcp(sessionId: string) {
    return this.json<SessionMcp>(
      `/sessions/${encodeURIComponent(sessionId)}/mcp`,
    );
  }

  connectMcp(sessionId: string, serverName: string) {
    return this.json<{ ok: boolean; status?: string; error?: string }>(
      `/sessions/${encodeURIComponent(sessionId)}/mcp/${encodeURIComponent(serverName)}/connect`,
      { method: "POST" },
    );
  }

  disconnectMcp(sessionId: string, serverName: string) {
    return this.json<{ ok: boolean; status?: string }>(
      `/sessions/${encodeURIComponent(sessionId)}/mcp/${encodeURIComponent(serverName)}/disconnect`,
      { method: "POST" },
    );
  }

  listHubAgents(refresh = false) {
    return this.json<{ agents: HubAgent[] }>(
      `/hub/agents${refresh ? "?refresh=true" : ""}`,
    );
  }

  getHubAgentStatus(agentId: string) {
    return this.json<{ agent_id: string; status?: Record<string, unknown>; error?: string }>(
      `/hub/agents/${encodeURIComponent(agentId)}/status`,
    );
  }

  sendHubMessage(target: string, content: string, fromIdentity = "webui", agentId?: string) {
    return this.json<{ ok: boolean; target: string }>("/hub/messages", {
      method: "POST",
      body: JSON.stringify({ target, content, from_identity: fromIdentity, agent_id: agentId }),
    });
  }

  async listHubCronJobs(refresh = false) {
    const view = await this.json<HubCronJobsView>(
      `/hub/cron-jobs${refresh ? "?refresh=true" : ""}`,
    );
    if (!Array.isArray(view?.jobs) || !Array.isArray(view.agents_responded) || !Array.isArray(view.agents_unavailable)) {
      throw new Error("Could not load scheduled jobs. Try refreshing the list.");
    }
    return view;
  }

  listSchedules() {
    return this.json<{ schedules: HubSchedule[]; file: string }>("/hub/schedules");
  }

  createSchedule(fields: HubScheduleFields) {
    return this.json<{ schedule: HubSchedule; via: string }>("/hub/schedules", {
      method: "POST",
      body: JSON.stringify(fields),
    });
  }

  updateSchedule(id: string, fields: HubScheduleFields) {
    return this.json<{ schedule: HubSchedule; via: string }>(
      `/hub/schedules/${encodeURIComponent(id)}`,
      { method: "PUT", body: JSON.stringify(fields) },
    );
  }

  deleteSchedule(id: string) {
    return this.json<{ ok: boolean; via: string }>(
      `/hub/schedules/${encodeURIComponent(id)}`,
      { method: "DELETE" },
    );
  }
}

/** Shared engine client for Web UI modules that do not need an isolated transport. */
export const engineApi = new EngineApi();
