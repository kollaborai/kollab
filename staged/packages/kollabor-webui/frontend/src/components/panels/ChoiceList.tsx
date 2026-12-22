import type { ComponentType } from "react";
import { cn, onOffIcon } from "@/lib/utils";

/** The design's selectable row list, shared by the Agent Settings Skills and Tools tabs. */
export type ChoiceRow = {
  id: string;
  title: string;
  detail: string;
  icon: ComponentType<{ className?: string; "aria-hidden"?: boolean | "true" | "false" }>;
  disabled?: boolean;
};

export function SelectableRow({ row, selected, onClick }: { row: ChoiceRow; selected: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={row.disabled}
      onClick={onClick}
      className={cn(
        "hover:bg-foreground/[0.04] flex min-w-0 w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors",
        row.disabled && "disabled:cursor-default disabled:hover:bg-transparent",
      )}
    >
      <row.icon aria-hidden="true" className={cn("size-8 shrink-0 transition-colors", onOffIcon(selected))} />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{row.title}</span>
        <span className="text-muted-foreground mt-0.5 block text-xs leading-relaxed">{row.detail}</span>
      </span>
    </button>
  );
}

export function ChoiceList({ rows, selected, onToggle }: { rows: ChoiceRow[]; selected: Set<string>; onToggle: (id: string) => void }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="flex flex-col rounded-xl bg-foreground/[0.035] p-1">
        {rows.map((row) => (
          <SelectableRow key={row.id} row={row} selected={selected.has(row.id)} onClick={() => onToggle(row.id)} />
        ))}
      </div>
    </div>
  );
}
