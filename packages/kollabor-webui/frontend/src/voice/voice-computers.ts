// Which of the person's computers hears and speaks (#904), or which server (#3685). The engine keeps the list and the
// pick: GET and PUT /voice/computers, and POST and DELETE /voice/servers/{kind}.
import { useCallback, useEffect, useRef, useState } from "react";
import type { EngineApi } from "../api";
import { reasonOf } from "./voice-settings";
import { roughly, type Download, type VoiceServer, type VoiceSetupStatus } from "./voice-setup";

/** `closed`: that computer lets nobody in from here. `old`: its Kollab does not know the question yet. */
export type VoiceComputer = Partial<Pick<Download, "downloaded" | "total">> & {
  id: string;
  name: string;
  here: boolean;
  state: Download["state"] | "off" | "closed" | "old";
  system?: string;
  apple_chip?: boolean;
};
/** One of the person's own, and a company's service. */
export type ServerKind = "server" | "online";
export type VoiceComputers = {
  /** The computer or the server the person picked. Empty: Automatic. */
  choice: string;
  /** The one that hears and speaks, and the one Automatic takes. Empty when that one cannot. */
  now: string;
  automatic: string;
  computers: VoiceComputer[];
  /** Null: nothing is saved. An older engine knows none. */
  servers?: Record<ServerKind, VoiceServer | null>;
};

/** What the person types about a server. A key that is null was not typed: the saved one stays. */
export type ServerFields = Omit<VoiceServer, "host" | "company" | "has_key" | "has_secret"> & { key: string | null; secret: string | null };

const LOOK_MS = 5000;

/** `onChange`: another computer hears and speaks from now on, or the same one can again. */
export function useVoiceComputers(api: Pick<EngineApi, "json">, onChange: () => void) {
  const [list, setList] = useState<VoiceComputers | null>(null);
  const [wrong, setWrong] = useState<string | null>(null);
  const line = useRef<Promise<unknown>>(Promise.resolve());
  const waiting = useRef(0);
  const changed = useRef(onChange);
  changed.current = onChange;
  const look = useCallback(async () => {
    const said = await api.json<VoiceComputers>("/voice/computers").catch(() => null);
    if (said?.computers && !waiting.current) setList(said);
  }, [api]);
  useEffect(() => {
    void look();
    const poll = setInterval(() => { if (!document.hidden && !waiting.current) void look(); }, LOOK_MS);
    return () => clearInterval(poll);
  }, [look]);
  const now = list?.now;
  const before = useRef(now);
  useEffect(() => {
    if (before.current !== undefined && before.current !== now) changed.current();
    before.current = now;
  }, [now]);
  /** One after the other: a test takes a while, and what the person pressed last counts. Returns what went wrong. */
  const send = (path: string, method: string, body?: object) => {
    waiting.current += 1;
    const answer = line.current.then(async () => {
      let why: string | null = null;
      try {
        const next = await api.json<VoiceComputers>(path, { method, ...(body && { body: JSON.stringify(body) }) });
        if (waiting.current === 1) setList(next);
        changed.current();
      } catch (error) {
        why = reasonOf(error);
      }
      waiting.current -= 1;
      return why;
    });
    line.current = answer;
    return answer;
  };
  return {
    list,
    wrong,
    pick: async (id: string) => {
      const last = list;
      setWrong(null);
      setList((it) => it && { ...it, choice: id });
      const why = await send("/voice/computers", "PUT", { id });
      if (!why) return;
      setList(last);
      setWrong(why);
      void look();
    },
    /** Kollab has the server speak and hear. When it does, it is saved and voice runs there (#3685). */
    tryOut: (kind: ServerKind, fields: ServerFields) => send(`/voice/servers/${kind}`, "POST", fields),
    forget: (kind: ServerKind) => send(`/voice/servers/${kind}`, "DELETE"),
  };
}

/** Its state is about both computers when the one that hears and speaks is not this one. */
export const withSetup = (row: VoiceComputer, status: VoiceSetupStatus | null): VoiceComputer =>
  status && status.state !== "away" ? { ...row, state: status.state, downloaded: status.downloaded, total: status.total } : row;

/** What kind of computer it is. "This" one is where the page is open, so on a phone none is. */
export function kindLine({ here, system, apple_chip }: VoiceComputer, phone: boolean): string {
  if (!system) return "";
  if (system !== "Darwin") return `${here && !phone ? "This computer, " : ""}${system}, no Apple chip`;
  if (here && !phone) return `This Mac, ${apple_chip ? "Apple chip" : "no Apple chip"}`;
  return apple_chip ? "Mac with an Apple chip" : "Mac without an Apple chip";
}

/** How voice is on it. */
export function stateLine({ state, downloaded = 0, total = 0 }: VoiceComputer): string {
  switch (state) {
    case "ready": return "Ready";
    case "unsupported": return "Cannot run voice";
    case "off": return "Off";
    case "closed": return "Closed to other computers";
    case "old": return "Needs a newer Kollab";
    case "running": return "Downloading";
    default: return downloaded < total ? `${roughly(total - downloaded)} to download` : "Not started";
  }
}

export const canBePicked = ({ state }: VoiceComputer) => !["unsupported", "off", "closed", "old"].includes(state);
