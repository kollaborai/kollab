import { useEffect, useRef, useState } from "react";
import type { ComponentType } from "react";
import {
  CpuFilled,
  DocumentDownloadFilled,
  DocumentUploadFilled,
  InfoCircleFilled,
} from "@aliimam/icons";
import { cn } from "@/lib/utils";
import { formatContent } from "@/utils/format-content";
import { detailTitle, type TrajectoryRecord } from "./trajectory-records";
import {
  formatDuration,
  formatTimestamp,
  formatTokens,
} from "./trajectory-format";

type DetailTab = "input" | "output" | "thinking";

const DETAIL_TABS: Array<{
  id: DetailTab;
  label: string;
  icon: ComponentType<{ className?: string }>;
}> = [
  { id: "input", label: "Input", icon: DocumentUploadFilled },
  { id: "output", label: "Output", icon: DocumentDownloadFilled },
  { id: "thinking", label: "Thinking", icon: CpuFilled },
];

function detailValue(record: TrajectoryRecord, tab: DetailTab): string {
  const value = record[tab];
  return value?.trim() ? formatContent(value) : "";
}

export function TrajectoryRecordDetail({
  record,
  className,
}: {
  record: TrajectoryRecord;
  className?: string;
}) {
  const [tab, setTab] = useState<DetailTab>(
    record.kind === "user" ? "input" : record.thinking ? "thinking" : "output",
  );
  const detailRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Do not return scrollIntoView's value: recent Chrome versions return a Promise.
    detailRef.current?.scrollIntoView({ block: "nearest" });
  }, []);

  const value = detailValue(record, tab);

  return (
    <div
      ref={detailRef}
      role="region"
      aria-label={`Record ${record.index} details`}
      data-testid="trajectory-record-detail"
      className={cn(
        "bg-muted/[0.14] flex min-w-0 flex-col gap-2 overflow-hidden pt-2 pr-3 pb-3",
        className,
      )}
    >
      <p className="min-w-0 wrap-anywhere text-xs font-medium">{detailTitle(record)}</p>
      <p className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[0.625rem] tabular-nums">
        <span>{formatTimestamp(record.timestamp)}</span>
        <span>{formatDuration(record.durationSeconds)}</span>
        {(record.inputTokens !== undefined || record.outputTokens !== undefined) && (
          <span>
            in {formatTokens(record.inputTokens)} · out {formatTokens(record.outputTokens)}
          </span>
        )}
        {record.isError && (
          <span className="text-destructive flex items-center gap-1 font-sans font-medium">
            <InfoCircleFilled className="size-3" />
            Error
          </span>
        )}
      </p>
      <div className="flex min-w-0 gap-3" role="tablist" aria-label={`Record ${record.index} content`}>
        {DETAIL_TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              "flex items-center gap-1.5 border-b-2 pt-1 pb-0.5 text-xs font-medium transition-colors",
              tab === id
                ? "border-highlight text-foreground"
                : "text-muted-foreground hover:text-foreground border-transparent",
              !record[id]?.trim() && tab !== id && "opacity-50",
            )}
          >
            <Icon className="size-3.5" />
            {label}
          </button>
        ))}
      </div>
      {value ? (
        <pre className="max-h-80 min-w-0 overflow-auto whitespace-pre-wrap wrap-anywhere font-mono text-[0.6875rem] leading-relaxed">
          {value}
        </pre>
      ) : (
        <p className="text-muted-foreground text-xs">No {tab} captured for this record.</p>
      )}
    </div>
  );
}
