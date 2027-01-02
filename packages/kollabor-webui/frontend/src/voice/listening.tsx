import { useCallback, useState } from "react";
import { Button } from "@/components/ui/button";
import type { Ear } from "./listen";
import { microphoneTrouble } from "./microphone";
import { troubleWith } from "./room-controller";
import { useVoiceLevel } from "./voice-buttons";
import { allowMicrophone } from "./voice-room";

// What every place that hears this device's microphone outside a talk shows: Settings > Voice, and a text field.

const BARS = [0.5, 0.9, 0.7, 1, 0.6, 0.85, 0.45, 0.75];

/** Bars that follow the voice of whoever talks. */
export function Levels({ level }: Pick<Ear, "level">) {
  const bars = useVoiceLevel(level);
  return (
    <span ref={bars} aria-hidden="true" className="flex h-6 items-center gap-[3px]">
      {BARS.map((share) => (
        <span key={share} className="bg-highlight w-1 rounded-sm" style={{ height: `max(4px, calc(${22 * share}px * var(--voice-level, 0)))` }} />
      ))}
    </span>
  );
}

/** Why there is no microphone, and the button that helps. */
export function useMicrophoneTrouble(phone: boolean) {
  const [now, setNow] = useState<{ why: ReturnType<typeof troubleWith>; again: () => Promise<boolean> } | null>(null);
  /** Returns whether the browser said no. */
  const failed = useCallback((error: unknown, again: () => Promise<boolean>) => {
    const why = troubleWith(error);
    setNow({ why, again });
    return why === "blocked";
  }, []);
  const { line, button } = now?.why ? microphoneTrouble(now.why, phone) : { line: "The microphone did not open.", button: "Try Again" };
  const press = () => now?.why === "blocked"
    ? allowMicrophone(now.again, () => setNow({ ...now, why: "denied" }))
    : now?.again();
  return {
    failed,
    clear: useCallback(() => setNow(null), []),
    element: now ? (
      <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[13px]">
        <span>{line}</span>
        <Button type="button" size="sm" variant="secondary" onClick={() => void press()}>{button}</Button>
      </div>
    ) : null,
  };
}
