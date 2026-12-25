import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { AddFilled, ArchiveBookFilled, ArrowLeft3Filled, ArrowRight2Filled, CloseCircleFilled, DocumentTextFilled, EditFilled, LockFilled, RotateLeftFilled, SearchNormal1Filled } from "@aliimam/icons";
import { errorText } from "@/api";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ResizeHandle } from "@/components/ui/ResizeHandle";
import { roleDisplayName } from "@/components/panels/panel-model";
import { cn, onOffIcon } from "@/lib/utils";
import { formatTokens } from "@/components/trajectory/trajectory-format";
import type {
  Composition,
  PromptLibrary,
  PromptSection,
  PromptsApi,
} from "@/prompts-api";
import {
  ALL_VARIANT,
  DEFAULTS_LIBRARY,
  diffLines,
  includedTotals,
  isDirty,
  libraryGroups,
  libraryLabel,
  roleGroups,
  toggleRow,
  variantLabel,
  variantNames,
  variantOf,
  type PromptTarget,
  type SectionGroup,
  type SectionRow,
} from "./prompts-model";

type Message = { ok: boolean; text: string };
type EditorTab = "edit" | "changes" | "full";

const ROLES_WIDTH_KEY = "kollab:prompts-roles-width:v1";
const SECTIONS_WIDTH_KEY = "kollab:prompts-sections-width:v1";
const ROLES_WIDTH = { min: 160, max: 320, initial: 180 };
const SECTIONS_WIDTH = { min: 260, max: 520, initial: 280 };

function loadWidth(key: string, limits: { min: number; max: number; initial: number }): number {
  if (typeof window === "undefined") return limits.initial;
  try {
    const saved = window.localStorage.getItem(key);
    if (saved === null) return limits.initial;
    const parsed = Number.parseInt(saved, 10);
    return Number.isFinite(parsed)
      ? Math.min(limits.max, Math.max(limits.min, parsed))
      : limits.initial;
  } catch {
    return limits.initial;
  }
}

function saveWidth(key: string, width: number): void {
  try {
    window.localStorage.setItem(key, String(width));
  } catch {
    // A blocked or full browser store leaves the current in-memory width usable.
  }
}

/** Where a row's text is read and saved, and what Save means for it. */
type Source =
  | { kind: "role"; role: string; key: string } // the role's own file, or its copy of a defaults section
  | { kind: "library"; library: string; key: string }
  | { kind: "per-turn"; key: string };

function sourceFor(target: PromptTarget, row: SectionRow): Source {
  if (row.origin === "per-turn") return { kind: "per-turn", key: row.key };
  if (target.kind === "role" && (row.origin === "role" || row.library === DEFAULTS_LIBRARY)) {
    return { kind: "role", role: target.name, key: row.key };
  }
  return { kind: "library", library: row.library ?? DEFAULTS_LIBRARY, key: row.key };
}

const tok = (n: number) => `${formatTokens(n)} tok`;

/**
 * The System Prompts settings page. Libraries hold shared sections ("Defaults"
 * ships with Kollab); a role ticks the sections it sends, per model variant,
 * and keeps its own. The server owns every fact (tokens, used-by counts,
 * paths); this page orchestrates the calls in `PromptsApi`.
 */
export function PromptsPage({ api, readOnly = false }: { api: PromptsApi; readOnly?: boolean }) {
  const [libraries, setLibraries] = useState<PromptLibrary[] | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [roleNames, setRoleNames] = useState<Record<string, string>>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  const [target, setTarget] = useState<PromptTarget>({ kind: "role", name: "default" });
  const [roleSections, setRoleSections] = useState<PromptSection[]>([]);
  const [composition, setComposition] = useState<Composition | null>(null);
  const [variant, setVariant] = useState(ALL_VARIANT);
  const [selected, setSelected] = useState<SectionRow | null>(null);
  const [stored, setStored] = useState<{ content: string; changed: boolean } | null>(null);
  const [draft, setDraft] = useState("");
  const [tab, setTab] = useState<EditorTab>("edit");
  const [preview, setPreview] = useState<{ rendered: string; tokens: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  const [retryingLibraries, setRetryingLibraries] = useState(false);
  const request = useRef(0);
  const retryingLibrariesRef = useRef(false);

  const refreshLibraries = useCallback(async () => {
    const result = await api.listLibraries();
    setLibraries(result.libraries);
    setRoles(result.roles);
  }, [api]);

  useEffect(() => {
    refreshLibraries().catch((reason) => setLoadError(errorText(reason)));
  }, [refreshLibraries]);

  useEffect(() => {
    let live = true;
    api.listPrompts().then(
      ({ prompts }) => {
        if (live) setRoleNames(Object.fromEntries(prompts.map((role) => [role.bundle, role.display_name || ""])));
      },
      () => { if (live) setRoleNames({}); },
    );
    return () => { live = false; };
  }, [api]);

  const retryLibraries = async () => {
    if (retryingLibrariesRef.current) return;
    retryingLibrariesRef.current = true;
    setRetryingLibraries(true);
    try {
      await refreshLibraries();
      setLoadError(null);
    } catch (reason) {
      setLoadError(errorText(reason));
    } finally {
      retryingLibrariesRef.current = false;
      setRetryingLibraries(false);
    }
  };

  // A role's own sections, overrides and picks.
  useEffect(() => {
    if (target.kind !== "role") return;
    let live = true;
    setRoleSections([]);
    setComposition(null);
    Promise.all([api.listSections(target.name), api.getComposition(target.name)])
      .then(([sections, picks]) => {
        if (!live) return;
        setRoleSections(sections.sections);
        setComposition(picks);
      })
      .catch((reason) => live && setMessage({ ok: false, text: errorText(reason) }));
    return () => {
      live = false;
    };
  }, [api, target]);

  const groups = useMemo<SectionGroup[]>(() => {
    if (!libraries) return [];
    if (target.kind === "library") {
      const library = libraries.find((l) => l.name === target.name);
      return library ? libraryGroups(library) : [];
    }
    return roleGroups(roleSections, libraries, variantOf(composition, variant));
  }, [libraries, target, roleSections, composition, variant]);

  const loadRow = useCallback(
    async (row: SectionRow) => {
      const id = ++request.current;
      setSelected(row);
      setStored(null);
      setDraft("");
      setTab("edit");
      setPreview(null);
      setMessage(null);
      setEditorOpen(true);
      const source = sourceFor(target, row);
      try {
        const loaded =
          source.kind === "role"
            ? await api.getSection(source.role, source.key).then((s) => ({ content: s.content, changed: s.overridden }))
            : await api
                .getLibrarySection(source.kind === "library" ? source.library : DEFAULTS_LIBRARY, source.key)
                .then((s) => ({ content: s.content, changed: s.edited }));
        if (id !== request.current) return;
        setStored(loaded);
        setDraft(loaded.content);
      } catch (reason) {
        if (id === request.current) setMessage({ ok: false, text: errorText(reason) });
      }
    },
    [api, target],
  );

  const openTarget = (next: PromptTarget) => {
    if (busy) return;
    ++request.current;
    setTarget(next);
    setVariant(ALL_VARIANT);
    setSelected(null);
    setStored(null);
    setDraft("");
    setMessage(null);
    setEditorOpen(false);
  };

  const run = async (label: string, work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setMessage({ ok: true, text: label });
    try {
      await work();
    } catch (reason) {
      setMessage({ ok: false, text: errorText(reason) });
    } finally {
      setBusy(false);
    }
  };

  const toggle = (row: SectionRow, include: boolean) =>
    run(include ? `Adding ${row.title}…` : `Removing ${row.title}…`, async () => {
      if (target.kind !== "role") return;
      const next = toggleRow(composition, variant, row, include);
      setComposition(next);
      setComposition(await api.saveComposition(target.name, next));
      await refreshLibraries();
      setMessage(null);
    });

  const save = () =>
    selected &&
    run("Saving…", async () => {
      const source = sourceFor(target, selected);
      if (source.kind === "per-turn") return;
      if (source.kind === "role") await api.saveSection(source.role, source.key, draft);
      else await api.saveLibrarySection(source.library, source.key, draft);
      setStored({ content: draft, changed: true });
      if (target.kind === "role") setRoleSections((await api.listSections(target.name)).sections);
      await refreshLibraries();
      setMessage({ ok: true, text: "Saved." });
    });

  const reset = () =>
    selected &&
    run("Resetting…", async () => {
      const source = sourceFor(target, selected);
      if (source.kind === "role") await api.deleteOverride(source.role, source.key);
      else if (source.kind === "library") await api.deleteLibrarySection(source.library, source.key);
      if (target.kind === "role") setRoleSections((await api.listSections(target.name)).sections);
      await refreshLibraries();
      if (source.kind === "library" && source.library !== DEFAULTS_LIBRARY) {
        setSelected(null);
        setEditorOpen(false);
        setMessage({ ok: true, text: "Section deleted." });
        return;
      }
      await loadRow(selected);
    });

  const showTab = async (next: EditorTab) => {
    setTab(next);
    if (next !== "full" || target.kind !== "role") return;
    const id = ++request.current;
    setPreview(null);
    try {
      const loaded = await api.preview(target.name, variant);
      if (id === request.current) setPreview(loaded);
    } catch (reason) {
      if (id === request.current) setMessage({ ok: false, text: errorText(reason) });
    }
  };

  const addVariant = (name: string, providers: string[]) =>
    run("Adding variant…", async () => {
      if (target.kind !== "role") return;
      const base = variantOf(composition, ALL_VARIANT);
      const next: Composition = {
        variants: { ...(composition?.variants ?? {}), [name]: { exclude: [...base.exclude], add: [...base.add], providers } },
      };
      setComposition(await api.saveComposition(target.name, next));
      setVariant(name);
      setMessage(null);
    });

  const addLibrary = (name: string) =>
    run("Creating library…", async () => {
      await api.createLibrary(name);
      await refreshLibraries();
      openTarget({ kind: "library", name });
    });

  const addSection = (key: string) =>
    run("Adding section…", async () => {
      if (target.kind !== "library") return;
      await api.saveLibrarySection(target.name, key, `# ${key}\n`);
      await refreshLibraries();
      setMessage(null);
    });

  return (
    <PromptsView
      libraries={libraries}
      roles={roles}
      roleNames={roleNames}
      loadError={loadError}
      retryingLibraries={retryingLibraries}
      readOnly={readOnly}
      target={target}
      groups={groups}
      composition={composition}
      variant={variant}
      selected={selected}
      stored={stored}
      draft={draft}
      tab={tab}
      preview={preview}
      busy={busy}
      message={message}
      editorOpen={editorOpen}
      onRetryLibraries={() => void retryLibraries()}
      onOpenTarget={openTarget}
      onSelectRow={(row) => void loadRow(row)}
      onToggleRow={(row, include) => void toggle(row, include)}
      onVariant={(name) => {
        setVariant(name);
        setPreview(null);
        if (tab === "full") setTab("edit");
      }}
      onAddVariant={(name, providers) => void addVariant(name, providers)}
      onAddLibrary={(name) => void addLibrary(name)}
      onAddSection={(key) => void addSection(key)}
      onDraftChange={setDraft}
      onTab={(next) => void showTab(next)}
      onSave={() => void save()}
      onReset={() => void reset()}
      onEditInLibrary={() => {
        if (!selected?.library) return;
        const row = selected;
        openTarget({ kind: "library", name: row.library ?? DEFAULTS_LIBRARY });
        setTimeout(() => void loadRow({ ...row, origin: "library" }), 0);
      }}
      onCloseEditor={() => setEditorOpen(false)}
    />
  );
}

const SLUG = /^[a-z0-9][a-z0-9_-]*$/;

/** One-line "name it" form used for new libraries, sections and variants. */
function InlineCreate({
  label,
  placeholder,
  onCreate,
  busy,
  withProviders = false,
}: {
  label: string;
  placeholder: string;
  onCreate: (name: string, providers: string[]) => void;
  busy: boolean;
  withProviders?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [providers, setProviders] = useState("");
  const valid = SLUG.test(name);
  if (!open) {
    return (
      <Button type="button" variant="ghost" size="xs" aria-label={label} onClick={() => setOpen(true)} disabled={busy}>
        <AddFilled />
        {withProviders ? "Variant" : null}
      </Button>
    );
  }
  return (
    <form
      className="bg-muted/60 flex w-full flex-col gap-2 rounded-lg p-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid) return;
        onCreate(
          name,
          providers.split(",").map((p) => p.trim()).filter(Boolean),
        );
        setOpen(false);
        setName("");
        setProviders("");
      }}
    >
      <label className="text-muted-foreground flex flex-col gap-1 text-xs font-medium">
        {label}
        <input
          autoFocus
          value={name}
          onChange={(event) => setName(event.target.value.toLowerCase())}
          placeholder={placeholder}
          className="bg-background text-foreground h-8 rounded-md px-2 text-sm outline-none"
        />
      </label>
      {withProviders && (
        <label className="text-muted-foreground flex flex-col gap-1 text-xs font-medium">
          Providers that use it
          <input
            value={providers}
            onChange={(event) => setProviders(event.target.value)}
            placeholder="ollama, lmstudio"
            className="bg-background text-foreground h-8 rounded-md px-2 text-sm outline-none"
          />
        </label>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="xs" disabled={!valid || busy}>
          Create
        </Button>
        <Button type="button" size="xs" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function UnderlineTab({
  active,
  onClick,
  children,
  ...rest
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={segmentedItem(active, "shrink-0")}
      {...rest}
    >
      {children}
    </button>
  );
}

/** All panels, presentational. Exported so tests can render it with fixtures. */
export function PromptsView(props: {
  libraries: PromptLibrary[] | null;
  roles: string[];
  roleNames?: Record<string, string>;
  loadError: string | null;
  retryingLibraries?: boolean;
  readOnly?: boolean;
  target: PromptTarget;
  groups: SectionGroup[];
  composition: Composition | null;
  variant: string;
  selected: SectionRow | null;
  stored: { content: string; changed: boolean } | null;
  draft: string;
  tab: EditorTab;
  preview: { rendered: string; tokens: number; storedOnly?: boolean } | null;
  busy: boolean;
  message: Message | null;
  editorOpen: boolean;
  onRetryLibraries?: () => void;
  onOpenTarget: (target: PromptTarget) => void;
  onSelectRow: (row: SectionRow) => void;
  onToggleRow: (row: SectionRow, include: boolean) => void;
  onVariant: (name: string) => void;
  onAddVariant: (name: string, providers: string[]) => void;
  onAddLibrary: (name: string) => void;
  onAddSection: (key: string) => void;
  onDraftChange: (draft: string) => void;
  onTab: (tab: EditorTab) => void;
  onSave: () => void;
  onReset: () => void;
  onEditInLibrary: () => void;
  onCloseEditor: () => void;
}) {
  const { libraries, roles, target, groups, selected, busy } = props;
  const roleName = (id: string) => roleDisplayName(id, props.roleNames?.[id]);
  const retryingLibraries = props.retryingLibraries ?? false;
  const [filter, setFilter] = useState("");
  const [targetSearch, setTargetSearch] = useState("");
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [rolesWidth, setRolesWidth] = useState(() => loadWidth(ROLES_WIDTH_KEY, ROLES_WIDTH));
  const [sectionsWidth, setSectionsWidth] = useState(() => loadWidth(SECTIONS_WIDTH_KEY, SECTIONS_WIDTH));
  const [columnBudget, setColumnBudget] = useState(848);
  const [editorExpanded, setEditorExpanded] = useState(false);
  const layoutRef = useRef<HTMLDivElement>(null);
  const isRole = target.kind === "role";
  const library = !isRole ? libraries?.find((l) => l.name === target.name) : undefined;
  const totals = includedTotals(groups);
  const needle = filter.trim().toLowerCase();
  const shown = needle
    ? groups
        .map((g) => ({ ...g, rows: g.rows.filter((r) => r.title.toLowerCase().includes(needle)) }))
        .filter((g) => g.rows.length)
    : groups;

  const targetValue = `${target.kind}:${target.name}`;
  useEffect(() => {
    const layout = layoutRef.current;
    if (!layout || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      if (window.innerWidth < 1024) return;
      setColumnBudget(Math.max(ROLES_WIDTH.min + SECTIONS_WIDTH.min, layout.clientWidth - 432));
    };
    const observer = new ResizeObserver(measure);
    observer.observe(layout);
    measure();
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (rolesWidth + sectionsWidth <= columnBudget) return;
    const nextRoles = Math.min(rolesWidth, columnBudget - SECTIONS_WIDTH.min);
    const nextSections = Math.min(sectionsWidth, columnBudget - nextRoles);
    setRolesWidth(nextRoles);
    setSectionsWidth(nextSections);
    saveWidth(ROLES_WIDTH_KEY, nextRoles);
    saveWidth(SECTIONS_WIDTH_KEY, nextSections);
  }, [columnBudget, rolesWidth, sectionsWidth]);

  useEffect(() => {
    if (!editorExpanded) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setEditorExpanded(false);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [editorExpanded]);

  const resetRolesWidth = () => {
    setRolesWidth(ROLES_WIDTH.initial);
    saveWidth(ROLES_WIDTH_KEY, ROLES_WIDTH.initial);
  };
  const resetSectionsWidth = () => {
    setSectionsWidth(SECTIONS_WIDTH.initial);
    saveWidth(SECTIONS_WIDTH_KEY, SECTIONS_WIDTH.initial);
  };
  const rolesMax = Math.max(ROLES_WIDTH.min, Math.min(ROLES_WIDTH.max, columnBudget - sectionsWidth));
  const sectionsMax = Math.max(SECTIONS_WIDTH.min, Math.min(SECTIONS_WIDTH.max, columnBudget - rolesWidth));
  const columnsStyle = {
    "--prompts-roles-width": `${rolesWidth}px`,
    "--prompts-sections-width": `${sectionsWidth}px`,
  } as CSSProperties;
  const targets = [
    ...(libraries ?? []).map((item) => ({ value: `library:${item.name}`, label: libraryLabel(item.name) })),
    ...roles.map((role) => ({ value: `role:${role}`, label: roleName(role) })),
  ];
  const openTargetValue = (value: string) => {
    const [kind, ...name] = value.split(":");
    props.onOpenTarget({ kind: kind as PromptTarget["kind"], name: name.join(":") });
  };
  const picker = (
    <label className="text-muted-foreground flex flex-col gap-1.5 text-xs font-medium lg:hidden">
      Library or Role
      {targets.length <= 12 ? (
        <div className={segmentedTrack} role="group" aria-label="Library or Role">
          {targets.map((item) => <Button key={item.value} type="button" variant="ghost" size="sm" disabled={busy} aria-pressed={targetValue === item.value} onClick={() => openTargetValue(item.value)} className={cn("h-auto min-h-9 whitespace-normal px-3 py-1.5 text-xs", targetValue === item.value && "bg-background shadow-sm")}>{item.label}</Button>)}
        </div>
      ) : (
        <div className="grid gap-2">
          <Input aria-label="Search Libraries And Roles" value={targetSearch} onChange={(event) => setTargetSearch(event.target.value)} placeholder="Search libraries and roles…" disabled={busy} />
          <div role="listbox" aria-label="Library or Role" className="bg-muted/50 grid max-h-48 gap-1 overflow-y-auto rounded-2xl p-2">
            {targets.filter((item) => item.label.toLowerCase().includes(targetSearch.toLowerCase())).map((item) => <Button key={item.value} type="button" role="option" aria-selected={targetValue === item.value} variant="ghost" size="sm" disabled={busy} onClick={() => openTargetValue(item.value)} className={cn("justify-start whitespace-normal text-left", targetValue === item.value && "bg-background shadow-sm")}>{item.label}</Button>)}
          </div>
        </div>
      )}
    </label>
  );

  if (props.loadError) {
    return (
      <div
        className="relative flex min-h-0 flex-1 flex-col lg:flex-row lg:gap-3 lg:px-6 lg:pb-6"
        data-testid="prompts-page"
        aria-busy={retryingLibraries}
      >
        <div
          className="flex w-full items-center gap-3 px-4 pt-3 pb-2 lg:px-0"
          data-testid="prompts-load-error"
        >
          <p role="alert" className="text-destructive min-w-0 flex-1 text-sm break-words">
            {props.loadError}
          </p>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            data-testid="prompts-retry"
            disabled={retryingLibraries}
            onClick={() => props.onRetryLibraries?.()}
          >
            {retryingLibraries ? "Retrying…" : "Retry"}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div ref={layoutRef} className="relative flex min-h-0 flex-1 flex-col lg:flex-row lg:gap-3 lg:px-6 lg:pb-6" data-testid="prompts-page" style={columnsStyle}>
      <aside
        aria-label="Libraries and roles"
        data-testid="prompts-sidebar"
        className={cn("relative -ml-2.5 hidden w-full shrink-0 overflow-y-auto pt-1 pb-3 lg:block lg:w-[var(--prompts-roles-width)]", editorExpanded && "lg:hidden")}
      >
        {props.loadError ? null : libraries === null ? (
          <p className="text-muted-foreground px-3 py-2 text-xs">Loading…</p>
        ) : (
          <>
            <div className="flex items-center justify-between px-3 pt-1 pb-1">
              <span className="text-muted-foreground text-xs font-medium">Libraries</span>
              <InlineCreate label="New library" placeholder="local-lite" busy={busy || !!props.readOnly} onCreate={props.onAddLibrary} />
            </div>
            {libraries.map((l) => {
              const current = !isRole && target.name === l.name;
              return (
                <button
                  key={l.name}
                  type="button"
                  data-testid="library-row"
                  aria-current={current ? "true" : undefined}
                  disabled={busy}
                  onClick={() => props.onOpenTarget({ kind: "library", name: l.name })}
                  className={cn(
                    "flex w-full flex-col rounded-lg px-2.5 py-1.5 text-left outline-none hover:bg-foreground/[0.04] focus-visible:ring-2 focus-visible:ring-ring/60",
                    current && "bg-foreground/[0.1] hover:bg-foreground/[0.1]",
                  )}
                >
                  <span className="flex items-center gap-2 text-sm font-medium">
                    <ArchiveBookFilled className={cn("size-3.5", current ? "text-highlight" : "text-muted-foreground")} />
                    {libraryLabel(l.name)}
                  </span>
                  <span className="text-muted-foreground pl-5.5 text-xs">
                    {l.sections.length} {l.sections.length === 1 ? "Section" : "Sections"}
                  </span>
                </button>
              );
            })}
            <p className="text-muted-foreground px-3 pt-4 pb-1 text-xs font-medium">Roles</p>
            {roles.map((r) => {
              const current = isRole && target.name === r;
              return (
                <button
                  key={r}
                  type="button"
                  data-testid="role-row"
                  aria-current={current ? "true" : undefined}
                  disabled={busy}
                  onClick={() => props.onOpenTarget({ kind: "role", name: r })}
                  className={cn(
                    "text-muted-foreground hover:text-foreground flex min-h-8 w-full items-center rounded-lg px-2.5 py-1 text-left text-[13px] leading-snug outline-none hover:bg-foreground/[0.04] focus-visible:ring-2 focus-visible:ring-ring/60",
                    current && "text-foreground bg-foreground/[0.1] font-medium hover:bg-foreground/[0.1]",
                  )}
                >
                  {roleName(r)}
                </button>
              );
            })}
          </>
        )}
        <ResizeHandle
          label="Resize roles and sections"
          value={rolesWidth}
          min={ROLES_WIDTH.min}
          max={rolesMax}
          onChange={setRolesWidth}
          onCommit={(width) => saveWidth(ROLES_WIDTH_KEY, width)}
          onReset={resetRolesWidth}
          className="hidden lg:right-0 lg:block"
        />
      </aside>

      <div
        aria-label="Prompt sections"
        data-testid="prompts-sections"
        className={cn("relative flex min-h-0 w-full flex-1 flex-col lg:w-[var(--prompts-sections-width)] lg:flex-none lg:overflow-hidden", editorExpanded && "lg:hidden")}
      >
        <div className="flex flex-col gap-2 px-4 pt-3 pb-2">
          {picker}
          {props.loadError && (
            <p role="alert" className="text-destructive px-1 py-2 text-sm break-words">
              {props.loadError}
            </p>
          )}
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="text-lg font-semibold" data-testid="target-title">
              {isRole ? roleName(target.name) : libraryLabel(target.name)}
            </h3>
            {!props.loadError && (
              <span className="text-muted-foreground text-xs whitespace-nowrap" data-testid="target-total">
                {isRole
                  ? `${totals.sections} Sections · ${tok(totals.tokens)}`
                  : `${library?.sections.length ?? 0} Sections`}
              </span>
            )}
          </div>
          <p className="text-muted-foreground text-xs">
            {isRole ? (
              <>
                Pick the sections this role sends. Runs as any persona:{" "}
                <code className="font-mono whitespace-nowrap">kollab --agent {target.name} --as lapis</code>
              </>
            ) : target.name === DEFAULTS_LIBRARY ? (
              "Ships with Kollab. An edit here reaches every role that sends the section."
            ) : (
              "Your sections. Roles add them from their checklist."
            )}
          </p>
          {isRole && (
            <div role="tablist" aria-label="Model variant" className={segmentedTrack}>
              {variantNames(props.composition).map((name) => (
                <UnderlineTab key={name} active={props.variant === name} onClick={() => props.onVariant(name)}>
                  {variantLabel(name)}
                </UnderlineTab>
              ))}
              <InlineCreate label="New variant" placeholder="local" busy={busy || !!props.readOnly} withProviders onCreate={props.onAddVariant} />
            </div>
          )}
          {!isRole && target.name !== DEFAULTS_LIBRARY && (
            <InlineCreate label="New section" placeholder="tool-workflow" busy={busy || !!props.readOnly} onCreate={(key) => props.onAddSection(key)} />
          )}
          <label className="text-muted-foreground flex h-8 items-center gap-2 rounded-lg bg-foreground/[0.05] px-2.5 focus-within:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),transparent)]">
            <SearchNormal1Filled className="size-4" />
            <input
              type="search"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              placeholder="Filter Sections"
              aria-label="Filter sections"
              className="text-foreground min-w-0 flex-1 bg-transparent text-base outline-none md:text-sm"
            />
          </label>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
          {props.loadError ? null : shown.map((group) => {
            const open = !closed.has(group.id) || Boolean(needle);
            const checkable = group.rows.filter((r) => r.checkable);
            const meta = checkable.length
              ? `${checkable.filter((r) => r.included).length} of ${checkable.length}`
              : `${group.rows.length}`;
            return (
              <div key={group.id} className="mt-2" data-testid="section-group">
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() =>
                    setClosed((current) => {
                      const next = new Set(current);
                      if (next.has(group.id)) next.delete(group.id);
                      else next.add(group.id);
                      return next;
                    })
                  }
                  className="text-muted-foreground hover:text-foreground flex min-h-9 w-full items-center gap-2 px-2 text-left text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                >
                  <ArrowRight2Filled className={cn("size-3.5 transition-transform", open && "rotate-90")} />
                  <span className={cn("flex-1", group.id === "role" && "text-highlight")}>
                    {group.library && group.library !== DEFAULTS_LIBRARY ? `${libraryLabel(group.library)} · ` : ""}
                    {group.name}
                  </span>
                  <span>{group.id === "per-turn" ? "Always sent" : meta}</span>
                </button>
                {open &&
                  group.rows.map((row) => {
                    const current = selected?.id === row.id;
                    return (
                      <div
                        key={row.id}
                        data-testid="section-row"
                        data-key={row.key}
                        className={cn(
                          "flex min-h-11 items-center gap-1 rounded-lg pr-1 lg:min-h-9",
                          current && "bg-foreground/[0.1]",
                        )}
                      >
                        {isRole && (
                          <label className="flex size-11 shrink-0 items-center justify-center lg:size-9">
                            {row.checkable || row.origin === "per-turn" ? (
                              <input
                                type="checkbox"
                                data-testid="section-include"
                                checked={row.included}
                                disabled={!row.checkable || busy || props.readOnly}
                                onChange={(event) => props.onToggleRow(row, event.target.checked)}
                                aria-label={`Include ${row.title}`}
                                className="peer sr-only"
                              />
                            ) : null}
                            {row.checkable || row.origin === "per-turn" ? (
                              <span
                                aria-hidden="true"
                                className={cn(
                                  "grid size-7 cursor-pointer place-items-center rounded-lg transition-colors peer-focus-visible:ring-2 peer-focus-visible:ring-ring/60 peer-disabled:cursor-default peer-disabled:opacity-60",
                                  onOffIcon(row.included),
                                )}
                              >
                                <DocumentTextFilled className="size-7" />
                              </span>
                            ) : null}
                          </label>
                        )}
                        <button
                          type="button"
                          onClick={() => props.onSelectRow(row)}
                          aria-current={current ? "true" : undefined}
                          className={cn(
                            "flex min-h-11 min-w-0 flex-1 items-center gap-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/60 lg:min-h-9",
                            !isRole && "pl-3",
                            row.included ? "text-foreground" : "text-muted-foreground",
                          )}
                        >
                          <span className="min-w-0 flex-1 truncate text-sm font-medium">{row.title}</span>
                          {row.origin === "per-turn" && (
                            <span className="text-muted-foreground flex items-center gap-1 text-xs font-medium">
                              <LockFilled className="size-3" />
                              Per-Turn
                            </span>
                          )}
                          {(row.overridden || row.edited) && (
                            <span className="text-highlight flex items-center gap-1 text-xs font-medium" data-testid="section-edited">
                              <EditFilled className="size-3" />
                              {row.overridden ? "Copy" : "Edited"}
                            </span>
                          )}
                          {!isRole && row.usedBy !== null && (
                            <span className="text-muted-foreground text-xs">Used by {row.usedBy}</span>
                          )}
                          <span className="text-muted-foreground font-mono text-xs whitespace-nowrap">{tok(row.tokens)}</span>
                        </button>
                      </div>
                    );
                  })}
              </div>
            );
          })}
        </div>
        <ResizeHandle
          label="Resize sections and editor"
          value={sectionsWidth}
          min={SECTIONS_WIDTH.min}
          max={sectionsMax}
          onChange={setSectionsWidth}
          onCommit={(width) => saveWidth(SECTIONS_WIDTH_KEY, width)}
          onReset={resetSectionsWidth}
          className="hidden lg:right-0 lg:block"
        />
      </div>

      <SectionEditor {...props} editorExpanded={editorExpanded} onToggleExpanded={() => setEditorExpanded((value) => !value)} />
    </div>
  );
}

function SectionEditor(
  props: Parameters<typeof PromptsView>[0] & {
    editorExpanded: boolean;
    onToggleExpanded: () => void;
  },
) {
  const { target, selected, stored, draft, tab, busy, message } = props;
  const roleName = roleDisplayName(target.name, props.roleNames?.[target.name]);
  const [confirmReset, setConfirmReset] = useState(false);
  const isRole = target.kind === "role";
  const perTurn = selected?.origin === "per-turn";
  const shared = selected?.library ?? null;
  const dirty = isDirty(draft, stored?.content ?? null);

  let status = message?.text ?? "";
  let saveLabel = "Save";
  let resetLabel: string | null = null;
  if (selected && !message) {
    if (perTurn) status = "Read-only: rendered each turn and sent ahead of your newest message.";
    else if (isRole && selected.origin === "role") {
      status = dirty ? `Saves to ${roleName} only.` : `This role only.`;
    } else if (isRole && shared === DEFAULTS_LIBRARY) {
      saveLabel = `Save for ${roleName}`;
      status = stored?.changed
        ? `${roleName} uses its own copy. Reset to go back to the library text.`
        : `From Defaults. Saving makes a copy for ${roleName} only.`;
    } else if (shared === DEFAULTS_LIBRARY) {
      saveLabel = "Save to Library";
      status = `Shared. Reaches the ${selected.usedBy ?? 0} roles that send it.`;
    } else if (shared) {
      saveLabel = "Save to Library";
      status = `In ${libraryLabel(shared)}. Used by ${selected.usedBy ?? 0} roles.`;
    }
  }
  if (selected && stored?.changed) {
    if (isRole && (selected.origin === "role" || shared === DEFAULTS_LIBRARY)) resetLabel = isRole && shared ? "Reset to Library" : "Reset";
    else if (shared === DEFAULTS_LIBRARY) resetLabel = "Revert to Shipped";
  }
  if (selected && !isRole && shared && shared !== DEFAULTS_LIBRARY) resetLabel = "Delete Section";

  const tabs: [EditorTab, string][] = perTurn
    ? [["edit", "Text"]]
    : isRole
      ? [["edit", "Edit"], ["changes", "Changes"], ["full", "Full Prompt"]]
      : [["edit", "Edit"], ["changes", "Changes"]];

  return (
    <section
      aria-label="Section editor"
      data-testid="prompts-editor"
      className={cn(
        "flex min-w-0 flex-col gap-3 px-4 pt-3 pb-4 lg:static lg:flex lg:min-w-[360px] lg:flex-1 lg:rounded-xl lg:bg-foreground/[0.03] lg:px-5",
        props.editorExpanded
          ? "lg:static lg:flex lg:w-auto lg:flex-1"
          : props.editorOpen
            ? "absolute inset-0 z-10 bg-background md:left-auto md:w-[36rem]"
            : "hidden lg:flex",
      )}
    >
      {props.editorOpen && <div aria-hidden className="fixed inset-0 -z-10 hidden bg-black/50 md:block lg:hidden" />}
      <header className="flex items-start gap-2">
        <Button type="button" variant="ghost" size="icon" aria-label="Back to sections" className="md:hidden" onClick={props.onCloseEditor}>
          <ArrowLeft3Filled />
        </Button>
        <div className="min-w-0 flex-1">
          <h3 id="prompt-editor-title" data-testid="editor-title" className="truncate text-lg font-semibold">
            {selected?.title ?? "No Section Selected"}
          </h3>
          {selected && (
            <p className={cn("text-xs font-medium", shared ? "text-highlight" : "text-muted-foreground")}>
              {shared ? `${libraryLabel(shared)} · Used by ${selected.usedBy ?? 0} Roles` : perTurn ? "Per-Turn Context" : `${roleName} Only`}
              {" · "}
              {tok(selected.tokens)}
            </p>
          )}
        </div>
        <Button type="button" variant="ghost" size="icon" aria-label="Close editor" className="hidden md:inline-flex lg:hidden" onClick={props.onCloseEditor}>
          <CloseCircleFilled />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-label={props.editorExpanded ? "Restore columns" : "Expand editor"}
          className="hidden shrink-0 lg:inline-flex"
          onClick={props.onToggleExpanded}
        >
          {props.editorExpanded ? "Restore columns" : "Expand"}
        </Button>
      </header>

      {selected && (
        <div role="tablist" aria-label="Section view" className={segmentedTrack}>
          {tabs.map(([id, label]) => (
            <UnderlineTab key={id} active={tab === id} onClick={() => props.onTab(id)}>
              {label}
            </UnderlineTab>
          ))}
        </div>
      )}

      {tab === "changes" ? (
        <div data-testid="section-diff" className="bg-background min-h-0 flex-1 overflow-auto rounded-lg py-3 font-mono text-xs leading-5">
          {!dirty ? (
            <p className="text-muted-foreground px-4">No unsaved changes.</p>
          ) : (
            diffLines(stored?.content ?? "", draft).map((line, i) => (
              <div
                key={i}
                className={cn(
                  "flex gap-3 px-4 whitespace-pre-wrap",
                  line.mark === "+" && "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
                  line.mark === "-" && "bg-destructive/10 text-destructive",
                  line.mark === " " && "text-muted-foreground",
                )}
              >
                <span className="w-3 shrink-0">{line.mark === "-" ? "−" : line.mark}</span>
                <span>{line.text}</span>
              </div>
            ))
          )}
        </div>
      ) : tab === "full" ? (
        <pre data-testid="preview-rendered" className="bg-background min-h-0 flex-1 overflow-auto rounded-lg p-4 font-mono text-xs leading-5 whitespace-pre-wrap">
          {props.preview
            ? `${props.preview.storedOnly ? "Stored prompt. Live includes and commands are evaluated only on the target device.\n\n" : ""}${props.preview.rendered}\n\n— ${formatTokens(props.preview.tokens)} tokens · ${variantLabel(props.variant)} —`
            : "Loading the full prompt…"}
        </pre>
      ) : (
        <textarea
          aria-labelledby="prompt-editor-title"
          data-testid="section-content"
          value={draft}
          readOnly={!selected || perTurn || !stored || busy || props.readOnly}
          placeholder={selected ? "" : "Pick a section to read or edit it."}
          onChange={(event) => props.onDraftChange(event.target.value)}
          spellCheck={false}
          className={cn(
            "bg-background placeholder:text-muted-foreground min-h-0 flex-1 resize-none rounded-lg p-4 font-mono text-base leading-6 outline-none focus-visible:ring-2 focus-visible:ring-ring/50 md:text-xs md:leading-5",
            perTurn && "text-muted-foreground",
            !selected && "bg-transparent px-0 font-sans text-sm focus-visible:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),transparent)] md:text-sm",
          )}
        />
      )}

      <footer className="flex flex-wrap items-center justify-between gap-3">
        <p
          data-testid="status-message"
          role="status"
          className={cn("min-w-0 text-xs break-words", message && !message.ok ? "text-destructive" : "text-muted-foreground")}
        >
          {status}
        </p>
        {selected && !perTurn && (
          <div className="flex shrink-0 flex-wrap gap-2">
            {resetLabel && (
              <Button type="button" variant="secondary" size="sm" data-testid="reset-section" disabled={busy || props.readOnly} onClick={() => setConfirmReset(true)}>
                <RotateLeftFilled />
                {resetLabel}
              </Button>
            )}
            {isRole && shared && (
              <Button type="button" variant="secondary" size="sm" data-testid="edit-in-library" disabled={busy} onClick={props.onEditInLibrary}>
                Edit in Library
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              data-testid="save-section"
              disabled={!dirty || !stored || busy || props.readOnly}
              onClick={props.onSave}
              className="bg-highlight text-highlight-foreground hover:bg-highlight/90"
            >
              {saveLabel}
            </Button>
          </div>
        )}
      </footer>
      <AlertDialog open={confirmReset} onOpenChange={setConfirmReset}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{resetLabel}?</AlertDialogTitle>
            <AlertDialogDescription>
              {resetLabel === "Delete Section"
                ? "This section and any unsaved edits are deleted, and roles that send it stop getting it."
                : "Your saved edit and any unsaved changes to this section are discarded."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="confirm-reset" onClick={props.onReset}>
              {resetLabel}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
