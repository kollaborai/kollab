import { MetaballLoader } from "@/components/ui/metaball-loader";
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ChangeEvent, type FocusEvent, type ReactNode } from "react";
import { BrushFilled, DangerFilled, ShuffleFilled, RefreshFilled, RotateLeftFilled } from "@aliimam/icons";
import { RadioGroup } from "radix-ui";
import type { AgentPoolEntry, AvatarSpec, GemAppearance, GemLook, LookColor } from "@/api";
import { appearanceErrorText } from "@/api";
import { Avatar } from "@/components/agents/Avatar";
import { isGemAvatar } from "@/components/agents/avatar-model";
import { isMascotPartCompatible, mascotName, resolveMascotSelection, useMascotCatalog, type MascotCatalogSnapshot } from "@/components/agents/mascot-catalog";
import { WORKING_ACTIVITIES } from "@/components/mascots/activity";
import { titleCase } from "@/components/panels/panel-model";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { HoverHelp } from "@/components/ui/hover-help";
import { Slider } from "@/components/ui/slider";
import { moveFocusAtOnce, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { agentName } from "@/utils/session-display";
import { GemAvatar } from "./GemAvatar";
import { GEM_PAD } from "./gem-engine";
import {
  EVERYDAY_FACES,
  EVERYDAY_HATS,
  randomCoat,
  GEM_LOOK_VOCABULARY,
  GEM_SWATCHES,
  GemAppearancePreview,
  useGemAppearance,
  useLookKey,
} from "./gem-appearance";
import {
  AURAS,
  COAT_KNOBS,
  EYE_STYLES,
  FUR_STYLES,
  HAIR_COLORS,
  HAIR_STYLES,
  HAT_STYLES,
  SEASONS,
  SPARKLES,
  type Activity,
  type CoatKnobs,
  type EyeStyle,
} from "./gem-face";
import { FUR_COATS, HAIR_COATS, type CoatStyle } from "./gem-fur";
import { draftAfterConflict, draftAfterSave, gemHatPick, resolveGemLook, withLook } from "./gem-look";
import { GEM_CUTS, gemSpec, isPoolGem, type GemCut } from "./gem-specs";

type Rgb = [number, number, number];

const STAGE_ACTIVITIES: Activity[] = ["idle", "thinking", "typing", "speaking", "dance", "error", "dreaming"];
function characterStageActivities(character: Record<string, unknown>) {
  const visual = character.visual;
  if (!isRecord(visual) || !isRecord(visual.activities)) return [];
  const activities = visual.activities;
  // Working plays only as the fallback for an unmapped typing, reading, searching, messaging or tasking. With all
  // five mapped no agent state reaches it, so the preview gets no Working button either.
  const workingValue = [...WORKING_ACTIVITIES].find((activity) => activities[activity] === undefined);
  return (["idle", "thinking", "working", ...WORKING_ACTIVITIES, "speaking", "dance", "error", "dreaming", "waiting", "booting", "offline"] as const)
    .flatMap((option) => {
      const value = option === "working" ? workingValue : option;
      return activities[option] !== undefined && value ? [{ key: option, value, label: titleCase(option) }] : [];
    });
}

const HAT_GROUPS = [...new Set(HAT_STYLES.map((hat) => hat.group))].sort(
  (a, b) => SEASONS.findIndex((season) => season.label === a) - SEASONS.findIndex((season) => season.label === b),
);
const SCROLL_TAB = "any-pointer-coarse:min-h-[44px] any-pointer-coarse:min-w-[44px] h-auto flex-none self-stretch px-1.5 focus-visible:ring-inset";

const toHex = (rgb: readonly number[]) =>
  `#${rgb.map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
const fromHex = (hex: string): Rgb => [
  parseInt(hex.slice(1, 3), 16),
  parseInt(hex.slice(3, 5), 16),
  parseInt(hex.slice(5, 7), 16),
];
const sameColor = (a?: readonly number[], b?: readonly number[]) =>
  Boolean(a && b && a.length === b.length && a.every((channel, i) => channel === b[i]));

function useScrollRegion() {
  const ref = useRef<HTMLDivElement>(null);
  const [scrollable, setScrollable] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => setScrollable(element.scrollHeight > element.clientHeight + 1);
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    for (const child of element.children) observer.observe(child);
    measure();
    return () => observer.disconnect();
  }, []);
  return { ref, scrollable };
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "border-b-2 px-1.5 pt-1 pb-0.5 text-xs transition-colors",
        active ? "border-highlight text-foreground" : "text-muted-foreground hover:text-foreground border-transparent",
      )}
    >
      {children}
    </button>
  );
}

/**
 * One agent's Appearance settings. The embedded editor does not open another dialog.
 */
export type StudioFocus = {
  gem: string;
  /** Where that agent runs (its folder, or its device): the look is that agent's alone. */
  where?: string | null;
  folder?: string | null;
  tab?: "eyes" | "hat" | "color";
};

/**
 * Dress the gems over the random look each was born with: eyes, hat and color
 * per gem, and the season for all, on a live stage. Edits a draft; Save writes
 * it to the engine (GET/PUT /agents/appearance) and every gem in the app
 * follows. Born looks are the engine's: Reset goes back to one. With `focus`
 * it dresses that one gem: no gem list and no season.
 */
export function GemStudio({
  open,
  onOpenChange,
  agents,
  focus = null,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  agents: readonly AgentPoolEntry[];
  focus?: StudioFocus | null;
}) {
  const focused = focus ? agents.find((agent) => agent.name === focus.gem) : undefined;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn(
          "flex max-h-[min(92vh,calc(100dvh-2*var(--safe-top)))] flex-col gap-0 overflow-hidden p-0 max-sm:h-[100dvh] max-sm:max-h-none max-sm:max-w-none max-sm:rounded-none max-sm:border-0 max-sm:pt-[var(--safe-top)] max-sm:pb-[var(--safe-bottom)] max-sm:[&>button]:top-[calc(1rem+var(--safe-top))]",
          focus ? "sm:max-w-[min(54rem,calc(100%-2rem))]" : "sm:max-w-[min(66rem,calc(100%-2rem))]",
        )}
      >
        {/* Mounted per open, so each visit starts from what is saved. */}
        {/* The list dresses gems; Agent Settings dresses one agent, whatever its roster drew it as. */}
        <StudioBody
          agents={agents.filter((agent) => isGemAvatar(agent.avatar))}
          pinned={focused ?? null}
          focus={focus}
          onDone={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

/** The per-agent editor, rendered directly inside Agent Settings without a nested dialog. */
export function AgentAppearance({ agents, focus, onDone, onOpenStudio }: {
  agents: readonly AgentPoolEntry[];
  focus: StudioFocus;
  onDone: () => void;
  /** Opens the Gem Studio for every gem and the season; the footer has no icon for it. */
  onOpenStudio?: () => void;
}) {
  const pinned = agents.find((agent) => agent.name === focus.gem) ?? null;
  return <StudioBody agents={agents} pinned={pinned} focus={focus} onDone={onDone} onOpenStudio={onOpenStudio} embedded />;
}

function StudioBody({
  agents,
  pinned: pooled,
  focus,
  onDone,
  onOpenStudio,
  embedded = false,
}: {
  agents: readonly AgentPoolEntry[];
  /** The focused agent, as the pool has it when the dialog opens. */
  pinned: AgentPoolEntry | null;
  focus: StudioFocus | null;
  onDone: () => void;
  onOpenStudio?: () => void;
  embedded?: boolean;
}) {
  const studio = useGemAppearance();
  // It opens as what the agent is then: one that exits while it is open leaves the pool.
  const [pinned] = useState(pooled);
  // What the editor opened on: a save that meets a newer copy merges only what changed since then.
  const [base, setBase] = useState<GemAppearance>(() => studio?.appearance ?? {});
  const [draft, setDraft] = useState<GemAppearance>(base);
  // The draft as it is now, read when a save returns: picks can change while the save is in flight.
  const latestDraft = useRef(draft);
  useEffect(() => { latestDraft.current = draft; }, [draft]);
  const [selected, setSelected] = useState(focus?.gem ?? "");
  const [activity, setActivity] = useState<string>("idle");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<{ message: string } | null>(null);
  const { ref: headerRef, scrollable: headerScrollable } = useScrollRegion();
  const { ref: footerRef, scrollable: footerScrollable } = useScrollRegion();

  useLayoutEffect(() => {
    const footer = footerRef.current;
    if (!error || !footer) return;
    footer.scrollTop = 0;
    if (footer.scrollHeight > footer.clientHeight + 1) footer.focus({ preventScroll: true });
  }, [error, footerRef]);

  const current: AgentPoolEntry | undefined =
    pinned ?? agents.find((agent) => agent.name === selected) ?? (focus ? { name: focus.gem } : agents[0]);
  const name = current ? agentName(current.name, current.display_name) : "No Gems";
  // A chat's Properties dress that agent; the list dresses the gems of the engine's own folder.
  const where = focus?.where;
  const key = useLookKey(current?.name, where);
  const target: GemLook = (key && draft.gems?.[key]) || {};
  // Eyes and hat dress a gem only (dressGem, below).
  const rosterAvatar = pinned?.avatar;
  // Installed characters (#2631): the engine's catalog, read again each time Appearance opens.
  const catalog = useMascotCatalog();
  const refreshCatalog = catalog?.refresh;
  useEffect(() => {
    void refreshCatalog?.().catch(() => undefined);
    // Once per open: a refresh changes `refresh` itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const snapshot = catalog?.snapshot ?? null;
  const selection = snapshot && key ? resolveMascotSelection({ snapshot, appearance: draft, lookKey: key, rosterAvatar }) : null;
  const character = selection?.hostData?.character ?? null;
  const stageActivities = character
    ? characterStageActivities(character)
    : STAGE_ACTIVITIES.map((option) => ({ key: option, value: option, label: titleCase(option) }));
  const selectedActivity = stageActivities.find((option) => option.key === activity);
  const previewActivity = selectedActivity?.value ?? "idle";
  useEffect(() => {
    if (!selectedActivity) setActivity("idle");
  }, [selectedActivity]);
  const characterId = typeof character?.id === "string" ? character.id : null;
  const characterLabel = typeof character?.label === "string" ? character.label : "";
  const characterSlots = character && isRecord(character.slots) ? Object.keys(character.slots) : [];
  // A picked character that is not installed: the agent falls back to its roster look, and the Avatar tab says so.
  // Compared by id: a roster that names an installed character still draws one when the pick is gone.
  const missingCharacter = target.avatar?.kind === "mascot" && characterId !== target.avatar.id ? mascotName(target.avatar.id) : null;
  // What it shows now: the user's pick over the roster's; a pick that is not installed shows the roster's.
  const dressGem = isGemAvatar(missingCharacter ? rosterAvatar : (target.avatar ?? rosterAvatar));
  // The tabs this look has, in the order they show. A pick or a gem switch that removes the open tab opens the first.
  const tabs = [
    ...(focus ? ["avatar"] : []),
    ...(dressGem ? ["shape", "eyes", "hair", "hat", "aura"] : []),
    ...characterSlots.map((slot) => `slot-${slot}`),
    ...(character ? [] : ["color"]),
  ];
  const [tab, setTab] = useState<string>(focus?.tab ?? (focus && !dressGem ? "avatar" : "eyes"));
  const shownTab = tabs.includes(tab) ? tab : tabs[0];
  // Characters can have fewer controls than gems; keep the gem's stage height.
  const stageRef = useRef<HTMLElement>(null);
  const [stageHeight, setStageHeight] = useState<number>();
  const setPart = (slot: string, id: string | null) => {
    if (!characterId) return;
    const parts = target.partsByCharacter ?? {};
    set({ partsByCharacter: { ...parts, [characterId]: { ...parts[characterId], [slot]: id } } });
  };
  // Installed gem hats (#2632) save as the built-in gem's headwear part; one replaces the built-in hat.
  const gemHats = selection?.avatar.kind === "gem" ? (selection.compatibleParts.headwear ?? []) : [];
  const savedGemHat = selection?.avatar.kind === "gem" ? selection.parts.headwear : undefined;
  // A saved hat that is gone or no longer fits draws nothing: the chips show the built-in hat drawn instead.
  const gemHat = savedGemHat?.status === "selected" ? savedGemHat.id : null;
  const goneGemHat = savedGemHat?.status === "missing" || savedGemHat?.status === "incompatible" ? savedGemHat : null;
  const pickHat = (patch: Partial<GemLook>, installed: string | null) => set(gemHatPick(target, patch, installed));
  const born = resolveGemLook({ born: draft.born, crew: draft.crew }, key, GEM_LOOK_VOCABULARY);
  const bornHat = HAT_STYLES.find((hat) => hat.id === born.bornHat)?.label;
  const baseColor = current?.color ?? (isPoolGem(current?.name) ? undefined : born.bornColor);
  const set = (patch: Partial<GemLook>) => {
    if (key) setDraft((prev) => withLook(prev, key, patch));
  };
  const pick = (pool: readonly string[]) => pool[Math.floor(Math.random() * pool.length)];
  const season = draft.season ?? "auto";
  const phone = useIsMobile();
  const compact = useIsMobile(640);
  const compactStage = useIsMobile(1024);
  const previewSize = compact ? 96 : phone ? 120 : compactStage ? 100 : 150;
  const revealFocused = (event: FocusEvent<HTMLDivElement>) => {
    if (event.target instanceof HTMLElement) event.target.scrollIntoView({ block: "nearest", inline: "nearest" });
  };

  const save = async () => {
    if (!studio) return;
    setSaving(true);
    setError(null);
    try {
      const result = await studio.saveDraft(base, draft, () => {
        setDraft((previous) => ({ ...previous, revision: undefined }));
      });
      if (result.conflict) {
        setBase(result.base);
        setDraft((now) => draftAfterConflict(draft, now, result.draft));
        setError({ message: "This look changed in another window. Your picks are kept; Save again to use them." });
      } else {
        const pending = draftAfterSave(draft, latestDraft.current, result.saved);
        if (!pending) onDone();
        else {
          setBase(result.saved);
          setDraft(pending);
        }
      }
    } catch (err) {
      setError({ message: appearanceErrorText(err) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      {/* Keep the editor reachable when a large introduction and wrapped footer share a short dialog. */}
      {embedded ? null : <DialogHeader
        ref={headerRef}
        tabIndex={headerScrollable ? 0 : -1}
        role="region"
        aria-label={focus ? `${name} studio introduction` : "Gem Studio introduction"}
        className="max-h-[30vh] shrink-0 overflow-y-auto px-5 py-4 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"
      >
        <DialogTitle>{focus ? name : "Gem Studio"}</DialogTitle>
        <DialogDescription>
          {focus
            ? "Pick this agent's avatar and dress it; every browser shows the same look."
            : "Agents are born with a random look that sticks. Dress them over it; every browser shows the same gems. An agent in another folder or on another computer has its own look: open its menu in the sidebar, then Agent Settings > Appearance."}
        </DialogDescription>
      </DialogHeader>}

      <GemAppearancePreview appearance={draft}>
        <div
          className={cn(
            "flex min-h-0 flex-1 flex-col overflow-y-auto lg:grid lg:overflow-hidden",
            focus ? "lg:grid-cols-[minmax(0,1fr)_27rem]" : "lg:grid-cols-[13rem_minmax(0,1fr)_22rem]",
          )}
        >
          {focus ? null : (
            <nav
              aria-label="Gems"
              className="bg-muted/20 flex shrink-0 gap-1 overflow-x-auto p-2 lg:min-h-0 lg:flex-col lg:overflow-x-visible lg:overflow-y-auto"
            >
              {agents.map((agent) => (
                <button
                  key={agent.name}
                  type="button"
                  aria-pressed={current?.name === agent.name}
                  onClick={() => setSelected(agent.name)}
                  className={cn(
                    "flex shrink-0 items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-sm transition-colors lg:w-full",
                    current?.name === agent.name ? "bg-accent text-accent-foreground" : "hover:bg-accent/50",
                  )}
                >
                  <Avatar gem={agent.name} avatar={agent.avatar} displayName={agent.display_name} caste={agent.caste} color={agent.color} state="idle" live season="auto" size={28} />
                  <span className="flex min-w-0 flex-col leading-tight">
                    <span className="font-medium">{titleCase(agent.name)}</span>
                    <span className="text-muted-foreground text-[0.6875rem]">
                      {draft.gems?.[agent.name] ? "Custom" : titleCase(agent.caste || "")}
                    </span>
                  </span>
                </button>
              ))}
            </nav>
          )}

          <section
            ref={stageRef}
            style={character && !compactStage ? { minHeight: stageHeight } : undefined}
            className="bg-background sticky top-0 z-10 flex max-h-[40vh] min-w-0 shrink-0 flex-col items-center gap-2 overflow-y-auto px-4 py-6 sm:px-6 lg:static lg:max-h-none lg:min-h-[19rem] lg:justify-center lg:gap-4 lg:overflow-visible lg:py-10"
          >
            {current ? (
              <Avatar
                key={`${key}:${characterId ?? "look"}`}
                gem={current.name}
                avatar={rosterAvatar}
                displayName={current.display_name}
                folder={focus?.folder ?? undefined}
                where={where}
                caste={current.caste}
                color={current.color}
                state="idle"
                live
                activity={previewActivity}
                season="auto"
                follow
                animationPriority="active"
                size={previewSize}
                label={name}
              />
            ) : null}
            {/* Gems and characters draw past their box by the canvas overhang, so leave space before the name. */}
            <div className="max-w-full break-words text-center" style={{ marginTop: `${(((GEM_PAD - 1) / 2) * previewSize) / 16 - (compactStage ? 0.5 : 1)}rem` }}>
              <p className="text-lg font-semibold">{name}</p>
              <p className="text-muted-foreground text-xs">{character ? characterLabel : titleCase(current?.caste || "")}</p>
            </div>
            {stageActivities.length > 1 && (dressGem || character) ? (
              <RadioGroup.Root
                aria-label="Preview activity"
                value={selectedActivity?.key ?? "idle"}
                onValueChange={setActivity}
                onKeyDownCapture={moveFocusAtOnce}
                onFocus={revealFocused}
                orientation="horizontal"
                tabIndex={-1}
                className="any-pointer-coarse:min-h-[44px] inline-flex min-h-9 w-full min-w-0 max-w-max items-center justify-start gap-1 overflow-x-auto text-muted-foreground"
              >
                {stageActivities.map(({ key: option, label }) => (
                  <RadioGroup.Item
                    key={option}
                    value={option}
                    onFocus={() => setActivity(option)}
                    className={cn(
                      SCROLL_TAB,
                      "inline-flex items-center justify-center border-b-2 py-1 text-xs font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                      (selectedActivity?.key ?? "idle") === option ? "border-highlight text-foreground" : "border-transparent hover:text-foreground/80",
                    )}
                  >
                    {label}
                  </RadioGroup.Item>
                ))}
              </RadioGroup.Root>
            ) : null}
            {dressGem ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => pickHat({ face: pick(EVERYDAY_FACES), hat: pick(EVERYDAY_HATS), ...randomCoat() }, null)}
                disabled={!current}
              >
                <ShuffleFilled className="size-4" />
                Random Look
              </Button>
            ) : null}
          </section>

          <aside className={cn(
            "bg-muted/20 flex min-w-0 shrink-0 flex-col lg:min-h-0",
            embedded && "overflow-hidden rounded-lg",
          )}>
            {(
              <Tabs
                value={shownTab}
                onValueChange={setTab}
                className="flex min-w-0 flex-col gap-0 lg:min-h-0 lg:flex-1"
              >
                <TabsList aria-label="Look" tabIndex={-1} onFocus={revealFocused} className="any-pointer-coarse:min-h-[44px] mx-3 mt-3 h-auto min-h-9 w-auto shrink-0 justify-start overflow-x-auto">
                  {focus ? <TabsTrigger className={SCROLL_TAB} value="avatar">Avatar</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="shape">Shape</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="eyes">Eyes</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="hair">Hair</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="hat">Hat</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="aura">Aura</TabsTrigger> : null}
                  {characterSlots.map((slot) => (
                    <TabsTrigger key={slot} className={SCROLL_TAB} value={`slot-${slot}`}>
                      {SLOT_TABS[slot] ?? titleCase(slot)}
                    </TabsTrigger>
                  ))}
                  {character ? null : <TabsTrigger className={SCROLL_TAB} value="color">Color</TabsTrigger>}
                </TabsList>

                {focus && current ? (
                  <TabsContent value="avatar" className="p-3 pb-6 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pb-3">
                    <AvatarPanel
                      agent={current}
                      where={where}
                      roster={rosterAvatar}
                      picked={target.avatar}
                      color={target.color ?? baseColor}
                      onPick={(avatar) => set({ avatar })}
                      snapshot={snapshot}
                      character={characterId}
                      missing={missingCharacter}
                      loadPoster={catalog ? (entry) => catalog.loadAsset(entry, "poster") : undefined}
                      onCharacter={(id) => {
                        if (!character && !compactStage) setStageHeight(stageRef.current?.offsetHeight);
                        set({ avatar: { kind: "mascot", id } });
                      }}
                    />
                  </TabsContent>
                ) : null}

                {character && snapshot && selection
                  ? characterSlots.map((slot) => {
                      const pickedPart = selection.parts[slot];
                      const fitting = selection.compatibleParts[slot] ?? [];
                      const fittingIds = new Set(fitting.map((part) => part.id));
                      const misfits = snapshot.items
                        .map((item) => item.manifest)
                        .filter((part) => part.kind === "part" && part.slot === slot && !fittingIds.has(part.id));
                      return (
                        <TabsContent key={slot} value={`slot-${slot}`} className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                          <div className="flex flex-col gap-3">
                            {pickedPart?.status === "missing" || pickedPart?.status === "incompatible" ? (
                              <GoneNotice>
                                {pickedPart.status === "missing"
                                  ? `${mascotName(pickedPart.id)} isn't installed on this computer`
                                  : `${partName(snapshot, pickedPart.id)} no longer fits ${characterLabel}`}
                                , so {characterLabel} shows no {(SLOT_TABS[slot] ?? slot).toLowerCase()}. Pick another one or None.
                              </GoneNotice>
                            ) : null}
                            <div className="flex flex-wrap gap-1.5">
                              {/* A saved part that is gone or no longer fits is not None: saving keeps it, and it returns if reinstalled. */}
                              <Chip active={!pickedPart || ["default", "none", "invalid"].includes(pickedPart.status)} onClick={() => setPart(slot, null)}>
                                None
                              </Chip>
                            </div>
                            <div className="flex flex-col gap-1.5">
                              <p className="text-muted-foreground text-[0.6875rem] font-medium">Installed</p>
                              {fitting.length ? (
                                <div className="flex flex-wrap gap-1.5">
                                  {fitting.map((part) => (
                                    <Chip
                                      key={String(part.id)}
                                      active={pickedPart?.status === "selected" && pickedPart.id === part.id}
                                      onClick={() => setPart(slot, String(part.id))}
                                    >
                                      {String(part.label)}
                                    </Chip>
                                  ))}
                                </div>
                              ) : (
                                <p className="text-muted-foreground text-xs">
                                  No installed {(SLOT_TABS[slot] ?? slot).toLowerCase()} fits {characterLabel} yet.
                                </p>
                              )}
                              {misfits.map((part) => (
                                <p key={String(part.id)} className="text-muted-foreground text-[0.6875rem]">
                                  {String(part.label)} fits {fitsLabel(snapshot, part)} only.
                                </p>
                              ))}
                            </div>
                          </div>
                        </TabsContent>
                      );
                    })
                  : null}


                <TabsContent value="shape" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                  {current ? (
                    <div className="grid grid-cols-3 gap-2 sm:grid-cols-6 lg:grid-cols-3">
                      <ShapeTile
                        active={!target.cut}
                        onClick={() => set({ cut: undefined })}
                        label="Born"
                        agent={current}
                        where={where}
                        cut={gemSpec(current.name, current.caste).cut}
                      />
                      {GEM_CUTS.map((cut) => (
                        <ShapeTile
                          key={cut}
                          active={target.cut === cut}
                          onClick={() => set({ cut })}
                          label={titleCase(cut)}
                          agent={current}
                          where={where}
                          cut={cut}
                        />
                      ))}
                    </div>
                  ) : null}
                </TabsContent>

                <TabsContent value="eyes" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                  <div className="grid grid-cols-3 gap-2 sm:grid-cols-6 lg:grid-cols-3">
                    {current ? (
                      <EyeTile
                        active={!target.face}
                        onClick={() => set({ face: undefined })}
                        label="Born"
                        agent={current}
                        where={where}
                        face={(born.face ?? "pill") as EyeStyle}
                      />
                    ) : null}
                    {current
                      ? EYE_STYLES.map((style) => (
                          <EyeTile
                            key={style.id}
                            active={target.face === style.id}
                            onClick={() => set({ face: style.id })}
                            label={style.label}
                            agent={current}
                            where={where}
                            face={style.id}
                          />
                        ))
                      : null}
                  </div>
                </TabsContent>

                <TabsContent value="hat" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                  <div className="flex flex-col gap-3">
                    {goneGemHat && snapshot ? (
                      <GoneNotice>
                        {goneGemHat.status === "missing"
                          ? `${mascotName(goneGemHat.id)} isn't installed on this computer`
                          : `${partName(snapshot, goneGemHat.id)} no longer fits ${name}`}
                        , so {name} wears the hat picked below. Pick another one.
                      </GoneNotice>
                    ) : null}
                    <div className="flex flex-col gap-1.5">
                      <p className="text-muted-foreground text-[0.6875rem] font-medium">Hat selection</p>
                      <div className="flex flex-wrap gap-1.5">
                        <Chip active={!gemHat && !target.hat} onClick={() => pickHat({ hat: undefined }, null)}>
                          Born
                        </Chip>
                        <Chip active={!gemHat && target.hat === "auto"} onClick={() => pickHat({ hat: "auto" }, null)}>
                          Auto
                        </Chip>
                      </div>
                    </div>
                    <p className="text-muted-foreground text-[0.6875rem]">
                      Born hat: {bornHat ?? "None"}. Seasonal costumes cover it; Auto picks a hat for its kind.
                    </p>
                    {HAT_GROUPS.map((group) => (
                      <div key={group} className="flex flex-col gap-1.5">
                        <p className="text-muted-foreground text-[0.6875rem] font-medium">{group}</p>
                        <div className="flex flex-wrap gap-1.5">
                          {HAT_STYLES.filter((hat) => hat.group === group).map((hat) => (
                            <Chip key={hat.id} active={!gemHat && target.hat === hat.id} onClick={() => pickHat({ hat: hat.id }, null)}>
                              {hat.label}
                            </Chip>
                          ))}
                        </div>
                      </div>
                    ))}
                    {gemHats.length ? (
                      <div className="flex flex-col gap-1.5">
                        <p className="text-muted-foreground text-[0.6875rem] font-medium">Installed</p>
                        <div className="flex flex-wrap gap-1.5">
                          {gemHats.map((part) => (
                            <Chip key={String(part.id)} active={gemHat === part.id} onClick={() => pickHat({}, String(part.id))}>
                              {String(part.label)}
                            </Chip>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                </TabsContent>

                <TabsContent value="hair" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                  <div className="flex flex-col gap-4">
                    <CoatPicker
                      title="Hair"
                      styles={HAIR_STYLES}
                      coats={HAIR_COATS}
                      picked={target.hair}
                      born={born.hair}
                      onPick={(hair) => set({ hair, hairKnobs: undefined })}
                      knobs={target.hairKnobs}
                      onKnobs={(hairKnobs) => set({ hairKnobs })}
                      color={target.hairColor ?? born.hairColor}
                      onColor={(hairColor) => set({ hairColor })}
                      gem={target.color ?? baseColor ?? [128, 128, 128]}
                    />
                    <CoatPicker
                      title="Fur"
                      styles={FUR_STYLES}
                      coats={FUR_COATS}
                      picked={target.fur}
                      born={born.fur}
                      onPick={(fur) => set({ fur, furKnobs: undefined })}
                      knobs={target.furKnobs}
                      onKnobs={(furKnobs) => set({ furKnobs })}
                      color={target.furColor ?? born.furColor}
                      onColor={(furColor) => set({ furColor })}
                      gem={target.color ?? baseColor ?? [128, 128, 128]}
                    />
                    <p className="text-muted-foreground text-[0.6875rem]">
                      A hat sits snug on the head over the hair. Gem keeps the coat in the body's color. Picking a style starts its details over.
                    </p>
                  </div>
                </TabsContent>

                <TabsContent value="aura" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                  <div className="flex flex-col gap-4">
                    <div className="flex flex-col gap-1.5">
                      <p className="text-muted-foreground text-[0.6875rem] font-medium">Auras</p>
                      <div className="flex flex-wrap gap-1.5">
                        {AURAS.map((aura) => {
                          const on = target.auras?.includes(aura.id) ?? false;
                          const others = (target.auras ?? []).filter((id) => id !== aura.id);
                          return (
                            <Chip key={aura.id} active={on} onClick={() => set({ auras: on ? (others.length ? others : undefined) : [...others, aura.id] })}>
                              {aura.label}
                            </Chip>
                          );
                        })}
                      </div>
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <p className="text-muted-foreground text-[0.6875rem] font-medium">Sparkles</p>
                      <div className="flex flex-wrap gap-1.5">
                        <Chip active={!target.sparkles} onClick={() => set({ sparkles: undefined })}>
                          Auto
                        </Chip>
                        {SPARKLES.map((amount) => (
                          <Chip key={amount.id} active={target.sparkles === amount.id} onClick={() => set({ sparkles: amount.id })}>
                            {amount.label}
                          </Chip>
                        ))}
                      </div>
                    </div>
                    <ColorRow
                      label="Aura Color"
                      value={target.auraColor ?? "gem"}
                      gem={target.color ?? baseColor ?? [128, 128, 128]}
                      onPick={(auraColor) => set({ auraColor })}
                    />
                    <p className="text-muted-foreground text-[0.6875rem]">
                      Quiet while idle, stronger while it works, gone while offline. Auto sparkles as gems always have.
                    </p>
                  </div>
                </TabsContent>

                <TabsContent value="color" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                  {current ? (
                    <div className="flex flex-col gap-3">
                      <div className="grid grid-cols-6 gap-2">
                        <Swatch
                          active={!target.color}
                          rgb={baseColor ?? [128, 128, 128]}
                          label={current.color ? (dressGem ? "Pool Color" : "Roster Color") : "Born Color"}
                          onClick={() => set({ color: undefined })}
                          ring
                        />
                        {GEM_SWATCHES.map((rgb) => (
                          <Swatch
                            key={rgb.join(",")}
                            active={sameColor(target.color, rgb)}
                            rgb={rgb}
                            label={toHex(rgb)}
                            onClick={() => set({ color: rgb })}
                          />
                        ))}
                      </div>
                      <label className="text-muted-foreground flex items-center gap-2 text-xs">
                        <input
                          type="color"
                          aria-label="Custom Color"
                          value={toHex(target.color ?? baseColor ?? [128, 128, 128])}
                          onChange={(event) => set({ color: fromHex(event.target.value) })}
                          className="size-8 cursor-pointer rounded-md bg-muted/60 p-0.5"
                        />
                        Custom
                      </label>
                      <p className="text-muted-foreground text-[0.6875rem]">
                        The ringed swatch is {name}'s {current.color ? (dressGem ? "pool" : "roster") : "born"} color.
                      </p>
                    </div>
                  ) : null}
                </TabsContent>
              </Tabs>
            )}

            {focus ? null : (
              <div className="bg-muted/30 shrink-0 p-3">
                <p className="text-muted-foreground mb-2 text-[0.6875rem] font-medium">Season · All Gems</p>
                <div className="flex flex-wrap gap-1.5">
                  <Chip active={season === "auto"} onClick={() => setDraft((prev) => ({ ...prev, season: "auto" }))}>
                    Auto
                  </Chip>
                  {SEASONS.map((option) => (
                    <Chip
                      key={option.id}
                      active={season === option.id}
                      onClick={() => setDraft((prev) => ({ ...prev, season: option.id }))}
                    >
                      {option.label}
                    </Chip>
                  ))}
                </div>
                <p className="text-muted-foreground mt-2 text-[0.6875rem]">
                  Auto: the holiday in season ({SEASONS.filter((s) => s.id !== "none").map((s) => s.label).join(", ")}).
                </p>
              </div>
            )}
          </aside>
        </div>
      </GemAppearancePreview>

      <DialogFooter
        ref={footerRef}
        tabIndex={footerScrollable ? 0 : -1}
        role="region"
        aria-label="Gem Studio actions"
        className="bg-muted/30 max-h-[40vh] shrink-0 flex-row flex-wrap items-center gap-2 overflow-y-auto scroll-py-[4px] px-5 py-3 outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset sm:justify-between"
      >
        <div className="min-w-0 max-w-full flex-[1_0_auto]">
          {error ? (
            <p role="alert" className="text-destructive break-words text-xs">{error.message}</p>
          ) : current ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() =>
                setDraft((prev) => {
                  const gems = { ...prev.gems };
                  delete gems[key];
                  return { ...prev, gems };
                })
              }
              disabled={!draft.gems?.[key]}
              aria-label={`Reset ${name}`}
              title={`Reset ${name}`}
              className="h-auto min-h-8 max-w-full whitespace-normal text-left"
            >
              <RotateLeftFilled className="size-4" />
              <span className="line-clamp-2 min-w-0 break-words">Reset {name}</span>
            </Button>
          ) : null}
        </div>
        {embedded ? (onOpenStudio ? <Button type="button" variant="ghost" onClick={onOpenStudio}><BrushFilled className="size-4" />Open Gem Studio</Button> : null) : <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>}
        <Button
          type="button"
          onClick={() => void save()}
          disabled={saving || !studio}
          className="bg-highlight text-highlight-foreground hover:bg-highlight/90"
        >
          {saving ? <MetaballLoader size={16} aria-hidden="true" /> : null}
          Save
        </Button>
      </DialogFooter>
    </>
  );
}

// The picker tiles' gems stay on Classic (routine 0): a routine's props (a yo-yo, a mug) would hang into the caption.
function ShapeTile({
  active,
  onClick,
  label,
  agent,
  where,
  cut,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  agent: AgentPoolEntry;
  where?: string | null;
  cut: GemCut;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      aria-label={`${label} Shape`}
      onClick={onClick}
      className={cn(
        "flex flex-col items-center gap-1 rounded-lg px-1 pt-3 pb-1.5 text-[0.6875rem] transition-colors",
        active ? "bg-accent" : "bg-muted/30 hover:bg-accent/50",
      )}
    >
      <GemAvatar gem={agent.name} where={where} caste={agent.caste} color={agent.color} cut={cut} state="idle" live season="auto" size={44} routine={0} />
      <span className="mt-1.5">{label}</span>
    </button>
  );
}

function EyeTile({
  active,
  onClick,
  label,
  agent,
  where,
  face,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  agent: AgentPoolEntry;
  where?: string | null;
  face: EyeStyle;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      aria-label={`${label} Eyes`}
      onClick={onClick}
      className={cn(
        "flex flex-col items-center gap-1 rounded-lg px-1 pt-3 pb-1.5 text-[0.6875rem] transition-colors",
        active ? "bg-accent" : "bg-muted/30 hover:bg-accent/50",
      )}
    >
      <GemAvatar
        gem={agent.name}
        where={where}
        caste={agent.caste}
        color={agent.color}
        face={face}
        state="idle"
        live
        season="auto"
        size={44}
        routine={0}
      />
      <span className="mt-1.5">{label}</span>
    </button>
  );
}

function Swatch({
  active,
  rgb,
  label,
  onClick,
  ring = false,
}: {
  active: boolean;
  rgb: readonly number[];
  label: string;
  onClick: () => void;
  ring?: boolean;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      aria-label={label}
      title={label}
      onClick={onClick}
      style={{ background: `rgb(${rgb.join(",")})` }}
      className={cn(
        "aspect-square rounded-full transition-transform hover:scale-110",
        ring && "ring-muted-foreground/60 ring-2 ring-offset-2 ring-offset-background",
        active && "outline-primary outline-2 outline-offset-2",
      )}
    />
  );
}

/** A coat's style row (Born, None and its styles) and its color row. */
function CoatPicker({
  title,
  styles,
  coats,
  picked,
  born,
  onPick,
  knobs,
  onKnobs,
  color,
  onColor,
  gem,
}: {
  title: "Hair" | "Fur";
  styles: readonly { id: string; label: string }[];
  coats: Readonly<Record<string, CoatStyle>>;
  picked?: string;
  born?: string;
  onPick: (style: string | undefined) => void;
  knobs?: CoatKnobs;
  onKnobs: (knobs: CoatKnobs | undefined) => void;
  color?: LookColor;
  onColor: (color: LookColor) => void;
  gem: readonly number[];
}) {
  const bornLabel = styles.find((style) => style.id === born)?.label ?? "None";
  // The style it wears now, picked or born; its details start at that style's own.
  const worn = picked ?? born;
  const style = worn && worn !== "none" ? coats[worn] : undefined;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <p className="text-muted-foreground text-[0.6875rem] font-medium">{title}</p>
        <div className="flex flex-wrap gap-1.5">
          <Chip active={!picked} onClick={() => onPick(undefined)}>
            Born
          </Chip>
          <Chip active={picked === "none"} onClick={() => onPick("none")}>
            None
          </Chip>
          {styles.map((style) => (
            <Chip key={style.id} active={picked === style.id} onClick={() => onPick(style.id)}>
              {style.label}
            </Chip>
          ))}
        </div>
        <p className="text-muted-foreground text-[0.6875rem]">Born {title.toLowerCase()}: {bornLabel}.</p>
      </div>
      <ColorRow label={`${title} Color`} value={color ?? "gem"} gem={gem} natural onPick={onColor} />
      {style ? (
        <div className="flex flex-col gap-2">
          <div className="flex min-h-6 items-center justify-between pointer-coarse:min-h-11">
            <p className="text-muted-foreground text-[0.6875rem] font-medium">{title} Details</p>
            {knobs ? (
              <Button type="button" variant="ghost" size="sm" className="h-6 px-1.5 text-[0.6875rem]" onClick={() => onKnobs(undefined)}>
                <RotateLeftFilled className="size-3" />
                Reset
              </Button>
            ) : null}
          </div>
          <div className="grid grid-cols-[6.5rem_minmax(0,1fr)_2.25rem] items-center gap-x-2 gap-y-2.5">
            {COAT_KNOBS.filter((knob) => title === "Hair" || !knob.hair).map((knob) => {
              const value = knobs?.[knob.key] ?? style[knob.key];
              return (
                <Fragment key={knob.key}>
                  <span className="text-muted-foreground truncate text-xs">{knob.label}</span>
                  <Slider
                    aria-label={`${title} ${knob.label}`}
                    min={knob.min}
                    max={knob.max}
                    step={knob.step}
                    value={[value]}
                    onValueChange={([next]) => onKnobs({ ...knobs, [knob.key]: Number(next.toFixed(2)) })}
                  />
                  <span className="text-right text-xs tabular-nums">{value.toFixed(2)}</span>
                </Fragment>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Gem (the body's own color), natural shades when asked, the gem swatches, and a custom color. */
function ColorRow({
  label,
  value,
  gem,
  natural = false,
  onPick,
}: {
  label: string;
  value: LookColor;
  gem: readonly number[];
  natural?: boolean;
  onPick: (color: LookColor) => void;
}) {
  const rgb = value === "gem" ? undefined : value;
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-muted-foreground text-[0.6875rem] font-medium">{label}</p>
      <div className="grid max-w-[22rem] grid-cols-10 gap-1.5">
        <Swatch active={value === "gem"} rgb={gem} label="Gem Color" onClick={() => onPick("gem")} ring />
        {(natural ? HAIR_COLORS : []).map((shade) => (
          <Swatch key={shade.label} active={sameColor(rgb, shade.rgb)} rgb={shade.rgb} label={shade.label} onClick={() => onPick(shade.rgb)} />
        ))}
        {GEM_SWATCHES.map((swatch) => (
          <Swatch key={swatch.join(",")} active={sameColor(rgb, swatch)} rgb={swatch} label={toHex(swatch)} onClick={() => onPick(swatch)} />
        ))}
      </div>
      <label className="text-muted-foreground flex items-center gap-2 text-xs">
        <input
          type="color"
          aria-label={`Custom ${label}`}
          value={toHex(rgb ?? gem)}
          onChange={(event) => onPick(fromHex(event.target.value))}
          className="size-8 cursor-pointer rounded-md bg-muted/60 p-0.5"
        />
        Custom
      </label>
    </div>
  );
}

/** A picked picture, shrunk to a square the appearance store keeps inline (the engine caps it at 200 KB). */
const PICTURE_SIZE = 256;

async function shrinkPicture(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const side = Math.min(bitmap.width, bitmap.height);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = PICTURE_SIZE;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("This browser cannot read pictures.");
  // Center crop to a square, as the tile shows it.
  ctx.drawImage(
    bitmap,
    (bitmap.width - side) / 2,
    (bitmap.height - side) / 2,
    side,
    side,
    0,
    0,
    PICTURE_SIZE,
    PICTURE_SIZE,
  );
  bitmap.close();
  const webp = canvas.toDataURL("image/webp", 0.85);
  // Safari draws no WebP and hands back a PNG: JPEG keeps it small.
  return webp.startsWith("data:image/webp") ? webp : canvas.toDataURL("image/jpeg", 0.85);
}

/** Tab names for a character's part slots. */
const SLOT_TABS: Readonly<Record<string, string>> = {
  headwear: "Hat",
  eyewear: "Glasses",
  clothing: "Clothes",
  hands: "Hands",
  face: "Face",
  eyes: "Eyes",
  hair: "Hair",
  fur: "Fur",
};

/** Why a package in the library did not load, in words; other codes read "its <thing> is not valid". */
const LOAD_PROBLEMS: Readonly<Record<string, string>> = {
  missing_asset: "a file it names is missing",
  unsafe_path: "a file path it uses is not allowed",
  unsafe_file: "a file it uses is not allowed",
  file_too_large: "a file is over the size limit",
  invalid_json: "its definition is not valid JSON",
  duplicate_key: "its definition repeats a key",
  unknown_key: "its definition has a key Kollab does not know",
  missing_key: "its definition is missing a key",
  invalid_glb: "its model file is not valid",
  invalid_poster: "its poster is not a PNG or JPEG of at most 512 px",
};

function loadProblem(code: string): string {
  if (LOAD_PROBLEMS[code]) return LOAD_PROBLEMS[code];
  const words = code.replace(/^invalid_/, "").replaceAll("_", " ");
  return code.startsWith("invalid_") ? `its ${words} is not valid` : words;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** Who a part fits, by the same rule that offers it: the gems and every installed character it is compatible with. */
function fitsLabel(snapshot: MascotCatalogSnapshot, part: Record<string, unknown>): string {
  const owners = [
    ...(isMascotPartCompatible({ id: "kollab.gem" }, part) ? ["the Roster look"] : []),
    ...snapshot.items
      .map((item) => item.manifest)
      .filter((item) => item.kind === "character" && isMascotPartCompatible(item, part))
      .map((item) => String(item.label)),
  ];
  return owners.length ? new Intl.ListFormat("en", { type: "conjunction" }).format(owners) : "a character that isn't installed";
}

/** An installed part's label, else the name mascotName gives a part that is gone. */
/** Says a saved pick is gone or no longer fits, and what shows instead. */
function GoneNotice({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="flex items-start gap-1.5 text-xs text-pretty">
      <DangerFilled aria-hidden="true" className="text-destructive size-4 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

function partName(snapshot: MascotCatalogSnapshot, id: string): string {
  const label = snapshot.items.find((item) => item.id === id)?.manifest.label;
  return typeof label === "string" ? label : mascotName(id);
}


/** An installed character's poster in the 44 px slot the other avatar tiles use. */
function PosterTile({ entry, load }: { entry: Record<string, unknown>; load?: (entry: Record<string, unknown>) => Promise<Blob> }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!load) return;
    let current = true;
    let made: string | null = null;
    load(entry).then(
      (blob) => {
        if (!current) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      },
      () => undefined,
    );
    return () => {
      current = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [entry, load]);
  return (
    <span className="flex size-11 items-center justify-center overflow-hidden">
      {url ? <img src={url} alt="" draggable={false} className="size-11 object-contain" /> : null}
    </span>
  );
}

/** The Avatar tab: what the agent shows as, over what its roster drew it as. */
function AvatarPanel({
  agent,
  where,
  roster,
  picked,
  color,
  onPick,
  snapshot = null,
  character = null,
  missing = null,
  loadPoster,
  onCharacter,
}: {
  agent: AgentPoolEntry;
  where?: string | null;
  roster?: AvatarSpec | null;
  picked?: AvatarSpec;
  color?: readonly number[];
  onPick: (avatar: AvatarSpec | undefined) => void;
  /** The engine's installed mascots; null while loading or on an engine without the library. */
  snapshot?: MascotCatalogSnapshot | null;
  /** The installed character this agent shows as now. */
  character?: string | null;
  /** A picked character this computer does not have. */
  missing?: string | null;
  loadPoster?: (entry: Record<string, unknown>) => Promise<Blob>;
  onCharacter?: (id: string) => void;
}) {
  const [problem, setProblem] = useState("");
  const [emoji, setEmoji] = useState(picked?.kind === "emoji" ? picked.value : "");
  const picture = picked?.kind === "image" ? picked : roster?.kind === "image" ? roster : null;
  const tile = (avatar: AvatarSpec | null | undefined) =>
    isGemAvatar(avatar) ? (
      <GemAvatar gem={agent.name} where={where} caste={agent.caste} color={agent.color} state="idle" live season="auto" size={44} routine={0} />
    ) : (
      // No gem name: the tile draws what it is handed, not the agent's pick.
      <Avatar gem="" avatar={avatar} displayName={agentName(agent.name, agent.display_name)} color={color ? [...color] : agent.color} size={44} />
    );
  const characters = (snapshot?.items ?? []).filter((item) => item.manifest.kind === "character");
  // Get More shows only where Apps can open: an open chat answers the check (App.tsx).
  const [appsOpen] = useState(() => !window.dispatchEvent(new CustomEvent("kollab:open-apps", { cancelable: true, detail: { check: true } })));
  const tileClass = (active: boolean) =>
    cn(
      "flex flex-col items-center gap-1 rounded-lg px-1 pt-3 pb-1.5 text-[0.6875rem] transition-colors",
      active ? "bg-accent" : "bg-muted/30 hover:bg-accent/50",
    );
  const options: { label: string; avatar: AvatarSpec | undefined; active: boolean }[] = [
    { label: "Roster", avatar: undefined, active: !picked || (picked.kind === "mascot" && !character) },
    ...(isGemAvatar(roster) ? [] : [{ label: "Gem", avatar: { kind: "gem" } as AvatarSpec, active: picked?.kind === "gem" }]),
    { label: "Initials", avatar: { kind: "initials" }, active: picked?.kind === "initials" },
    { label: "Emoji", avatar: { kind: "emoji", value: emoji || "🙂" }, active: picked?.kind === "emoji" },
    ...(picture ? [{ label: "Picture", avatar: picture, active: picked?.kind === "image" }] : []),
  ];

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setProblem("");
    try {
      onPick({ kind: "image", url: await shrinkPicture(file) });
    } catch {
      setProblem("That file is not a picture this browser can read.");
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {missing ? (
        <GoneNotice>
          {missing} isn't installed on this computer, so {agentName(agent.name, agent.display_name)} shows its roster look. Pick
          another avatar below{appsOpen ? ", or use Get More to reinstall it" : ""}.
        </GoneNotice>
      ) : null}
      <div className="grid grid-cols-3 gap-2">
        {options.map((option) => (
          <button
            key={option.label}
            type="button"
            aria-pressed={option.active && !character}
            onClick={() => onPick(option.avatar)}
            className={tileClass(option.active && !character)}
          >
            {tile(option.avatar ?? roster)}
            <span className="mt-1.5">{option.label}</span>
          </button>
        ))}
      </div>
      <label className="text-muted-foreground flex items-center gap-2 text-xs">
        <input
          aria-label="Emoji"
          value={emoji}
          maxLength={16}
          placeholder="🙂"
          onChange={(event) => {
            setEmoji(event.target.value);
            if (event.target.value.trim()) onPick({ kind: "emoji", value: event.target.value.trim() });
          }}
          className="bg-muted/60 text-foreground w-16 rounded-md px-2 py-1.5 text-center text-base"
        />
        Emoji
      </label>
      <label className="text-muted-foreground flex cursor-pointer items-center gap-2 text-xs">
        <span className="bg-muted/60 text-foreground hover:bg-accent shrink-0 rounded-md px-3 py-1.5 font-medium whitespace-nowrap transition-colors">
          Upload Picture
        </span>
        <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="sr-only" onChange={(event) => void upload(event)} />
        PNG, JPEG, WebP or GIF; cropped square.
      </label>
      {problem ? <p className="text-destructive text-[0.6875rem]">{problem}</p> : null}
      {snapshot ? (
        <div className="flex flex-col gap-1.5">
          {characters.length || snapshot.errors.length ? (
            <HoverHelp
              className="text-muted-foreground text-[0.6875rem] font-medium"
              text="Characters installed on this computer. Every browser connected to it sees the same set."
            >
              <span>Installed</span>
            </HoverHelp>
          ) : null}
          {characters.length ? (
            <div className="grid grid-cols-3 gap-2">
              {characters.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  aria-pressed={character === item.id}
                  onClick={() => onCharacter?.(item.id)}
                  className={tileClass(character === item.id)}
                >
                  <PosterTile entry={item.manifest} load={loadPoster} />
                  <span className="mt-1.5">{String(item.manifest.label)}</span>
                </button>
              ))}
            </div>
          ) : null}
          {snapshot.errors.map((problem) => (
            <p key={`${problem.file}:${problem.field}`} className="text-muted-foreground text-[0.6875rem]">
              {problem.file} couldn't load: {loadProblem(problem.code)}.
            </p>
          ))}
          <div className="text-muted-foreground flex items-center gap-2 text-xs">
            {appsOpen ? (
              <>
                <button
                  type="button"
                  onClick={() => window.dispatchEvent(new CustomEvent("kollab:open-apps", { cancelable: true }))}
                  className="bg-muted/60 text-foreground hover:bg-accent shrink-0 rounded-md px-3 py-1.5 font-medium whitespace-nowrap transition-colors"
                >
                  Get More
                </button>
                Or ask {agentName(agent.name, agent.display_name)} to design one with you.
              </>
            ) : (
              <>Ask {agentName(agent.name, agent.display_name)} to design one with you.</>
            )}
          </div>
        </div>
      ) : null}
      <p className="text-muted-foreground text-[0.6875rem]">
        The avatar shows wherever this agent does, in every browser. Roster is what {agentName(agent.name, agent.display_name)}'s roster drew.
      </p>
    </div>
  );
}
