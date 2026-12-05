import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { EngineApi, SessionContext } from "@/api";
import { ApiError } from "@/api";
import { CloseCircleFilled, SpeedometerFilled } from "@aliimam/icons";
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

function ContextCard({
  context,
  used,
  windowSize,
  percent,
  onClose,
  onCompact,
  busy,
  compacted,
  result,
  surface,
}: {
  context: SessionContext;
  used: number;
  windowSize: number;
  percent: number;
  onClose: () => void;
  onCompact: () => void;
  busy: boolean;
  compacted: boolean;
  result: string;
  surface: "panel" | "sheet" | "peek";
}) {
  const hardLimit = context.hard_cap ?? windowSize;
  const threshold = context.threshold ?? Math.min(windowSize * 0.75, hardLimit);
  const hardPercent = Math.min(100, (hardLimit / windowSize) * 100);
  const thresholdPercent = Math.min(100, Math.max(0, (threshold / windowSize) * 100));
  const automatic = context.threshold_source === "automatic";
  const heldAtLimit = automatic && context.threshold != null && context.threshold < windowSize * 0.75;

  return (
    <section
      id="session-context-card"
      aria-label="Context"
      className={
        surface === "sheet"
          ? "bg-sidebar-accent text-sidebar-accent-foreground mt-3 flex min-w-0 flex-col gap-2 rounded-xl p-3"
          : surface === "peek"
            ? "mt-3 flex min-w-0 flex-col gap-2"
            : "bg-sidebar text-sidebar-foreground flex min-w-0 flex-col gap-2 rounded-xl p-3 shadow-lg"
      }
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-semibold">Context</h3>
        <span className="text-muted-foreground ml-auto text-[11px] tabular-nums">{formatTokens(used)} / {formatTokens(windowSize)} · {Math.round(percent)}%</span>
        <Button type="button" variant="ghost" size="icon" aria-label="Close context" title="Close" onClick={onClose} className="text-muted-foreground -mr-1 size-6">
          <CloseCircleFilled className="size-3.5" />
        </Button>
      </div>
      <div aria-label="Context usage" className="relative h-3 overflow-hidden rounded-full bg-muted">
        {hardPercent < 100 ? (
          <div aria-hidden="true" title="Past the hard limit" className="absolute inset-y-0 right-0" style={{ left: `${hardPercent}%`, backgroundImage: "repeating-linear-gradient(135deg, transparent 0 2px, color-mix(in srgb, var(--foreground) 32%, transparent) 2px 4px)" }} />
        ) : null}
        <div className="bg-highlight absolute inset-y-0 left-0 rounded-full" style={{ width: `${percent}%` }} />
        <span aria-hidden="true" className="bg-foreground/70 absolute inset-y-[-2px] z-10 w-0.5 -translate-x-1/2 rounded-full" style={{ left: `${thresholdPercent}%` }} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 text-[11px]">
        <span className="font-medium whitespace-nowrap">Compacts at {formatTokens(threshold)}</span>
        <span className="text-muted-foreground whitespace-nowrap">{formatTokens(hardLimit)} hard limit</span>
      </div>
      <p className="text-muted-foreground m-0 text-[11px]">
        {automatic ? heldAtLimit ? `Automatic: held at the ${formatTokens(hardLimit)} limit` : "Automatic: 75% of the window" : `Threshold source: ${context.threshold_source ?? "unavailable"}`}
        {automatic ? <span className="sr-only"> automatic</span> : null}
      </p>
      <Button type="button" size="sm" variant="secondary" disabled={busy || compacted || context.status === "compacting"} onClick={onCompact} className="h-7 w-full text-xs">
        {busy || context.status === "compacting" ? "Compacting…" : compacted ? "Compacted" : "Compact Now"}
      </Button>
      {result ? <p role="status" className={cn("m-0 break-words text-[11px]", result.toLowerCase().includes("failed") ? "text-destructive" : "text-muted-foreground")}>{result}</p> : null}
    </section>
  );
}

export function SessionContextMeter({ api, sessionId, cardHost, cardSurface = "panel" }: { api: EngineApi; sessionId: string; cardHost?: HTMLElement | null; cardSurface?: "panel" | "sheet" | "peek" }) {
  const [context, setContext] = useState<SessionContext | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [compacted, setCompacted] = useState(false);
  const [result, setResult] = useState("");

  useEffect(() => {
    let current = true;
    setContext(null);
    setReason(null);
    setResult("");
    setCompacted(false);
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
    setCompacted(false);
    try {
      const response = await api.compactSession(sessionId);
      setResult(response.result);
      setCompacted(true);
    } catch (error) {
      setResult(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const label = available ? `Context: ${formatTokens(used)} / ${formatTokens(windowSize)}` : "Context unavailable";
  const card = expanded && available && context ? (
    <ContextCard
      context={context}
      used={used}
      windowSize={windowSize}
      percent={percent}
      onClose={() => setExpanded(false)}
      onCompact={() => void compact()}
      busy={busy}
      compacted={compacted}
      result={result}
      surface={cardSurface}
    />
  ) : null;

  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-label={label}
        aria-expanded={expanded}
        aria-controls="session-context-card"
        aria-disabled={!available}
        className={cn(
          "h-7 w-full justify-start gap-2 px-2 text-xs font-normal pointer-coarse:min-h-11",
          expanded && "bg-accent text-accent-foreground",
        )}
        onClick={() => { if (available) setExpanded((open) => !open); }}
      >
        <SpeedometerFilled className="size-3.5 shrink-0" />
        <span className="shrink-0">Context</span>
        {available ? (
          <>
            <span aria-hidden="true" className="bg-muted relative mx-1 h-1.5 min-w-8 flex-1 overflow-hidden rounded-full">
              <span className="bg-highlight absolute inset-y-0 left-0 rounded-full" style={{ width: `${percent}%` }} />
              {context?.threshold != null && windowSize ? <span className="bg-foreground/70 absolute inset-y-[-2px] z-10 w-0.5 -translate-x-1/2 rounded-full" style={{ left: `${Math.min(100, context.threshold / windowSize * 100)}%` }} /> : null}
            </span>
            <span className="text-muted-foreground shrink-0 tabular-nums">{Math.round(percent)}%</span>
            <span className="sr-only">{formatTokens(used)} / {formatTokens(windowSize)}</span>
          </>
        ) : <span className="text-muted-foreground ml-auto truncate">{reason ?? "Loading…"}</span>}
      </Button>
      {cardHost ? card ? createPortal(card, cardHost) : null : card}
    </>
  );
}
