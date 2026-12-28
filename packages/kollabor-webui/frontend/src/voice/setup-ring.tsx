import { Import3Filled, TickCircleFilled, Warning2Filled } from "@aliimam/icons";
import { createContext, useContext, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { ShareRing } from "./voice-buttons";
import { amount, NO_SETUP, ringShare, setupPending, shareOf, timeLeft, trouble, type VoiceSetup, type VoiceSetupView } from "./voice-setup";

export const VoiceSetupContext = createContext<VoiceSetup | null>(null);

const NO_SUBSCRIBE = () => () => undefined;

export function useVoiceSetup(): VoiceSetupView & { setup: VoiceSetup | null } {
  const setup = useContext(VoiceSetupContext);
  const now = () => setup?.getView() ?? NO_SETUP;
  const view = useSyncExternalStore(setup?.subscribe ?? NO_SUBSCRIBE, now, now);
  return { ...view, setup };
}

export function Bar({ share, quiet, className }: { share: number; quiet?: boolean; className?: string }) {
  return (
    <span className={cn("bg-foreground/15 block h-[3px] overflow-hidden rounded-full", className)}>
      <span className={cn("block h-full rounded-full", quiet ? "bg-muted-foreground" : "bg-highlight")} style={{ width: `${100 * share}%` }} />
    </span>
  );
}

const PARTS = [["hearing", "Hearing"], ["speaking", "Speaking"], ["support", "Voice Support"]] as const;

function CardLine({ title, line, children }: { title: string; line?: string; children?: ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-semibold">{title}</p>
        {line ? <p className="text-muted-foreground text-[13px] break-words tabular-nums">{line}</p> : null}
      </div>
      {children}
    </div>
  );
}

/** Top right on every screen while voice comes onto the computer: a ring that fills up, and the card behind it (#2976). */
export function VoiceSetupRing({ className }: { className?: string }) {
  const { setup, status, card, covered, fresh, canTalk } = useVoiceSetup();
  const button = useRef<HTMLButtonElement>(null);
  // Each header has a ring, and only one header is on the screen: the others keep their card shut.
  const [seen, setSeen] = useState(true);
  useLayoutEffect(() => {
    const now = button.current?.checkVisibility?.() ?? true;
    if (now !== seen) setSeen(now);
  });
  if (!setup || !status || !(fresh || (setupPending(status) && status.state !== "needed"))) return null;
  const ready = status.state === "ready";
  const stopped = trouble(status);
  const says = ready ? "Voice is ready" : stopped ? stopped.title : "Voice is setting up";
  return (
    <Popover open={card && !covered && seen} onOpenChange={setup.setCard}>
      <PopoverTrigger asChild>
        <Button
          ref={button}
          type="button"
          size="icon"
          variant="ghost"
          aria-label={ready || stopped ? says : `Voice setup, ${Math.floor(100 * shareOf(status))} percent`}
          data-testid="voice-setup-ring"
          onPointerEnter={() => { if (card) setup.hold(true); }}
          onPointerLeave={() => setup.hold(false)}
          className={cn("relative size-8 rounded-full p-0", className)}
        >
          {ready ? <TickCircleFilled className="text-highlight size-5" aria-hidden="true" />
            : status.state === "error" ? <Warning2Filled className="size-5" aria-hidden="true" />
            : (
              <>
                <ShareRing share={ringShare(status)} quiet={!!stopped} className="absolute inset-0 m-auto size-7" />
                <Import3Filled className="size-3.5" aria-hidden="true" />
              </>
            )}
        </Button>
      </PopoverTrigger>
      <span role="status" className="sr-only">{says}</span>
      <PopoverContent
        align="end"
        sideOffset={8}
        collisionPadding={24}
        aria-label="Voice Setup"
        onOpenAutoFocus={(event) => event.preventDefault()}
        onPointerEnter={() => setup.hold(true)}
        onPointerLeave={() => setup.hold(false)}
        onFocus={() => setup.hold(true)}
        onBlur={() => setup.hold(false)}
        className="flex w-[calc(100vw-3rem)] flex-col sm:w-75 gap-3.5 rounded-xl border-0 px-4 py-3.5 shadow-2xl"
      >
        {ready ? (
          <CardLine title="Voice Is Ready" line={canTalk ? undefined : "Open a chat and press its microphone."}>
            {canTalk ? <Button type="button" size="sm" onClick={setup.startTalking}>Start Talking</Button> : null}
          </CardLine>
        ) : stopped ? (
          <CardLine title={stopped.title} line={stopped.line}>
            <Button type="button" size="sm" onClick={() => void setup.start()}>{stopped.button}</Button>
          </CardLine>
        ) : (
          <>
            <div className="flex items-baseline justify-between gap-3">
              <p className="text-[15px] font-semibold">Setting Up Voice</p>
              <p className="text-muted-foreground text-xs">{timeLeft(status)}</p>
            </div>
            <dl className="flex flex-col gap-2.5 text-[13px]">
              {PARTS.map(([part, name]) => {
                const bytes = status.parts[part];
                return bytes ? (
                  <div key={part} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1.5">
                    <dt>{name}</dt>
                    <dd className="text-muted-foreground tabular-nums">{bytes.downloaded >= bytes.total ? "Done" : amount(bytes)}</dd>
                    <dd className="col-span-2" aria-hidden="true"><Bar share={shareOf(bytes)} /></dd>
                  </div>
                ) : null;
              })}
            </dl>
            <div className="-mb-1.5 flex items-center justify-between gap-3">
              <p className="text-muted-foreground text-xs tabular-nums">{amount(status)}</p>
              <Button type="button" size="sm" variant="ghost" className="-mr-3" onClick={() => void setup.pause()}>Pause</Button>
            </div>
          </>
        )}
      </PopoverContent>
    </Popover>
  );
}
