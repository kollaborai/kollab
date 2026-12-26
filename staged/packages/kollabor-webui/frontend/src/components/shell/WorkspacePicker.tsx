import { MetaballLoader } from "@/components/ui/metaball-loader";
import { useCallback, useEffect, useMemo, useState } from "react";
import { TickCircleFilled, ArrowRight2Filled, ArrowUp3Filled, FolderFilled, FolderOpenFilled } from "@aliimam/icons";
import type { EngineApi, WorkspaceEntry } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { touchFirst } from "@/utils/touch-first";
import { cn } from "@/lib/utils";
import { HoverHelp } from "@/components/ui/hover-help";

export type FolderListing = { path: string; name: string; parent: string | null; dirs: string[] };
export type FolderEntry = WorkspaceEntry & { note?: string };

/** The folders available to a picker, from either the engine or a remote agent. */
export type FolderSource = {
  list: () => Promise<{ home: FolderEntry; recent: FolderEntry[] }>;
  browse: (path: string) => Promise<FolderListing>;
  recentLabel?: string;
  help?: string;
  /** When true, selecting home returns its absolute path instead of the engine-default empty value. */
  absolute?: boolean;
};

function engineSource(api: EngineApi, absolute = false): FolderSource {
  return {
    list: async () => {
      const result = await api.listWorkspaces();
      return { home: { ...result.home, note: "Engine Folder" }, recent: result.recent };
    },
    browse: (path) => api.browseWorkspace(path),
    absolute,
  };
}

/** New Session's folder: the engine's own (empty value), a recent one, or any folder browsed to or typed. */
export function WorkspacePicker({
  api,
  source: givenSource,
  value,
  absolute = false,
  displayValue,
  displayValueMono = false,
  ariaLabel,
  className,
  onChange,
  id = "new-session-workspace",
}: {
  value: string;
  absolute?: boolean;
  displayValue?: string;
  displayValueMono?: boolean;
  ariaLabel?: string;
  /** Extra classes for the trigger, such as a taller row height. */
  className?: string;
  onChange: (path: string) => void;
  /** The trigger's id, for the label that names it. */
  id?: string;
} & ({ api: EngineApi; source?: undefined } | { api?: undefined; source: FolderSource })) {
  const source = useMemo(() => givenSource ?? engineSource(api!, absolute), [givenSource, api, absolute]);
  const [open, setOpen] = useState(false);
  const [home, setHome] = useState<FolderEntry | null>(null);
  const [recent, setRecent] = useState<FolderEntry[]>([]);
  const [listing, setListing] = useState<FolderListing | null>(null);
  const [typed, setTyped] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const browse = useCallback(
    async (path: string) => {
      setLoading(true);
      setError("");
      try {
        const next = await source.browse(path);
        setListing(next);
        return next;
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : String(reason));
        return null;
      } finally {
        setLoading(false);
      }
    },
    [source],
  );

  // The engine's folder names the field before it is ever opened.
  useEffect(() => {
    source
      .list()
      .then((result) => setHome(result.home))
      .catch(() => {});
  }, [source]);

  useEffect(() => {
    if (!open) return;
    setTyped("");
    source
      .list()
      .then((result) => {
        setHome(result.home);
        setRecent(result.recent);
        void browse(value || result.home.path);
      })
      .catch(() => void browse(value));
  }, [open, source, browse, value]);

  const choose = (path: string) => {
    onChange(path === home?.path && !source.absolute ? "" : path);
    setOpen(false);
  };
  const chosen = value || home?.path || "";
  const name = value ? value.split("/").filter(Boolean).pop() || value : home?.name;
  const isDefault = !value || value === home?.path;

  const row = (entry: FolderEntry, label = entry.note) => (
    <button
      key={entry.path}
      type="button"
      onClick={() => choose(entry.path)}
      title={entry.path}
      className="hover:bg-accent flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left"
    >
      <FolderFilled className="text-muted-foreground size-4 shrink-0" />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-xs font-medium">
          {entry.name}
          {label ? <span className="text-muted-foreground font-normal"> · {label}</span> : null}
        </span>
        <Tail className="text-[0.6875rem]" text={entry.path} />
      </span>
      {entry.live ? (
        <span className="text-muted-foreground shrink-0 text-[0.6875rem] tabular-nums">{entry.live} Live</span>
      ) : null}
      {entry.path === chosen ? <TickCircleFilled className="size-3.5 shrink-0" /> : null}
    </button>
  );

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          aria-label={ariaLabel}
          type="button"
          variant="outline"
          size="sm"
          className={cn("h-8 w-full min-w-0 justify-start gap-2 px-2.5 text-xs font-normal pointer-coarse:min-h-11", className)}
          title={value || "This engine's folder"}
        >
          <FolderOpenFilled className="text-muted-foreground size-3.5 shrink-0" />
          <span className={cn("truncate", displayValueMono && "font-mono")}>{displayValue ?? name ?? "Default Folder"}</span>
          {isDefault && displayValue === undefined ? <span className="text-muted-foreground shrink-0">· Default</span> : null}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="start"
        collisionPadding={16}
        className="flex max-h-[min(30rem,70vh)] w-80 max-w-[calc(100vw-2rem)] flex-col gap-2 p-2"
        onOpenAutoFocus={(event) => { if (touchFirst()) event.preventDefault(); }}
      >
        <form
          onSubmit={async (event) => {
            event.preventDefault();
            const path = typed.trim();
            if (!path) return;
            const found = await browse(path);
            if (found) choose(found.path);
          }}
        >
          <Input
            autoFocus={!touchFirst()}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            placeholder="Type a path, press Enter"
            className="h-8 text-xs"
            aria-label="Folder path"
          />
        </form>
        {error ? <p className="text-destructive px-1 text-[0.6875rem]">{error}</p> : null}
        <div className="min-h-0 flex-1 overflow-y-auto">
          {home ? (
            <>
              <p className="text-muted-foreground px-2 pt-1 pb-0.5 text-[0.6875rem] font-medium">Default</p>
              {row(home)}
            </>
          ) : null}
          {recent.length ? (
            <>
              <p className="text-muted-foreground px-2 pt-2 pb-0.5 text-[0.6875rem] font-medium">{source.recentLabel ?? "Recent"}</p>
              {recent.map((entry) => row(entry))}
            </>
          ) : null}
          <p className="text-muted-foreground flex items-center gap-1 px-2 pt-2 pb-0.5 text-[0.6875rem] font-medium">
            Browse
            {loading ? <MetaballLoader size={12} aria-hidden="true" /> : null}
          </p>
          {listing ? (
            <>
              <div className="flex items-center gap-1 px-1">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="size-7 shrink-0"
                  disabled={!listing.parent}
                  onClick={() => listing.parent && void browse(listing.parent)}
                  aria-label="Up One Folder"
                >
                  <ArrowUp3Filled className="size-3.5" />
                </Button>
                <Tail className="min-w-0 flex-1 text-[0.6875rem]" text={listing.path} />
              </div>
              {listing.dirs.map((dir) => (
                <button
                  key={dir}
                  type="button"
                  onClick={() => void browse(`${listing.path.replace(/\/$/, "")}/${dir}`)}
                  className="hover:bg-accent flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-xs"
                >
                  <FolderFilled className="text-muted-foreground size-3.5 shrink-0" />
                  <span className="min-w-0 flex-1 truncate">{dir}</span>
                  <ArrowRight2Filled className="text-muted-foreground size-3.5 shrink-0" />
                </button>
              ))}
              {!listing.dirs.length ? (
                <p className="text-muted-foreground px-2 py-1 text-[0.6875rem]">No folders inside.</p>
              ) : null}
            </>
          ) : null}
        </div>
        {listing ? (
          <HoverHelp
            className="w-full"
            side="bottom"
            text={source.help ?? "New sessions start in this folder. Each folder keeps its own sessions and local agents."}
          >
            <Button
              type="button"
              size="sm"
              className={cn("min-w-0 flex-1", listing.path === chosen && "opacity-80")}
              onClick={() => choose(listing.path)}
            >
              <span className="truncate">Use {listing.name}</span>
            </Button>
          </HoverHelp>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}

/** A path cut from the left, so the folder it ends in stays visible. */
function Tail({ text, className }: { text: string; className?: string }) {
  return (
    <span dir="rtl" title={text} className={cn("text-muted-foreground truncate text-left", className)}>
      {`‎${text}`}
    </span>
  );
}
