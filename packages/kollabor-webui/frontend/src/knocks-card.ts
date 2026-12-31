// The Knocks card in an agent's session panel (#3075): the data the connect-knocks
// panel returns for it, the counts its row shows, and how the knock notice asks
// the session panel to open it.

import type { AgentNetwork } from "./api";

export type KnocksCardData = {
  /** This device's own address, domain/c/16 hex; copied, never shown. */
  address: string;
  domain: string;
  mode: "everyone" | "contacts" | "nobody";
  online: boolean;
  ringing: { id: string; device: string; text: string; left: number }[];
  calls: { route: string; target: string; state: "ringing" | "redialing"; left: number }[];
  missed: { id: string; device: string; text: string; at: number }[];
  /** Routes whose first knock is accepted (Expect A Knock). */
  expected: string[];
  blocked: { route: string; device: string }[];
  /** Accepted devices, and which local agents each may message. */
  contacts: {
    key: string;
    device: string;
    route: string;
    /** open (Always Allow), agents (Allow Some Agents) or ask (Ask Me); absent from an older daemon, which means agents. */
    trust?: "open" | "agents" | "ask";
    /** The newest held messages from this device, with the time each has left (#3071). */
    held?: { id: string; agent: string; text: string; at: number; left: number }[];
    /** Every message from this device that waits, which can be more than `held` lists. */
    waiting?: number;
    agents: { name: string; allowed: boolean; online: boolean }[];
  }[];
  /** Optional: a panel from before the Recent list (#3074) has none. Newest first. */
  recent?: RecentMessage[];
  /** The hub could not read the Recent list; the rest of the card still shows. */
  recent_error?: boolean;
  /** The agent this card speaks for: the one Let In Once lets a knock message. Missing before #3073. */
  agent?: string;
  /** Network trust is manual, which overrides a contact's Always Allow (#3071). */
  network_manual?: boolean;
  /** Devices let in for one hour, one agent each. Missing before #3073. */
  guests?: { route: string; device: string; agent: string; left: number }[];
};

/** One message from a contact, as the Recent list shows it (#3074). */
export type RecentMessage = {
  id: string;
  /** The device that sent it. A removed device's name can go to another one while its rows are kept. */
  key: string;
  device: string;
  agent: string;
  /** Cut to RECENT_CUT_CHARS characters by the hub. */
  text: string;
  /** Epoch seconds when it arrived. */
  at: number;
  /** delivered, refused, held, waiting, ended, declined, or unknown:<state>. */
  outcome: string;
};

/** How many characters the hub keeps of a message for its Recent row; a row at that length was cut (#3074). */
export const RECENT_CUT_CHARS = 280;

/** The muted line under a Recent row: what became of the message (#3074). */
export function recentOutcome(row: RecentMessage): string {
  switch (row.outcome) {
    case "delivered":
      return `Delivered to ${row.agent}`;
    case "refused":
      return `Refused: not allowed to message ${row.agent}`;
    case "held":
      return "Waiting for you";
    case "waiting":
      return `Waiting for ${row.agent}`;
    case "ended":
      return "Ended before an answer";
    case "declined":
      return "Declined";
    default:
      return `Unknown outcome (${row.outcome.replace(/^unknown:/, "")})`;
  }
}

/**
 * What rings and what was missed on one folder's device, or null when that folder has no network. The hub leaves the
 * knock summary out when nothing waits, so a networked folder without one counts zero: its row still copies the
 * address and knocks.
 */
export function knockCounts(network: AgentNetwork | null | undefined, folder: string | null | undefined): { ringing: number; missed: number; waiting: number } | null {
  const blocks = (network?.networks ?? []).filter((item) => item.folder === folder);
  if (!blocks.length) return null;
  const block = blocks.find((item) => item.knocks);
  if (!block?.knocks) return { ringing: 0, missed: 0, waiting: 0 };
  return {
    ringing: (block.knocks.ringing ?? []).filter((name) => typeof name === "string" && name).length,
    missed: typeof block.knocks.missed === "number" ? block.knocks.missed : 0,
    waiting: typeof block.knocks.waiting === "number" ? block.knocks.waiting : 0,
  };
}

/** Whether a result line is about a call the card already shows live, with its countdown and Stop button. */
export function callCovers(data: KnocksCardData | null | undefined, message: string): boolean {
  return Boolean(data?.calls.some((call) => message.toLowerCase().includes(call.route)));
}

export const KNOCKS_OPEN_EVENT = "kollab:knocks-open";
let pendingOpen: string | null = null;

/** Open the Knocks card on one chat's session panel, now or as soon as that chat shows. */
export function requestKnocksOpen(sessionId: string) {
  pendingOpen = sessionId;
  window.dispatchEvent(new CustomEvent(KNOCKS_OPEN_EVENT, { detail: sessionId }));
}

/** Whether an open is waiting for this chat's Knocks card, without taking it. */
export function knocksOpenPending(sessionId: string): boolean {
  return pendingOpen === sessionId;
}

/** Whether an open was asked for this chat before its panel was on screen; asking takes it. */
export function takeKnocksOpen(sessionId: string): boolean {
  if (pendingOpen !== sessionId) return false;
  pendingOpen = null;
  return true;
}
