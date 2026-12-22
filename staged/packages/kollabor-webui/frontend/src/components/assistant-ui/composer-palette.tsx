"use client";

import type {
  Unstable_DirectiveFormatter,
  Unstable_TriggerAdapter,
  Unstable_TriggerItem,
} from "@assistant-ui/core";
import {
  ComposerPrimitive,
  unstable_useTriggerPopoverScopeContext,
} from "@assistant-ui/react";
import { GhostFilled, CommandFilled, ArrowRight3Filled, VolumeHighFilled, SearchNormal1Filled } from "@aliimam/icons";
import { Fragment, useEffect, useMemo, type FC } from "react";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { cn } from "@/lib/utils";

export type ComposerPaletteItem = {
  id: string;
  label: string;
  description?: string;
  type: "command" | "agent";
  searchText?: string;
  secondary?: string;
  status?: string;
  icon?: "command" | "agent" | "broadcast";
  insertText?: string;
  commandPath?: string;
  category?: string;
  parentId?: string;
  subcommand?: string;
  aliases?: readonly string[];
  strictArgSlot?: boolean;
  depth?: number;
  args?: string;
};

type TriggerMatch = {
  readonly query: string;
  readonly offset: number;
  readonly endOffset: number;
};

export function paletteItemClassName(depth: number): string {
  return cn(
    "data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground group flex w-full min-w-0 overflow-hidden items-center gap-2.5 text-left transition-colors hover:bg-accent/70 pointer-coarse:min-h-11 any-pointer-coarse:min-h-11",
    depth > 0
      ? "ml-2 rounded-md py-1.5 pl-2 pr-2 sm:ml-6"
      : "rounded-lg px-2.5 py-1.5",
  );
}

type ComposerPaletteProps = {
  char: "/" | "@";
  items: readonly ComposerPaletteItem[];
  title: string;
  emptyMessage: string;
  emptyHint: string;
  isLoading?: boolean;
  /** Runs right after a selected item's text lands in the composer. */
  onInserted?: ((item: Unstable_TriggerItem) => void) | undefined;
};

/**
 * Shared trigger palette for slash commands and agent mentions.
 *
 * The trigger primitive owns cursor-aware detection, filtering, keyboard
 * navigation, ARIA state, and replacing the active token. This component only
 * supplies the catalog and visual treatment, so another trigger can reuse the
 * same interaction contract without another bespoke composer.
 */
export const ComposerPalette: FC<ComposerPaletteProps> = ({
  char,
  items,
  title,
  emptyMessage,
  emptyHint,
  isLoading = false,
  onInserted,
}) => {
  const triggerItems = useMemo<readonly Unstable_TriggerItem[]>(
    () =>
      items.map((item) => ({
        id: item.id,
        type: item.type,
        label: item.label,
        ...(item.description ? { description: item.description } : {}),
        metadata: {
          ...(item.searchText ? { searchText: item.searchText } : {}),
          ...(item.secondary ? { secondary: item.secondary } : {}),
          ...(item.status ? { status: item.status } : {}),
          ...(item.insertText ? { insertText: item.insertText } : {}),
          ...(item.commandPath ? { commandPath: item.commandPath } : {}),
          ...(item.category ? { category: item.category } : {}),
          ...(item.parentId ? { parentId: item.parentId } : {}),
          ...(item.subcommand ? { subcommand: item.subcommand } : {}),
          ...(item.aliases?.length ? { aliases: item.aliases } : {}),
          ...(item.strictArgSlot ? { strictArgSlot: true } : {}),
          ...(item.depth !== undefined ? { depth: item.depth } : {}),
          ...(item.args ? { args: item.args } : {}),
          icon: item.icon ?? item.type,
        },
      })),
    [items],
  );

  const matcher = useMemo(
    () =>
      char === "/"
        ? (text: string, triggerChar: string, cursorPosition: number) =>
            matchSlashCommand(triggerItems, text, triggerChar, cursorPosition, isLoading)
        : undefined,
    [char, triggerItems, isLoading],
  );

  const adapter = useMemo<Unstable_TriggerAdapter>(
    () => ({
      categories: () => [],
      categoryItems: () => [],
      search: (query) => {
        if (char === "/") return searchCommandItems(triggerItems, query);
        return searchTriggerItems(triggerItems, query);
      },
    }),
    [char, triggerItems],
  );

  const formatter = useMemo<Unstable_DirectiveFormatter>(
    () => ({
      // Keep the inserted value in Kollab's native input syntax. The selected
      // token remains editable, and the existing send path handles `/...` and
      // `@...` exactly as if the user had typed it themselves.
      serialize: (item) =>
        `${char}${readMetadata(item, "insertText") ?? item.id}`,
      parse: (text) => [{ kind: "text", text }],
    }),
    [char],
  );

  return (
    <ComposerPrimitive.Unstable_TriggerPopover
      char={char}
      matcher={matcher}
      adapter={adapter}
      isLoading={isLoading}
      aria-label={title}
      className="bg-popover absolute inset-x-0 bottom-full z-30 mb-2 overflow-hidden rounded-xl p-1.5 shadow-[0_10px_30px_-8px_rgba(0,0,0,0.16)] dark:shadow-[0_14px_36px_-8px_rgba(0,0,0,0.7)]"
    >
      <ComposerPrimitive.Unstable_TriggerPopover.Directive
        formatter={formatter}
        onInserted={onInserted}
      />
      <PaletteContent
        char={char}
        title={title}
        emptyMessage={emptyMessage}
        emptyHint={emptyHint}
      />
    </ComposerPrimitive.Unstable_TriggerPopover>
  );
};

const PaletteContent: FC<{
  char: "/" | "@";
  title: string;
  emptyMessage: string;
  emptyHint: string;
}> = ({ char, title, emptyMessage, emptyHint }) => {
  const scope = unstable_useTriggerPopoverScopeContext();

  useEffect(() => {
    if (!scope.open || !scope.highlightedItemId) return;

    const highlightedItem = document.getElementById(scope.highlightedItemId);
    const list = highlightedItem?.closest<HTMLElement>("[data-palette-list]");
    if (!highlightedItem || !list) return;

    // The assistant-ui primitive owns the highlight index but deliberately
    // leaves scrolling to the consumer. Adjust only this list's scrollTop so
    // arrow navigation never moves the page or the composer itself.
    const itemRect = highlightedItem.getBoundingClientRect();
    const listRect = list.getBoundingClientRect();
    if (itemRect.top < listRect.top) {
      list.scrollTop -= listRect.top - itemRect.top;
    } else if (itemRect.bottom > listRect.bottom) {
      list.scrollTop += itemRect.bottom - listRect.bottom;
    }
  }, [scope.highlightedItemId, scope.open]);

  // TriggerPopover intentionally renders its children in place while closed
  // so the Directive can register. Keep the visual catalog out of that closed
  // branch; otherwise the palette header leaks above the composer.
  if (!scope.open) return null;

  const parsedStage = char === "/" ? parseSlashStage(scope.query) : null;
  const isScopedStage = Boolean(parsedStage && parsedStage.stage > 1);
  const headerTitle =
    parsedStage && parsedStage.stage === 3
      ? `${title} · /${parsedStage.command} ${parsedStage.subcommand}`
      : parsedStage && parsedStage.stage === 2
        ? `${title} · /${parsedStage.command}`
        : title;
  const headerHint = isScopedStage ? "type to filter" : `${char} to search`;
  const isSkillsArgStage =
    parsedStage?.stage === 3 &&
    (parsedStage.command === "skills" ||
      parsedStage.command === "skill" ||
      parsedStage.command === "sk");
  const effectiveEmptyMessage = isSkillsArgStage
    ? parsedStage.subcommand === "unload" && !parsedStage.argQuery
      ? "No skills currently loaded"
      : parsedStage.argQuery
        ? "No matching skills"
        : "No skills available to load"
    : emptyMessage;
  const effectiveEmptyHint = isSkillsArgStage
    ? parsedStage.subcommand === "unload" && !parsedStage.argQuery
      ? "Use /skills load to activate a skill first."
      : "Try another skill name or press Esc to close."
    : emptyHint;

  return (
    <>
      <div className="text-muted-foreground flex items-center justify-between px-2.5 py-1.5 text-[0.6875rem] font-medium tracking-[0.08em] uppercase">
        <span className="truncate">{headerTitle}</span>
        <span className="text-muted-foreground shrink-0 font-mono text-[0.625rem] normal-case tracking-normal">
          {headerHint}
        </span>
      </div>
      <ComposerPrimitive.Unstable_TriggerPopoverItems
        data-palette-list="true"
        className="max-h-[min(22rem,45vh)] overflow-y-auto overscroll-contain pb-1 pr-0.5"
      >
        {(visibleItems) =>
          visibleItems.length === 0 ? (
            scope.isLoading ? (
              <div className="text-muted-foreground flex items-center gap-2.5 px-3 py-4 text-xs">
                <MetaballLoader size={14} aria-hidden="true" />
                <span>Loading options…</span>
              </div>
            ) : (
              <div className="text-muted-foreground flex items-center gap-3 px-3 py-5 text-sm">
                <SearchNormal1Filled className="size-4 shrink-0 opacity-60" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="text-foreground/80 font-medium">{effectiveEmptyMessage}</p>
                  <p className="mt-0.5 text-xs">{effectiveEmptyHint}</p>
                </div>
              </div>
            )
          ) : (
            (() => {
              let lastCategory: string | undefined;
              return visibleItems.map((item) => {
                const depth = readMetadataNumber(item, "depth");
                const visualDepth = isScopedStage ? 0 : depth;
                const category = readMetadata(item, "category");
                const showCategory =
                  char === "/" &&
                  !isScopedStage &&
                  depth === 0 &&
                  Boolean(category) &&
                  category !== lastCategory;
                if (showCategory) lastCategory = category;

                return (
                  <Fragment key={item.id}>
                    {showCategory ? (
                      <div className="text-muted-foreground px-3 pb-1 pt-2 text-[0.625rem] font-semibold tracking-[0.16em] uppercase first:pt-1">
                        {prettyCategoryName(category!)}
                      </div>
                    ) : null}
                    <ComposerPrimitive.Unstable_TriggerPopoverItem
                      item={item}
                      className={paletteItemClassName(visualDepth)}
                    >
                      <PaletteIcon item={item} visualDepth={visualDepth} />
                      <span className="min-w-0 flex-1">
                        <span className="flex min-w-0 items-center gap-2">
                          <span
                            className={cn(
                              "truncate font-medium",
                              visualDepth > 0 ? "text-[0.8125rem]" : "text-sm",
                            )}
                          >
                            {item.label}
                          </span>
                          {item.type === "command" && !isScopedStage && depth < 2 ? (
                            <span className="text-muted-foreground min-w-0 max-w-[45%] truncate font-mono text-[0.625rem]">
                              /
                              {depth > 0
                                ? (readMetadata(item, "commandPath") ??
                                  item.id)
                                : item.id}
                            </span>
                          ) : null}
                          {readMetadata(item, "args") ? (
                            <span className="text-muted-foreground min-w-0 truncate font-mono text-[0.625rem]">
                              {readMetadata(item, "args")}
                            </span>
                          ) : null}
                        </span>
                        {item.description ? (
                          <span className="text-muted-foreground group-data-[highlighted]:text-accent-foreground/70 mt-0.5 block truncate text-xs">
                            {item.description}
                          </span>
                        ) : null}
                      </span>
                      {readMetadata(item, "secondary") ? (
                        <span className="text-muted-foreground group-data-[highlighted]:text-accent-foreground/70 hidden max-w-36 truncate text-[0.6875rem] sm:block">
                          {readMetadata(item, "secondary")}
                        </span>
                      ) : null}
                      {readMetadata(item, "status") ? (
                        <span className="flex shrink-0 items-center gap-1.5 text-[0.625rem] font-medium">
                          <span className="bg-highlight size-1.5 rounded-full" />
                          <span className="text-muted-foreground group-data-[highlighted]:text-accent-foreground/70">
                            {readMetadata(item, "status")}
                          </span>
                        </span>
                      ) : null}
                    </ComposerPrimitive.Unstable_TriggerPopoverItem>
                  </Fragment>
                );
              });
            })()
          )
        }
      </ComposerPrimitive.Unstable_TriggerPopoverItems>
      <div className="text-muted-foreground bg-foreground/[0.03] mt-1 hidden items-center gap-3 rounded-lg px-2.5 py-1.5 text-[0.625rem] sm:flex">
        <span>
          <kbd className="bg-foreground/[0.06] mr-0.5 rounded px-1 font-mono">
            ↑↓
          </kbd>{" "}
          navigate
        </span>
        <span>
          <kbd className="bg-foreground/[0.06] mr-0.5 rounded px-1 font-mono">
            tab
          </kbd>
          /
          <kbd className="bg-foreground/[0.06] mr-0.5 rounded px-1 font-mono">
            ↵
          </kbd>{" "}
          select
        </span>
        <span>
          <kbd className="bg-foreground/[0.06] mr-0.5 rounded px-1 font-mono">
            esc
          </kbd>{" "}
          close
        </span>
      </div>
    </>
  );
};

const PaletteIcon: FC<{ item: Unstable_TriggerItem; visualDepth: number }> = ({
  item,
  visualDepth,
}) => {
  if (visualDepth > 0) {
    return (
      <span className="text-muted-foreground/60 flex size-6 shrink-0 items-center justify-center" aria-hidden="true">
        <ArrowRight3Filled className="size-3.5" aria-hidden="true" />
      </span>
    );
  }

  const icon = readMetadata(item, "icon");
  const Icon =
    icon === "broadcast"
      ? VolumeHighFilled
      : item.type === "agent"
        ? item.id === "broadcast"
          ? VolumeHighFilled
          : GhostFilled
        : icon === "command"
          ? CommandFilled
          : CommandFilled;

  return (
    <span
      aria-hidden="true"
      className={cn(
        "text-muted-foreground group-data-[highlighted]:text-foreground flex size-5 shrink-0 items-center justify-center",
        item.type === "agent" && icon !== "broadcast" && item.id !== "broadcast" && "text-highlight",
      )}
    >
      <Icon className="size-4" aria-hidden="true" />
    </span>
  );
};

function readMetadata(
  item: Unstable_TriggerItem,
  key: string,
): string | undefined {
  const value = item.metadata?.[key];
  return typeof value === "string" ? value : undefined;
}

function readMetadataNumber(
  item: Unstable_TriggerItem,
  key: string,
): number {
  const value = item.metadata?.[key];
  return typeof value === "number" ? value : 0;
}

function readMetadataAliases(item: Unstable_TriggerItem): readonly string[] {
  const value = item.metadata?.aliases;
  return Array.isArray(value)
    ? value.filter((entry): entry is string => typeof entry === "string")
    : [];
}

function readMetadataBoolean(item: Unstable_TriggerItem, key: string): boolean {
  return item.metadata?.[key] === true;
}

function parseSlashStage(query: string): {
  stage: 1 | 2 | 3 | 4;
  command: string;
  subcommand: string;
  argQuery: string;
  hasTrailingSpace: boolean;
} {
  const hasTrailingSpace = /\s$/.test(query);
  const tokens = query.trim().split(/\s+/).filter(Boolean);
  if (!/\s/.test(query)) {
    return {
      stage: 1,
      command: tokens[0]?.toLowerCase() ?? "",
      subcommand: "",
      argQuery: "",
      hasTrailingSpace: false,
    };
  }
  if (tokens.length === 1 && hasTrailingSpace) {
    return {
      stage: 2,
      command: tokens[0]!.toLowerCase(),
      subcommand: "",
      argQuery: "",
      hasTrailingSpace: true,
    };
  }
  if (tokens.length === 2 && !hasTrailingSpace) {
    return {
      stage: 2,
      command: tokens[0]!.toLowerCase(),
      subcommand: tokens[1]!.toLowerCase(),
      argQuery: "",
      hasTrailingSpace: false,
    };
  }
  if (tokens.length === 2 && hasTrailingSpace) {
    return {
      stage: 3,
      command: tokens[0]!.toLowerCase(),
      subcommand: tokens[1]!.toLowerCase(),
      argQuery: "",
      hasTrailingSpace: true,
    };
  }
  if (tokens.length === 3 && !hasTrailingSpace) {
    return {
      stage: 3,
      command: tokens[0]!.toLowerCase(),
      subcommand: tokens[1]!.toLowerCase(),
      argQuery: tokens[2]!.toLowerCase(),
      hasTrailingSpace: false,
    };
  }
  return {
    stage: 4,
    command: tokens[0]?.toLowerCase() ?? "",
    subcommand: tokens[1]?.toLowerCase() ?? "",
    argQuery: tokens.slice(2).join(" ").toLowerCase(),
    hasTrailingSpace,
  };
}

function resolveParentCommand(
  parents: readonly Unstable_TriggerItem[],
  token: string,
): Unstable_TriggerItem | undefined {
  const lower = token.toLowerCase();
  return parents.find(
    (item) =>
      item.id.toLowerCase() === lower ||
      readMetadataAliases(item).some((alias) => alias.toLowerCase() === lower),
  );
}

function rankByLabel(
  items: readonly Unstable_TriggerItem[],
  lower: string,
): readonly Unstable_TriggerItem[] {
  if (!lower) return items;
  const rank = (item: Unstable_TriggerItem) => {
    const label = item.label.toLowerCase();
    if (label === lower) return 0;
    if (label.startsWith(lower)) return 1;
    if (label.includes(lower)) return 2;
    return 3;
  };
  return items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => rank(a.item) - rank(b.item) || a.index - b.index)
    .map(({ item }) => item);
}

/**
 * Keep the slash palette open across spaces while completing known subcommands
 * and argument choices (e.g. `/hub status`, `/skills load <skill>`), and step
 * out of the way for free-form arguments or completed commands so Enter sends.
 */
export function matchSlashCommand(
  items: readonly Unstable_TriggerItem[],
  text: string,
  triggerChar: string,
  cursorPosition: number,
  isLoading = false,
): TriggerMatch | null {
  if (cursorPosition <= 0 || !text.startsWith(triggerChar)) return null;
  const beforeCursor = text.slice(0, cursorPosition);
  if (beforeCursor.includes("\n")) return null;
  const rawQuery = beforeCursor.slice(triggerChar.length);

  // Stage 1: before the first space (`/`, `/hub`, `/skill`).
  if (!/\s/.test(rawQuery)) {
    return { query: rawQuery, offset: 0, endOffset: cursorPosition };
  }

  // Leading space immediately after `/` (`/ hello`) is ordinary prose.
  if (/^\s/.test(rawQuery)) return null;

  const parsed = parseSlashStage(rawQuery);
  if (parsed.stage === 4) return null;

  const parents = items.filter((item) => readMetadataNumber(item, "depth") === 0);
  const parent = resolveParentCommand(parents, parsed.command);
  if (!parent) return null;

  const subcommands = items.filter(
    (item) =>
      readMetadataNumber(item, "depth") === 1 &&
      readMetadata(item, "parentId") === parent.id,
  );
  if (subcommands.length === 0) return null;

  if (parsed.stage === 2) {
    if (!parsed.subcommand) {
      return { query: rawQuery, offset: 0, endOffset: cursorPosition };
    }
    const matchingSubs = subcommands.filter((item) =>
      matchesTriggerItem(item, parsed.subcommand),
    );
    return matchingSubs.length > 0
      ? { query: rawQuery, offset: 0, endOffset: cursorPosition }
      : null;
  }

  // Stage 3: `/command subcommand <arg>`
  const matchedSub = subcommands.find(
    (item) => item.label.toLowerCase() === parsed.subcommand,
  );
  if (!matchedSub) return null;

  const argChoices = items.filter(
    (item) =>
      readMetadataNumber(item, "depth") === 2 &&
      readMetadata(item, "parentId") === parent.id &&
      readMetadata(item, "subcommand")?.toLowerCase() === parsed.subcommand,
  );
  const strictSlot = readMetadataBoolean(matchedSub, "strictArgSlot");
  if (isLoading && strictSlot) {
    return { query: rawQuery, offset: 0, endOffset: cursorPosition };
  }
  if (argChoices.length === 0) {
    return strictSlot
      ? { query: rawQuery, offset: 0, endOffset: cursorPosition }
      : null;
  }
  if (!parsed.argQuery) {
    return { query: rawQuery, offset: 0, endOffset: cursorPosition };
  }
  const matchingArgs = argChoices.filter((item) =>
    matchesTriggerItem(item, parsed.argQuery),
  );
  return matchingArgs.length > 0 || strictSlot
    ? { query: rawQuery, offset: 0, endOffset: cursorPosition }
    : null;
}

function prettyCategoryName(category: string): string {
  return category
    .replace(/[-_]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

function searchTriggerItems(
  items: readonly Unstable_TriggerItem[],
  query: string,
): readonly Unstable_TriggerItem[] {
  const lower = query.trim().toLowerCase();
  if (!lower) return items;
  return items.filter((item) => matchesTriggerItem(item, lower));
}

/**
 * Mirror the terminal command menu's useful hierarchy in a single search
 * result: a matching parent stays visible, and its named subcommands appear
 * immediately below it. Once a space is typed after a command or subcommand,
 * narrow the menu directly to the next argument level (subcommands or choices).
 */
export function searchCommandItems(
  items: readonly Unstable_TriggerItem[],
  query: string,
): readonly Unstable_TriggerItem[] {
  const parents = items.filter((item) => readMetadataNumber(item, "depth") === 0);
  const children = items.filter((item) => readMetadataNumber(item, "depth") === 1);
  const argChoices = items.filter((item) => readMetadataNumber(item, "depth") === 2);

  const normalized = query.trim().toLowerCase();
  if (!normalized) return parents;

  const parsed = parseSlashStage(query);
  if (parsed.stage === 2) {
    const parent = resolveParentCommand(parents, parsed.command);
    if (!parent) return [];
    const scoped = children.filter(
      (child) => readMetadata(child, "parentId") === parent.id,
    );
    if (!parsed.subcommand) return scoped;
    return rankByLabel(
      scoped.filter((child) => matchesTriggerItem(child, parsed.subcommand)),
      parsed.subcommand,
    );
  }

  if (parsed.stage === 3) {
    const parent = resolveParentCommand(parents, parsed.command);
    if (!parent) return [];
    const scoped = argChoices.filter(
      (choice) =>
        readMetadata(choice, "parentId") === parent.id &&
        readMetadata(choice, "subcommand")?.toLowerCase() === parsed.subcommand,
    );
    if (!parsed.argQuery) return scoped;
    return rankByLabel(
      scoped.filter((choice) => matchesTriggerItem(choice, parsed.argQuery)),
      parsed.argQuery,
    );
  }

  const parentQuery = normalized;
  const matchingParents = parents.filter((item) =>
    matchesTriggerItem(item, normalized),
  );
  const parentIds = new Set(matchingParents.map((item) => item.id));
  const matchingChildren = children.filter((item) => {
    const parentId = readMetadata(item, "parentId");
    if (!parentId) return false;
    return matchesTriggerItem(item, normalized) || parentIds.has(parentId);
  });
  for (const child of matchingChildren) {
    const parentId = readMetadata(child, "parentId");
    if (parentId) parentIds.add(parentId);
  }

  const matchingChildIds = new Set(matchingChildren.map((item) => item.id));
  // Name matches first: the first row is what Enter selects, and a typed
  // `/config` must not land on `/agent` just because its description says
  // "configurations". Children stay directly under their parent.
  const rank = (item: Unstable_TriggerItem) => {
    const name = item.id.toLowerCase();
    if (name === parentQuery) return 0;
    if (readMetadataAliases(item).some((alias) => alias.toLowerCase() === parentQuery)) return 0;
    if (name.startsWith(parentQuery)) return 1;
    const aliases = readMetadata(item, "secondary")?.toLowerCase() ?? "";
    return name.includes(parentQuery) || aliases.includes(parentQuery) ? 2 : 3;
  };
  return parents
    .filter((item) => parentIds.has(item.id))
    .map((item, index) => ({ item, index }))
    .sort((a, b) => rank(a.item) - rank(b.item) || a.index - b.index)
    .flatMap(({ item }) => [
      item,
      ...children.filter(
        (child) =>
          readMetadata(child, "parentId") === item.id &&
          matchingChildIds.has(child.id),
      ),
    ]);
}

function matchesTriggerItem(
  item: Unstable_TriggerItem,
  lower: string,
): boolean {
  const metadataSearch = item.metadata?.searchText;
  const searchText =
    typeof metadataSearch === "string" ? metadataSearch : "";
  return [item.id, item.label, item.description, searchText]
    .filter(Boolean)
    .some((value) => value!.toLowerCase().includes(lower));
}
