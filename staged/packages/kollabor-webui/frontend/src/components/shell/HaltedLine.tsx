import { useCallback, useState } from "react";
import { PauseCircleFilled } from "@aliimam/icons";
import type { EngineApi, PanelDescription } from "@/api";
import { useSequentialPoll } from "@/hooks/use-sequential-poll";
import { haltedLine } from "./halted-line";

const POLL_MS = 15_000;

/** One plain line above the agent list while halted (spec "TUI and Web UI"). Rows stay as they are. */
export function HaltedLine({ api, folder, onOpen }: { api: EngineApi; folder: string; onOpen: () => void }) {
  const [panel, setPanel] = useState<PanelDescription | null>(null);
  const load = useCallback(async (signal: AbortSignal) => {
    if (!folder) return;
    try {
      const next = await api.haltPanel(folder, signal);
      if (!signal.aborted) setPanel(next);
    } catch {
      if (!signal.aborted) setPanel(null);
    }
  }, [api, folder]);
  useSequentialPoll({ active: Boolean(folder), intervalMs: POLL_MS, poll: load });
  const line = haltedLine(panel);
  if (!line) return null;
  return (
    <div className="text-muted-foreground flex items-start gap-2 px-2.5 py-1.5 text-xs" role="status">
      <PauseCircleFilled className="text-destructive mt-0.5 size-3.5 shrink-0" aria-hidden />
      <p className="min-w-0 break-words">
        {line.text}.{" "}
        <button
          type="button"
          className="text-foreground underline underline-offset-2"
          onClick={() => {
            api.haltFolder = folder;
            onOpen();
          }}
        >
          {line.link}
        </button>
      </p>
    </div>
  );
}
