import { useEffect, useState, type ElementType, type ReactNode } from "react";
import { ArrowLeft3Filled, ArrowRight2Filled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";

export type SettingsArea<T extends string> = { id: T; label: string; icon?: ElementType<{ className?: string }> };

export function SettingsShell<T extends string>({ areas, selected, onSelect, title, scope, caption, jump, page, children }: {
  areas: readonly SettingsArea<T>[];
  selected: T;
  onSelect: (area: T) => void;
  title: ReactNode;
  scope: ReactNode;
  caption?: ReactNode;
  /** Bumped when a command or button opens a named screen; on a phone it then skips the menu (#2671). */
  jump?: number;
  /** A page inside the area: its name takes the place of the area's, with the way back. */
  page?: { title: string; onBack: () => void } | null;
  children: ReactNode;
}) {
  const mobile = useIsMobile();
  const [view, setView] = useState<"menu" | "content">("menu");
  const current = areas.find((area) => area.id === selected) ?? areas[0];
  useEffect(() => setView(mobile && !jump ? "menu" : "content"), [mobile, jump]);
  const menu = (
    <nav aria-label="Settings areas" className="flex flex-col gap-px">
      {areas.map((area) => {
        const active = selected === area.id;
        const Icon = area.icon;
        return <button key={area.id} type="button" aria-current={active ? "page" : undefined}
          onClick={() => { onSelect(area.id); if (mobile) setView("content"); }}
          className={cn("flex h-8 items-center gap-2.5 rounded-lg px-2.5 text-left text-[13px] text-muted-foreground transition-colors hover:bg-foreground/[0.04] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none", active && !mobile && "bg-foreground/[0.1] font-medium text-foreground hover:bg-foreground/[0.1]", mobile && "h-11 text-sm text-foreground")}>
          {Icon ? <Icon aria-hidden="true" className={cn("size-4 shrink-0", active && !mobile ? "text-highlight" : "text-muted-foreground/60")} /> : null}
          {area.label}{mobile ? <ArrowRight2Filled aria-hidden="true" className="text-muted-foreground/60 ml-auto size-4" /> : null}
        </button>;
      })}
    </nav>
  );
  const back = (label: string, onBack: () => void) => (
    <Button type="button" variant="ghost" size="icon-sm" aria-label={label} onClick={onBack} className={mobile ? undefined : "-my-2 -ml-2"}><ArrowLeft3Filled className="size-4" /></Button>
  );
  const backToArea = page && back(`Back to ${current?.label}`, page.onBack);
  const name = page ? page.title : <><CurrentIcon area={current} />{current?.label}</>;
  const head = <div className="flex flex-col gap-3 px-2.5 pb-3">{title}{scope}{caption}</div>;
  if (mobile) return view === "menu" ? <div className="min-h-0 flex-1 overflow-y-auto px-3 pt-5 pb-6">{head}{menu}</div> : (
    <section className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="sr-only">{title}</div>
      <header className="flex shrink-0 items-center gap-1 px-2 pt-3 pb-1">
        {backToArea ?? back("Back to settings areas", () => setView("menu"))}
        <h2 className="flex items-center gap-2 text-[15px] font-semibold">{name}</h2>
      </header>{children}
    </section>
  );
  return <div className="grid min-h-0 flex-1 grid-cols-[15rem_minmax(0,1fr)] overflow-hidden">
    <aside className="flex min-h-0 flex-col overflow-y-auto bg-sidebar px-2.5 pt-5 pb-4">{head}{menu}</aside>
    <section className="relative flex min-h-0 min-w-0 flex-col overflow-hidden">
      <header className="flex shrink-0 items-center gap-1 px-4 pt-5 pb-2 pr-24 sm:px-6">
        {backToArea}
        <h2 className="flex items-center gap-2 text-[15px] leading-none font-semibold">{name}</h2>
      </header>{children}
    </section>
  </div>;
}

function CurrentIcon<T extends string>({ area }: { area?: SettingsArea<T> }) {
  const Icon = area?.icon;
  return Icon ? <Icon aria-hidden="true" className="text-highlight size-[18px] shrink-0" /> : null;
}

export function ScopeToggle<T extends string>({ options, value, onChange }: {
  options: readonly { id: T; label: string }[];
  value: T;
  onChange: (next: T) => void;
}) {
  return <div role="group" aria-label="Settings scope" className={cn(segmentedTrack, "grid w-full self-stretch grid-flow-col auto-cols-fr")}>
    {options.map((option) => {
      const active = option.id === value;
      return <button key={option.id} type="button" aria-pressed={active} onClick={() => onChange(option.id)} className={segmentedItem(active, "px-2")}>{option.label}</button>;
    })}
  </div>;
}
