// What the pages of Settings > Voice are made of.
import type { ReactNode } from "react";
import { TickCircleFilled } from "@aliimam/icons";
import { Label } from "@/components/ui/label";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";
import { Unpicked } from "@/voice/voice-names";

export const NOTE = "text-muted-foreground text-[13px]";
/** In light, buttons and fields are as gray as a card. On this one they are darker. */
export const CARD = "bg-muted/50 not-dark:[--secondary:var(--input)] rounded-xl p-4";
export const FIELD = "bg-foreground/[0.08] focus-visible:bg-foreground/[0.14]";

/** A name, what goes with it, and a word about it. */
export function Detail({ name, id, help, children }: { name: string; id?: string; help?: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-1.5">
      {id ? <Label htmlFor={id} className="text-[13px]">{name}</Label> : <span className="text-[13px] font-medium">{name}</span>}
      {children}
      {help ? <p className="text-muted-foreground text-xs">{help}</p> : null}
    </div>
  );
}

export const FIT = {
  narrow: "grid gap-x-8 gap-y-4.5 grid-cols-[repeat(auto-fit,minmax(min(100%,12.5rem),1fr))]",
  wide: "grid gap-x-8 gap-y-4.5 grid-cols-[repeat(auto-fit,minmax(min(100%,17rem),1fr))]",
};

export function Segments<T extends string>({ name, options, value, onPick }: {
  name: string;
  options: readonly (readonly [T, string, ...unknown[]])[];
  value: T;
  onPick: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={name} className={segmentedTrack}>
      {options.map(([id, label]) => (
        <button key={id} type="button" aria-pressed={id === value} onClick={() => onPick(id)} className={segmentedItem(id === value, "pointer-coarse:min-h-10")}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** One line of a list where one is yours: a name, what it is, and what the end says. */
export function Choice({ yours, name, note, end, off, filled, open, onPick }: {
  yours: boolean;
  name: string;
  note?: string;
  end?: ReactNode;
  /** It cannot be picked. Its end says why. */
  off?: boolean;
  /** Yours has a ground of its own. */
  filled?: boolean;
  /** Whether what belongs to it shows below. */
  open?: boolean;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={yours}
      aria-expanded={open}
      disabled={off}
      onClick={onPick}
      className={cn(
        "hover:bg-foreground/[0.05] focus-visible:ring-ring flex min-h-9.5 min-w-0 flex-1 items-center gap-2.5 rounded-lg px-3 py-1 text-left text-sm outline-none focus-visible:ring-2 disabled:pointer-events-none pointer-coarse:min-h-11",
        filled && yours && "bg-foreground/[0.1] hover:bg-foreground/[0.1]",
      )}
    >
      {yours ? <TickCircleFilled className="text-highlight size-4.5 shrink-0" aria-hidden="true" /> : <span className={cn("flex shrink-0", off && "opacity-50")}><Unpicked /></span>}
      <span className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2.5">
        <span className={cn("break-words", filled ? "font-semibold" : "font-medium", off && "text-muted-foreground")}>{name}</span>
        {note ? <span className={NOTE}>{note}</span> : null}
      </span>
      {end ? <span className={cn(NOTE, "shrink-0")}>{end}</span> : null}
    </button>
  );
}
