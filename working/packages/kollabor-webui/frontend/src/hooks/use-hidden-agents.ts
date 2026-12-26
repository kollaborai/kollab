import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorText, type EngineApi, type HiddenAgent } from "@/api";
import { dropLegacyHiddenAgents } from "@/components/shell/hidden-agents";

/**
 * The sidebar rows hidden for every client of this engine (engine:
 * hidden_agents.py). The list rides GET /sessions, so each client's session
 * refresh is also its sync. Apply changes to the roster and the popover
 * together. A refresh that began before an edit (`stamp`) cannot bring the old list
 * back.
 */
export function useHiddenAgents(api: EngineApi) {
  const [hidden, setHidden] = useState<HiddenAgent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const edits = useRef(0);
  const confirmed = useRef<HiddenAgent[]>([]);
  type Edit = (agents: HiddenAgent[]) => HiddenAgent[];
  const pending = useRef<Edit[]>([]);
  const tail = useRef(Promise.resolve());
  useEffect(dropLegacyHiddenAgents, []);

  const stamp = useCallback(() => edits.current, []);
  const sync = useCallback((from: number, list: HiddenAgent[] | undefined) => {
    if (!list || pending.current.length || from !== edits.current) return;
    confirmed.current = list;
    setHidden(list);
  }, []);

  const change = useCallback((apply: Edit, request: () => Promise<{ hidden: HiddenAgent[] }>) => {
    // Each write returns the entire list. Preserve click order on the engine
    // and reapply later clicks if an earlier request fails or finishes late.
    edits.current += 1;
    setError(null);
    pending.current.push(apply);
    setHidden(apply);
    tail.current = tail.current.then(async () => {
      try {
        confirmed.current = (await request()).hidden;
      } catch (reason) {
        setError(errorText(reason));
      } finally {
        edits.current += 1;
        pending.current.shift();
        setHidden(pending.current.reduce((list, edit) => edit(list), confirmed.current));
      }
    });
    return tail.current;
  }, []);

  return useMemo(() => ({
    hidden,
    /** Why the last hide or show failed. */
    error,
    stamp,
    sync,
    hide: (entry: HiddenAgent) => change(
      (list) => [...list.filter((item) => item.key !== entry.key), entry],
      () => api.hideAgent(entry),
    ),
    show: (key: string) => change((list) => list.filter((item) => item.key !== key), () => api.showAgent(key)),
    showAll: () => change(() => [], () => api.showAllAgents()),
  }), [api, change, error, hidden, stamp, sync]);
}

export type HiddenAgents = ReturnType<typeof useHiddenAgents>;
