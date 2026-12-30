// Which of the person's computers hears and speaks (#904). The engine keeps the list and the pick: GET and PUT
// /voice/computers.
import { useCallback, useEffect, useRef, useState } from "react";
import type { EngineApi } from "../api";
import { reasonOf } from "./voice-settings";
import { roughly, type Download, type VoiceSetupStatus } from "./voice-setup";

/** `closed`: that computer lets nobody in from here. `old`: its Kollab does not know the question yet. */
export type VoiceComputer = Partial<Pick<Download, "downloaded" | "total">> & {
  id: string;
  name: string;
  here: boolean;
  state: Download["state"] | "off" | "closed" | "old";
  system?: string;
  apple_chip?: boolean;
};
export type VoiceComputers = {
  /** The computer the person picked. Empty: Automatic. */
  choice: string;
  /** The one that hears and speaks, and the one Automatic takes. Empty when that one cannot. */
  now: string;
  automatic: string;
  computers: VoiceComputer[];
};

const LOOK_MS = 5000;

/** `onChange`: another computer hears and speaks from now on, or the same one can again. */
export function useVoiceComputers(api: Pick<EngineApi, "json">, onChange: () => void) {
  const [list, setList] = useState<VoiceComputers | null>(null);
  const [wrong, setWrong] = useState<string | null>(null);
  const picking = useRef(false);
  const changed = useRef(onChange);
  changed.current = onChange;
  const look = useCallback(async () => {
    const said = await api.json<VoiceComputers>("/voice/computers").catch(() => null);
    if (said?.computers && !picking.current) setList(said);
  }, [api]);
  useEffect(() => {
    void look();
    const poll = setInterval(() => { if (!document.hidden && !picking.current) void look(); }, LOOK_MS);
    return () => clearInterval(poll);
  }, [look]);
  const now = list?.now;
  const before = useRef(now);
  useEffect(() => {
    if (before.current !== undefined && before.current !== now) changed.current();
    before.current = now;
  }, [now]);
  return {
    list,
    wrong,
    pick: async (id: string) => {
      const last = list;
      picking.current = true;
      setWrong(null);
      setList((it) => it && { ...it, choice: id });
      try {
        setList(await api.json<VoiceComputers>("/voice/computers", { method: "PUT", body: JSON.stringify({ id }) }));
        changed.current();
      } catch (error) {
        setList(last);
        setWrong(reasonOf(error));
      }
      picking.current = false;
    },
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
