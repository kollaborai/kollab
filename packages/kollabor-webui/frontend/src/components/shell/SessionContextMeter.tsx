import { useCallback, useEffect, useRef, useState } from "react";
import type {
  KeyboardEvent as ReactKeyboardEvent,
  PointerEvent as ReactPointerEvent,
} from "react";
import { createPortal } from "react-dom";
import type { EngineApi, SessionContext } from "@/api";
import { ApiError } from "@/api";
import {
  CloseCircleFilled,
  RotateLeftFilled,
  SpeedometerFilled,
} from "@aliimam/icons";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { Button } from "@/components/ui/button";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";

const formatTokens = (tokens: number | null | undefined) => {
  if (tokens == null) return "—";
  if (tokens >= 1_000_000)
    return `${(tokens / 1_000_000).toFixed(tokens % 1_000_000 ? 1 : 0)}M`;
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}k`;
  return String(tokens);
};

const FLOOR = 40_000;
const HARD_CAP = 272_000;
const SNAP = 5_000;

function isNearThreshold(used: number | null, threshold: number | null): boolean {
  return used != null && threshold != null && threshold - used <= threshold * 0.1;
}

function unavailableReason(error: unknown) {
  if (error instanceof ApiError && error.status === 409)
    return "Agent is not running";
  return "Context is unavailable";
}

function ContextCard({
  context,
  used,
  windowSize,
  percent,
  onClose,
  onCompact,
  onSaveThreshold,
  busy,
  compacted,
  result,
  setResult,
  surface,
}: {
  context: SessionContext;
  used: number;
  windowSize: number;
  percent: number;
  onClose: () => void;
  onCompact: () => void;
  onSaveThreshold: (
    tokens: number | null,
    scope: "session" | "loadout",
  ) => Promise<SessionContext>;
  busy: boolean;
  compacted: boolean;
  result: string;
  setResult: (result: string) => void;
  surface: "panel" | "sheet" | "peek";
}) {
  const hardLimit = Math.min(windowSize, context.hard_cap ?? HARD_CAP);
  const floor = Math.min(FLOOR, hardLimit);
  const serverThreshold =
    context.threshold ?? Math.min(windowSize * 0.75, hardLimit);
  const [threshold, setThreshold] = useState(
    Math.min(serverThreshold, hardLimit),
  );
  const [scope, setScope] = useState<"session" | "loadout">("session");
  const [moved, setMoved] = useState(false);
  const barRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef(false);
  const thresholdRef = useRef(threshold);
  const keyTimer = useRef<number | null>(null);
  const savePending = useRef(false);
  const canEdit =
    context.window != null &&
    context.threshold_source != null &&
    context.enabled !== false;
  const showControls =
    moved ||
    context.threshold_source === "session" ||
    context.threshold_source === "loadout";
  useEffect(() => {
    const next = Math.min(
      context.threshold ?? Math.min(windowSize * 0.75, hardLimit),
      hardLimit,
    );
    if (dragRef.current || keyTimer.current != null || savePending.current) return;
    setThreshold(next);
    thresholdRef.current = next;
  }, [context.threshold, windowSize, hardLimit]);
  useEffect(() => {
    if (context.threshold_source === "session") setScope("session");
    if (context.threshold_source === "loadout") setScope("loadout");
  }, [context.threshold_source]);
  useEffect(
    () => () => {
      if (keyTimer.current != null) window.clearTimeout(keyTimer.current);
    },
    [],
  );
  const hardPercent = Math.min(100, (hardLimit / windowSize) * 100);
  const thresholdPercent = Math.min(
    100,
    Math.max(0, (threshold / windowSize) * 100),
  );
  const automatic = context.threshold_source === "automatic";
  const sourceLabel = context.threshold_source === "loadout"
    ? "Profile"
    : context.threshold_source ?? "unavailable";
  const heldAtLimit =
    automatic &&
    context.threshold != null &&
    context.threshold < windowSize * 0.75;
  const nearThreshold = isNearThreshold(
    context.used != null && context.window != null ? used : null,
    context.threshold != null ? threshold : null,
  );
  const stagedCompaction =
    context.used != null &&
    context.window != null &&
    context.threshold != null &&
    used >= threshold &&
    context.status === "ready_to_retry";

  const commitThreshold = async (
    tokens: number | null,
    selectedScope = scope,
  ) => {
    setResult("");
    savePending.current = true;
    try {
      const next = await onSaveThreshold(tokens, selectedScope);
      const value = Math.min(
        next.threshold ?? Math.min(windowSize * 0.75, hardLimit),
        hardLimit,
      );
      thresholdRef.current = value;
      setThreshold(value);
      setResult("");
    } catch (error) {
      const rollback = Math.min(
        context.threshold ?? Math.min(windowSize * 0.75, hardLimit),
        hardLimit,
      );
      thresholdRef.current = rollback;
      setThreshold(rollback);
      setScope(scope);
      const detail = error instanceof Error ? error.message : String(error);
      setResult(detail);
    } finally {
      savePending.current = false;
    }
  };

  // The floor and the hard limit are reachable as they are; values between
  // them snap to the 5k step.
  const snapToStep = (value: number) => {
    const clamped = Math.max(floor, Math.min(hardLimit, value));
    if (clamped === floor || clamped === hardLimit) return clamped;
    return Math.max(floor, Math.min(hardLimit, Math.round(clamped / SNAP) * SNAP));
  };

  const updatePointer = (event: ReactPointerEvent<HTMLDivElement>) => {
    const barBounds = barRef.current?.getBoundingClientRect();
    // A pointer event normally lands on the bar. Keep a target fallback for
    // events dispatched directly on the thumb by the existing UI tests.
    const targetBounds = (event.target as HTMLElement).getBoundingClientRect?.();
    const bounds = barBounds?.width ? barBounds : targetBounds;
    if (!bounds?.width) return;
    const ratio = Math.max(
      0,
      Math.min(1, (event.clientX - bounds.left) / bounds.width),
    );
    const next = snapToStep(ratio * windowSize);
    thresholdRef.current = next;
    setThreshold(next);
    setMoved(true);
  };

  const moveKeyboard = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!canEdit) return;
    const step = event.shiftKey ? 25_000 : SNAP;
    let next: number | null = null;
    if (event.key === "ArrowLeft" || event.key === "ArrowDown")
      next = thresholdRef.current - step;
    if (event.key === "ArrowRight" || event.key === "ArrowUp")
      next = thresholdRef.current + step;
    if (event.key === "PageDown") next = thresholdRef.current - 25_000;
    if (event.key === "PageUp") next = thresholdRef.current + 25_000;
    if (event.key === "Home") next = floor;
    if (event.key === "End") next = hardLimit;
    if (next == null) return;
    event.preventDefault();
    next = snapToStep(next);
    thresholdRef.current = next;
    setThreshold(next);
    setMoved(true);
    if (keyTimer.current != null) window.clearTimeout(keyTimer.current);
    keyTimer.current = window.setTimeout(() => {
      keyTimer.current = null;
      void commitThreshold(next);
    }, 400);
  };

  const reset = () => {
    setMoved(false);
    void commitThreshold(null);
  };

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
        <span className="text-muted-foreground ml-auto text-[11px] tabular-nums">
          {formatTokens(used)} / {formatTokens(windowSize)} ·{" "}
          {Math.round(percent)}%
        </span>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Close context"
          title="Close"
          onClick={onClose}
          className="text-muted-foreground -mr-1 size-6"
        >
          <CloseCircleFilled className="size-3.5" />
        </Button>
      </div>
      <div
        ref={barRef}
        onPointerDown={(event) => {
          if (!canEdit) return;
          dragRef.current = true;
          if (typeof event.currentTarget.setPointerCapture === "function")
            event.currentTarget.setPointerCapture(event.pointerId);
          updatePointer(event);
        }}
        onPointerMove={(event) => {
          if (dragRef.current) updatePointer(event);
        }}
        onPointerUp={(event) => {
          if (!dragRef.current) return;
          dragRef.current = false;
          if (
            typeof event.currentTarget.hasPointerCapture === "function" &&
            event.currentTarget.hasPointerCapture(event.pointerId) &&
            typeof event.currentTarget.releasePointerCapture === "function"
          )
            event.currentTarget.releasePointerCapture(event.pointerId);
          void commitThreshold(thresholdRef.current);
        }}
        onPointerCancel={() => {
          if (!dragRef.current) return;
          dragRef.current = false;
          void commitThreshold(thresholdRef.current);
        }}
        className={cn(
          "relative h-3 touch-none rounded-full bg-muted",
          canEdit ? "cursor-pointer" : "cursor-default",
        )}
      >
        {hardPercent < 100 ? (
          <div
            aria-hidden="true"
            title="Past the hard limit"
            className="absolute inset-y-0 right-0"
            style={{
              left: `${hardPercent}%`,
              backgroundImage:
                "repeating-linear-gradient(135deg, transparent 0 2px, color-mix(in srgb, var(--foreground) 32%, transparent) 2px 4px)",
            }}
          />
        ) : null}
        <div
          className={cn(
            nearThreshold ? "bg-amber-500" : "bg-highlight",
            "absolute inset-y-0 left-0 rounded-full",
          )}
          style={{ width: `${percent}%` }}
        />
        <div
          role="slider"
          tabIndex={canEdit ? 0 : -1}
          aria-label="Compaction threshold"
          aria-valuemin={floor}
          aria-valuemax={hardLimit}
          aria-valuenow={Math.min(hardLimit, threshold)}
          aria-valuetext={`Compacts at ${formatTokens(Math.min(hardLimit, threshold))} of ${formatTokens(windowSize)}`}
          aria-disabled={!canEdit}
          onKeyDown={moveKeyboard}
          className="absolute top-1/2 z-10 grid size-11 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize touch-manipulation place-items-center rounded-full bg-transparent outline-none focus-visible:ring-2 focus-visible:ring-highlight/50"
          style={{ left: `${thresholdPercent}%` }}
        >
          <span
            aria-hidden="true"
            className="h-6 w-1 rounded-full bg-foreground shadow-sm"
          />
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 text-[11px]">
        <span className="font-medium whitespace-nowrap">
          Compacts at {formatTokens(threshold)}
        </span>
        <span className="text-muted-foreground whitespace-nowrap">
          {formatTokens(hardLimit)} hard limit
        </span>
      </div>
      <p className="text-muted-foreground m-0 text-[11px]">
        {automatic
          ? heldAtLimit
            ? `Automatic: held at the ${formatTokens(hardLimit)} limit`
            : "Automatic: 75% of the window"
          : `Threshold source: ${sourceLabel}`}
        {automatic ? <span className="sr-only"> automatic</span> : null}
      </p>
      {showControls ? (
        <div className="flex flex-wrap items-center gap-1.5">
          <div
            role="group"
            aria-label="Threshold scope"
            className={segmentedTrack}
          >
            <Button
              type="button"
              size="xs"
              variant="ghost"
              aria-pressed={scope === "session"}
              disabled={!canEdit}
              className={segmentedItem(
                scope === "session",
                "min-h-6 px-2 text-[10px]",
              )}
              onClick={() => {
                setScope("session");
                void commitThreshold(thresholdRef.current, "session");
              }}
            >
              This Agent
            </Button>
            <Button
              type="button"
              size="xs"
              variant="ghost"
              aria-pressed={scope === "loadout"}
              disabled={!canEdit}
              className={segmentedItem(
                scope === "loadout",
                "min-h-6 px-2 text-[10px]",
              )}
              onClick={() => {
                setScope("loadout");
                void commitThreshold(thresholdRef.current, "loadout");
              }}
            >
              Profile
            </Button>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            disabled={!canEdit}
            onClick={reset}
            className="h-6 px-2 text-[10px]"
          >
            <RotateLeftFilled className="size-3" /> Reset To Automatic
          </Button>
        </div>
      ) : null}
      {stagedCompaction ? (
        <p role="status" className="text-amber-700 dark:text-amber-400 m-0 text-[11px]">Compacts before the next message</p>
      ) : null}
      <Button
        type="button"
        size="sm"
        variant={nearThreshold ? "default" : "secondary"}
        disabled={busy || compacted || context.status === "compacting"}
        onClick={onCompact}
        className="h-7 w-full text-xs"
      >
        {busy || context.status === "compacting"
          ? "Compacting…"
          : compacted
            ? "Compacted"
            : "Compact Now"}
      </Button>
      {result ? (
        <p
          role="status"
          className={cn(
            "m-0 break-words text-[11px]",
            result.toLowerCase().includes("failed")
              ? "text-destructive"
              : "text-muted-foreground",
          )}
        >
          {result}
        </p>
      ) : null}
    </section>
  );
}

export function SessionContextMeter({
  api,
  sessionId,
  refreshSignal = 0,
  cardHost,
  cardSurface = "panel",
}: {
  api: EngineApi;
  sessionId: string;
  refreshSignal?: number;
  cardHost?: HTMLElement | null;
  cardSurface?: "panel" | "sheet" | "peek";
}) {
  const [context, setContext] = useState<SessionContext | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [compacted, setCompacted] = useState(false);
  const [result, setResult] = useState("");
  const saveQueue = useRef<Promise<SessionContext>>(
    Promise.resolve(null as unknown as SessionContext),
  );
  const writeGeneration = useRef(0);
  const requestGeneration = useRef(0);
  const currentSessionId = useRef(sessionId);
  currentSessionId.current = sessionId;
  const previousRequest = useRef({ api, sessionId, refreshSignal });
  const requestStarted = useRef(false);

  const loadContext = useCallback(
    (
      requestedSession: string,
      { clearCompactResult = false }: { clearCompactResult?: boolean } = {},
    ) => {
      const generation = ++requestGeneration.current;
      void api.getSessionContext(requestedSession).then(
        (value) => {
          if (
            generation !== requestGeneration.current ||
            currentSessionId.current !== requestedSession
          )
            return;
          setContext(value);
          if (
            value.status === "unavailable" ||
            value.used == null ||
            value.window == null
          ) {
            setReason(
              value.status === "unavailable" && value.source === "daemon"
                ? "Context is unavailable"
                : "Context usage is unavailable",
            );
          } else {
            setReason(null);
          }
          if (clearCompactResult) {
            setCompacted(false);
            setResult("");
          }
        },
        (error: unknown) => {
          if (
            generation === requestGeneration.current &&
            currentSessionId.current === requestedSession
          )
            setReason(unavailableReason(error));
        },
      );
    },
    [api],
  );

  useEffect(() => {
    const previous = previousRequest.current;
    const initialRequest = !requestStarted.current;
    requestStarted.current = true;
    const sessionChanged =
      initialRequest || previous.api !== api || previous.sessionId !== sessionId;
    const refreshChanged = previous.refreshSignal !== refreshSignal;
    previousRequest.current = { api, sessionId, refreshSignal };

    if (sessionChanged) {
      setContext(null);
      setReason(null);
      setResult("");
      setCompacted(false);
    } else if (!refreshChanged) {
      return;
    }

    const clearCompactResult = refreshChanged && !sessionChanged;
    loadContext(sessionId, { clearCompactResult });
  }, [api, loadContext, refreshSignal, sessionId]);

  const used = context?.used ?? null;
  const windowSize = context?.window ?? null;
  const percent =
    used != null && windowSize
      ? Math.max(0, Math.min(100, (used / windowSize) * 100))
      : 0;
  const rowThreshold =
    context?.threshold != null && windowSize != null
      ? Math.min(context.threshold, Math.min(windowSize, context.hard_cap ?? HARD_CAP))
      : null;
  const rowNearThreshold = isNearThreshold(
    windowSize != null ? used : null,
    rowThreshold,
  );
  const available =
    !reason &&
    context != null &&
    context.status !== "unavailable" &&
    context.window != null;

  const compact = async () => {
    setBusy(true);
    setResult("");
    setCompacted(false);
    try {
      const response = await api.compactSession(sessionId);
      setResult(response.result);
      setCompacted(true);
      loadContext(sessionId);
    } catch (error) {
      setResult(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const saveThreshold = (
    tokens: number | null,
    scope: "session" | "loadout",
  ) => {
    const generation = ++writeGeneration.current;
    const queued = saveQueue.current
      .catch(() => context as SessionContext)
      .then(() => api.setContextThreshold(sessionId, tokens, scope));
    saveQueue.current = queued;
    return queued.then((value) => {
      if (generation === writeGeneration.current) setContext(value);
      return value;
    });
  };

  const label = available
    ? `Context: ${formatTokens(used)} / ${formatTokens(windowSize)}`
    : "Context unavailable";
  const card =
    expanded && available && context ? (
      <ContextCard
        context={context}
        used={used ?? 0}
        windowSize={windowSize ?? 0}
        percent={percent}
        onClose={() => setExpanded(false)}
        onCompact={() => void compact()}
        onSaveThreshold={saveThreshold}
        busy={busy}
        compacted={compacted}
        result={result}
        setResult={setResult}
        surface={cardSurface}
      />
    ) : null;

  // Only the row sits inside its hover card: a portaled card counts as inside whatever wraps it, so wrapping the
  // whole meter opened the row's hover card over the open card (#3075).
  return (
    <>
      <MenuHoverCard card={MENU_CARDS.context}>
        <div className="w-full">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label={label}
            aria-description={reason ?? undefined}
            aria-expanded={expanded}
            aria-controls="session-context-card"
            aria-disabled={!available}
            className={cn(
              "session-panel-row h-7 w-full justify-start gap-2 px-2 text-xs font-normal pointer-coarse:min-h-11",
              expanded && "bg-accent text-accent-foreground",
            )}
            onClick={() => {
              if (available) setExpanded((open) => !open);
            }}
          >
            <SpeedometerFilled className="size-3.5 shrink-0" />
            <span className="shrink-0">Context</span>
            {available ? (
              <>
                <span
                  aria-hidden="true"
                  className="bg-muted relative mx-1 h-1.5 min-w-8 flex-1 overflow-hidden rounded-full"
                >
                  <span
                    className={cn(
                      rowNearThreshold ? "bg-amber-500" : "bg-highlight",
                      "absolute inset-y-0 left-0 rounded-full",
                    )}
                    style={{ width: `${percent}%` }}
                  />
                  {context?.threshold != null && windowSize ? (
                    <span
                      className="bg-foreground/70 absolute inset-y-[-2px] z-10 w-0.5 -translate-x-1/2 rounded-full"
                      style={{
                        left: `${Math.min(100, (Math.min(context.threshold, context.hard_cap ?? windowSize) / windowSize) * 100)}%`,
                      }}
                    />
                  ) : null}
                </span>
                <span className="text-muted-foreground shrink-0 tabular-nums">
                  {Math.round(percent)}%
                </span>
                <span className="sr-only">
                  {formatTokens(used)} / {formatTokens(windowSize)}
                </span>
              </>
            ) : (
              <span
                className="text-muted-foreground ml-auto truncate"
                title={reason ?? undefined}
              >
                {reason ? (
                  <>
                    <span>Unavailable</span>
                    <span className="sr-only">{reason}</span>
                  </>
                ) : (
                  "Loading…"
                )}
              </span>
            )}
          </Button>
        </div>
      </MenuHoverCard>
      {cardHost ? (card ? createPortal(card, cardHost) : null) : card}
    </>
  );
}
