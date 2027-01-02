import { useEffect, useRef, useState } from "react";
import { Microphone2Filled } from "@aliimam/icons";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { inPhoneApp } from "@/utils/page-route";
import { listen, type Ear } from "./listen";
import { Levels, useMicrophoneTrouble } from "./listening";
import { useVoiceSetup } from "./setup-ring";
import { reasonOf, SOUND } from "./voice-settings";

export type DictateProps = {
  /** What the words are for, as the person knows the field: "What should this panel do?" */
  field: string;
  /** Gets the words when the person is done talking. Nothing is sent anywhere else. */
  onText: (text: string) => void;
  disabled?: boolean;
  /** True from the press until the words are there, so that the form is not sent without them. */
  onBusy?: (busy: boolean) => void;
};

export const MOST_MS = 60_000;

/** A microphone for a text field: press it, talk, press Done Talking. Kollab writes it down on the computer that hears and keeps no sound. */
export function Dictate({ request, field, onText, disabled, onBusy }: DictateProps & Pick<EngineApi, "request">) {
  const [now, setNow] = useState<"ready" | "opening" | "listening" | "writing">("ready");
  const [ear, setEar] = useState<Ear | null>(null);
  const [wrong, setWrong] = useState<{ line: string; setup?: boolean } | null>(null);
  const { failed, clear, element } = useMicrophoneTrouble(inPhoneApp(window.location.pathname));
  const { setup } = useVoiceSetup();
  const turn = useRef(0); // whatever comes back for an earlier press, or after the field is gone, is dropped
  const open = useRef<{ ear: Ear; sound: Blob[] } | null>(null);
  const close = () => {
    const was = open.current;
    open.current = null;
    was?.ear.stop();
    setEar(null);
    return was;
  };
  useEffect(() => () => {
    turn.current += 1;
    open.current?.ear.stop();
  }, []);
  const busy = now !== "ready", tell = useRef(onBusy);
  tell.current = onBusy;
  useEffect(() => {
    if (!busy) return;
    tell.current?.(true);
    return () => tell.current?.(false);
  }, [busy]);

  const trouble = (error: unknown) => {
    close();
    const line = reasonOf(error).replace(/^\d{3}: /, "");
    setWrong({ line, setup: /not set up/.test(line) });
    setNow("ready");
  };

  const start = async (): Promise<boolean> => {
    const mine = ++turn.current;
    clear();
    setWrong(null);
    setNow("opening");
    const sound: Blob[] = [];
    try {
      const next = await listen((heard) => sound.push(new Blob([heard])));
      if (mine !== turn.current) {
        next.stop();
        return false;
      }
      open.current = { ear: next, sound };
      setEar(next);
      setNow("listening");
      // The speech model loads while the person talks. Where voice cannot hear, they know it now and not after a minute.
      request("/voice/dictation", { method: "POST", headers: SOUND }).catch((error: unknown) => {
        if (mine !== turn.current) return;
        turn.current += 1;
        trouble(error);
      });
      return false;
    } catch (error) {
      if (mine !== turn.current) return false;
      setNow("ready");
      return failed(error, start);
    }
  };
  const cancel = () => {
    turn.current += 1;
    close();
    setNow("ready");
  };
  const done = async () => {
    const mine = turn.current;
    const body = new Blob(close()?.sound ?? []);
    setNow("writing");
    try {
      const said = body.size
        ? ((await (await request("/voice/dictation", { method: "POST", body, headers: SOUND })).json()) as { text: string }).text
        : "";
      if (mine !== turn.current) return;
      if (said) onText(said);
      else setWrong({ line: "Kollab heard no words." });
    } catch (error) {
      if (mine === turn.current) trouble(error);
      return;
    }
    setNow("ready");
  };
  const finish = useRef(done);
  finish.current = done;
  useEffect(() => {
    if (!ear) return;
    const over = setTimeout(() => void finish.current(), MOST_MS);
    return () => clearTimeout(over);
  }, [ear]);

  return (
    <div role="group" aria-label={`Microphone for ${field}`} className="flex flex-wrap items-center gap-2 text-[13px]">
      {ear ? (
        <>
          <Levels level={ear.level} />
          <Button type="button" size="sm" className="bg-highlight text-highlight-foreground hover:bg-highlight/90" onClick={() => void done()}>Done Talking</Button>
          <Button type="button" size="sm" variant="ghost" onClick={cancel}>Cancel</Button>
        </>
      ) : now === "writing" || now === "opening" ? <MetaballLoader size={16} /> : (
        <Button type="button" size="sm" variant="ghost" className="-ml-2.5" disabled={disabled} aria-label={`Talk instead of typing: ${field}`} onClick={() => void start()}>
          <Microphone2Filled className="size-4" aria-hidden="true" />Talk
        </Button>
      )}
      <span role="status" className="text-muted-foreground">
        {now === "listening" ? "Listening" : now === "writing" ? "Writing it down" : now === "opening" ? "Opening the microphone" : ""}
      </span>
      {element}
      {wrong ? (
        <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <span>{wrong.line}</span>
          {wrong.setup && setup ? <Button type="button" size="sm" variant="secondary" onClick={setup.open}>Set Up Voice</Button> : null}
        </div>
      ) : null}
    </div>
  );
}
