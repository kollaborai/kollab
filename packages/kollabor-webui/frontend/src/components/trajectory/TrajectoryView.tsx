import { MetaballLoader } from "@/components/ui/metaball-loader";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { InfoCircleFilled, RefreshFilled, SearchNormal1Filled, Setting3Filled } from "@aliimam/icons";
import type { EngineApi, SessionEvent } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { TrajectoryInspector } from "./TrajectoryInspector";
import { projectTrajectory, type TrajectoryRecord } from "./trajectory-records";
import { TrajectoryTable } from "./TrajectoryTable";
import { TrajectoryWaterfall } from "./TrajectoryWaterfall";

function errorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function waitForRetry(
  signal: AbortSignal,
  delayMs: number,
  timerRef: { current: number | null },
): Promise<void> {
  return new Promise((resolve) => {
    const finish = () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      signal.removeEventListener("abort", finish);
      resolve();
    };
    timerRef.current = window.setTimeout(finish, delayMs);
    signal.addEventListener("abort", finish, { once: true });
  });
}

export function TrajectoryView({
  api,
  sessionId,
  refreshSignal = 0,
}: {
  api: EngineApi;
  sessionId: string;
  refreshSignal?: number;
}) {
  const [records, setRecords] = useState<TrajectoryRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [collapseTurns, setCollapseTurns] = useState(false);
  const [layout, setLayout] = useState<"table" | "waterfall">("table");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [canLoadEarlier, setCanLoadEarlier] = useState(false);
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mountedRef = useRef(false);
  const refreshSequenceRef = useRef(0);
  const historyLimitRef = useRef(200);

  const refreshHistory = useCallback(
    async (initial = false) => {
      const sequence = ++refreshSequenceRef.current;
      if (initial) setLoading(true);
      else setRefreshing(true);
      try {
        const result = await api.getHistory(sessionId, historyLimitRef.current);
        if (
          !mountedRef.current ||
          sequence !== refreshSequenceRef.current
        ) {
          return;
        }
        const history = result.history || [];
        setRecords(projectTrajectory(history));
        setCanLoadEarlier(history.length >= historyLimitRef.current);
        setError(null);
      } catch (reason) {
        if (
          mountedRef.current &&
          sequence === refreshSequenceRef.current
        ) {
          setError(errorMessage(reason));
        }
      } finally {
        if (
          mountedRef.current &&
          sequence === refreshSequenceRef.current
        ) {
          setLoading(false);
          setRefreshing(false);
        }
      }
  },
  [api, sessionId],
  );

  const loadEarlier = useCallback(async () => {
    if (loadingEarlier || !canLoadEarlier) return;
    const nextLimit = historyLimitRef.current + 200;
    historyLimitRef.current = nextLimit;
    setLoadingEarlier(true);
    try {
      await refreshHistory();
    } finally {
      if (mountedRef.current) setLoadingEarlier(false);
    }
  }, [canLoadEarlier, loadingEarlier, refreshHistory]);

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    const retryTimerRef = { current: null as number | null };

    void refreshHistory(true);

    const followEvents = async () => {
      while (mountedRef.current && !controller.signal.aborted) {
        try {
          await api.streamEvents(
            sessionId,
            controller.signal,
            (event: SessionEvent) => {
              if (event.type === "turn_complete" || event.type === "error") {
                // History is a settled-view surface: token/tool events stay
                // on the transport, while completed/error boundaries trigger
                // one fresh projection.
                void refreshHistory();
              }
            },
          );
        } catch (reason) {
          if (controller.signal.aborted || !mountedRef.current) break;
          setError(errorMessage(reason));
          await waitForRetry(controller.signal, 1000, retryTimerRef);
          continue;
        }
        if (!mountedRef.current || controller.signal.aborted) break;
        // GET /events follows the session across turns and ends only after
        // the engine's idle timeout or a daemon exit. Reconnect so a
        // trajectory tab left open keeps observing.
        await waitForRetry(controller.signal, 50, retryTimerRef);
      }
    };

    void followEvents();
    return () => {
      mountedRef.current = false;
      controller.abort();
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
    };
  }, [api, refreshHistory, sessionId]);

  useEffect(() => {
    if (refreshSignal > 0) void refreshHistory();
  }, [refreshHistory, refreshSignal]);

  useEffect(() => {
    if (selectedId && !records.some((record) => record.id === selectedId)) {
      setSelectedId(null);
    }
  }, [records, selectedId]);

  const visibleRecords = useMemo(() => {
    const query = search.trim().toLowerCase();
    return records.filter((record) => {
      if (
        collapseTurns &&
        (record.kind === "tool" || record.kind === "tool-batch")
      ) {
        return false;
      }
      if (!query) return true;
      return `${record.title} ${record.summary} ${record.kind}`
        .toLowerCase()
        .includes(query);
    });
  }, [collapseTurns, records, search]);

  const toolCount = useMemo(
    () =>
      records.filter(
        (record) => record.kind === "tool" || record.kind === "tool-batch",
      ).length,
    [records],
  );
  const errorCount = useMemo(
    () => records.filter((record) => record.isError).length,
    [records],
  );

  const selectedRecord =
    records.find((record) => record.id === selectedId) || null;
  // The two-pane inspector needs more room than the global mobile breakpoint
  // allows. Keep the ledger readable on compact laptop/tablet widths and use
  // the same bottom sheet interaction there.
  const isMobile = useIsMobile(1024);

  return (
    <div
      className="flex min-h-0 flex-1 flex-col overflow-hidden"
      data-testid="trajectory-view"
    >
      {/* The session header's Trajectory tab already names this view: counts only. */}
      <div className="flex shrink-0 flex-col gap-3 px-4 py-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <p className="text-muted-foreground text-xs tabular-nums">
              {visibleRecords.length} of {records.length} records
              <span className="mx-1.5">·</span>
              {toolCount} {toolCount === 1 ? "tool" : "tools"}
              {errorCount > 0 && (
                <>
                  <span className="mx-1.5">·</span>
                  <span className="text-destructive">
                    {errorCount} {errorCount === 1 ? "error" : "errors"}
                  </span>
                </>
              )}
            </p>
            {refreshing && (
              <span className="text-muted-foreground flex items-center gap-1.5 text-xs">
                <MetaballLoader size={12} aria-hidden="true" />
                Refreshing
              </span>
            )}
          </div>
          {/* Phones: a full row where the search flexes (Refresh wrapped alone). */}
          <div className="flex w-full items-center justify-end gap-2 sm:w-auto sm:flex-wrap">
            <div
              className="flex shrink-0 items-center gap-1"
              role="group"
              aria-label="Trajectory layout"
            >
              {(["table", "waterfall"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={layout === option}
                  data-testid={`trajectory-${option}-tab`}
                  onClick={() => setLayout(option)}
                  className={cn(
                    "border-b-2 px-1.5 pt-1 pb-0.5 text-xs font-medium transition-colors",
                    layout === option
                      ? "border-highlight text-foreground"
                      : "text-muted-foreground hover:text-foreground border-transparent",
                  )}
                >
                  {option === "table" ? "Table" : "Waterfall"}
                </button>
              ))}
            </div>
            <div className="relative min-w-0 flex-1 sm:w-64 sm:flex-none">
              <SearchNormal1Filled className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
              <Input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search records"
                aria-label="Search trajectory"
                className="h-8 rounded-lg pl-8 text-xs shadow-none"
              />
            </div>
            <label className="text-muted-foreground flex items-center gap-2 text-xs">
              <Switch
                checked={collapseTurns}
                onCheckedChange={setCollapseTurns}
                aria-label="Collapse tool rows"
                size="sm"
              />
              <span className="hidden sm:inline">Collapse Tools</span>
            </label>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void refreshHistory()}
              disabled={refreshing}
              aria-label="Refresh trajectory"
              className="rounded-lg shadow-none"
            >
              {refreshing ? <MetaballLoader size={16} aria-hidden="true" /> : <RefreshFilled className="size-4" />}
              <span className="hidden sm:inline">Refresh</span>
            </Button>
          </div>
        </div>
        {error && (
          <div className="text-destructive flex items-start gap-2 rounded-lg bg-destructive/10 px-3 py-2 text-xs">
            <InfoCircleFilled className="mt-0.5 size-4 shrink-0" />
            <span className="min-w-0 break-words">{error}</span>
          </div>
        )}
      </div>
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-3 md:p-4">
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-2xl bg-card/60 lg:flex-row">
          {layout === "table" ? (
            <TrajectoryTable
              records={visibleRecords}
              selectedId={selectedId}
              loading={loading}
              canLoadEarlier={canLoadEarlier}
              loadingEarlier={loadingEarlier}
              onLoadEarlier={() => void loadEarlier()}
              onSelect={setSelectedId}
            />
          ) : (
            <TrajectoryWaterfall
              records={visibleRecords}
              selectedId={selectedId}
              loading={loading}
              canLoadEarlier={canLoadEarlier}
              loadingEarlier={loadingEarlier}
              onLoadEarlier={() => void loadEarlier()}
              onSelect={setSelectedId}
            />
          )}
          <div className="hidden min-h-0 min-w-0 w-[min(30rem,42%)] lg:flex">
            <TrajectoryInspector record={selectedRecord} className="w-full" />
          </div>
        </div>
      </div>
      <Sheet
        open={isMobile && Boolean(selectedRecord)}
        onOpenChange={(open) => {
          if (!open) setSelectedId(null);
        }}
      >
        <SheetContent side="bottom" className="max-h-[75vh] rounded-t-2xl p-0 pointer-coarse:pt-14">
          <SheetHeader className="sr-only">
            <SheetTitle>Record Details</SheetTitle>
          </SheetHeader>
          <TrajectoryInspector record={selectedRecord} className="min-h-0" />
        </SheetContent>
      </Sheet>
    </div>
  );
}
