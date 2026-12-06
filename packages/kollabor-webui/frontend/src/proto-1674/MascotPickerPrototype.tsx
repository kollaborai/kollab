import { useEffect, useState } from "react";
import { DangerFilled } from "@aliimam/icons";
import type { AgentPoolEntry } from "@/api";
import { GemAvatar } from "@/components/gems/GemAvatar";
import { GemAppearancePreview } from "@/components/gems/gem-appearance";
import type { Activity } from "@/components/gems/gem-face";
import { Button } from "@/components/ui/button";
import { HoverHelp } from "@/components/ui/hover-help";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";
import type { StudioFocus } from "@/components/gems/GemStudio";
import { mascotFixture, mascotMissingPickEnabled, type MascotChoice } from "./mascot-fixture";
import hamburgerHat from "./hamburger-hat.svg";

type ActivityChoice = "Idle" | "Thinking" | "Working" | "Offline";

const choices: { id: MascotChoice; label: string; poster?: string; source: string }[] = [
  { id: "gem", label: "Gem", source: "Built-in" },
  ...mascotFixture.characters.map((character) => ({ id: character.id.endsWith("clay-walker") ? "clay-walker" as const : "puddle" as const, label: character.label, poster: character.poster, source: character.source })),
  { id: "picture", label: "Picture", source: "Built-in" },
  { id: "emoji", label: "Emoji", source: "Built-in" },
  { id: "initials", label: "Initials", source: "Built-in" },
  { id: "roster", label: "Roster Default", source: "Built-in" },
];

export function MascotPickerPrototype({
  agents,
  focus,
  embedded,
  onDone,
  onOpenGemControls,
}: {
  agents: readonly AgentPoolEntry[];
  focus: StudioFocus | null;
  embedded: boolean;
  onDone: () => void;
  onOpenGemControls: () => void;
}) {
  const current = agents.find((agent) => agent.name === focus?.gem) ?? agents[0];
  const [choice, setChoice] = useState<MascotChoice>("gem");
  const [activity, setActivity] = useState<ActivityChoice>("Idle");
  const [part, setPart] = useState(mascotFixture.part.id);
  const [emoji, setEmoji] = useState("🙂");
  const [picture, setPicture] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [missingPick, setMissingPick] = useState(mascotMissingPickEnabled());

  useEffect(() => {
    if (!notice) return;
    const timeout = window.setTimeout(() => setNotice(""), 2600);
    return () => window.clearTimeout(timeout);
  }, [notice]);

  const unavailableCount = choice === "gem" ? 0 : 1;
  const currentLabel = choices.find((item) => item.id === choice)?.label ?? "Gem";
  const activityByChoice: Record<ActivityChoice, Activity> = { Idle: "idle", Thinking: "thinking", Working: "typing", Offline: "offline" };
  const mappedActivity = activityByChoice[activity];

  return (
    <GemAppearancePreview appearance={{}}>
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[minmax(0,0.92fr)_minmax(21rem,1.08fr)] lg:overflow-hidden">
          <section aria-label="Preview" className="flex min-h-[180px] max-h-[180px] min-w-0 flex-col items-center justify-center bg-background px-4 py-3 lg:max-h-none lg:min-h-0">
            <div className="relative flex h-28 w-28 flex-none items-center justify-center">
              {choice === "gem" ? (
                <GemAvatar gem={current?.name ?? "preview"} caste={current?.caste} color={current?.color} state={mappedActivity} live season="auto" size={112} />
              ) : choice === "clay-walker" || choice === "puddle" ? (
                <img src={choices.find((item) => item.id === choice)?.poster} alt={currentLabel} className="h-full max-h-40 max-w-full object-contain" />
              ) : choice === "picture" && picture ? (
                <img src={picture} alt="Selected picture" className="h-full max-h-40 max-w-full rounded-full object-cover" />
              ) : choice === "emoji" ? (
                <span className="text-7xl" aria-label="Emoji preview">{emoji || "🙂"}</span>
              ) : (
                <GemAvatar gem={current?.name ?? "preview"} caste={current?.caste} color={current?.color} state={mappedActivity} live season="auto" size={112} />
              )}
              {choice === "gem" && part === mascotFixture.part.id ? <img src={hamburgerHat} alt="Hamburger Hat" className="pointer-events-none absolute top-0 h-12 w-16 object-contain" /> : null}
            </div>
            <p className="text-muted-foreground mt-1 text-xs">{currentLabel} Preview</p>
            <div role="group" aria-label="Preview activity" className={cn(segmentedTrack, "mt-2 self-center") }>
              {(["Idle", "Thinking", "Working", "Offline"] as const).map((item) => (
                <button key={item} type="button" aria-pressed={activity === item} onClick={() => setActivity(item)} className={segmentedItem(activity === item)}>{item}</button>
              ))}
            </div>
          </section>

          <div className="flex min-w-0 flex-col gap-4 px-4 py-4 sm:px-5 lg:min-h-0 lg:overflow-y-auto">
            <section aria-labelledby="mascot-avatar-heading">
              <h2 id="mascot-avatar-heading" className="mb-2 text-xs font-semibold">Avatar</h2>
              <div className="grid grid-cols-4 gap-x-2 gap-y-1.5 sm:grid-cols-7">
                {choices.map((item) => (
                  <button key={item.id} type="button" aria-pressed={choice === item.id} onClick={() => setChoice(item.id)} className={cn("flex min-w-0 flex-col items-center gap-1 px-1 py-1 text-center transition-colors", choice === item.id ? "bg-highlight/15 font-medium" : "hover:bg-highlight/10")}>
                    <span className="flex h-10 w-full items-center justify-center">
                      {item.poster ? <img src={item.poster} alt="" className="h-10 w-10 object-contain" /> : item.id === "gem" || item.id === "roster" ? <GemAvatar gem={current?.name ?? "preview"} caste={current?.caste} color={current?.color} state="idle" live season="auto" size={36} /> : item.id === "emoji" ? <span className="text-2xl">{emoji || "🙂"}</span> : item.id === "picture" && picture ? <img src={picture} alt="" className="h-9 w-9 rounded-full object-cover" /> : item.id === "initials" ? <span className="text-sm font-medium">{(current?.display_name ?? current?.name ?? "A").slice(0, 2).toUpperCase()}</span> : <span className="size-8" />}
                    </span>
                    <span className="text-[0.6875rem] leading-tight">{item.label}</span>
                    <span className="text-muted-foreground text-[0.6875rem] leading-tight">{item.source}</span>
                  </button>
                ))}
              </div>
              {choice === "emoji" ? <label className="text-muted-foreground mt-2 flex items-center gap-2 text-xs">Emoji <input aria-label="Emoji" value={emoji} maxLength={16} onChange={(event) => setEmoji(event.target.value)} className="bg-muted/60 text-foreground w-20 rounded-md px-2 py-1 text-center text-base" /></label> : null}
              {choice === "picture" ? <label className="text-muted-foreground mt-2 flex cursor-pointer items-center gap-2 text-xs"><span className="font-medium text-foreground">Choose Picture</span><input type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="sr-only" onChange={(event) => { const file = event.target.files?.[0]; if (file) setPicture(URL.createObjectURL(file)); }} /></label> : null}
            </section>

            <section aria-labelledby="mascot-parts-heading" className="min-w-0">
              <div className="mb-2 flex items-center justify-between gap-3">
                <h2 id="mascot-parts-heading" className="text-muted-foreground text-[0.6875rem] font-semibold uppercase tracking-[0.12em]">{choice === "gem" ? "Hat" : "Headwear"}</h2>
                <Button type="button" variant="ghost" size="xs" onClick={() => { setPart(""); setMissingPick(false); }}>Reset</Button>
              </div>
              <div className="flex flex-col">
                {choice === "gem" || choice === "clay-walker" || choice === "puddle" ? (
                  <>
                    <button type="button" aria-pressed={!part} onClick={() => setPart("")} className={cn("flex min-h-10 items-center gap-2 px-2 text-left text-sm", !part ? "bg-accent font-medium" : "hover:bg-accent/50")}>None</button>
                    {choice === "gem" ? <button type="button" aria-pressed={part === mascotFixture.part.id} onClick={() => setPart(mascotFixture.part.id)} className={cn("flex min-h-12 items-center gap-2 px-2 text-left", part === mascotFixture.part.id ? "bg-accent font-medium" : "hover:bg-accent/50")}><img src={hamburgerHat} alt="" className="size-9 object-contain"/><span className="flex min-w-0 flex-col"><span className="text-sm">{mascotFixture.part.label}</span><span className="text-muted-foreground text-[0.6875rem]">Installed</span></span></button> : null}
                  </>
                ) : <p className="text-muted-foreground px-2 py-1 text-xs">No headwear slot for {currentLabel}.</p>}
              </div>
              {unavailableCount > 0 ? <p className="text-muted-foreground mt-2 text-xs"><HoverHelp text="Hamburger Hat is fitted for Gem and doesn't fit this avatar."><span>{unavailableCount} installed item doesn't fit {currentLabel}</span></HoverHelp></p> : null}
              {missingPick ? <p role="status" className="mt-2 flex min-w-0 items-start gap-2 text-xs"><DangerFilled aria-hidden="true" className="text-destructive mt-0.5 size-4 shrink-0"/><span className="min-w-0">{mascotFixture.missingPick.label} isn't installed. Choose another item or reinstall it from Apps.</span></p> : null}
            </section>

            <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-2 text-xs">
              {choice === "gem" ? <Button type="button" variant="ghost" size="xs" onClick={onOpenGemControls}>Gem Controls</Button> : null}
              <HoverHelp text="Installed mascots live in ~/.kollab/mascots."><span className="text-muted-foreground">{mascotFixture.installedCount} installed</span></HoverHelp>
              <Button type="button" variant="ghost" size="xs" onClick={() => setNotice("Mascots refreshed")}>Refresh</Button>
              <Button type="button" variant="ghost" size="xs" onClick={() => setNotice("Apps · Mascots")}>Get More</Button>
              <HoverHelp text="An agent designs a mascot with you using the mascot-creation skill."><Button type="button" variant="ghost" size="xs" onClick={() => setNotice("Mascot creation starts with an agent")}>Make Your Own</Button></HoverHelp>
            </div>
          </div>
        </div>
        <div className="bg-muted/30 flex shrink-0 flex-wrap items-center justify-end gap-2 px-4 py-3">
          {!embedded ? <Button type="button" variant="outline" onClick={onDone}>Cancel</Button> : null}
          <Button type="button" onClick={() => setNotice("Prototype only · no changes saved")} className="bg-highlight text-highlight-foreground hover:bg-highlight/90">Save</Button>
        </div>
        {notice ? <div role="status" className="bg-popover text-popover-foreground fixed bottom-5 left-1/2 z-50 -translate-x-1/2 rounded-md px-3 py-2 text-xs shadow-md">{notice}</div> : null}
      </div>
    </GemAppearancePreview>
  );
}
