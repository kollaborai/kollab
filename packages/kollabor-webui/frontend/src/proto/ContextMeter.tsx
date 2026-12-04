import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, KeyboardEvent as ReactKeyboardEvent } from "react";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { CloseCircleFilled, RotateLeftFilled } from "@aliimam/icons";
import { MessageAddFilled, SpeedometerFilled } from "@aliimam/icons";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Scenario = "calm" | "near" | "compacting" | "compacted";
type Scope = "This Agent" | "Loadout";
const FLOOR = 40_000;
const HARD_CAP = 272_000;
const formatTokens = (tokens: number) => tokens === 1_000_000 ? "1M" : `${Math.round(tokens / 1_000)}k`;

function mockContext() {
  const params = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
  const scenario = params.get("ctx");
  const contextWindow = params.get("window") === "1m" ? 1_000_000 : 200_000;
  const hardLimit = Math.min(contextWindow, HARD_CAP);
  const validScenario: Scenario = ["near", "compacting", "compacted"].includes(scenario || "")
    ? scenario as Scenario
    : "calm";
  const used = validScenario === "calm"
    ? Math.min(Math.round(contextWindow * 0.31), Math.round(hardLimit * 0.5))
    : validScenario === "near"
      ? Math.max(0, Math.min(contextWindow === 1_000_000 ? 264_000 : 142_000, hardLimit - 8_000))
      : validScenario === "compacting"
        ? Math.min(Math.round(contextWindow * 0.84), Math.round(hardLimit * 1.03))
        : Math.min(Math.round(contextWindow * 0.36), Math.round(hardLimit * 0.5));
  return { contextWindow, scenario: validScenario, used };
}

/** One context state shared by the one-line bar in the panel menu and the card it opens. */
export function useContextModel() {
  const [initial, setInitial] = useState(mockContext);
  const automaticThreshold = Math.min(0.75 * initial.contextWindow, HARD_CAP);
  const [threshold, setThreshold] = useState(automaticThreshold);
  const [customized, setCustomized] = useState(false);
  const [scope, setScope] = useState<Scope>("This Agent");
  const [compaction, setCompaction] = useState<"idle" | "compacting" | "compacted">(
    initial.scenario === "compacting" ? "compacting" : initial.scenario === "compacted" ? "compacted" : "idle",
  );
  const barRef = useRef<HTMLDivElement>(null);
  const [freshChat, setFreshChat] = useState(false);
  useEffect(() => {
    const onChat = (event: Event) => { setFreshChat((event as CustomEvent<boolean>).detail); setCompaction("idle"); };
    window.addEventListener("proto-new-chat", onChat);
    return () => window.removeEventListener("proto-new-chat", onChat);
  }, []);
  const contextWindow = initial.contextWindow;
  const hardLimit = Math.min(contextWindow, HARD_CAP);
  const minThreshold = Math.min(FLOOR, hardLimit);
  const used = freshChat ? 12_000 : initial.used;
  const usedPercent = Math.min(100, (used / contextWindow) * 100);
  const hardPercent = (hardLimit / contextWindow) * 100;
  const thresholdPercent = (threshold / contextWindow) * 100;
  const nearThreshold = threshold - used <= threshold * 0.1;
  const overThreshold = used >= threshold;

  useEffect(() => {
    setInitial(mockContext());
  }, []);

  useEffect(() => {
    if (!customized) setThreshold(Math.min(0.75 * initial.contextWindow, HARD_CAP));
  }, [initial.contextWindow, customized]);

  useEffect(() => {
    setCompaction(initial.scenario === "compacting" ? "compacting" : initial.scenario === "compacted" ? "compacted" : "idle");
  }, [initial.scenario]);

  useEffect(() => {
    if (compaction !== "compacting") return;
    const timer = window.setTimeout(() => setCompaction("compacted"), 1300);
    return () => window.clearTimeout(timer);
  }, [compaction]);

  const updateFromPointer = (event: ReactPointerEvent<HTMLDivElement>) => {
    const bounds = barRef.current?.getBoundingClientRect();
    if (!bounds) return;
    const ratio = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width));
    const next = Math.round((ratio * contextWindow) / 5_000) * 5_000;
    setThreshold(Math.max(minThreshold, Math.min(hardLimit, next)));
    setCustomized(true);
  };

  const moveByKeyboard = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 25_000 : 5_000;
    let next: number | null = null;
    if (event.key === "ArrowLeft" || event.key === "ArrowDown") next = threshold - step;
    if (event.key === "ArrowRight" || event.key === "ArrowUp") next = threshold + step;
    if (event.key === "PageDown") next = threshold - 25_000;
    if (event.key === "PageUp") next = threshold + 25_000;
    if (event.key === "Home") next = minThreshold;
    if (event.key === "End") next = hardLimit;
    if (next === null) return;
    event.preventDefault();
    setThreshold(Math.max(minThreshold, Math.min(hardLimit, next)));
    setCustomized(true);
  };

  const reset = () => {
    setThreshold(automaticThreshold);
    setCustomized(false);
    setScope("This Agent");
  };

  return {
    barRef, compaction, setCompaction, contextWindow, customized, freshChat, hardLimit, hardPercent, minThreshold,
    moveByKeyboard, nearThreshold, overThreshold, reset, scope, setScope, threshold, thresholdPercent,
    updateFromPointer, used, usedPercent,
  };
}

export type ContextModel = ReturnType<typeof useContextModel>;

/** One-line context widget for the panel menu; pressing it opens the full context card under the panel. */
export function ContextBar({ model, open, onToggle, className }: { model: ContextModel; open: boolean; onToggle: () => void; className?: string }) {
  const { compaction, contextWindow, nearThreshold, threshold, thresholdPercent, used, usedPercent } = model;
  return (
    <MenuHoverCard card={MENU_CARDS.context} status={`${formatTokens(used)} of ${formatTokens(contextWindow)} used; compacts at ${formatTokens(threshold)}.`}>
    <Button
      type="button"
      variant="ghost"
      size="sm"
      aria-expanded={open}
      aria-controls="proto-context-card"
      onClick={onToggle}
      className={cn(className, open && "bg-accent text-accent-foreground")}
    >
      <SpeedometerFilled className="size-3.5" /><span>Context</span>
      <span aria-hidden="true" className="relative mx-1 h-1.5 min-w-8 flex-1 rounded-full bg-muted">
        <span className={cn("absolute inset-y-0 left-0 rounded-full", nearThreshold ? "bg-amber-500" : "bg-highlight")} style={{ width: `${usedPercent}%` }} />
        <span className="absolute -inset-y-1 w-0.5 -translate-x-1/2 rounded-full bg-foreground/70" style={{ left: `${thresholdPercent}%` }} />
      </span>
      <span className="text-muted-foreground tabular-nums">{compaction === "compacting" ? "…" : `${Math.round(usedPercent)}%`}</span>
    </Button>
    </MenuHoverCard>
  );
}

function ContextMeter({ model, onClose }: { model: ContextModel; onClose: () => void }) {
  const {
    barRef, compaction, setCompaction, contextWindow, customized, freshChat, hardLimit, hardPercent, minThreshold,
    moveByKeyboard, nearThreshold, overThreshold, reset, scope, setScope, threshold, thresholdPercent,
    updateFromPointer, used, usedPercent,
  } = model;
  return (
    <section id="proto-context-card" aria-label="Context" className="flex min-w-0 flex-col gap-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-semibold">Context</h3>
        <span className="text-muted-foreground ml-auto text-[11px] tabular-nums">{formatTokens(used)} / {formatTokens(contextWindow)} · {Math.round(usedPercent)}%</span>
        <Button type="button" variant="ghost" size="icon" aria-label="Close context" title="Close" onClick={onClose} className="text-muted-foreground -mr-1 size-6"><CloseCircleFilled className="size-3.5" /></Button>
      </div>
      <div
        ref={barRef}
        className="relative h-3 touch-none rounded-full bg-muted"
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          updateFromPointer(event);
        }}
        onPointerMove={(event) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) updateFromPointer(event); }}
        aria-label="Compaction threshold"
      >
        {contextWindow > HARD_CAP ? <div aria-hidden="true" title="Past the hard limit" className="absolute inset-y-0 right-0 rounded-r-full" style={{ left: `${hardPercent}%`, backgroundImage: "repeating-linear-gradient(135deg, transparent 0 2px, color-mix(in srgb, var(--foreground) 32%, transparent) 2px 4px)" }} /> : null}
        <div className={cn("absolute inset-y-0 left-0 rounded-full", nearThreshold ? "bg-amber-500" : "bg-highlight")} style={{ width: `${usedPercent}%` }} />
        <div
          role="slider"
          tabIndex={0}
          aria-label="Compaction threshold"
          aria-valuemin={minThreshold}
          aria-valuemax={hardLimit}
          aria-valuenow={threshold}
          aria-valuetext={`Compacts at ${formatTokens(threshold)} of ${formatTokens(contextWindow)}`}
          onKeyDown={moveByKeyboard}
          onPointerDown={(event) => {
            event.stopPropagation();
            barRef.current?.setPointerCapture(event.pointerId);
            updateFromPointer(event as unknown as ReactPointerEvent<HTMLDivElement>);
          }}
          onPointerMove={(event) => {
            if (barRef.current?.hasPointerCapture(event.pointerId)) updateFromPointer(event as unknown as ReactPointerEvent<HTMLDivElement>);
          }}
          className="absolute top-1/2 z-10 grid size-11 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize touch-manipulation place-items-center rounded-full bg-transparent outline-none focus-visible:ring-2 focus-visible:ring-highlight/50"
          style={{ left: `${thresholdPercent}%` }}
        ><span aria-hidden="true" className="h-6 w-1 rounded-full bg-foreground shadow-sm" /></div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 text-[11px]">
        <span className="font-medium whitespace-nowrap">Compacts at {formatTokens(threshold)}</span>
        <span className="text-muted-foreground whitespace-nowrap">{formatTokens(hardLimit)} hard limit</span>
      </div>
      <p className="text-muted-foreground m-0 text-[11px]">{0.75 * contextWindow > HARD_CAP ? "Automatic: held at the 272k limit" : "Automatic: 75% of the window"}</p>
      {customized ? (
        <div className="flex flex-wrap items-center gap-1.5">
          <div className={segmentedTrack} role="group" aria-label="Threshold scope">
            {(["This Agent", "Loadout"] as const).map((item) => (
              <Button key={item} type="button" size="xs" variant="ghost" aria-pressed={scope === item} onClick={() => setScope(item)} className={segmentedItem(scope === item, "min-h-6 px-2 text-[10px]")}>{item}</Button>
            ))}
          </div>
          <Button type="button" size="xs" variant="ghost" onClick={reset} className="h-6 px-2 text-[10px]"><RotateLeftFilled className="size-3" /> Reset To Automatic</Button>
        </div>
      ) : null}
      {overThreshold ? <p role="status" className="text-amber-700 dark:text-amber-400 m-0 text-[11px]">Compacts before the next message</p> : null}
      <Button type="button" size="sm" variant={nearThreshold ? "default" : "secondary"} disabled={compaction !== "idle" || freshChat} onClick={() => setCompaction("compacting")} className="h-7 w-full text-xs">
        {compaction === "compacting" ? "Compacting…" : compaction === "compacted" ? "Compacted" : "Compact Now"}
      </Button>
    </section>
  );
}

export function ProtoSessionActions({ onStatus }: { onStatus: (message: string) => void }) {
  const [newChat, setNewChat] = useState(false);
  return (
    <>
      <MenuHoverCard card={MENU_CARDS.newChat}>
        <Button type="button" variant="ghost" size="sm" className="h-7 w-full justify-start gap-2 px-2 text-xs font-normal" onClick={() => { setNewChat(true); window.dispatchEvent(new CustomEvent("proto-new-chat", { detail: true })); onStatus("New chat ready"); }}>
          <MessageAddFilled className="size-3.5" /><span>New Chat</span>
        </Button>
      </MenuHoverCard>
      {newChat ? <div className="bg-background/60 flex items-center justify-between gap-2 rounded-lg px-2 py-1.5">
        <span className="text-muted-foreground min-w-0 text-[10px] leading-snug">The last chat is saved in history</span>
        <Button type="button" size="xs" variant="secondary" className="h-6 px-2 text-[10px]" onClick={() => { setNewChat(false); window.dispatchEvent(new CustomEvent("proto-new-chat", { detail: false })); onStatus("Reopened the last chat"); }}>Reopen</Button>
      </div> : null}
    </>
  );
}

export { ContextMeter };
