import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactElement, type ReactNode } from "react";
import { ArrowDownFilled, SearchNormal1Filled, Setting2Filled, Star1Filled, TickCircleFilled } from "@aliimam/icons";
import type { EngineApi, ModelChoice, Profile } from "@/api";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ProviderMark, hasMark, profileMarkKey } from "@/components/icons/ProviderMark";
import { choiceLabel, matchesChoice, sameChoice, withoutUnaddedBuiltins } from "@/components/shell/model-choice";
import { loadModelChoices, rowsForProfiles, useModelChoices } from "@/components/shell/model-choices";
import { cliHarness } from "@/utils/cli-harness";
import { touchFirst } from "@/utils/touch-first";
import { cn } from "@/lib/utils";
import { providerProfileLabel } from "@/components/panels/provider-profile-label";

/**
 * "gpt-6-luna · max · codex-cli": the parts after the first in muted text. The level never shrinks: a
 * narrow label drops the profile first, then cuts the model short. The whole label shows on hover.
 */
function ChoiceLabel({ parts }: { parts: string[] }) {
  const [first, level, ...rest] = parts;
  const profile = rest.filter(Boolean).join(" · ");
  return (
    <span className="flex min-w-0 flex-1 overflow-hidden text-left" title={parts.filter(Boolean).join(" · ")}>
      <span data-part="model" className="truncate">{first}</span>
      {level ? <span data-part="level" className="text-muted-foreground shrink-0 whitespace-pre"> · {level}</span> : null}
      {profile ? (
        // basis 0: the profile gets only the room the model and level leave, so it is the first to go
        <span data-part="profile" className="text-muted-foreground min-w-0 flex-1 basis-0 overflow-hidden text-ellipsis whitespace-pre"> · {profile}</span>
      ) : null}
    </span>
  );
}

/** A profile's mark key: the one the Providers list draws, else a built-in harness name such as codex-cli (#2766). */
const markKeyOf = (profiles: readonly Profile[], profile: string, provider: string) => {
  const saved = profiles.find((item) => item.name === profile);
  const key = saved ? profileMarkKey(saved) : undefined;
  if (hasMark(key)) return key;
  // An adapter the engine reports is the answer, as in the Providers list; only a Profile without one is guessed by name.
  if (saved?.acp_adapter) return null;
  return provider === "acp" ? cliHarness({ provider, profile, harness: undefined })?.brand ?? null : null;
};

/** A profile's mark: its brand logo when it has one, else its first letter. */
function ProfileMark({ profiles, profile, provider, className }: { profiles: readonly Profile[]; profile: string; provider: string; className?: string }) {
  const key = markKeyOf(profiles, profile, provider);
  if (key) return <ProviderMark id={key} decorative className={className} />;
  return (
    <span aria-hidden="true" className={cn("bg-foreground/10 grid shrink-0 place-items-center rounded font-semibold uppercase", className)}>
      {profile.slice(0, 1)}
    </span>
  );
}

const FAVORITES = "\u0000favorites";
const ALL_PROFILES = "\u0000all-profiles";
const STATUS = "text-muted-foreground flex items-start justify-between gap-3 px-3 pb-3 text-xs leading-relaxed";
const FAVORITES_KEY = "kollab.model-favorites.v1";
const keyOf = (choice: Pick<ModelChoice, "profile" | "model" | "effort">) => `${choice.profile}\u0000${choice.model}\u0000${choice.effort}`;
const readFavorites = () => {
  try {
    return new Set<string>(JSON.parse(localStorage.getItem(FAVORITES_KEY) || "[]"));
  } catch {
    return new Set<string>();
  }
};

/**
 * Pick a provider profile, model and effort. A rail on the left holds Favorites and one entry per profile; the
 * list shows that profile's models. Typing searches every profile: "codex luna max" finds Codex CLI's
 * gpt-6-luna at max. ⌘1-⌘9 pick the first nine rows; the star keeps a row in Favorites.
 */
export function ModelPicker({
  id,
  api,
  profiles,
  value,
  onPick,
  disabled,
  className,
  folder,
  session = "",
  row,
  icon,
  wrapTrigger,
  onManageProviders,
}: {
  onManageProviders?: () => void;
  id?: string;
  api: EngineApi;
  /** Shown until the engine's list arrives, or when it can't send one. */
  profiles: readonly Profile[];
  value: Pick<ModelChoice, "profile" | "model" | "effort">;
  onPick: (choice: ModelChoice) => void;
  disabled?: boolean;
  className?: string;
  /** The workspace the picker lists for; empty is the engine's own folder. */
  folder?: string;
  /** An agent on another computer: its own daemon lists the choices, and `folder` (a path there) is not sent. */
  session?: string;
  /** Opened from a menu row (icon and label, no chevron) instead of a field. */
  row?: boolean;
  /** Row only: the row's icon. */
  icon?: ReactNode;
  /** Wraps the trigger, such as in a hover card; `open` says whether the picker is showing. */
  wrapTrigger?: (trigger: ReactElement, open: boolean) => ReactElement;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [rail, setRail] = useState(ALL_PROFILES);
  const [favorites, setFavorites] = useState(readFavorites);
  const opening = useRef(false);
  // The page keeps one list per workspace (model-choices.ts): the engine folder's was asked for when the shell
  // loaded, so it is usually complete before this opens. Each opening asks again, quietly; the list held stays
  // up until the answer lands, and another folder's answer never lands in this one.
  const workspace = session ? "" : folder?.trim() || "";
  const { choices: loaded, discovering, incomplete, failed } = useModelChoices(api, workspace, session);
  const addedProfiles = new Set(profiles.filter((profile) => !profile.is_builtin).map((profile) => profile.name));
  const addedDiscovering = discovering.filter((profile) => addedProfiles.has(profile));
  const addedIncomplete = incomplete.filter((profile) => addedProfiles.has(profile));
  const list = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const listId = useId();

  useEffect(() => {
    if (open) void loadModelChoices(api, { workspace, session });
  }, [open, api, workspace, session]);

  const retry = () => {
    void loadModelChoices(api, { retry: true, workspace, session });
    search.current?.focus();
  };

  const choices = useMemo<ModelChoice[]>(
    () =>
      withoutUnaddedBuiltins(
        loaded
          ? rowsForProfiles(loaded, profiles)
          : profiles.map((profile) => ({
              profile: profile.name,
              provider: profile.provider || "",
              model: profile.provider === "acp" ? "" : profile.model || "",
              effort: "",
            })),
        profiles,
        value,
      ),
    [loaded, profiles, value],
  );
  // One rail entry per profile, in list order.
  const railProfiles = useMemo(() => {
    const seen = new Map<string, string>();
    for (const choice of choices) if (!seen.has(choice.profile)) seen.set(choice.profile, choice.provider);
    return [...seen];
  }, [choices]);
  const searching = query.trim() !== "";
  const shown = useMemo(
    () =>
      choices.filter((choice) =>
        searching
          ? matchesChoice(choice, query.trim())
          : rail === FAVORITES
            ? favorites.has(keyOf(choice))
            : rail === ALL_PROFILES || choice.profile === rail,
      ),
    [choices, query, searching, rail, favorites],
  );
  const shownGroups = useMemo(() => {
    const groups = new Map<string, { choice: ModelChoice; index: number }[]>();
    shown.forEach((choice, index) => {
      const group = groups.get(choice.profile) ?? [];
      group.push({ choice, index });
      groups.set(choice.profile, group);
    });
    return [...groups];
  }, [shown]);

  useEffect(() => {
    if (!open || !opening.current || loaded === null) return;
    const currentIndex = shown.findIndex((choice) => sameChoice(choice, value));
    setActive(currentIndex < 0 ? 0 : currentIndex);
    opening.current = false;
    // The running row, once the list is drawn.
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: "center" });
  }, [loaded, open, shown, value]);

  const toggle = (next: boolean) => {
    setOpen(next);
    setQuery("");
    if (next) {
      setRail(value.profile);
      const currentIndex = choices
        .filter((choice) => choice.profile === value.profile)
        .findIndex((choice) => sameChoice(choice, value));
      setActive(currentIndex < 0 ? 0 : currentIndex);
      opening.current = true;
    } else {
      opening.current = false;
      setActive(0);
    }
  };
  const pick = (choice: ModelChoice | undefined) => {
    if (!choice) return;
    setOpen(false);
    onPick(choice);
  };
  const star = (choice: ModelChoice) => {
    setFavorites((current) => {
      const next = new Set(current);
      const key = keyOf(choice);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      try {
        localStorage.setItem(FAVORITES_KEY, JSON.stringify([...next]));
      } catch {
        // Keep the in-memory favorite when browser storage is unavailable.
      }
      return next;
    });
  };
  const move = (step: number) => {
    const next = Math.min(Math.max(active + step, 0), shown.length - 1);
    setActive(next);
    list.current?.querySelector(`[data-index="${next}"]`)?.scrollIntoView({ block: "nearest" });
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if ((event.metaKey || event.ctrlKey) && /^[1-9]$/.test(event.key)) {
      event.preventDefault();
      pick(shown[Number(event.key) - 1]);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      move(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Enter") {
      event.preventDefault();
      pick(shown[active]);
    }
  };
  const current = profiles.find((profile) => profile.name === value.profile);
  const displayValue = { ...value, profile: providerProfileLabel(value.profile) };
  const label = <ChoiceLabel parts={choiceLabel(displayValue, current)} />;
  const markKey = markKeyOf(profiles, value.profile, current?.provider || "");
  // The chip wears the brand mark its rows do; the caller's glyph stays for providers without one.
  const mark = markKey ? <ProviderMark id={markKey} decorative className="size-3.5" /> : null;

  const railButton = (key: string, name: string, mark: ReactNode) => (
    <button
      key={key}
      type="button"
      aria-pressed={!searching && rail === key}
      title={name}
      aria-label={name}
      onClick={() => {
        setRail(key);
        setQuery("");
        setActive(0);
        if (!touchFirst()) search.current?.focus();
      }}
      className={cn(
        "grid size-9 shrink-0 place-items-center rounded-lg transition-colors outline-none hover:bg-foreground/[0.06] focus-visible:ring-2 focus-visible:ring-ring",
        !searching && rail === key && "bg-foreground/[0.08]",
      )}
    >
      {mark}
    </button>
  );

  const trigger = (
      <PopoverTrigger asChild>
        {row ? (
          <Button
            id={id}
            type="button"
            variant="ghost"
            size="sm"
            disabled={disabled}
            aria-label="Model"
            aria-description={choiceLabel(displayValue, current).filter(Boolean).join(" · ")}
            className={cn("w-full min-w-0 justify-start font-normal", className, open && "bg-accent text-accent-foreground")}
          >
            {mark ?? icon}
            {label}
          </Button>
        ) : (
          <Button
            id={id}
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled}
            aria-label="Model"
            className={cn("w-full min-w-0 shrink justify-between font-normal", className)}
          >
            {mark}
            {label}
            <ArrowDownFilled className="size-4 shrink-0 opacity-50" />
          </Button>
        )}
      </PopoverTrigger>
  );

  return (
    <Popover open={open} onOpenChange={toggle}>
      {wrapTrigger ? wrapTrigger(trigger, open) : trigger}
      <PopoverContent
        align="start"
        collisionPadding={12}
        className="bg-sidebar text-sidebar-foreground flex max-h-[min(26rem,calc(100dvh-1.5rem))] w-[26rem] max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-xl p-0 shadow-2xl"
      >
        <nav aria-label="Model sources" className="bg-foreground/[0.03] flex w-12 shrink-0 flex-col items-center py-2">
          <div className="flex min-h-0 flex-1 flex-col items-center gap-1 overflow-y-auto">
            {railButton(FAVORITES, "Favorites", <Star1Filled className="size-4" />)}
            <span aria-hidden="true" className="h-1.5 shrink-0" />
            {railProfiles.map(([profile, provider]) =>
              railButton(profile, providerProfileLabel(profile), <ProfileMark profiles={profiles} profile={profile} provider={provider} className="size-5 text-[11px]" />),
            )}
          </div>
          {onManageProviders ? (
            <button type="button" aria-label="Add or manage providers" title="Add or manage providers"
              className="grid size-9 shrink-0 place-items-center rounded-lg outline-none hover:bg-foreground/[0.06] focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => { toggle(false); onManageProviders(); }}>
              <Setting2Filled className="size-4" aria-hidden="true" />
            </button>
          ) : null}
        </nav>
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <label className="bg-foreground/[0.05] m-2 flex h-9 pointer-coarse:h-11 shrink-0 items-center gap-2 rounded-lg px-2.5 focus-within:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),transparent)]">
            <SearchNormal1Filled className="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
            <input
              ref={search}
              autoFocus={!touchFirst()}
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActive(0);
              }}
              onKeyDown={onKeyDown}
              placeholder="Search Models…"
              aria-label="Search models"
              role="combobox"
              aria-expanded={open}
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={shown[active] ? `${listId}-${active}` : undefined}
              className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-sm outline-none"
            />
          </label>
          {/* Load notes: same inset as the search text, a full line of air before the list. */}
          {loaded === null ? (
            <p role="status" className={STATUS}>
              <span>{failed ? "The full model list did not load." : "Loading models…"}</span>
              {failed ? (
                <Button type="button" variant="ghost" size="xs" onClick={retry} className="-my-1 shrink-0">
                  Retry
                </Button>
              ) : null}
            </p>
          ) : null}
          {loaded !== null && addedDiscovering.length > 0 ? (
            <p role="status" className={STATUS}>
              <span>Loading more model options: {addedDiscovering.join(", ")}…</span>
            </p>
          ) : null}
          {loaded !== null && addedIncomplete.length > 0 ? (
            <p role="status" className={STATUS}>
              <span>Some model options did not load: {addedIncomplete.join(", ")}.</span>
              <Button type="button" variant="ghost" size="xs" onClick={retry} className="-my-1 shrink-0">
                Retry
              </Button>
            </p>
          ) : null}
          <div ref={list} id={listId} role="listbox" aria-label="Models" className="max-h-80 min-h-0 flex-1 overflow-y-auto px-1.5 pb-1.5">
            {shownGroups.map(([profile, entries]) => (
              <div key={profile} role="group" aria-label={providerProfileLabel(profile)}>
                {entries.map(({ choice, index }) => {
                  const isCurrent = sameChoice(choice, value);
                  const isFavorite = favorites.has(keyOf(choice));
                  const name = choice.model || "Default Model";
                  return (
                    <div
                      key={keyOf(choice)}
                      id={`${listId}-${index}`}
                      role="option"
                      aria-label={name}
                      aria-selected={isCurrent}
                      aria-current={isCurrent || undefined}
                      data-index={index}
                      onMouseEnter={() => setActive(index)}
                      onClick={() => pick(choice)}
                      className={cn(
                        "group flex min-w-0 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2",
                        index === active && "bg-accent text-accent-foreground",
                      )}
                    >
                      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                        <span className="flex min-w-0 items-center text-[13px]">
                          <span className={cn("truncate", isCurrent && "font-medium")}>{name}</span>
                          {choice.effort ? <span className="text-muted-foreground shrink-0 whitespace-pre"> · {choice.effort}</span> : null}
                          {/* The star rides beside the name: shown on hover, on the keyboard row, on touch, and always once starred. */}
                          <button
                            type="button"
                            aria-pressed={isFavorite}
                            aria-label={`${isFavorite ? "Remove" : "Add"} ${name} ${isFavorite ? "from" : "to"} Favorites`}
                            title={isFavorite ? "Remove from Favorites" : "Add to Favorites"}
                            onClick={(event) => {
                              event.stopPropagation();
                              star(choice);
                            }}
                            className={cn(
                              "text-muted-foreground hover:text-foreground ml-1 grid size-5 shrink-0 place-items-center rounded outline-none transition-opacity focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:opacity-100",
                              isFavorite || index === active ? "opacity-100" : "opacity-0 group-hover:opacity-100",
                            )}
                          >
                            <Star1Filled className={cn("size-3", isFavorite && "fill-current text-foreground")} />
                          </button>
                        </span>
                        <span className="text-muted-foreground flex min-w-0 items-center gap-1.5 text-[11px]">
                          <ProfileMark profiles={profiles} profile={choice.profile} provider={choice.provider} className="size-3.5 text-[9px]" />
                          <span className="truncate">{providerProfileLabel(choice.profile)}</span>
                        </span>
                      </span>
                      {isCurrent ? (
                        <>
                          <TickCircleFilled className="text-highlight size-4 shrink-0" aria-hidden="true" />
                          <span className="sr-only">, current</span>
                        </>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ))}
            {!shown.length && loaded !== null ? (
              <p className="text-muted-foreground px-2.5 py-2 text-xs">
                {searching ? "No model matches." : rail === FAVORITES ? "No favorites yet. Star a model to keep it here." : "No models for this profile."}
              </p>
            ) : null}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  );
}
