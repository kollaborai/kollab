import { useEffect, useState } from "react";
import type { AgentBundleEntry, EngineApi } from "@/api";

const EMPTY_BUNDLES: AgentBundleEntry[] = [];

/** The role metadata resolved in a particular folder, or none while unavailable. */
export function useRoleBundles(api: EngineApi, workspace: string, enabled = true): AgentBundleEntry[] {
  const [result, setResult] = useState<{ workspace: string; bundles: AgentBundleEntry[] } | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let live = true;
    // A lookup that throws or rejects leaves id-based labels; it never breaks the screen.
    Promise.resolve().then(() => api.listAgentBundles(workspace)).then(
      (data) => { if (live) setResult({ workspace, bundles: data.bundles || [] }); },
      () => { if (live) setResult({ workspace, bundles: [] }); },
    );
    return () => { live = false; };
  }, [api, workspace, enabled]);

  return enabled && result?.workspace === workspace ? result.bundles : EMPTY_BUNDLES;
}
