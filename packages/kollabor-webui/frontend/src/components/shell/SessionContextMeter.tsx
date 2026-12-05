import { useEffect, useState } from "react";
import type { EngineApi, SessionContext } from "@/api";
import { ApiError } from "@/api";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const formatTokens = (tokens: number | null | undefined) => {
  if (tokens == null) return "—";
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(tokens % 1_000_000 ? 1 : 0)}M`;
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}k`;
  return String(tokens);
};

function unavailableReason(error: unknown) {
  if (error instanceof ApiError && error.status === 409) return "Agent is not running";
  return "Context is unavailable";
}

export function SessionContextMeter({ api, sessionId }: { api: EngineApi; sessionId: string }) {
  const [context, setContext] = useState<SessionContext | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");

  useEffect(() => {
    let current = true;
    setContext(null);
    setReason(null);
    setResult("");
    void api.getSessionContext(sessionId).then(
      (value) => {
        if (!current) return;
        setContext(value);
        if (value.status === "unavailable" || value.used == null || value.window == null) {
          setReason(value.status === "unavailable" && value.source === "daemon" ? "Context is unavailable" : "Context usage is unavailable");
        }
      },
      (error: unknown) => {
        if (current) setReason(unavailableReason(error));
      },
    );
    return () => { current = false; };
  }, [api, sessionId]);

  const used = context?.used ?? null;
  const windowSize = context?.window ?? null;
  const percent = used != null && windowSize ? Math.max(0, Math.min(100, used / windowSize * 100)) : 0;
  const available = !reason && used != null && windowSize != null;

  const compact = async () => {
    setBusy(true);
    setResult("");
    try {
      const response = await api.compactSession(sessionId);
      setResult(response.result);
    } catch (error) {
      setResult(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const label = available ? `Context: ${formatTokens(used)} / ${formatTokens(windowSize)}` : `Context unavailable: ${reason ?? "Loading context…"}`;

  return (
    <div className="flex min-w-0 flex-col gap-1">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-label={available ? label : "Context unavailable"}
        aria-expanded={expanded}
        aria-controls="session-context-card"
        aria-disabled={!available}
        className="h-7 w-full justify-start gap-2 px-2 text-xs font-normal pointer-coarse:min-h-11"
        onClick={() => setExpanded((open) => !open)}
      >
        <span className="min-w-0 flex-1 truncate text-left">Context</span>
        {available ? (
          <span className="flex min-w-0 flex-1 items-center gap-2">
            <span aria-hidden="true" className="bg-muted h-1.5 min-w-0 flex-1 overflow-hidden rounded-full">
              <span className="bg-highlight block h-full rounded-full" style={{ width: `${percent}%` }} />
            </span>
            <span className="text-muted-foreground shrink-0 tabular-nums">{formatTokens(used)} / {formatTokens(windowSize)}</span>
          </span>
        ) : <span className="text-muted-foreground ml-auto truncate">{reason ?? "Loading…"}</span>}
      </Button>
      {expanded ? (
        <section id="session-context-card" aria-label={available ? "Context details" : "Context unavailable"} className="bg-background/60 flex min-w-0 flex-col gap-2 rounded-lg p-2.5 text-[11px]">
          {!available || !context ? <p className="text-muted-foreground m-0">{reason ?? "Loading context…"}</p> : (
            <>
              <div className="flex items-center justify-between gap-2">
                <span>Used / window</span>
                <span className="tabular-nums">{formatTokens(used)} / {formatTokens(windowSize)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Compacts at</span>
                <span className="tabular-nums">{formatTokens(context.threshold)}</span>
              </div>
              <p className="text-muted-foreground m-0">Threshold source: {context.threshold_source ?? "unavailable"}</p>
              <div className="flex items-center justify-between gap-2">
                <span>Hard limit</span>
                <span className="tabular-nums">{formatTokens(context.hard_cap)}</span>
              </div>
              <Button type="button" size="sm" variant="secondary" disabled={busy || context.status === "compacting"} onClick={() => void compact()} className="h-7 w-full text-xs">
                {busy || context.status === "compacting" ? "Compacting…" : "Compact Now"}
              </Button>
              {result ? <p role="status" className={cn("m-0 break-words", result.toLowerCase().includes("failed") ? "text-destructive" : "text-muted-foreground")}>{result}</p> : null}
            </>
          )}
        </section>
      ) : null}
    </div>
  );
}
