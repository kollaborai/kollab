import { cn } from "@/lib/utils";

/**
 * One look for every segmented toggle in the app: a recessed track with the selected
 * segment raised. Use with role="group" on the track and aria-pressed on each button.
 */
export const segmentedTrack =
  "inline-flex w-fit max-w-full self-start flex-wrap items-center gap-0.5 rounded-lg bg-black/[0.06] p-0.5 dark:bg-black/30";

export function segmentedItem(active: boolean, className?: string) {
  return cn(
    "inline-flex h-auto min-h-7 items-center justify-center rounded-md px-2.5 py-1 text-xs whitespace-nowrap text-muted-foreground shadow-none transition-colors outline-none",
    "hover:bg-foreground/[0.05] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50",
    active && "bg-background font-medium text-foreground shadow-sm hover:bg-background dark:bg-foreground/[0.12] dark:shadow-none dark:hover:bg-foreground/[0.12]",
    className,
  );
}

/** The same look for Radix tabs (TabsList gets segmentedTrack, each TabsTrigger gets this). */
export const segmentedTab = cn(
  segmentedItem(false),
  "flex-none font-normal data-[state=active]:bg-background data-[state=active]:font-medium data-[state=active]:text-foreground data-[state=active]:shadow-sm",
  "dark:data-[state=active]:bg-foreground/[0.12] dark:data-[state=active]:shadow-none",
);
