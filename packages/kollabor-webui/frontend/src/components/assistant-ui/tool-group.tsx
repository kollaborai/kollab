"use client";

import { MetaballLoader } from "@/components/ui/metaball-loader";

import {
  memo,
  useCallback,
  useRef,
  useState,
  type FC,
  type PropsWithChildren,
} from "react";
import { ArrowDownFilled, CloseCircleFilled, TickCircleFilled } from "@aliimam/icons";
import { cva, type VariantProps } from "class-variance-authority";
import { useAuiState, useScrollLock } from "@assistant-ui/react";
import { useShallow } from "zustand/shallow";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";
import { formatToolDuration } from "@/components/assistant-ui/tool-fallback";
import { humanizeToolName, nativeToolName, normalizeHubMcpToolName, summarizeToolCall } from "@/utils/tool-summary";

const ANIMATION_DURATION = 200;

const toolGroupVariants = cva("aui-tool-group-root group/tool-group w-full", {
  variants: {
    variant: {
      outline: "bg-muted/50 dark:bg-card/70 rounded-lg px-2.5 py-2",
      ghost:
        "data-open:-mx-2.5 data-open:w-[calc(100%+1.25rem)] data-open:rounded-lg data-open:bg-muted/40 dark:data-open:bg-card/70 data-open:px-1 data-open:py-1",
      muted: "bg-muted/50 dark:bg-card/70 rounded-lg px-2.5 py-2",
    },
  },
  defaultVariants: { variant: "outline" },
});

export type ToolGroupRootProps = Omit<
  React.ComponentProps<typeof Collapsible>,
  "open" | "onOpenChange"
> &
  VariantProps<typeof toolGroupVariants> & {
    open?: boolean;
    onOpenChange?: (open: boolean) => void;
    defaultOpen?: boolean;
  };

function ToolGroupRoot({
  className,
  variant,
  open: controlledOpen,
  onOpenChange: controlledOnOpenChange,
  defaultOpen = false,
  children,
  ...props
}: ToolGroupRootProps) {
  const collapsibleRef = useRef<HTMLDivElement>(null);
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const lockScroll = useScrollLock(collapsibleRef, ANIMATION_DURATION);

  const isControlled = controlledOpen !== undefined;
  const isOpen = isControlled ? controlledOpen : uncontrolledOpen;

  const handleOpenChange = useCallback(
    (open: boolean) => {
      lockScroll();
      if (!isControlled) {
        setUncontrolledOpen(open);
      }
      controlledOnOpenChange?.(open);
    },
    [lockScroll, isControlled, controlledOnOpenChange],
  );

  return (
    <Collapsible
      ref={collapsibleRef}
      data-slot="tool-group-root"
      data-variant={variant ?? "outline"}
      open={isOpen}
      onOpenChange={handleOpenChange}
      className={cn(
        toolGroupVariants({ variant }),
        "group/tool-group-root",
        className,
      )}
      style={
        {
          "--animation-duration": `${ANIMATION_DURATION}ms`,
        } as React.CSSProperties
      }
      {...props}
    >
      {children}
    </Collapsible>
  );
}

type ToolGroupSummary = {
  totalMs: number | undefined;
  failedCount: number;
  succeededCount: number;
  runningSummary: string | undefined;
  preview: string;
};

/** Extract a concise action label for a collapsed group summary line. */
export function conciseStepLabel(toolName: string, argsText: string | undefined, result?: unknown): string {
  const metadata =
    result && typeof result === "object" && !Array.isArray(result)
      ? (result as Record<string, unknown>).metadata
      : undefined;
  const acp =
    metadata && typeof metadata === "object" && !Array.isArray(metadata)
      ? (metadata as Record<string, unknown>).acp
      : undefined;
  const cardTitle =
    acp && typeof acp === "object" && !Array.isArray(acp) && typeof (acp as Record<string, unknown>).title === "string"
      ? ((acp as Record<string, unknown>).title as string).trim()
      : "";
  const normalizedCardTitle = cardTitle
    ? !/\s|[/\\]/.test(cardTitle)
      ? humanizeToolName(normalizeHubMcpToolName(cardTitle))
      : cardTitle
    : "";
  const full = normalizedCardTitle || summarizeToolCall(toolName, argsText);
  if (full.startsWith("Run · ")) {
    const cmd = full.slice("Run · ".length).trim();
    return cmd.length > 24 ? `${cmd.slice(0, 23).trimEnd()}…` : cmd || "Run Command";
  }
  const head = full.split(" · ", 1)[0]?.trim();
  if (head) return head.length > 26 ? `${head.slice(0, 25).trimEnd()}…` : head;
  return humanizeToolName(normalizeHubMcpToolName(nativeToolName(toolName)));
}

/** Summarize the grouped steps for a scannable single-line collapsed header. */
function useToolGroupSummary(indices?: readonly number[]): ToolGroupSummary {
  return useAuiState(
    useShallow((s) => {
      if (!indices?.length) {
        return { totalMs: undefined, failedCount: 0, succeededCount: 0, runningSummary: undefined, preview: "" };
      }
      let total = 0;
      let hasAllTimings = true;
      let failedCount = 0;
      let succeededCount = 0;
      let runningSummary: string | undefined;
      const labels: string[] = [];

      for (const index of indices) {
        const part = s.message.parts[index];
        if (part?.type !== "tool-call") {
          hasAllTimings = false;
          continue;
        }
        const timing = part.timing;
        if (timing?.completedAt === undefined) {
          hasAllTimings = false;
        } else {
          total += Math.max(0, timing.completedAt - timing.startedAt);
        }
        if (part.isError) failedCount += 1;
        else if (part.result !== undefined && (!part.status || part.status.type === "complete")) succeededCount += 1;
        const summary = summarizeToolCall(part.toolName, part.argsText);
        if (part.status?.type === "running" || part.result === undefined) {
          runningSummary = summary;
        }
        const shortName = conciseStepLabel(part.toolName, part.argsText, part.result);
        if (shortName && !labels.includes(shortName)) labels.push(shortName);
      }

      const preview =
        labels.length > 3
          ? `${labels.slice(0, 3).join(", ")} +${labels.length - 3}`
          : labels.join(", ");

      return {
        totalMs: hasAllTimings ? total : undefined,
        failedCount,
        succeededCount,
        runningSummary,
        preview,
      };
    }),
  );
}

function ToolGroupTrigger({
  count,
  indices,
  active = false,
  className,
  ...props
}: React.ComponentProps<typeof CollapsibleTrigger> & {
  count: number;
  /** Message part indices of the group; enables inline summary and total duration. */
  indices?: readonly number[];
  active?: boolean;
}) {
  const { totalMs, failedCount, succeededCount, runningSummary, preview } = useToolGroupSummary(indices);
  const stepCount = `${succeededCount} ${succeededCount === 1 ? "step" : "steps"}`;
  const primaryText = active && runningSummary ? runningSummary : preview || `${count} ${count === 1 ? "call" : "calls"}`;
  const metaText = totalMs !== undefined && !active ? formatToolDuration(totalMs) : undefined;

  return (
    <CollapsibleTrigger
      data-slot="tool-group-trigger"
      className={cn(
        "aui-tool-group-trigger group/trigger flex max-w-full min-w-0 origin-left items-center gap-2 rounded-md text-xs transition-[color,background-color,scale] active:scale-[0.99] pointer-coarse:min-h-11",
        "group-data-[variant=ghost]/tool-group-root:text-muted-foreground group-data-[variant=ghost]/tool-group-root:hover:text-foreground group-data-[variant=ghost]/tool-group-root:px-1.5 group-data-[variant=ghost]/tool-group-root:py-1 group-data-[variant=ghost]/tool-group-root:-ms-1.5 group-data-[variant=ghost]/tool-group-root:hover:bg-muted/50 group-data-[variant=ghost]/tool-group-root:group-data-open/tool-group-root:ms-0 group-data-[variant=ghost]/tool-group-root:group-data-open/tool-group-root:w-full",
        "group-data-[variant=outline]/tool-group-root:w-full group-data-[variant=outline]/tool-group-root:px-2 group-data-[variant=outline]/tool-group-root:py-1",
        "group-data-[variant=muted]/tool-group-root:w-full group-data-[variant=muted]/tool-group-root:px-2 group-data-[variant=muted]/tool-group-root:py-1",
        className,
      )}
      {...props}
    >
      {active ? (
        <MetaballLoader size={13} data-slot="tool-group-trigger-loader" className="aui-tool-group-trigger-loader shrink-0" aria-hidden="true" />
      ) : succeededCount > 0 ? (
        <TickCircleFilled className="text-chart-2 size-3.5 shrink-0" aria-hidden="true" />
      ) : failedCount > 0 ? (
        <CloseCircleFilled className="text-destructive size-3.5 shrink-0" aria-hidden="true" />
      ) : (
        <span className="size-3.5 shrink-0" aria-hidden="true" />
      )}
      {succeededCount > 0 && !active ? <span className="shrink-0 tabular-nums">{stepCount}</span> : null}
      <span
        data-slot="tool-group-trigger-label"
        className={cn(
          "aui-tool-group-trigger-label-wrapper relative min-w-0 truncate text-start leading-5 font-medium",
          "group-data-open/tool-group-root:grow",
          "group-data-[variant=outline]/tool-group-root:grow",
          "group-data-[variant=muted]/tool-group-root:grow",
        )}
      >
        <span>{primaryText}</span>
        {active && (
          <span
            aria-hidden
            data-slot="tool-group-trigger-shimmer"
            className="aui-tool-group-trigger-shimmer shimmer pointer-events-none absolute inset-0 truncate motion-reduce:animate-none"
          >
            {primaryText}
          </span>
        )}
      </span>
      {active && succeededCount > 0 ? <span className="shrink-0 tabular-nums">{stepCount}</span> : null}
      {failedCount > 0 ? (
        <span className="text-destructive shrink-0 tabular-nums">
          {failedCount} failed
        </span>
      ) : null}
      {metaText ? (
        <span className="text-muted-foreground shrink-0 tabular-nums">
          {metaText}
        </span>
      ) : null}
      <ArrowDownFilled
        data-slot="tool-group-trigger-chevron"
        aria-hidden="true"
        className={cn(
          "aui-tool-group-trigger-chevron size-3 shrink-0 opacity-60 transition-[transform,opacity] duration-(--animation-duration) ease-[cubic-bezier(0.32,0.72,0,1)] group-hover/trigger:opacity-100 motion-reduce:transition-none",
          "-rotate-90",
          "group-data-open/trigger:rotate-0",
          "group-data-panel-open/trigger:rotate-0",
        )}
      />
    </CollapsibleTrigger>
  );
}

function ToolGroupContent({
  className,
  children,
  ...props
}: React.ComponentProps<typeof CollapsibleContent>) {
  return (
    <CollapsibleContent
      data-slot="tool-group-content"
      className={cn(
        "aui-tool-group-content relative overflow-hidden text-xs outline-none",
        "group/collapsible-content ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:animate-none",
        "data-closed:animate-collapsible-up",
        "data-open:animate-collapsible-down",
        "data-closed:fill-mode-forwards",
        "data-closed:pointer-events-none",
        "data-open:duration-(--animation-duration)",
        "data-closed:duration-(--animation-duration)",
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          "mt-0.5 flex flex-col gap-0.5",
          "group-data-[variant=outline]/tool-group-root:mt-2 group-data-[variant=outline]/tool-group-root:px-2",
          "group-data-[variant=muted]/tool-group-root:mt-2 group-data-[variant=muted]/tool-group-root:px-2",
          "[&>*]:animate-in [&>*]:fade-in-0 [&>*]:slide-in-from-top-1 [&>*]:duration-(--animation-duration) [&>*]:ease-[cubic-bezier(0.32,0.72,0,1)]",
          "[&>*]:motion-reduce:animate-none",
          "[&>*:nth-child(2)]:[animation-delay:30ms]",
          "[&>*:nth-child(3)]:[animation-delay:60ms]",
          "[&>*:nth-child(4)]:[animation-delay:90ms]",
          "[&>*:nth-child(n+5)]:[animation-delay:120ms]",
        )}
      >
        {children}
      </div>
    </CollapsibleContent>
  );
}

type ToolGroupProps = PropsWithChildren<{
  group: { indices: readonly number[]; status: { type: string } };
}>;

type ToolGroupComponent = FC<ToolGroupProps> & {
  Root: typeof ToolGroupRoot;
  Trigger: typeof ToolGroupTrigger;
  Content: typeof ToolGroupContent;
};

const ToolGroupImpl: FC<ToolGroupProps> = ({ children, group }) =>
  // One call needs no "1 tool call" header: its row shows name, state and time.
  group.indices.length === 1 ? (
    <>{children}</>
  ) : (
    <ToolGroupRoot variant="ghost">
      <ToolGroupTrigger
        count={group.indices.length}
        indices={group.indices}
        active={group.status.type === "running"}
      />
      <ToolGroupContent>{children}</ToolGroupContent>
    </ToolGroupRoot>
  );

/** The `ToolGroup` slot of `ThreadComponents` (see `Thread.tsx`). */
const ToolGroup = memo(ToolGroupImpl) as unknown as ToolGroupComponent;

ToolGroup.displayName = "ToolGroup";
ToolGroup.Root = ToolGroupRoot;
ToolGroup.Trigger = ToolGroupTrigger;
ToolGroup.Content = ToolGroupContent;

export {
  ToolGroup,
  ToolGroupRoot,
  ToolGroupTrigger,
  ToolGroupContent,
  toolGroupVariants,
};
