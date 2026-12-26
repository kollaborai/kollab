import { Microphone2Filled, MicrophoneSlashFilled } from "@aliimam/icons";
import { useEffect, useRef, useState } from "react";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Microphone } from "./microphone";

export const ROUND_BUTTON =
  "size-9 shrink-0 rounded-full p-1 active:scale-90 pointer-coarse:size-11 motion-reduce:transition-none";
export const BUTTON_ARRIVES = "animate-in fade-in zoom-in-75 duration-150 motion-reduce:animate-none";

const PRESS = {
  talk: { name: "Talk", card: MENU_CARDS.voiceTalk },
  setup: { name: "Voice setup", card: MENU_CARDS.voiceSetup },
  mute: { name: "Mute", card: MENU_CARDS.voiceMute },
  unmute: { name: "Unmute", card: MENU_CARDS.voiceUnmute },
  off: { name: "Turn voice off", card: MENU_CARDS.voiceOff },
} as const;
const WAITS = { off: "Talk", setup: "Voice setup", starting: "Voice is starting", on: "Turn voice off", muted: "Unmute" } as const;
const SAYS = {
  off: "Voice is off.",
  setup: "",
  starting: "Voice is starting.",
  on: "Kollab hears you.",
  muted: "The microphone is muted.",
} as const;

/** A ring that fills by what is downloaded, and spins when that is not known. A quiet one waits. */
export function ShareRing({ share, quiet, className }: { share: number | null; quiet?: boolean; className?: string }) {
  const around = 2 * Math.PI * 18;
  return (
    <svg
      viewBox="0 0 40 40"
      fill="none"
      strokeWidth="3.4"
      aria-hidden="true"
      className={cn("voice-ring -rotate-90", className)}
      data-spins={share === null || undefined}
    >
      <circle cx="20" cy="20" r="18" className="stroke-foreground/20" />
      <circle cx="20" cy="20" r="18" className={quiet ? "stroke-muted-foreground" : "stroke-highlight"} strokeLinecap="round" strokeDasharray={`${around * (share ?? 0.25)} ${around}`} />
    </svg>
  );
}

export function CrossMark() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" className="size-5" aria-hidden="true">
      <path d="M7 7L17 17M17 7L7 17" />
    </svg>
  );
}

/** Gives an element how loud somebody is, as --voice-level, 0 to 1. Without `level` it stays as it is. */
export function useVoiceLevel(level: (() => number) | null) {
  const element = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!level) return;
    let frame = 0;
    const draw = () => {
      element.current?.style.setProperty("--voice-level", String(level()));
      frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [level]);
  return element;
}

/** Behind the microphone while it listens: it breathes, and follows the voice of whoever talks. */
function Glow({ talking, level }: Pick<Microphone, "talking" | "level">) {
  const glow = useVoiceLevel(talking ? level : null);
  return <span ref={glow} className="voice-glow" data-talking={talking || undefined} aria-hidden="true" />;
}

/** The X and the microphone at the end of the message box: the whole voice screen (#3627). */
export function VoiceButtons({ microphone }: { microphone: Microphone }) {
  const { look, share, waits, talking, press, turnOff, level, about } = microphone;
  const mic = useRef<HTMLButtonElement>(null);
  // A screen reader hears nothing about voice until somebody uses it.
  const [used, setUsed] = useState(false);
  if (!used && look !== "off" && look !== "setup") setUsed(true);
  const card = press ? PRESS[press.does].card : MENU_CARDS.voiceTalk;
  const Icon = look === "muted" ? MicrophoneSlashFilled : Microphone2Filled;
  return (
    <>
      {turnOff ? (
        <MenuHoverCard card={MENU_CARDS.voiceOff} side="top">
          <Button
            type="button"
            size="icon"
            variant="secondary"
            aria-label="Turn voice off"
            className={cn(ROUND_BUTTON, BUTTON_ARRIVES, "z-1")}
            onClick={(event) => {
              // Pressed with a key: this button goes away, so the keyboard goes on from the microphone.
              if (event.detail === 0) mic.current?.focus();
              turnOff();
            }}
          >
            <CrossMark />
          </Button>
        </MenuHoverCard>
      ) : null}
      <MenuHoverCard card={press?.does === "talk" ? { ...card, description: about } : card} side="top" off={!press}>
        <Button
          ref={mic}
          type="button"
          size="icon"
          variant={look === "off" ? "default" : "secondary"}
          aria-label={press ? PRESS[press.does].name : WAITS[look]}
          aria-disabled={press ? undefined : true}
          onClick={() => press?.run()}
          className={cn(
            ROUND_BUTTON,
            "relative",
            look === "on" && "bg-highlight text-highlight-foreground hover:bg-highlight",
            look === "off" && !press && "opacity-50",
          )}
        >
          {look === "on" ? <Glow talking={talking} level={level} /> : null}
          {look === "starting" || look === "setup"
            ? <ShareRing share={share} quiet={waits} className="absolute -inset-[3px] size-[calc(100%+6px)]" /> : null}
          <Icon className="relative size-5" aria-hidden="true" />
        </Button>
      </MenuHoverCard>
      <span role="status" className="sr-only">{used ? SAYS[look] : ""}</span>
    </>
  );
}

/** One line above the message with the one button that fixes it. */
export function VoiceNoticeLine({ line, button, why, onPress }: {
  line: string;
  button?: string | null;
  why?: string;
  onPress?: () => void;
}) {
  return (
    <div role={button ? "alert" : "status"} data-slot="aui_voice-notice" title={why} className="flex min-h-8 min-w-0 flex-wrap items-center gap-x-3 gap-y-1 px-1 text-sm">
      <span className="min-w-36 flex-1">{line}</span>
      {button ? <Button type="button" size="sm" variant="secondary" className="ml-auto" onClick={onPress}>{button}</Button> : null}
    </div>
  );
}
