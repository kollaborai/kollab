import type { ReactNode } from "react";
import { TickCircleFilled } from "@aliimam/icons";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { cn } from "@/lib/utils";
import { Bar, useVoiceSetup } from "@/voice/setup-ring";
import { canBePicked, kindLine, stateLine, useVoiceComputers, withSetup, type VoiceComputer } from "@/voice/voice-computers";
import { Unpicked } from "@/voice/voice-names";
import { moves, roughly, shareOf, trouble } from "@/voice/voice-setup";

const NOTE = "text-muted-foreground text-[13px]";

/** One line of a list where one is yours: a name, what it is, and what the end says. */
export function Choice({ yours, name, note, end, off, filled, onPick }: {
  yours: boolean;
  name: string;
  note?: string;
  end?: ReactNode;
  /** It cannot be picked. Its end says why. */
  off?: boolean;
  /** Yours has a ground of its own. */
  filled?: boolean;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={yours}
      disabled={off}
      onClick={onPick}
      className={cn(
        "hover:bg-foreground/[0.05] focus-visible:ring-ring flex min-h-9.5 min-w-0 flex-1 items-center gap-2.5 rounded-lg px-3 py-1 text-left text-sm outline-none focus-visible:ring-2 disabled:pointer-events-none pointer-coarse:min-h-11",
        filled && yours && "bg-foreground/[0.1] hover:bg-foreground/[0.1]",
      )}
    >
      {yours ? <TickCircleFilled className="text-highlight size-4.5 shrink-0" aria-hidden="true" /> : <span className={cn("flex shrink-0", off && "opacity-50")}><Unpicked /></span>}
      <span className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2.5">
        <span className={cn("break-words", filled ? "font-semibold" : "font-medium", off && "text-muted-foreground")}>{name}</span>
        {note ? <span className={NOTE}>{note}</span> : null}
      </span>
      {end ? <span className={cn(NOTE, "shrink-0")}>{end}</span> : null}
    </button>
  );
}

/** Settings > Voice > Runs On: the person's computers, and which one hears and speaks (#904). */
export function Computers({ api, phone, onChange, onNetwork }: {
  api: EngineApi;
  phone: boolean;
  onChange: () => void;
  onNetwork: () => void;
}) {
  const { setup, status } = useVoiceSetup();
  const { list, wrong, pick } = useVoiceComputers(api, onChange);
  const nameOf = (id: string) => list?.computers.find((it) => it.id === id)?.name;
  const automatic = nameOf(list?.automatic ?? "");
  const stopped = status && trouble(status);

  const row = (it: VoiceComputer) => {
    const used = it.id === list?.now && it.name === status?.computer; // after a pick, the setup still is about the last one
    const shown = used ? withSetup(it, status) : it;
    const yours = it.id === list?.choice;
    const download = used && !["ready", "running", "unsupported"].includes(shown.state);
    return (
      <li key={it.id} data-computer={it.name} className="flex flex-col">
        <span className={cn("flex items-center rounded-lg", yours && download && "bg-foreground/[0.1]")}>
          <Choice
            filled
            yours={yours}
            name={it.name}
            note={kindLine(it, phone)}
            end={used && moves(status) && !stopped ? <Progress share={shareOf(status!)} /> : download ? null : stateLine(shown)}
            off={!yours && !canBePicked(it)}
            onPick={() => void pick(it.id)}
          />
          {download ? (
            <Button type="button" size="sm" variant="secondary" className="mr-3 shrink-0" onClick={() => void setup?.start()}>
              {stopped?.button ?? `Download, ${roughly((shown.total ?? 0) - (shown.downloaded ?? 0))}`}
            </Button>
          ) : null}
        </span>
        {download && stopped ? <span role="status" className={cn(NOTE, "px-3 pl-10 break-words")}>{stopped.title}. {stopped.line}</span> : null}
      </li>
    );
  };

  return (
    <section aria-label="Your Computers" className="flex flex-col gap-1.5">
      <h3 className="text-base font-semibold">Your Computers</h3>
      {wrong ? <p role="alert" className="text-destructive text-[13px] break-words">{wrong}</p> : null}
      {list ? (
        <ul className="-mx-3 flex flex-col gap-0.5">
          <li className="flex">
            <Choice filled yours={!list.choice} name="Automatic" note={`Takes the best one that is on.${automatic ? ` Right now that is ${automatic}` : ""}`} onPick={() => void pick("")} />
          </li>
          {list.computers.map(row)}
        </ul>
      ) : <span className="flex min-h-9.5 items-center"><MetaballLoader size={16} aria-label="Looking for your computers" /></span>}
      {list && !list.automatic ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <span className={NOTE}>Voice needs a Mac with an Apple chip that is on. You can add one in Network.</span>
          <Button type="button" size="sm" variant="secondary" onClick={onNetwork}>Open Network</Button>
        </div>
      ) : null}
    </section>
  );
}

function Progress({ share }: { share: number }) {
  const percent = Math.floor(100 * share);
  return (
    <span role="progressbar" aria-label="Voice setup" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="flex items-center gap-2.5 tabular-nums">
      <Bar share={share} className="w-21" />
      {percent}%
    </span>
  );
}
