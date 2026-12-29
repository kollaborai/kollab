import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { PanelAction, PanelField } from "@/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { ProviderMark } from "@/components/shell/CliBadge";
import { TickCircleFilled } from "@aliimam/icons";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";
import { confirmStep } from "./confirm";
import { optionLabel } from "./panel-model";

/** Unsaved edits by field path. `null` on a secret field means "clear it". */
export type Draft = Record<string, unknown>;

const EMPTY_OPTION = "__empty__";

function SearchableOptions({
  id,
  label,
  options,
  value,
  disabled,
  onChange,
  render,
}: {
  id: string;
  label: string;
  options: string[];
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
  render: (value: string) => string;
}) {
  const [query, setQuery] = useState("");
  const filtered = options.filter((option) => render(option).toLowerCase().includes(query.toLowerCase()));
  return (
    <div className="grid min-w-0 gap-2">
      <Input id={id} value={query} onChange={(event) => setQuery(event.target.value)} placeholder={`Search ${label.toLowerCase()}…`} disabled={disabled} />
      <div role="listbox" aria-label={label} className="bg-muted/50 grid max-h-48 gap-1 overflow-y-auto rounded-2xl p-2">
        {filtered.map((option) => <Button key={option || EMPTY_OPTION} type="button" role="option" aria-selected={value === option} variant="ghost" size="sm" disabled={disabled} onClick={() => onChange(option)} className={cn("justify-start whitespace-normal text-left", value === option && "bg-background text-foreground shadow-sm")}>{render(option)}</Button>)}
      </div>
    </div>
  );
}

/** Provider names are long enough that a short provider list reads better as choices. */
function longChoices(field: PanelField, options: string[]): boolean {
  return options.length > 3 && options.some((option) => (optionLabel(field, option) || "").length > 22);
}

export function fieldValue(field: PanelField, draft: Draft): unknown {
  return field.path in draft ? draft[field.path] : field.value;
}

/** The draft after `field` takes `value`; a value equal to the daemon's drops out. */
export function nextDraft(
  draft: Draft,
  field: PanelField,
  value: unknown,
): Draft {
  const unchanged = field.secret
    ? value === ""
    : (value ?? "") === (field.value ?? "");
  const rest = { ...draft };
  delete rest[field.path];
  return unchanged ? rest : { ...rest, [field.path]: value };
}

/** A cleared secret travels as "" (the daemon validates strings), never null. */
export function serializeDraft(draft: Draft): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(draft).map(([path, value]) => [
      path,
      value === null ? "" : value,
    ]),
  );
}

function FieldShell({
  id,
  field,
  dirty,
  error,
  aside,
  children,
}: {
  id: string;
  field: PanelField;
  dirty: boolean;
  error?: string | null;
  aside?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div
      className="flex min-w-0 flex-col gap-1.5 py-2.5"
      data-field={field.path}
    >
      <div className="flex min-w-0 items-center justify-between gap-3">
        <label
          htmlFor={id}
          title={field.path}
          className="min-w-0 text-sm font-medium break-words"
        >
          {field.label}
          {dirty ? (
            <span
              role="img"
              aria-label="Unsaved change"
              title="Unsaved change"
              className="ml-2 inline-block size-1.5 rounded-full bg-amber-500 align-middle"
            />
          ) : null}
        </label>
        {aside}
      </div>
      {children}
      {field.help ? (
        <p className="text-muted-foreground max-w-prose text-xs break-words">
          {field.help}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-destructive text-xs break-words">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function readOnlyText(field: PanelField): string {
  if (field.secret) return field.is_set ? "Set" : "Not set";
  const { value } = field;
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "On" : "Off";
  return String(value);
}

/** A read-only row, with buttons, progress and a text to read when the daemon sends them. */
function LabelRow({ field, disabled, onAction }: {
  field: PanelField;
  disabled?: boolean;
  onAction?: (action: PanelAction) => void;
}) {
  const [armed, setArmed] = useState<string | null>(null);
  const text = readOnlyText(field);
  const actions = onAction ? field.actions ?? [] : [];
  const question = actions.find((action) => action.id === armed)?.confirm;
  const percent = Math.round((field.progress ?? 0) * 100);
  const row = useRef<HTMLDivElement>(null);
  const reading = Boolean(field.body);
  useEffect(() => { if (reading) row.current?.scrollIntoView?.({ block: "nearest" }); }, [reading]);
  const fire = (action: PanelAction) => {
    if (confirmStep(armed, action.id, action.confirm) === "arm") {
      setArmed(action.id);
      window.setTimeout(() => setArmed((now) => (now === action.id ? null : now)), 4000);
      return;
    }
    setArmed(null);
    onAction?.(action);
  };
  return (
    <div ref={row} className="flex min-w-0 flex-col gap-0.5 py-2.5" data-field={field.path}>
      <div className={cn("flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1", actions.length && "pointer-coarse:mb-1.5")}>
        <p className="text-sm font-medium break-words">{field.label}</p>
        {actions.length ? (
          <div className="flex flex-wrap gap-1">
            {/* Keyed by place, so the focus stays when Record turns into Cancel. */}
            {actions.map((action, at) => (
              <Button
                key={at}
                type="button"
                size="xs"
                variant={armed === action.id ? "destructive" : "ghost"}
                disabled={disabled}
                className={cn("pointer-coarse:min-h-11 pointer-coarse:px-3", armed !== action.id && "h-6 bg-foreground/[0.06] px-2 text-foreground/90 hover:bg-foreground/[0.12]")}
                onClick={() => fire(action)}
              >
                {armed === action.id ? "Confirm" : action.label}
              </Button>
            ))}
          </div>
        ) : null}
      </div>
      {text !== "—" ? (
        <p className={cn("text-muted-foreground text-xs break-words", /^[~/]|^--|\s--|\/[\w.-]+\//.test(text) && "font-mono")}>
          {text}
        </p>
      ) : null}
      {typeof field.progress === "number" ? (
        <div
          role="progressbar"
          aria-label={field.label}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="bg-muted my-1.5 h-1.5 w-full max-w-prose overflow-hidden rounded-full"
        >
          <div className="bg-highlight h-full rounded-full transition-[width]" style={{ width: `${percent}%` }} />
        </div>
      ) : null}
      {question || field.help ? (
        <p role={question ? "status" : undefined} className="text-muted-foreground max-w-prose text-xs break-words">
          {question || field.help}
        </p>
      ) : null}
      {field.body ? (
        <p className="my-1.5 max-w-prose rounded-xl bg-foreground/[0.035] px-3.5 py-2.5 text-base leading-relaxed break-words">
          {field.body}
        </p>
      ) : null}
    </div>
  );
}

function decimalsOf(step: number | null | undefined): number {
  return (String(step ?? 1).split(".")[1] || "").length;
}

/** Text-backed number box: keeps "1." while typing, reports only valid numbers. */
function NumberInput({
  id,
  value,
  min,
  max,
  step,
  disabled,
  onCommit,
}: {
  id: string;
  value: unknown;
  min?: number | null;
  max?: number | null;
  step?: number | null;
  disabled?: boolean;
  onCommit: (value: number) => void;
}) {
  const asText = (v: unknown) => (v === null || v === undefined ? "" : String(v));
  const [text, setText] = useState(() => asText(value));
  useEffect(() => {
    // Take outside changes (revert, save, fresh panel); keep text that still
    // parses to the same number.
    setText((current) =>
      current !== "" && Number(current) === Number(value)
        ? current
        : asText(value),
    );
  }, [value]);
  return (
    <Input
      id={id}
      type="number"
      inputMode="decimal"
      min={min ?? undefined}
      max={max ?? undefined}
      step={step ?? undefined}
      value={text}
      disabled={disabled}
      onChange={(event) => {
        setText(event.target.value);
        const parsed =
          event.target.value.trim() === "" ? Number.NaN : Number(event.target.value);
        if (Number.isFinite(parsed)) onCommit(parsed);
      }}
      onBlur={() => setText(asText(value))}
    />
  );
}

/**
 * One setting. `draft` holds the unsaved edits for the whole panel; changes go
 * up as the next draft, so the parent owns the state and it survives re-renders.
 */
export function FieldRenderer({
  field,
  draft,
  error,
  disabled,
  onChange,
  onAction,
}: {
  field: PanelField;
  draft: Draft;
  error?: string | null;
  disabled?: boolean;
  onChange: (draft: Draft) => void;
  /** Runs a label row's button. Without it the row shows no buttons. */
  onAction?: (action: PanelAction) => void;
}) {
  const id = useId();
  const dirty = field.path in draft;
  const value = fieldValue(field, draft);
  const set = (next: unknown) => onChange(nextDraft(draft, field, next));
  const revert = () => {
    const rest = { ...draft };
    delete rest[field.path];
    onChange(rest);
  };

  if (field.type === "label") {
    return <LabelRow field={field} disabled={disabled} onAction={onAction} />;
  }

  if (!field.editable) {
    return (
      <FieldShell
        id={id}
        field={field}
        dirty={false}
        aside={
          field.managed_by ? (
            <Badge variant="outline">Managed by {field.managed_by}</Badge>
          ) : null
        }
      >
        <p id={id} className="text-muted-foreground text-sm break-words">
          {readOnlyText(field)}
        </p>
      </FieldShell>
    );
  }

  if (field.type === "checkbox") {
    return (
      <FieldShell
        id={id}
        field={field}
        dirty={dirty}
        error={error}
        aside={
          <label htmlFor={id} className="pointer-coarse:flex pointer-coarse:size-11 pointer-coarse:items-center pointer-coarse:justify-center">
            <Switch
              id={id}
              checked={Boolean(value)}
              disabled={disabled}
              onCheckedChange={set}
            />
          </label>
        }
      />
    );
  }

  if (field.type === "slider") {
    const min = field.min_value ?? 0;
    const max = field.max_value ?? 100;
    const step = field.step ?? 1;
    const current = typeof value === "number" ? value : Number(value ?? min);
    const decimals = decimalsOf(step);
    return (
      <FieldShell id={id} field={field} dirty={dirty} error={error}>
        <div className="flex min-w-0 items-center gap-3">
          <Slider
            id={id}
            aria-label={field.label}
            className="min-w-0 flex-1 pointer-coarse:min-h-11"
            min={min}
            max={max}
            step={step}
            value={[Number.isFinite(current) ? current : min]}
            disabled={disabled}
            onValueChange={([next]) => set(Number(next.toFixed(decimals)))}
          />
          <span className="w-14 shrink-0 text-right text-sm tabular-nums">
            {Number.isFinite(current) ? current.toFixed(decimals) : "—"}
          </span>
        </div>
      </FieldShell>
    );
  }

  if (field.type === "spinbox") {
    return (
      <FieldShell id={id} field={field} dirty={dirty} error={error}>
        <NumberInput
          id={id}
          value={value}
          min={field.min_value}
          max={field.max_value}
          step={field.step}
          disabled={disabled}
          onCommit={set}
        />
      </FieldShell>
    );
  }

  if (field.type === "dropdown" && field.options?.length) {
    const current = value === null || value === undefined ? "" : String(value);
    const options = field.options.includes(current) || current === ""
      ? field.options
      : [current, ...field.options];
    const selected = (option: string) => current === option;
    const choose = (option: string) => set(option === EMPTY_OPTION ? "" : option);
    return (
      <FieldShell id={id} field={field} dirty={dirty} error={error}>
        {options.length <= 12 && longChoices(field, options) ? (
          <div className="flex max-w-xl flex-col rounded-xl bg-foreground/[0.035] p-1" role="group" aria-label={field.label}>
            {options.map((option) => (
              <button key={option || EMPTY_OPTION} type="button" disabled={disabled} aria-pressed={selected(option)} onClick={() => choose(option)}
                className={cn("text-muted-foreground hover:text-foreground flex min-h-8 items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 text-left text-[13px] outline-none hover:bg-foreground/[0.04] focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50", selected(option) && "text-foreground bg-foreground/[0.1] font-medium hover:bg-foreground/[0.1]") }>
                <span className="flex min-w-0 items-center gap-2.5">
                  {/provider/i.test(`${field.path} ${field.label}`) ? <ProviderMark label={optionLabel(field, option) || option} on={selected(option)} /> : null}
                  <span className="min-w-0">{optionLabel(field, option) || "(default)"}</span>
                </span>
                {selected(option) ? <TickCircleFilled aria-hidden="true" className="text-highlight size-4 shrink-0" /> : null}
              </button>
            ))}
          </div>
        ) : options.length <= 12 ? (
          <div className={segmentedTrack} role="group" aria-label={field.label}>
            {options.map((option) => <Button key={option || EMPTY_OPTION} type="button" size="sm" variant="ghost" disabled={disabled} aria-pressed={selected(option)} onClick={() => choose(option)} className={segmentedItem(selected(option), "whitespace-normal")}>{optionLabel(field, option) || "(default)"}</Button>)}
          </div>
        ) : (
          options.length > 12 ? (
            <SearchableOptions id={id} label={field.label} options={options} value={current} disabled={Boolean(disabled)} onChange={choose} render={(option) => optionLabel(field, option) || "(default)"} />
          ) : null
        )}
      </FieldShell>
    );
  }

  if (field.type === "textarea") {
    return (
      <FieldShell id={id} field={field} dirty={dirty} error={error}>
        <textarea
          id={id}
          value={value === null || value === undefined ? "" : String(value)}
          placeholder={field.placeholder ?? undefined}
          disabled={disabled}
          rows={4}
          onChange={(event) => set(event.target.value)}
          className="min-h-24 w-full min-w-0 resize-y rounded-md border bg-muted/50 px-3 py-2 text-base leading-5 shadow-xs transition-[color,box-shadow] outline-none selection:bg-primary selection:text-primary-foreground placeholder:text-muted-foreground focus-visible:bg-muted disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 md:text-sm dark:bg-input/30 dark:focus-visible:bg-input/50"
        />
      </FieldShell>
    );
  }

  if (field.secret) {
    const cleared = dirty && value === null;
    const typed = typeof value === "string" ? value : "";
    return (
      <FieldShell
        id={id}
        field={field}
        dirty={dirty}
        error={error}
        aside={
          <Badge variant={field.is_set ? "secondary" : "outline"}>
            {field.is_set ? "Set" : "Not set"}
          </Badge>
        }
      >
        <div className="flex min-w-0 gap-2">
          <Input
            id={id}
            type="password"
            autoComplete="new-password"
            value={typed}
            disabled={disabled || cleared}
            placeholder={
              cleared
                ? "Will be cleared on save"
                : field.is_set
                  ? "Set. Type to replace"
                  : "Not set"
            }
            maxLength={4096}
            onChange={(event) => set(event.target.value)}
          />
          {cleared ? (
            <Button type="button" variant="outline" size="sm" onClick={revert}>
              Undo
            </Button>
          ) : field.is_set ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={disabled}
              onClick={() => set(null)}
            >
              Clear
            </Button>
          ) : null}
        </div>
      </FieldShell>
    );
  }

  return (
    <FieldShell id={id} field={field} dirty={dirty} error={error}>
      <Input
        id={id}
        type="text"
        value={value === null || value === undefined ? "" : String(value)}
        placeholder={field.placeholder ?? undefined}
        disabled={disabled}
        maxLength={4096}
        onChange={(event) => set(event.target.value)}
      />
    </FieldShell>
  );
}
