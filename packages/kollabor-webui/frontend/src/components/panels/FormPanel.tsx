import { useEffect, useMemo, useState } from "react";
import { ArrowRight2Filled, SearchNormal1Filled } from "@aliimam/icons";
import type { PanelAction, PanelField, PanelForm, PanelSection } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PathText } from "@/components/ui/path-text";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { FieldRenderer, type Draft } from "./FieldRenderer";
import { confirmStep } from "./confirm";
import { displayTitle, savePaths, titleCase } from "./panel-model";

function matches(field: PanelField, q: string): boolean {
  return [field.label, field.help, field.path].some((text) =>
    (text ?? "").toLowerCase().includes(q),
  );
}

/** Same rule as the terminal's /config search: a title match keeps every field. */
function filterSections(sections: PanelSection[], q: string): PanelSection[] {
  if (!q) return sections;
  return sections.flatMap((section) => {
    if (section.title.toLowerCase().includes(q)) return [section];
    const fields = section.fields.filter((field) => matches(field, q));
    return fields.length ? [{ ...section, fields }] : [];
  });
}

/** A section's named parts in field order, when it has two or more; otherwise none. */
function groupsOf(section: PanelSection): string[] {
  const names = [...new Set(section.fields.map((field) => field.group).filter((name): name is string => Boolean(name)))];
  return names.length > 1 ? names : [];
}

const TARGET_NAMES: Record<string, string> = { local: "Project", global: "Global" };

function buttonLabel(action: PanelAction, target: string | null): string {
  const base = action.label || titleCase(action.id);
  if (!target) return base;
  if (target === "device") return "Save for This Device";
  if (action.id === "save") {
    return target === "local" ? "Save to Project" : "Save Globally";
  }
  return `${base} (${TARGET_NAMES[target] ?? titleCase(target)})`;
}

/** Searchable, collapsible sections of fields with a Project / Global save footer. */
export function FormPanel({
  panel,
  draft,
  errors,
  busy,
  onDraftChange,
  onAction,
}: {
  panel: PanelForm;
  draft: Draft;
  errors: Record<string, string>;
  busy: boolean;
  onDraftChange: (draft: Draft) => void;
  onAction: (action: PanelAction, target: string | null) => void;
}) {
  const [query, setQuery] = useState("");
  // An action with `confirm` asks for a second click, as PickerList's row actions do.
  const [armed, setArmed] = useState<string | null>(null);
  const fire = (action: PanelAction, target: string | null) => {
    const key = `${action.id}:${target ?? ""}`;
    if (confirmStep(armed, key, action.confirm) === "arm") {
      setArmed(key);
      window.setTimeout(() => setArmed((now) => (now === key ? null : now)), 4000);
      return;
    }
    setArmed(null);
    onAction(action, target);
  };
  const q = query.trim().toLowerCase();
  const sections = useMemo(
    () => filterSections(panel.sections ?? [], q),
    [panel.sections, q],
  );
  const total = (panel.sections ?? []).reduce((n, s) => n + s.fields.length, 0);
  const shown = sections.reduce((n, s) => n + s.fields.length, 0);
  const dirtyCount = Object.keys(draft).length;
  // Short forms (an edit form) open flat; the long config list starts collapsed.
  const small = (panel.sections?.length ?? 0) <= 2;
  // An action form (a context, one section: Halt Network) is two fields, not a settings list: no search, no section header.
  const flat = Boolean(panel.context) && panel.sections?.length === 1;
  const actions = panel.actions ?? [];
  const paths = panel.save_targets ?? {};
  // A long form on a wide screen is a split view: section list left, the picked section's fields right.
  const isMobile = useIsMobile();
  const split = !small && !flat && !isMobile;
  const [picked, setPicked] = useState<string | null>(null);
  const [pickedGroup, setPickedGroup] = useState<string | null>(null);
  const current = sections.find((s) => s.id === picked) ?? sections[0];
  // A long section split into parts shows one part at a time, picked from the sub menu under it.
  const currentGroups = current ? groupsOf(current) : [];
  const currentGroup = currentGroups.length ? (currentGroups.includes(pickedGroup ?? "") ? pickedGroup : currentGroups[0]) : null;
  // A failed save shows the first section (and part) with an error, so the message is never off screen.
  useEffect(() => {
    const failed = (panel.sections ?? []).find((s) => s.fields.some((f) => f.path in errors));
    if (failed) {
      setPicked(failed.id);
      setPickedGroup(failed.fields.find((f) => f.path in errors)?.group ?? null);
    }
  }, [errors, panel.sections]);

  const fieldsOf = (section: PanelSection, group: string | null = null) =>
    section.fields.filter((field) => !group || field.group === group).map((field) => (
      <FieldRenderer
        key={field.path}
        field={field}
        draft={draft}
        error={errors[field.path]}
        disabled={busy}
        onChange={onDraftChange}
      />
    ));
  const search = (
    <>
      <div className={flat ? "hidden" : "relative"}>
        <SearchNormal1Filled className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
        <Input
          type="search"
          aria-label="Search settings"
          placeholder="Search settings"
          className="pl-8"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {q ? (
        <p className="text-muted-foreground text-xs" aria-live="polite">
          Showing {shown} of {total} settings
        </p>
      ) : null}
    </>
  );
  const noMatch = (
    <p className="text-muted-foreground rounded-xl bg-white/[0.035] px-3 py-6 text-center text-sm">
      No settings match your search.
    </p>
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {panel.notice ? (
        <p
          role="alert"
          className="mx-4 mt-2 rounded-xl bg-white/[0.035] px-3.5 py-2.5 text-sm break-words sm:mx-6"
        >
          {panel.notice}
        </p>
      ) : null}
      {split ? (
        <div className="flex min-h-0 flex-1 gap-6 px-4 pt-2 pb-3 sm:px-6">
          {/* Rows share the search box's left edge; the list's 2px inset keeps a row's focus ring inside the scroller. */}
          <nav aria-label="Settings sections" className="flex w-52 shrink-0 flex-col">
            <div className="flex flex-col gap-1 pb-2">{search}</div>
            <div className="-mx-0.5 flex min-h-0 flex-1 flex-col gap-px overflow-y-auto px-0.5 pb-2">
              {sections.map((section) => {
                const changed = section.fields.filter((f) => f.path in draft).length;
                const open = section.id === current?.id;
                const groups = open ? currentGroups : [];
                return (
                  <div key={section.id} className="flex flex-col gap-px">
                    <button
                      type="button"
                      aria-current={open && !groups.length ? "true" : undefined}
                      aria-expanded={groupsOf(section).length ? open : undefined}
                      onClick={() => { setPicked(section.id); setPickedGroup(null); }}
                      className={cn(
                        "text-muted-foreground hover:text-foreground flex h-8 w-full items-center gap-2 rounded-lg px-2.5 text-left text-[13px] outline-none hover:bg-white/[0.04] focus-visible:ring-2 focus-visible:ring-ring/60",
                        open && !groups.length && "text-foreground bg-white/[0.1] font-medium hover:bg-white/[0.1]",
                        open && groups.length && "text-foreground font-medium",
                        section.fields.some((f) => f.path in errors) && "text-destructive",
                      )}
                    >
                      <span className="min-w-0 flex-1 break-words">{displayTitle(section.title)}</span>
                      <span className={cn("shrink-0 text-[11px] font-normal tabular-nums", changed ? "text-highlight" : "text-muted-foreground/70")}>
                        {changed ? `${changed} changed` : section.fields.length}
                      </span>
                    </button>
                    {groups.map((group) => {
                      const fields = section.fields.filter((f) => f.group === group);
                      const groupChanged = fields.filter((f) => f.path in draft).length;
                      const active = group === currentGroup;
                      return (
                        <button
                          key={group}
                          type="button"
                          aria-current={active ? "true" : undefined}
                          onClick={() => setPickedGroup(group)}
                          className={cn(
                            "text-muted-foreground hover:text-foreground flex h-7 w-full items-center gap-2 rounded-lg pr-2.5 pl-5 text-left text-[12.5px] outline-none hover:bg-white/[0.04] focus-visible:ring-2 focus-visible:ring-ring/60",
                            active && "text-foreground bg-white/[0.1] font-medium hover:bg-white/[0.1]",
                            fields.some((f) => f.path in errors) && "text-destructive",
                          )}
                        >
                          <span className="min-w-0 flex-1 truncate">{group}</span>
                          <span className={cn("shrink-0 text-[11px] font-normal tabular-nums", groupChanged ? "text-highlight" : "text-muted-foreground/70")}>
                            {groupChanged ? `${groupChanged} changed` : fields.length}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                );
              })}
              {!sections.length ? <p className="text-muted-foreground px-3 py-2 text-sm">No settings match your search.</p> : null}
            </div>
          </nav>
          <section
            aria-label={current?.title ?? "Settings"}
            className="min-w-0 flex-1 overflow-y-auto pr-1 pb-2"
          >
            {current ? <>{fieldsOf(current, currentGroup)}</> : null}
          </section>
        </div>
      ) : (
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-3 sm:px-6">
        {/* Where the dialog sits on a fractional pixel, the scroller's clip edge and this box's edge snap a device
            row apart and a row of scrolled settings showed above the search; the 1px shadow in the box's own
            colour covers that row. */}
        <div className="bg-background sticky top-0 z-10 flex flex-col gap-1 pt-3 pb-3 shadow-[0_-1px_0_var(--color-background)]">
          {search}
        </div>

        <div className="flex flex-col gap-2">
          {sections.map((section) => {
            const changed = section.fields.filter((f) => f.path in draft).length;
            const failed = section.fields.some((f) => f.path in errors);
            if (flat) {
              return (
                <div key={section.id} className="px-3">
                  {fieldsOf(section)}
                </div>
              );
            }
            return (
              <details
                key={section.id}
                open={q || failed || small || section.open ? true : undefined}
                className="group rounded-xl bg-white/[0.035]"
              >
                <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5 text-sm font-medium select-none [&::-webkit-details-marker]:hidden">
                  <ArrowRight2Filled className="size-4 shrink-0 transition-transform group-open:rotate-90" />
                  <span className="min-w-0 flex-1 break-words">{displayTitle(section.title)}</span>
                  {changed ? (
                    <Badge variant="secondary">{changed} changed</Badge>
                  ) : null}
                  <span className="text-muted-foreground shrink-0 text-xs font-normal">
                    {section.fields.length}
                  </span>
                </summary>
                <div className="px-3 pb-1">
                  {groupsOf(section).length
                    ? groupsOf(section).map((group) => (
                        <div key={group}>
                          <p className="text-muted-foreground pt-3 text-xs font-medium">{group}</p>
                          {fieldsOf(section, group)}
                        </div>
                      ))
                    : fieldsOf(section)}
                </div>
              </details>
            );
          })}
          {!sections.length ? noMatch : null}
        </div>
      </div>
      )}

      <footer className="@container shrink-0 bg-white/[0.025] px-4 py-3 sm:px-6">
        <div className="flex flex-col gap-2 @xl:flex-row @xl:items-center @xl:justify-between">
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className="text-muted-foreground text-xs" aria-live="polite">
            {dirtyCount
              ? `${dirtyCount} unsaved change${dirtyCount === 1 ? "" : "s"}`
              : flat
                ? ""
                : "No unsaved changes"}
          </p>
          <div className="text-muted-foreground/80 flex min-w-0 flex-wrap gap-x-3 gap-y-0.5 text-[11px]">
            {actions.flatMap((action) =>
              (action.targets ?? []).flatMap((target) => (target && paths[target] ? [target] : [])).map((target: string) => (
                <span key={`${action.id}:${target}:path`} className="inline-flex min-w-0 items-baseline gap-1">
                  <span>{target.charAt(0).toUpperCase() + target.slice(1)}</span>
                  {savePaths((panel.sections ?? []).flatMap((s) => s.fields), draft, paths[target] ?? "").map((path) => (
                    <PathText key={path} path={path} tail={3} className="min-w-0" />
                  ))}
                </span>
              )),
            )}
          </div>
        </div>
        <div className="flex shrink-0 justify-end gap-2">
          {actions.flatMap((action) =>
            (action.targets?.length ? action.targets : [null]).map((target) => (
              <Button
                key={`${action.id}:${target ?? ""}`}
                type="button"
                variant={
                  armed === `${action.id}:${target ?? ""}`
                    ? "destructive"
                    : target === "global"
                      ? "secondary"
                      : "default"
                }
                disabled={busy || (dirtyCount === 0 && !panel.context)}
                onClick={() => fire(action, target)}
              >
                {busy
                  ? "Saving…"
                  : armed === `${action.id}:${target ?? ""}`
                    ? `Confirm ${buttonLabel(action, target)}`
                    : buttonLabel(action, target)}
              </Button>
            )),
          )}
        </div>
        </div>
      </footer>
    </div>
  );
}
