import { useEffect, useState } from "react";
import type { AgentBundleEntry, AgentTypeEntry, EngineApi, LiveAgent, Profile, Session } from "@/api";
import { hasMark, profileMarkKey } from "@/components/icons/ProviderMark";
import { cliHarness } from "@/utils/cli-harness";
import { liveAgentOf } from "./live-agent";
import { readPinLayout, type PinLayout } from "./pin-rows";
import type { SharedDock } from "./dock-sync";

export const dockDefaults = {
  names: true, activity: true, providers: true, models: false, motion: true,
};
export type DockOptions = typeof dockDefaults;
export type DockSettings = { options: DockOptions; pins: string[]; layout: PinLayout; localRows?: boolean };
export const dockKey = "kollab.sidebar.dock";

export function readDock(value: string | null): DockSettings {
  const options = { ...dockDefaults };
  try {
    const parsed = JSON.parse(value || "{}");
    for (const key of Object.keys(options) as (keyof DockOptions)[]) {
      if (typeof parsed?.options?.[key] === "boolean") options[key] = parsed.options[key];
    }
    const pins = Array.isArray(parsed?.pins)
      ? Array.from(new Set<string>(parsed.pins.filter((key: unknown) => typeof key === "string" && !!key))) : [];
    return { options, pins, layout: readPinLayout(parsed?.layout, pins.length), localRows: parsed?.localRows === true };
  } catch { /* A malformed preference should never take the roster with it. */ }
  return { options, pins: [], layout: "auto" };
}

export function placePin(pins: string[], key: string, index: number) {
  const next = pins.filter((pin) => pin !== key);
  next.splice(index, 0, key);
  return next;
}

export function useDockSettings(shared?: SharedDock) {
  const [dock, set] = useState(() => {
    try { return readDock(localStorage.getItem(dockKey)); } catch { return readDock(null); }
  });
  const store = (change: Partial<DockSettings>) => {
    const next = { ...dock, ...change };
    set(next);
    try {
      localStorage.setItem(dockKey, JSON.stringify(next));
      return true;
    } catch { return false; }
  };
  useEffect(() => {
    const sync = (e: StorageEvent) => { if (e.key === dockKey) set(readDock(e.newValue)); };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  const preset = Array.isArray(dock.layout) ? "auto" : dock.layout;
  const layout = shared ? (!dock.localRows && shared.rows) || preset : dock.layout;
  const savePins = (pins: string[], next: PinLayout, customDrop = false) => {
    if (!shared) return store({ pins, layout: next });
    void shared.edit({ pins, rows: Array.isArray(next) ? next : null });
    if (customDrop && dock.localRows) store({ localRows: false });
  };
  const save = (change: { options: DockOptions; layout?: PinLayout }) => {
    if (!shared) return store(change);
    // A deliberate preset overrides custom breaks on this screen only.
    // Saving display switches alone never changes the shared pin arrangement.
    return store({ options: change.options, layout: change.layout ?? preset,
      localRows: dock.localRows || (change.layout !== undefined && !!shared.rows) });
  };
  return { options: dock.options, layout, pins: shared?.pins ?? dock.pins, save, savePins };
}

export function providerKey(session: Pick<Session, "harness" | "provider" | "profile">, profiles: Profile[]) {
  const cli = cliHarness(session)?.brand;
  if (cli) return cli;
  const profile = profiles.find((item) => item.name === session.profile);
  if (profile && (!session.provider || session.provider === "acp" || session.provider === "auto" || session.provider === profile.provider)) {
    return profileMarkKey(profile);
  }
  return hasMark(session.provider) ? session.provider : undefined;
}

/** A role can be assigned a different shared type in each workspace. Never apply it to another device. */
export function useDockTypes(api: EngineApi, folders: string[], workspace: string, bundles: AgentBundleEntry[], editing: boolean) {
  const [types, setTypes] = useState(new Map<string, AgentTypeEntry>());
  const [roles, setRoles] = useState(new Map<string, AgentBundleEntry[]>());
  const otherFolders = JSON.stringify([...new Set(folders.filter((folder) => folder && folder !== workspace))].sort());
  useEffect(() => {
    if (editing) return;
    let stale = false;
    void api.listAgentTypes?.().then(({ types }) => {
      if (!stale) setTypes(new Map(types.map((type) => [type.slug, type])));
    }).catch(() => {});
    return () => { stale = true; };
  }, [api, editing]);
  useEffect(() => {
    if (editing) return;
    let stale = false;
    const paths: string[] = JSON.parse(otherFolders);
    // A large roster can span many folders. Bound parallel requests and stop
    // starting new ones when the user switches project or opens Settings.
    const entries = new Map<string, AgentBundleEntry[]>();
    async function load() {
      while (!stale && paths.length) {
        const path = paths.pop()!;
        const result = await api.listAgentBundles(path).catch(() => null);
        entries.set(path, result?.bundles ?? []);
      }
    }
    void Promise.all(Array.from({ length: Math.min(paths.length, 3) }, load)).then(() => {
      if (!stale) setRoles(entries);
    });
    return () => { stale = true; };
  }, [api, otherFolders, editing]);

  return (role?: string, folder?: string | null) => {
    const available = !folder || folder === workspace ? bundles : roles.get(folder);
    const bundle = available?.find((item) => item.name === role);
    const type = bundle?.type || role;
    const entry = type ? types.get(type) : undefined;
    return {
      type,
      role: (bundle?.type ? entry?.name : bundle?.display_name) || entry?.name,
      description: bundle?.description || entry?.description,
    };
  };
}

export function currentTask(agent?: LiveAgent) {
  return agent?.current_task?.trim() || agent?.current_tool?.name?.replaceAll("_", " ") || "";
}

type Activity = { last: string; seen?: number; unread: boolean; working: boolean };

/** Track the last observed work for this instance. Never open N chats or retain their text on disk. */
export function useDockActivity(sessions: Session[], agents: LiveAgent[], activeId: string | null) {
  const [activity, setActivity] = useState(new Map<string, Activity>());
  useEffect(() => {
    setActivity((prev) => {
      const next = new Map<string, Activity>();
      for (const session of sessions) {
        const key = session.instance || session.session_id;
        const agent = liveAgentOf(session, agents);
        const old = prev.get(key);
        const count = session.total_turns;
        const working = agent?.state === "working";
        const finished = (old?.working && agent?.state === "idle") ||
          (count !== undefined && old?.seen !== undefined && count > old.seen);
        next.set(key, {
          last: currentTask(agent) || old?.last || "",
          unread: session.session_id !== activeId && Boolean(old?.unread || finished),
          seen: count, working,
        });
      }
      return next;
    });
  }, [sessions, agents, activeId]);
  return activity;
}
