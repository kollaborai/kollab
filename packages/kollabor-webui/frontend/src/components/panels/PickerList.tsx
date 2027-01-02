import { useMemo, useState } from "react";
import { TickCircleFilled, SearchNormal1Filled } from "@aliimam/icons";
import type { PanelAction, PanelField, PanelPicker, PanelRow } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { FieldRenderer, type Draft } from "./FieldRenderer";
import { PanelSummary } from "./PanelSummary";
import { displayTitle, pickerControlNeedsApply, titleCase } from "./panel-model";

const SEARCH_FROM_ROWS = 8;

function actionLabel(action: PanelAction, panelName: string): string {
  const label = action.label || titleCase(action.id);
  return panelName === "llm" || panelName === "model" ? displayTitle(label) : label;
}

/** Group names read as one noun phrase: "Models — Custom" shows as "Custom Models". */
function groupLabel(group: string): string {
  const parts = group.split(" — ");
  return displayTitle(parts.length === 2 ? `${parts[1]} ${parts[0]}` : group);
}

/**
 * A grouped, searchable list with row and toolbar actions. It also draws the
 * generic extras a picker may carry: `summary` rows, a read-only `notice`,
 * `controls` (immediate except Knocks route text) and `empty_groups`.
 */
export function PickerList({
  panel,
  busy,
  onRowAction,
  onToolbarAction,
  onControlChange,
  draft,
  onDraftChange,
  errors,
  compactControls = false,
  emptyText,
}: {
  panel: PanelPicker;
  busy: boolean;
  onRowAction: (action: PanelAction, row: PanelRow) => void;
  onToolbarAction: (action: PanelAction) => void;
  onControlChange: (field: PanelField, value: unknown) => void;
  draft: Draft;
  onDraftChange: (draft: Draft) => void;
  errors?: Record<string, string>;
  compactControls?: boolean;
  emptyText?: string;
}) {
  const [query, setQuery] = useState("");
  // The row action waiting for a second click (confirm: true).
  const [armed, setArmed] = useState<string | null>(null);
  const q = query.trim().toLowerCase();
  const rows = panel.rows ?? [];

  const groups = useMemo(() => {
    const byGroup = new Map<string, PanelRow[]>();
    for (const row of rows) {
      const haystack = [row.label, row.detail, row.group, row.id, ...(row.badges ?? [])]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (q && !haystack.includes(q)) continue;
      const key = row.group ?? "";
      byGroup.set(key, [...(byGroup.get(key) ?? []), row]);
    }
    return [...byGroup.entries()];
  }, [rows, q]);

  const emptyGroups = q ? [] : (panel.empty_groups ?? []);
  const rowActions = panel.row_actions ?? [];
  const toolbar = panel.toolbar_actions ?? [];

  const fire = (action: PanelAction, row: PanelRow) => {
    const key = `${row.id}:${action.id}`;
    if (action.confirm && armed !== key) {
      setArmed(key);
      window.setTimeout(() => setArmed((now) => (now === key ? null : now)), 4000);
      return;
    }
    setArmed(null);
    onRowAction(action, row);
  };

  return (
    <div className="flex min-w-0 flex-col gap-3">
      {panel.notice ? (
        <p className="rounded-xl bg-foreground/[0.035] px-3.5 py-2.5 text-sm break-words">
          {panel.notice}
        </p>
      ) : null}

      <PanelSummary summary={panel.summary} />

      {panel.controls?.length ? (
        <div className="rounded-xl bg-foreground/[0.035] px-3.5">
          {panel.controls.map((control) => {
            const deferred = pickerControlNeedsApply(panel.panel, control);
            const field = (
              <FieldRenderer
                field={control}
                draft={deferred ? draft : {}}
                error={errors?.[control.path]}
                disabled={busy}
                onChange={(next) => {
                  if (deferred) {
                    onDraftChange(next);
                  } else if (control.path in next) {
                    onControlChange(control, next[control.path]);
                  }
                }}
              />
            );
            return (
              <div key={control.path} className={cn(compactControls && "max-w-sm")}>
                {deferred ? (
                  <form
                    className="pb-2.5"
                    onSubmit={(event) => {
                      event.preventDefault();
                      if (!busy && control.editable && control.path in draft) {
                        onControlChange(control, draft[control.path]);
                      }
                    }}
                  >
                    {field}
                    <Button type="submit" variant="outline" size="sm" aria-label={`Apply ${control.label}`} disabled={busy || !control.editable || !(control.path in draft)}>
                      Apply
                    </Button>
                  </form>
                ) : field}
              </div>
            );
          })}
        </div>
      ) : null}

      {toolbar.length || rows.length >= SEARCH_FROM_ROWS ? (
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {rows.length >= SEARCH_FROM_ROWS ? (
            <div className="relative min-w-0 flex-1 basis-48">
              <SearchNormal1Filled className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
              <Input
                type="search"
                aria-label="Search"
                placeholder="Search"
                className="pl-8"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </div>
          ) : null}
          {toolbar.map((action) => (
            <Button
              key={action.id}
              type="button"
              size="sm"
              variant={armed === `toolbar:${action.id}` ? "destructive" : "outline"}
              disabled={busy}
              onClick={() => {
                const key = `toolbar:${action.id}`;
                if (action.confirm && armed !== key) {
                  setArmed(key);
                  window.setTimeout(() => setArmed((now) => (now === key ? null : now)), 4000);
                  return;
                }
                setArmed(null);
                onToolbarAction(action);
              }}
            >
              {armed === `toolbar:${action.id}` ? "Confirm" : actionLabel(action, panel.panel)}
            </Button>
          ))}
        </div>
      ) : null}

      {groups.map(([group, groupRows]) => (
        <section key={group || "rows"} className="flex min-w-0 flex-col gap-1.5">
          {group ? (
            <h3 className="text-muted-foreground text-[11px] font-medium tracking-wider uppercase">
              {groupLabel(group)}
            </h3>
          ) : null}
          <ul className="flex min-w-0 flex-col overflow-hidden rounded-xl bg-foreground/[0.035] py-1">
            {groupRows.map((row) => {
              const armedAction = rowActions.find((action) => armed === `${row.id}:${action.id}`);
              const confirmation = armedAction
                ? row.action_confirmations?.[armedAction.id]
                : undefined;
              return (
              <li
                key={row.id}
                data-current={row.current ? "true" : undefined}
                className="mx-1 flex min-w-0 flex-col gap-1 rounded-lg px-2.5 py-2 data-[current=true]:bg-foreground/[0.06]"
              >
                <div className="flex min-w-0 flex-col gap-1">
                  <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1">
                    <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                      <span className="min-w-0 text-sm font-medium break-words">
                        {row.label}
                      </span>
                      {row.current ? (
                        <Badge>
                          <TickCircleFilled />
                          Current
                        </Badge>
                      ) : null}
                      {(row.badges ?? []).map((badge) => (
                        <Badge key={badge} variant="secondary" className="capitalize">
                          {badge}
                        </Badge>
                      ))}
                    </div>
                  <div className="flex flex-wrap gap-1">
                    {rowActions
                      .filter((action) => !row.actions || row.actions.includes(action.id))
                      .map((action) => {
                        const isArmed = armed === `${row.id}:${action.id}`;
                        const rawLabel = row.action_labels?.[action.id] || actionLabel(action, panel.panel);
                        const label = panel.panel === "llm" || panel.panel === "model" ? displayTitle(rawLabel) : rawLabel;
                        return (
                          <span key={action.id} className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
                            <Button
                              type="button"
                              size="xs"
                              variant={isArmed ? "destructive" : "ghost"}
                              disabled={busy}
                              className={cn("pointer-coarse:min-h-11 pointer-coarse:px-3", !isArmed && "h-6 bg-foreground/[0.06] px-2 text-foreground/90 hover:bg-foreground/[0.12]")}
                              aria-label={`${isArmed ? "Confirm" : label} ${row.label}`}
                              onClick={() => fire(action, row)}
                            >
                              {isArmed ? "Confirm" : label}
                            </Button>
                          </span>
                        );
                      })}
                  </div>
                  </div>
                  {row.detail ? (
                    <span
                      className={cn(
                        "text-muted-foreground text-[11px] leading-relaxed",
                        panel.panel === "connect-knocks"
                          ? "min-w-0 break-words" // sentences and people's messages: all of it, before Accept
                          : panel.panel === "llm" && row.group === "ACP Agents"
                          ? "block min-w-0 overflow-hidden font-mono text-ellipsis whitespace-nowrap"
                          : "overflow-x-auto font-mono whitespace-nowrap [mask-image:linear-gradient(to_right,black_calc(100%-2rem),transparent)] pr-6 [scrollbar-width:none]",
                      )}
                      title={row.detail}
                    >
                      {row.detail}
                    </span>
                  ) : null}
                </div>
                {confirmation ? (
                  <span role="status" className="text-muted-foreground max-w-72 text-xs break-words">
                    {confirmation}
                  </span>
                ) : null}
              </li>
              );
            })}
          </ul>
        </section>
      ))}

      {emptyGroups.map((entry) => {
        const confirmation = entry.actions?.find(
          (actionId) => armed === `empty:${entry.group}:${actionId}`,
        );
        return (
        <section key={`empty-${entry.group}`} className="flex flex-col gap-1">
          <h3 className="text-muted-foreground text-[11px] font-medium tracking-wider uppercase">
            {groupLabel(entry.group)}
          </h3>
          <div className="flex min-w-0 flex-col gap-2 rounded-xl bg-foreground/[0.035] px-3.5 py-2.5">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <p className="text-muted-foreground min-w-0 flex-1 text-sm break-words">
                {entry.reason}
              </p>
              {entry.actions?.map((actionId) => {
                const action = rowActions.find((candidate) => candidate.id === actionId);
                if (!action || !entry.id) return null;
                const key = `empty:${entry.group}:${action.id}`;
                const isArmed = armed === key;
                const rawLabel = entry.action_labels?.[action.id] || actionLabel(action, panel.panel);
                const label = panel.panel === "llm" || panel.panel === "model" ? displayTitle(rawLabel) : rawLabel;
                const emptyRow: PanelRow = {
                  id: entry.id,
                  label: entry.group,
                  group: entry.group,
                };
                return (
                  <span key={action.id} className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
                    <Button
                      type="button"
                      size="xs"
                      variant={isArmed ? "destructive" : "outline"}
                      disabled={busy}
                      aria-label={`${isArmed ? "Confirm" : label} ${entry.group}`}
                      onClick={() => {
                        if (action.confirm && armed !== key) {
                          setArmed(key);
                          window.setTimeout(() => setArmed((now) => (now === key ? null : now)), 4000);
                          return;
                        }
                        setArmed(null);
                        onRowAction(action, emptyRow);
                      }}
                    >
                      {isArmed ? "Confirm" : label}
                    </Button>
                  </span>
                );
              })}
            </div>
            {confirmation ? (
              <span role="status" className="text-muted-foreground max-w-72 text-xs break-words">
                {entry.action_confirmations?.[confirmation]}
              </span>
            ) : null}
          </div>
        </section>
        );
      })}

      {!groups.length && !emptyGroups.length && (q || emptyText || !panel.notice) ? (
        <p className="text-muted-foreground rounded-xl bg-foreground/[0.035] px-3 py-6 text-center text-sm">
          {q ? "Nothing matches your search." : emptyText || "Nothing to show here yet."}
        </p>
      ) : null}
    </div>
  );
}
