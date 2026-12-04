import { useEffect, useRef, useState, type ElementType } from "react";
import { DocumentDownloadFilled, DocumentUploadFilled, InfoCircleFilled, LampChargeFilled } from "@aliimam/icons";
import { detailTitle, type TrajectoryRecord } from "./trajectory-records";
import { formatDuration, formatTimestamp, formatTokens } from "./trajectory-format";
import { cn } from "@/lib/utils";
import { formatContent } from "@/utils/format-content";

type DetailTab = "input" | "output" | "thinking";

const DETAIL_TABS: Array<{ id: DetailTab; label: string; icon: ElementType<{ className?: string }> }> = [
  { id: "input", label: "Input", icon: DocumentDownloadFilled },
  { id: "output", label: "Output", icon: DocumentUploadFilled },
  { id: "thinking", label: "Thinking", icon: LampChargeFilled },
];

function detailValue(record: TrajectoryRecord, tab: DetailTab): string {
  const value = record[tab];
  return value?.trim() ? formatContent(value) : "";
}

/**
 * One record, unfolded under its row in the Table or the Waterfall, the way a folder opens in the code editor:
 * its full title, when it ran, its tokens, and its input, output or thinking. Key it by the record's id so each
 * record opens on its own best tab.
 */
export function TrajectoryRecordDetail({ record, className }: { record: TrajectoryRecord; className?: string }) {
  const [tab, setTab] = useState<DetailTab>(record.kind === "user" ? "input" : record.thinking ? "thinking" : "output");
  const ref = useRef<HTMLDivElement>(null);
  // Opening a row near the bottom (or with the arrow keys) brings what opened into view. A block body: Chrome's
  // scrollIntoView returns a Promise, and React would call a returned value as the cleanup and crash.
  useEffect(() => {
    ref.current?.scrollIntoView({ block: "nearest" });
  }, []);
  const value = detailValue(record, tab);
  return (
    <div
      ref={ref}
      role="region"
      aria-label={`Record ${record.index} details`}
      data-testid="trajectory-record-detail"
      className={cn("bg-muted/[0.14] flex min-w-0 flex-col gap-2 pt-2 pr-3 pb-3", className)}
    >
      <p className="min-w-0 text-xs font-medium break-words">{detailTitle(record)}</p>
      <p className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[0.625rem] tabular-nums">
        <span>{formatTimestamp(record.timestamp)}</span>
        <span>{formatDuration(record.durationSeconds)}</span>
        {record.inputTokens !== undefined || record.outputTokens !== undefined ? (
          <span>
            in {formatTokens(record.inputTokens)} · out {formatTokens(record.outputTokens)}
          </span>
        ) : null}
        {record.isError ? (
          <span className="text-destructive flex items-center gap-1 font-sans font-medium">
            <InfoCircleFilled className="size-3" />
            Error
          </span>
        ) : null}
      </p>
      <div className="flex gap-3" role="tablist" aria-label={`Record ${record.index} content`}>
        {DETAIL_TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              "flex items-center gap-1.5 border-b-2 pt-1 pb-0.5 text-xs font-medium transition-colors",
              tab === id ? "border-highlight text-foreground" : "text-muted-foreground hover:text-foreground border-transparent",
              !record[id]?.trim() && tab !== id && "opacity-50",
            )}
          >
            <Icon className="size-3.5" />
            {label}
          </button>
        ))}
      </div>
      {value ? (
        <pre className="max-h-80 overflow-auto font-mono text-[0.6875rem] leading-relaxed break-words whitespace-pre-wrap">{value}</pre>
      ) : (
        <p className="text-muted-foreground text-xs">No {tab} captured for this record.</p>
      )}
    </div>
  );
}
