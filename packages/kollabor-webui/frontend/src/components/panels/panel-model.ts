import type { PanelActionResult, PanelField, SlashCommand } from "@/api";

export type SettingsTab =
  | "agent-types"
  | "providers"
  | "session"
  | "configuration"
  | "sidebar"
  | "network"
  | "phonelink"
  | "notifications"
  | "security"
  | "voice"
  | "plugins"
  | "prompts"
  | "cron"
  | "goals";
export type PanelTab = Exclude<
  SettingsTab,
  "sidebar" | "session" | "agent-types" | "providers" | "phonelink" | "notifications" | "security" | "plugins" | "cron" | "goals"
>;
export type SettingsIconKey =
  | "agent-types"
  | "play-circle"
  | "setting-2"
  | "sidebar"
  | "key"
  | "global"
  | "mobile"
  | "notification"
  | "microphone-2"
  | "component"
  | "document-text"
  | "calendar"
  | "flag";

/** A step to run once the tab is ready: `/connect code`, `/connect knocks`. */
export type PanelIntent = "new_code" | "knocks" | "halt" | "add_provider";
/** A screen outside Settings that a slash command opens: the Agents library, the Apps list, What's New. */
export type AppScreen = "agents" | "apps" | "updates";
export type PanelOpenRequest = { tab: SettingsTab; intent?: PanelIntent } | { screen: AppScreen };

/** Tab order, labels and the scope line shown under the title. */
export const SETTINGS_TABS: readonly {
  id: SettingsTab;
  label: string;
  scope: string;
  icon: SettingsIconKey;
}[] = [
  { id: "agent-types", label: "Agent Types", scope: "Reusable defaults for agents in any project", icon: "agent-types" },
  { id: "providers", label: "Providers", scope: "Connections Kollab runs models on and the Profiles assigned to each job", icon: "key" },
  { id: "session", label: "Session", scope: "This session only, not saved", icon: "play-circle" },
  {
    id: "configuration",
    label: "Configuration",
    scope: "Saved to the Project or Global config file",
    icon: "setting-2",
  },
  { id: "sidebar", label: "Sidebar Settings", scope: "Display and motion on this device", icon: "sidebar" },
  { id: "network", label: "Network", scope: "This device's agent network", icon: "global" },
  { id: "phonelink", label: "PhoneLink", scope: "Open this computer’s Kollab on your phone", icon: "mobile" },
  { id: "notifications", label: "Notifications", scope: "What reaches this phone while Kollab is closed", icon: "notification" },
  { id: "security", label: "Security", scope: "Protect the phone app and command approvals", icon: "key" },
  { id: "voice", label: "Voice", scope: "Saved for every chat on the device running Kollab", icon: "microphone-2" },
  { id: "plugins", label: "Plugins", scope: "Plugins installed on this computer", icon: "component" },
  {
    id: "prompts",
    label: "Prompts",
    scope: "Shared libraries and each role's picks, saved in ~/.kollab",
    icon: "document-text",
  },
  {
    id: "cron",
    label: "Schedules",
    scope: "Scheduled prompts on every live agent",
    icon: "calendar",
  },
  {
    id: "goals",
    label: "Goals",
    scope: "Limits and the reviewer for new goals",
    icon: "flag",
  },
];

/** Tabs of the phone app only. */
const PHONE_TABS: readonly SettingsTab[] = ["notifications", "security"];

/** Session controls are part of Agent Settings; phone-only tabs are registered separately. */
export const APP_SETTINGS_TABS = SETTINGS_TABS.filter((item) => item.id !== "session" && !PHONE_TABS.includes(item.id));

/** The daemon panel behind each non-session tab (key == slash command). */
export const PANEL_NAME: Record<PanelTab, string> = {
  configuration: "config",
  network: "connect",
  voice: "voice",
  prompts: "prompts",
};

const TAB_FOR_PANEL: Record<string, SettingsTab> = {
  config: "configuration",
  llm: "providers",
  model: "providers",
  setup: "providers",
  profiles: "providers",
  providers: "providers",
  "add-provider": "providers",
  connect: "network",
  voice: "voice",
  prompts: "prompts",
};

/** Slash commands that open a screen outside Settings (key == the daemon's `panel`, or the typed command). */
const SCREEN_FOR_PANEL: Record<string, AppScreen> = {
  agents: "agents",
  agent: "agents",
  apps: "apps",
  updates: "updates",
};

export const PANEL_COMMAND_NAMES = [...Object.keys(TAB_FOR_PANEL), ...Object.keys(SCREEN_FOR_PANEL)];

const BARE_COMMAND = /^\/([A-Za-z0-9][A-Za-z0-9_-]*)(?:[ \t]+([A-Za-z]+))?$/;

/**
 * The panel a composer line opens, or null when it is an ordinary message.
 * Only a bare command opens one (`/config`, `/m`), plus `/connect code` and
 * `/connect knocks`. Anything with other arguments goes to the daemon as typed.
 */
export function panelCommandRequest(
  text: string,
  commands: readonly SlashCommand[],
): PanelOpenRequest | null {
  const match = BARE_COMMAND.exec(text.trim());
  if (!match) return null;
  const word = match[1].toLowerCase();
  const arg = match[2]?.toLowerCase();
  const known = commands.find(
    (command) =>
      command.name.toLowerCase() === word ||
      command.aliases?.some((alias) => alias.toLowerCase() === word),
  );
  const panel = known?.panel || known?.name.toLowerCase() || word;
  const screen = SCREEN_FOR_PANEL[panel];
  if (screen) return arg ? null : { screen };
  const tab = TAB_FOR_PANEL[panel];
  if (!tab) return null;
  if (panel === "add-provider") return arg ? null : { tab, intent: "add_provider" };
  // /voice alone toggles listening; only /voice config opens the settings.
  if (tab === "voice") return arg === "config" ? { tab } : null;
  if (!arg) return { tab };
  if (tab === "network" && arg === "code") return { tab, intent: "new_code" };
  if (tab === "network" && arg === "knocks") return { tab, intent: "knocks" };
  return null;
}

export function titleCase(id: string): string {
  return id
    .replace(/[-_]+/g, " ")
    .trim()
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

const MINOR_WORDS = /(?<=\s)(A|An|And|As|At|By|For|In|Of|On|Or|The|To|Via|With)(?=\s)/g;

/** Keep short connector words lowercase in supplied human-readable labels. */
export function displayTitle(text: string): string {
  return text
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase())
    .replace(MINOR_WORDS, (word) => word.toLowerCase());
}

/** An agent bundle's name for people ("creative-writer" reads "Creative Writer"); none is the default one. The API keeps the id. */
export function bundleName(bundle?: string | null): string {
  return titleCase(bundle || "default");
}

/** A role's own title takes precedence over the label derived from its ID. */
export function roleDisplayName(bundle?: string | null, displayName?: string | null): string {
  return displayName || bundleName(bundle);
}

/** Look up the title in the effective bundles for the relevant folder. */
export function roleNameFromBundles(
  bundle: string | null | undefined,
  bundles: readonly { name: string; display_name?: string | null }[],
): string {
  return roleDisplayName(bundle, bundles.find((item) => item.name === (bundle || "default"))?.display_name);
}

/** An online agent's state for people ("idle" reads "Idle"); one that reports none is Online. Every list of agents reads its status here. */
export function agentStatus(state?: string | null): string {
  return state ? titleCase(state) : "Online";
}

/** What a dropdown option reads as: the label the daemon gave it, else the option itself. */
export function optionLabel(
  field: { option_labels?: Record<string, string> | null },
  option: string,
): string {
  return field.option_labels?.[option] ?? option;
}

/** Route text is an action payload, so an incomplete keystroke must stay local. */
export function pickerControlNeedsApply(panel: string, field: Pick<PanelField, "type"> & { path?: string }): boolean {
  // Choosing a device must not hand it a login before the person says so.
  return (panel === "connect-knocks" && field.type === "text_input") || field.path === "share_login";
}

export type PanelControlSubmission = { path: string; value: unknown };

/** Settle just the submitted control, retaining other drafts and useful field errors. */
export function settleControlSubmission(
  current: { draft: Record<string, unknown>; errors: Record<string, string> },
  submitted: PanelControlSubmission,
  result: Pick<PanelActionResult, "ok" | "errors" | "message">,
): { draft: Record<string, unknown>; errors: Record<string, string> } {
  const errors = { ...current.errors, ...result.errors };
  if (!result.ok) {
    errors[submitted.path] = result.errors?.[submitted.path] || result.message || "That did not work.";
    return { draft: current.draft, errors };
  }
  delete errors[submitted.path];
  // A late response must not erase a newer edit to the same control.
  if (!(submitted.path in current.draft) || !Object.is(current.draft[submitted.path], submitted.value)) {
    return { draft: current.draft, errors };
  }
  const draft = { ...current.draft };
  delete draft[submitted.path];
  return { draft, errors };
}

export type PanelSummaryRow = {
  label: string;
  value: string;
  /** Only an explicit daemon opt-in on a nonempty string enables copying. */
  copyable?: true;
};

/** Summary rows, preserving the existing tuple and object-map contracts. */
export function summaryRows(
  summary: unknown,
): PanelSummaryRow[] {
  const text = (value: unknown) =>
    value === null || value === undefined ? "" : String(value);
  if (Array.isArray(summary)) {
    return summary.flatMap((item) => {
      if (Array.isArray(item)) {
        return [{ label: text(item[0]), value: text(item[1]) }];
      }
      if (item && typeof item === "object") {
        const row = item as Record<string, unknown>;
        const value = text(row.value);
        return [{
          label: text(row.label),
          value,
          ...(row.copyable === true && typeof row.value === "string" && value.trim()
            ? { copyable: true as const }
            : {}),
        }];
      }
      return [];
    });
  }
  if (summary && typeof summary === "object") {
    return Object.entries(summary).map(([label, value]) => ({
      label,
      value: text(value),
    }));
  }
  return [];
}

/** The address must come from the owning daemon, never from browser identity. */
export function networkSummaryRows(summary: unknown): PanelSummaryRow[] {
  const rows = summaryRows(summary);
  let hasAddress = false;
  const shown = rows.map((row) => {
    if (row.label.trim().toLowerCase() !== "knocks address") return row;
    hasAddress = true;
    return !row.value.trim() || row.value.trim().toLowerCase() === "unavailable"
      ? { label: row.label, value: "Unavailable" }
      : row;
  });
  return hasAddress ? shown : [...shown, { label: "Knocks Address", value: "Unavailable" }];
}

/**
 * `expires_at` as epoch milliseconds. The daemon sends epoch seconds; an ISO
 * string or a millisecond value is tolerated too.
 */
// ponytail: assumes the browser and daemon clocks agree (both on loopback);
// switch to server-sent remaining seconds if the engine ever serves remote browsers.
export function parseExpiry(expiresAt: unknown): number | null {
  if (typeof expiresAt === "number" && Number.isFinite(expiresAt)) {
    return expiresAt < 1e12 ? expiresAt * 1000 : expiresAt;
  }
  if (typeof expiresAt === "string" && expiresAt) {
    const parsed = Date.parse(expiresAt);
    return Number.isNaN(parsed) ? null : parsed;
  }
  return null;
}

// Where a save writes: each changed field's own file, else the panel's save target (#412).
export function savePaths(fields: Pick<PanelField, "path" | "save_path">[], changed: Record<string, unknown>, fallback: string): string[] {
  const files = [...new Set(fields.filter((f) => f.path in changed).map((f) => f.save_path || fallback))];
  return files.length ? files : [fallback];
}

/** A session-shaped object with only what the Settings host decision reads. */
export type HostSessionLike = { session_id: string; halted?: string; workspace?: string | null };

/** How App mounts the Settings host: a live session, the halt waiter, or sessionless setup. */
export type PanelHostMount = {
  mount: boolean;
  key: string;
  session: HostSessionLike | null;
};

/**
 * Whether and how App shows PanelHost. A live, unhalted session owns the
 * dialog; with none, an open Settings still mounts it - over a halted
 * folder as the halt waiter, otherwise sessionless (#1114/#1115: the setup
 * guide's Provider and Network steps open Settings before any session).
 */
export function panelHostMount(
  activeSession: HostSessionLike | null | undefined,
  settingsOpen: boolean,
  haltFolder: string,
): PanelHostMount {
  if (activeSession && !activeSession.halted) {
    return { mount: true, key: activeSession.session_id, session: activeSession };
  }
  if (!settingsOpen) return { mount: false, key: "", session: null };
  if (haltFolder) {
    return { mount: true, key: "halt", session: { session_id: "", workspace: haltFolder } };
  }
  return { mount: true, key: "setup", session: { session_id: "", workspace: "" } };
}

/**
 * The panel a sessionless Settings mount serves for one tab. A halted folder
 * opens on Halt and Resume; the setup mount serves the tab's own daemon
 * panel through the engine's sessionless routes (#1114/#1115).
 */
export function sessionlessPanelName(tab: PanelTab, haltFolder: string): string {
  return haltFolder ? "connect-halt" : PANEL_NAME[tab];
}

/** The tabs a sessionless Settings mount offers. */
export function sessionlessTabs(_haltedFolder: boolean): readonly SettingsTab[] {
  return ["providers", "agent-types", "sidebar", "network", "plugins"];
}
