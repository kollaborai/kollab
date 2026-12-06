import { MetaballLoader } from "@/components/ui/metaball-loader";
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ChangeEvent, type FocusEvent, type ReactNode } from "react";
import { DangerFilled, ShuffleFilled, RefreshFilled, RotateLeftFilled } from "@aliimam/icons";
import { RadioGroup } from "radix-ui";
import type { AgentPoolEntry, AvatarSpec, GemAppearance, GemLook, LookColor } from "@/api";
import { Avatar } from "@/components/agents/Avatar";
import { isGemAvatar } from "@/components/agents/avatar-model";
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
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { agentName } from "@/utils/session-display";
import { GemAvatar } from "./GemAvatar";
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
import { resolveGemLook, withLook } from "./gem-look";
import { GEM_CUTS, gemSpec, isPoolGem, type GemCut } from "./gem-specs";
import { HoverHelp } from "@/components/ui/hover-help";
import {
  GEM_CROWN,
  PROTO_INSTALLED,
  PROTO_MASCOTS,
  PROTO_MISSING,
  PROTO_PARTS,
  mascotMissingPickEnabled,
  mascotProtoEnabled,
  type ProtoMascot,
} from "@/proto-1674/mascot-fixture";

type Rgb = [number, number, number];

const STAGE_ACTIVITIES: Activity[] = ["idle", "thinking", "typing", "speaking", "dance", "error", "dreaming"];
const HAT_GROUPS = [...new Set(HAT_STYLES.map((hat) => hat.group))];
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
          "flex max-h-[min(92vh,calc(100dvh-2*var(--safe-top)))] flex-col gap-0 overflow-hidden p-0",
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
export function AgentAppearance({ agents, focus, onDone }: {
  agents: readonly AgentPoolEntry[];
  focus: StudioFocus;
  onDone: () => void;
}) {
  const pinned = agents.find((agent) => agent.name === focus.gem) ?? null;
  return <StudioBody agents={agents} pinned={pinned} focus={focus} onDone={onDone} embedded />;
}

function StudioBody({
  agents,
  pinned: pooled,
  focus,
  onDone,
  embedded = false,
}: {
  agents: readonly AgentPoolEntry[];
  /** The focused agent, as the pool has it when the dialog opens. */
  pinned: AgentPoolEntry | null;
  focus: StudioFocus | null;
  onDone: () => void;
  embedded?: boolean;
}) {
  const studio = useGemAppearance();
  // It opens as what the agent is then: one that exits while it is open leaves the pool.
  const [pinned] = useState(pooled);
  const [draft, setDraft] = useState<GemAppearance>(() => studio?.appearance ?? {});
  const [selected, setSelected] = useState(focus?.gem ?? "");
  const [activity, setActivity] = useState<Activity>("idle");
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
  // What it shows now: the user's pick over the roster's. Eyes and hat dress a gem only.
  const rosterAvatar = pinned?.avatar;
  // Prototype (#1674): an installed character or wearable picked in this mockup. Not saved.
  const proto = mascotProtoEnabled();
  const [mascotId, setMascotId] = useState<string | null>(null);
  const [partId, setPartId] = useState<string | null>(null);
  const mascot = PROTO_MASCOTS.find((item) => item.id === mascotId) ?? null;
  const headwearProfile = mascot ? mascot.headwear : GEM_CROWN;
  const fitting = PROTO_PARTS.filter((part) => part.profile === headwearProfile);
  const misfits = PROTO_PARTS.filter((part) => part.profile !== headwearProfile);
  const gemPart = !mascot ? PROTO_PARTS.find((part) => part.id === partId && part.profile === GEM_CROWN) : undefined;
  const dressGem = !mascot && isGemAvatar(target.avatar ?? rosterAvatar);
  const born = resolveGemLook({ born: draft.born, crew: draft.crew }, key, GEM_LOOK_VOCABULARY);
  const bornHat = HAT_STYLES.find((hat) => hat.id === born.bornHat)?.label;
  const baseColor = current?.color ?? (isPoolGem(current?.name) ? undefined : born.bornColor);
  const set = (patch: Partial<GemLook>) => {
    if (key) setDraft((prev) => withLook(prev, key, patch));
  };
  const pick = (pool: readonly string[]) => pool[Math.floor(Math.random() * pool.length)];
  const season = draft.season ?? "auto";
  const phone = useIsMobile();
  const revealFocused = (event: FocusEvent<HTMLDivElement>) => {
    if (event.target instanceof HTMLElement) event.target.scrollIntoView({ block: "nearest", inline: "nearest" });
  };

  const save = async () => {
    if (!studio) return;
    setSaving(true);
    setError(null);
    try {
      await studio.save(draft);
      onDone();
    } catch (err) {
      setError({ message: err instanceof Error ? err.message : String(err) });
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
            : "Agents are born with a random look that sticks. Dress them over it; every browser shows the same gems. An agent in another folder or on another computer has its own look: dress it from Agent Settings."}
        </DialogDescription>
      </DialogHeader>}

      {/* Prototype: an installed hat replaces the gem's own hat and seasonal costume in the preview. */}
      <GemAppearancePreview appearance={gemPart && key ? { ...withLook(draft, key, { hat: "none" }), season: "none" } : draft}>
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
                  <GemAvatar gem={agent.name} caste={agent.caste} color={agent.color} state="idle" live season="auto" size={28} />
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

          <section className="flex min-h-[19rem] min-w-0 shrink-0 flex-col items-center justify-center gap-4 px-4 py-10 sm:px-6">
            {mascot ? (
              <img
                src={(partId && mascot.wearing?.[partId]) || mascot.poster}
                alt={`${name} as ${mascot.label}`}
                className="size-[150px] object-contain sm:size-[180px] lg:size-[210px]"
              />
            ) : current ? (
              <div className="relative">
                <Avatar
                  key={key}
                  gem={current.name}
                  avatar={rosterAvatar}
                  displayName={current.display_name}
                  folder={focus?.folder ?? undefined}
                  where={where}
                  caste={current.caste}
                  color={current.color}
                  state="idle"
                  live
                  activity={activity}
                  season="auto"
                  follow
                  size={phone ? 120 : 150}
                  label={name}
                />
                {gemPart?.art ? (
                  <img
                    src={gemPart.art}
                    alt=""
                    className="pointer-events-none absolute left-1/2 -translate-x-1/2"
                    style={{ top: phone ? 2 : 4, width: phone ? 64 : 80 }}
                  />
                ) : null}
              </div>
            ) : null}
            <div className="text-center">
              <p className="text-lg font-semibold">{name}</p>
              <p className="text-muted-foreground text-xs">
                {mascot ? `${mascot.label} · Installed` : titleCase(current?.caste || "")}
              </p>
            </div>
            {!dressGem ? null : (
              <>
                <RadioGroup.Root
                  aria-label="Preview activity"
                  value={activity}
                  onValueChange={(value) => setActivity(value as Activity)}
                  onFocus={revealFocused}
                  orientation="horizontal"
                  tabIndex={-1}
                  className="any-pointer-coarse:min-h-[44px] inline-flex min-h-9 w-full min-w-0 max-w-max items-center justify-start gap-1 overflow-x-auto text-muted-foreground"
                >
                  {STAGE_ACTIVITIES.map((option) => (
                    <RadioGroup.Item
                      key={option}
                      value={option}
                      onFocus={() => setActivity(option)}
                      className={cn(
                        SCROLL_TAB,
                        "inline-flex items-center justify-center border-b-2 py-1 text-xs font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                        activity === option ? "border-highlight text-foreground" : "border-transparent hover:text-foreground/80",
                      )}
                    >
                      {titleCase(option)}
                    </RadioGroup.Item>
                  ))}
                </RadioGroup.Root>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => set({ face: pick(EVERYDAY_FACES), hat: pick(EVERYDAY_HATS), ...randomCoat() })}
                  disabled={!current}
                >
                  <ShuffleFilled className="size-4" />
                  Random Look
                </Button>
              </>
            )}
          </section>

          <aside className="bg-muted/20 flex min-w-0 shrink-0 flex-col lg:min-h-0">
            {(
              <Tabs
                defaultValue={focus?.tab ?? (focus && !dressGem ? "avatar" : "eyes")}
                className="flex min-w-0 flex-col gap-0 lg:min-h-0 lg:flex-1"
              >
                <TabsList aria-label="Look" tabIndex={-1} onFocus={revealFocused} className="any-pointer-coarse:min-h-[44px] mx-3 mt-3 h-auto min-h-9 w-auto shrink-0 justify-start overflow-x-auto">
                  {focus ? <TabsTrigger className={SCROLL_TAB} value="avatar">Avatar</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="shape">Shape</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="eyes">Eyes</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="hair">Hair</TabsTrigger> : null}
                  {dressGem || mascot ? <TabsTrigger className={SCROLL_TAB} value="hat">Hat</TabsTrigger> : null}
                  {dressGem ? <TabsTrigger className={SCROLL_TAB} value="aura">Aura</TabsTrigger> : null}
                  {mascot ? null : <TabsTrigger className={SCROLL_TAB} value="color">Color</TabsTrigger>}
                </TabsList>

                {focus && current ? (
                  <TabsContent value="avatar" className="p-3 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
                    <AvatarPanel
                      agent={current}
                      where={where}
                      roster={rosterAvatar}
                      picked={target.avatar}
                      color={target.color ?? baseColor}
                      onPick={(avatar) => {
                        setMascotId(null);
                        set({ avatar });
                      }}
                      proto={proto}
                      mascot={mascot}
                      onMascot={(id) => {
                        setMascotId(id);
                        setPartId(null);
                      }}
                    />
                  </TabsContent>
                ) : null}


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
                  {mascot ? (
                    <div className="flex flex-col gap-3">
                      <div className="flex flex-wrap gap-1.5">
                        <Chip active={!partId} onClick={() => setPartId(null)}>
                          None
                        </Chip>
                      </div>
                      <InstalledHats parts={fitting} picked={partId} onPick={setPartId} misfits={misfits} owner={mascot.label} />
                    </div>
                  ) : (
                  <div className="flex flex-col gap-3">
                    <div className="flex flex-wrap gap-1.5">
                      <Chip active={!gemPart && !target.hat} onClick={() => { setPartId(null); set({ hat: undefined }); }}>
                        Born
                      </Chip>
                      <Chip active={!gemPart && target.hat === "auto"} onClick={() => { setPartId(null); set({ hat: "auto" }); }}>
                        Auto
                      </Chip>
                    </div>
                    <p className="text-muted-foreground text-[0.6875rem]">
                      Born hat: {bornHat ?? "None"}. Seasonal costumes cover it; Auto picks a hat for its caste.
                    </p>
                    {HAT_GROUPS.map((group) => (
                      <div key={group} className="flex flex-col gap-1.5">
                        <p className="text-muted-foreground text-[0.6875rem] font-medium">{group}</p>
                        <div className="flex flex-wrap gap-1.5">
                          {HAT_STYLES.filter((hat) => hat.group === group).map((hat) => (
                            <Chip key={hat.id} active={!gemPart && target.hat === hat.id} onClick={() => { setPartId(null); set({ hat: hat.id }); }}>
                              {hat.label}
                            </Chip>
                          ))}
                        </div>
                      </div>
                    ))}
                    {proto ? <InstalledHats parts={fitting} picked={partId} onPick={setPartId} misfits={misfits} owner="gems" /> : null}
                  </div>
                  )}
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
                  Auto: Halloween in October, Christmas in December.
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
        {embedded ? null : <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>}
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
      <GemAvatar gem={agent.name} where={where} caste={agent.caste} color={agent.color} cut={cut} state="idle" live season="auto" size={44} />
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
          <div className="flex h-6 items-center justify-between">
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

/** The Avatar tab: what the agent shows as, over what its roster drew it as. */
function InstalledHats({
  parts,
  picked,
  onPick,
  misfits,
  owner,
}: {
  parts: readonly { id: string; label: string }[];
  picked: string | null;
  onPick: (id: string) => void;
  misfits: readonly { label: string }[];
  owner: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-muted-foreground text-[0.6875rem] font-medium">Installed</p>
      {parts.length ? (
        <div className="flex flex-wrap gap-1.5">
          {parts.map((part) => (
            <Chip key={part.id} active={picked === part.id} onClick={() => onPick(part.id)}>
              {part.label}
            </Chip>
          ))}
        </div>
      ) : (
        <p className="text-muted-foreground text-xs">No installed hat fits {owner} yet.</p>
      )}
      {misfits.length ? (
        <HoverHelp
          className="text-muted-foreground text-[0.6875rem]"
          text={`${misfits.map((part) => part.label).join(", ")}: made for a different body, so ${owner} can't wear ${misfits.length === 1 ? "it" : "them"}.`}
        >
          <span>
            {misfits.length} installed {misfits.length === 1 ? "hat doesn't" : "hats don't"} fit {owner}
          </span>
        </HoverHelp>
      ) : null}
    </div>
  );
}

function AvatarPanel({
  agent,
  where,
  roster,
  picked,
  color,
  onPick,
  proto = false,
  mascot = null,
  onMascot,
}: {
  agent: AgentPoolEntry;
  where?: string | null;
  roster?: AvatarSpec | null;
  picked?: AvatarSpec;
  color?: readonly number[];
  onPick: (avatar: AvatarSpec | undefined) => void;
  /** Prototype (#1674): installed characters sit beside the built-in avatars. */
  proto?: boolean;
  mascot?: ProtoMascot | null;
  onMascot?: (id: string | null) => void;
}) {
  const [problem, setProblem] = useState("");
  const [libraryNote, setLibraryNote] = useState("");
  const [emoji, setEmoji] = useState(picked?.kind === "emoji" ? picked.value : "");
  const picture = picked?.kind === "image" ? picked : roster?.kind === "image" ? roster : null;
  const tile = (avatar: AvatarSpec | null | undefined) =>
    isGemAvatar(avatar) ? (
      <GemAvatar gem={agent.name} where={where} caste={agent.caste} color={agent.color} state="idle" live season="auto" size={44} />
    ) : (
      // No gem name: the tile draws what it is handed, not the agent's pick.
      <Avatar gem="" avatar={avatar} displayName={agentName(agent.name, agent.display_name)} color={color ? [...color] : agent.color} size={44} />
    );
  const options: { label: string; avatar: AvatarSpec | undefined; active: boolean }[] = [
    { label: "Roster", avatar: undefined, active: !picked },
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

  const tileClass = (active: boolean) =>
    cn(
      "flex flex-col items-center gap-1 rounded-lg px-1 pt-3 pb-1.5 text-[0.6875rem] transition-colors",
      active ? "bg-accent" : "bg-muted/30 hover:bg-accent/50",
    );

  return (
    <div className="flex flex-col gap-3">
      {proto && mascotMissingPickEnabled() && !mascot ? (
        <p role="status" className="flex items-start gap-1.5 text-xs">
          <DangerFilled aria-hidden="true" className="text-destructive mt-0.5 size-3.5 shrink-0" />
          <span>
            {PROTO_MISSING} isn't installed on this engine, so {agentName(agent.name, agent.display_name)} shows its roster look.
            Pick another avatar or reinstall it from Apps.
          </span>
        </p>
      ) : null}
      <div className="grid grid-cols-3 gap-2">
        {options.map((option) => (
          <button
            key={option.label}
            type="button"
            aria-pressed={option.active && !mascot}
            onClick={() => onPick(option.avatar)}
            className={tileClass(option.active && !mascot)}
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
      {proto ? (
        <div className="flex flex-col gap-1.5">
          <p className="text-muted-foreground text-[0.6875rem] font-medium">Installed</p>
          <div className="grid grid-cols-3 gap-2">
            {PROTO_MASCOTS.map((item) => (
              <button
                key={item.id}
                type="button"
                aria-pressed={mascot?.id === item.id}
                onClick={() => onMascot?.(item.id)}
                className={tileClass(mascot?.id === item.id)}
              >
                <span className="block size-11 overflow-hidden">
                  <img
                    src={item.poster}
                    alt=""
                    className="size-full object-contain"
                    style={{ transform: `scale(${item.zoom})`, transformOrigin: "50% 22%" }}
                  />
                </span>
                <span className="mt-1.5">{item.label}</span>
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-x-0.5 text-xs">
            <HoverHelp
              className="text-muted-foreground mr-1"
              text="Characters and hats installed on this engine, in ~/.kollab/mascots. Every browser on this engine sees the same set."
            >
              <span>{PROTO_INSTALLED} Installed</span>
            </HoverHelp>
            <Button type="button" variant="ghost" size="xs" onClick={() => setLibraryNote("Library refreshed: nothing new.")}>
              Refresh
            </Button>
            <Button type="button" variant="ghost" size="xs" onClick={() => setLibraryNote("Opens Apps at Mascots.")}>
              Get More
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => setLibraryNote("Starts a chat where an agent designs one with you.")}
            >
              Make Your Own
            </Button>
          </div>
          {libraryNote ? <p className="text-muted-foreground text-[0.6875rem]">{libraryNote}</p> : null}
        </div>
      ) : null}
      <p className="text-muted-foreground text-[0.6875rem]">
        The avatar shows wherever this agent does, in every browser. Roster is what {agentName(agent.name, agent.display_name)}'s roster drew.
      </p>
    </div>
  );
}
