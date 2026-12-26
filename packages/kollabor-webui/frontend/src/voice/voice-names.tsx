import { PlayCircleFilled, TickCircleFilled } from "@aliimam/icons";
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/** Every voice says the same line. The files come with Kollab, so they play before anything is downloaded. */
const SAMPLES = import.meta.glob<string>("./samples/*.mp3", { eager: true, query: "?url", import: "default" });
export const VOICES = Object.entries(SAMPLES).map(([file, url]) => {
  const name = file.slice(file.lastIndexOf("/") + 1, -".mp3".length);
  return { name: name[0].toUpperCase() + name.slice(1), url };
});

/** One sound at a time: a new one ends the one before. */
export function useSound() {
  const sound = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const audio = sound.current;
    return () => audio?.pause();
  }, []);
  const play = async (name: string, url: string) => {
    const audio = sound.current;
    if (!audio) return;
    audio.src = url;
    setFailed(false);
    setPlaying(name);
    try {
      await audio.play();
    } catch (error) {
      // Another one was pressed before this one could start.
      if ((error as Error).name === "AbortError") return;
      setPlaying(null);
      setFailed(true);
    }
  };
  return { playing, failed, play, element: <audio ref={sound} onEnded={() => setPlaying(null)} /> };
}

/** The names of the voices. A voice with a sound says its line when it is pressed. */
export function VoiceNames({ names, picked, playing, sounds = true, onPick, className }: {
  names: readonly string[];
  picked: string | null;
  playing: string | null;
  sounds?: boolean;
  onPick: (name: string) => void;
  className?: string;
}) {
  return (
    <div role="group" aria-label="Agent Voice" className={cn("grid gap-1", className)}>
      {names.map((name) => {
        const yours = name === picked;
        return (
          <button
            key={name}
            type="button"
            aria-pressed={yours}
            onClick={() => onPick(name)}
            className={cn(
              "text-muted-foreground hover:text-foreground focus-visible:ring-ring flex h-9.5 min-w-0 items-center gap-2.5 rounded-lg px-3 text-left text-sm font-medium outline-none focus-visible:ring-2 pointer-coarse:h-11",
              yours && "bg-foreground/[0.1] text-foreground",
            )}
          >
            {playing === name ? <span className="voice-bars text-highlight" aria-hidden="true"><i /><i /><i /></span>
              : yours ? <TickCircleFilled className="text-highlight size-4.5" aria-hidden="true" />
              : sounds ? <PlayCircleFilled className="size-4.5" aria-hidden="true" />
              : <Unpicked />}
            {name}
          </button>
        );
      })}
    </div>
  );
}

/** The empty circle of a choice that is not yours. */
export function Unpicked() {
  return <span aria-hidden="true" className="border-foreground/30 size-4.5 shrink-0 rounded-full border-2" />;
}
