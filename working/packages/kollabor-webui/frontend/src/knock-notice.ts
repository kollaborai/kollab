// Knocks on this device (#3037). A knock's lines reach only the terminal of the
// window that owns the network connection, so the web UI reads the summary each
// network block carries (GET /sessions) and shows one notice above the chat,
// whichever chat is open.

import type { AgentNetwork } from "./api";

/** `folder`: the folder whose device the knock is on, so Answer opens Knocks there. */
export type KnockNotice = { key: string; text: string; action: "Answer" | "Knocks"; folder?: string };

/** The one knock line to show: who is ringing, else the latest call outcome, else the missed count. */
export function knockNotice(network: AgentNetwork | null | undefined): KnockNotice | null {
  const ringing: string[] = [];
  let missed = 0;
  let latest: { at: number; text: string; folder?: string } | null = null;
  let ringingFolder: string | undefined;
  let missedFolder: string | undefined;
  for (const block of network?.networks ?? []) {
    const knocks = block.knocks;
    if (!knocks) continue;
    for (const name of knocks.ringing ?? []) {
      if (typeof name !== "string" || !name) continue;
      ringing.push(name);
      ringingFolder ??= block.folder;
    }
    if (typeof knocks.missed === "number" && knocks.missed > 0) {
      missed += knocks.missed;
      missedFolder ??= block.folder;
    }
    for (const row of knocks.notices ?? []) {
      if (typeof row?.at !== "number" || typeof row.text !== "string" || !row.text) continue;
      if (!latest || row.at >= latest.at) latest = { at: row.at, text: row.text, folder: block.folder };
    }
  }
  if (ringing.length) {
    const others = ringing.length - 1;
    const text = others
      ? `${ringing[0]} and ${others} more ${others === 1 ? "device" : "devices"} are knocking.`
      : `${ringing[0]} is knocking.`;
    return { key: `ringing:${ringing.join(",")}`, text, action: "Answer", folder: ringingFolder };
  }
  if (latest) return { key: `notice:${latest.at}:${latest.text}`, text: latest.text, action: "Knocks", folder: latest.folder };
  if (missed) return { key: `missed:${missed}`, text: `${missed} missed ${missed === 1 ? "knock" : "knocks"}.`, action: "Knocks", folder: missedFolder };
  return null;
}
