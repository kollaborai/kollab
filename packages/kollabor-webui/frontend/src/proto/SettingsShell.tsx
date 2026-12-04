import { useEffect, useState, type ElementType, type ReactNode } from "react";
import { ArrowLeft3Filled, ArrowRight2Filled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn, onOffIcon } from "@/lib/utils";

/** One settings area: its menu row, and the title over its content; the filled icon shows on both. */
export type SettingsArea<T extends string> = { id: T; label: string; icon?: ElementType<{ className?: string }> };

/**
 * Shared layout for app and per-agent settings: a sidebar (title, scope toggle, areas)
 * flush with the dialog edge and one flat content column. On phones the menu and the
 * selected area are two screens with a back button.
 */
export function SettingsShell<T extends string>({
  areas,
  selected,
  onSelect,
  title,
  scope,
  caption,
  children,
}: {
  areas: readonly SettingsArea<T>[];
  selected: T;
  onSelect: (area: T) => void;
  /** The dialog title (a DialogTitle), shown above the scope toggle. */
  title: ReactNode;
  /** The App Settings | Agent Settings toggle. */
  scope: ReactNode;
  /** Optional line under the toggle, e.g. which agent the settings are for. */
  caption?: ReactNode;
  children: ReactNode;
}) {
  const mobile = useIsMobile();
  const [view, setView] = useState<"menu" | "content">("menu");
  const current = areas.find((area) => area.id === selected) ?? areas[0];
  useEffect(() => setView(mobile ? "menu" : "content"), [mobile]);

  const menu = (
    <nav aria-label="Settings areas" className="flex flex-col gap-px">
      {areas.map((area) => {
        const active = selected === area.id;
        const Icon = area.icon;
        return (
          <button key={area.id} type="button" aria-current={active ? "page" : undefined}
            onClick={() => { onSelect(area.id); if (mobile) setView("content"); }}
            className={cn(
              "flex h-8 items-center gap-2.5 rounded-lg px-2.5 text-left text-[13px] text-muted-foreground transition-colors",
              "hover:bg-white/[0.04] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
              active && !mobile && "bg-white/[0.1] font-medium text-foreground hover:bg-white/[0.1]",
              mobile && "h-11 text-sm text-foreground",
            )}>
            {Icon ? <Icon aria-hidden="true" className={cn("size-4 shrink-0 transition-colors", onOffIcon(active && !mobile))} /> : null}
            {area.label}
            {mobile ? <ArrowRight2Filled aria-hidden="true" className="text-muted-foreground/60 ml-auto size-4" /> : null}
          </button>
        );
      })}
    </nav>
  );

  const head = (
    <div className="flex flex-col gap-3 px-2.5 pb-3">
      {title}
      {scope}
      {caption}
    </div>
  );

  if (mobile) {
    return view === "menu" ? (
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pt-5 pb-6">
        {head}
        {menu}
      </div>
    ) : (
      <section className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="sr-only">{title}</div>
        <header className="flex shrink-0 items-center gap-1 px-2 pt-3 pb-1">
          <Button type="button" variant="ghost" size="icon-sm" aria-label="Back to settings areas" onClick={() => setView("menu")}>
            <ArrowLeft3Filled className="size-4" />
          </Button>
          <h2 className="flex items-center gap-2 text-[15px] font-semibold">{areaIcon(current)}{current.label}</h2>
        </header>
        {children}
      </section>
    );
  }

  return (
    <div className="grid min-h-0 flex-1 grid-cols-[15rem_minmax(0,1fr)] overflow-hidden">
      <aside className="flex min-h-0 flex-col overflow-y-auto bg-sidebar px-2.5 pt-5 pb-4">
        {head}
        {menu}
      </aside>
      <section className="relative flex min-h-0 min-w-0 flex-col overflow-hidden">
        <h2 className="flex shrink-0 items-center gap-2 px-4 pt-5 pb-2 pr-24 text-[15px] leading-none font-semibold sm:px-6">{areaIcon(current)}{current.label}</h2>
        {children}
      </section>
    </div>
  );
}

/** The open area's icon beside its title, green like its selected menu row. */
function areaIcon<T extends string>(area: SettingsArea<T>) {
  const Icon = area.icon;
  return Icon ? <Icon aria-hidden="true" className="text-highlight size-[18px] shrink-0" /> : null;
}

/** Two-segment toggle used for the settings scope; selected segment is the raised one. */
export function ScopeToggle<T extends string>({
  options,
  value,
  onChange,
}: {
  options: readonly { id: T; label: string }[];
  value: T;
  onChange: (next: T) => void;
}) {
  return (
    <div role="group" aria-label="Settings scope" className={cn(segmentedTrack, "grid w-full self-stretch grid-flow-col auto-cols-fr")}>
      {options.map((option) => {
        const active = option.id === value;
        return (
          <button key={option.id} type="button" aria-pressed={active} onClick={() => onChange(option.id)}
            className={segmentedItem(active, "px-2")}>
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
