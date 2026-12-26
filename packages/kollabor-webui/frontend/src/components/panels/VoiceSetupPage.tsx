import { cloneElement, useEffect, useRef, useState, type ComponentProps, type ReactElement, type ReactNode } from "react";
import { Microphone2Filled, MicrophoneSlashFilled, PlayCircleFilled, TickCircleFilled } from "@aliimam/icons";
import type { MascotAvatar } from "@/components/agents/Avatar";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { inPhoneApp } from "@/utils/page-route";
import { Bar, useVoiceSetup } from "@/voice/setup-ring";
import { CrossMark } from "@/voice/voice-buttons";
import { amount, roughly, shareOf, timeLeft, trouble, type VoiceSetupStatus } from "@/voice/voice-setup";

/** Every voice says the same line. The files come with Kollab, so they play before anything is downloaded. */
const SAMPLES = import.meta.glob<string>("../../voice/samples/*.mp3", { eager: true, query: "?url", import: "default" });
const VOICES = Object.entries(SAMPLES).map(([file, url]) => {
  const name = file.slice(file.lastIndexOf("/") + 1, -".mp3".length);
  return { name: name[0].toUpperCase() + name.slice(1), url };
});
const SAMPLE_LINE = "This is how I sound. What are we building today?";

export type VoiceFace = ReactElement<ComponentProps<typeof MascotAvatar>>;

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3.5">
      <h4 className="text-base font-semibold">{title}</h4>
      {children}
    </section>
  );
}

function PickVoice({ picked, onPick, face }: { picked: string | null; onPick: (voice: string) => void; face?: VoiceFace }) {
  const mobile = useIsMobile();
  const sound = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const play = async (voice: (typeof VOICES)[number]) => {
    onPick(voice.name);
    const audio = sound.current;
    if (!audio) return;
    audio.src = voice.url;
    setFailed(false);
    setPlaying(voice.name);
    try {
      await audio.play();
    } catch (error) {
      // Another name was pressed before this one could start.
      if ((error as Error).name === "AbortError") return;
      setPlaying(null);
      setFailed(true);
    }
  };
  useEffect(() => {
    const audio = sound.current;
    return () => audio?.pause();
  }, []);
  return (
    <Part title="Pick a Voice">
      <div role="group" aria-label="Agent Voice" className="grid grid-cols-2 gap-1 sm:grid-cols-[repeat(auto-fill,minmax(6.75rem,1fr))]">
        {VOICES.map((voice) => {
          const yours = voice.name === picked;
          return (
            <button
              key={voice.name}
              type="button"
              aria-pressed={yours}
              onClick={() => void play(voice)}
              className={cn(
                "text-muted-foreground hover:text-foreground focus-visible:ring-ring flex h-9.5 items-center gap-2.5 rounded-lg px-3 text-left text-sm font-medium outline-none focus-visible:ring-2 pointer-coarse:h-11",
                yours && "bg-foreground/[0.1] text-foreground",
              )}
            >
              {playing === voice.name ? <span className="voice-bars text-highlight" aria-hidden="true"><i /><i /><i /></span>
                : yours ? <TickCircleFilled className="text-highlight size-4.5" aria-hidden="true" />
                : <PlayCircleFilled className="size-4.5" aria-hidden="true" />}
              {voice.name}
            </button>
          );
        })}
      </div>
      <div className="flex items-center gap-3 sm:pt-2">
        {face ? <span className="-ml-3 flex shrink-0 sm:-ml-5">{cloneElement(face, { size: mobile ? 96 : 184, state: playing ? "speaking" : "idle" })}</span> : null}
        <p role="status" className={cn("bg-foreground/[0.06] min-w-0 rounded-2xl px-4 py-3 text-[15px]", !playing && "text-muted-foreground")}>
          {failed ? "This sample cannot play here." : playing ? SAMPLE_LINE : "Press a name to hear it."}
        </p>
      </div>
      <audio ref={sound} onEnded={() => setPlaying(null)} />
    </Part>
  );
}

function Sign({ className, icon, children }: { className: string; icon: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-center gap-3.5">
      <span aria-hidden="true" className={cn("flex size-9 shrink-0 items-center justify-center rounded-full", className)}>{icon}</span>
      <span className="min-w-0">{children}</span>
    </li>
  );
}

function HowItWorks({ computer, phone }: { computer: string; phone: boolean }) {
  return (
    <Part title="How It Works">
      <ul className="flex flex-col gap-4 text-sm">
        <Sign className="bg-primary text-primary-foreground" icon={<Microphone2Filled className="size-5" />}>
          Kollab uses this {phone ? "phone" : "computer"}'s microphone. When you are asked, press Allow.
        </Sign>
        <Sign className="bg-highlight text-highlight-foreground" icon={<Microphone2Filled className="size-5" />}>
          Green means Kollab hears you. Just talk. You can talk over the agent.
        </Sign>
        <Sign className="bg-secondary" icon={<MicrophoneSlashFilled className="size-5" />}>
          Press the microphone to mute it. The agent can still answer.
        </Sign>
        <Sign className="bg-secondary" icon={<CrossMark />}>The X turns voice off.</Sign>
      </ul>
      <p className="text-muted-foreground text-[13px]">
        {phone ? `Your voice goes to ${computer}, your own computer, and stays there.` : "Your voice stays on this computer."}{" "}
        Only the words go to the agent's model, the same as when you type.
      </p>
    </Part>
  );
}

function headline(status: VoiceSetupStatus, phone: boolean, canTalk: boolean): string {
  if (status.state === "ready") return canTalk ? "Press Start Talking. That is all." : "Open a chat and press its microphone. That is all.";
  if (status.state === "needed") return "Talk to your agents instead of typing.";
  if (status.state === "running") {
    if (status.downloaded >= status.total) return "Everything is here. Kollab gets it ready now.";
    return phone
      ? `Voice downloads to ${status.computer}, not to this phone. Pick a voice meanwhile, or close this.`
      : `Kollab is downloading voice, ${roughly(status.total)}, only this once. Pick a voice meanwhile, or close this and keep working.`;
  }
  return status.downloaded < status.total ? "The download is paused." : "Everything is here, but voice did not start.";
}

/** The whole first setup on one page, in Settings > Voice (#2976). */
export default function VoiceSetupPage({ face, onClose }: { face?: VoiceFace; onClose: () => void }) {
  const { setup, status, canTalk } = useVoiceSetup();
  const phone = inPhoneApp(window.location.pathname);
  useEffect(() => {
    setup?.shown();
  }, [setup]);
  if (!setup || !status) return null;
  const ready = status.state === "ready";
  const stopped = trouble(status);
  return (
    <>
      <div className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-4 pt-1 pb-6 sm:px-6">
        <div>
          <h3 className="text-2xl font-semibold tracking-tight">{ready ? "Voice Is Ready" : "Set Up Voice"}</h3>
          <p className="text-muted-foreground mt-1.5 text-sm">{headline(status, phone, canTalk)}</p>
        </div>
        <div className="grid gap-x-11 gap-y-7 xl:grid-cols-2">
          {status.voice ? <PickVoice picked={status.voice} onPick={(voice) => void setup.pick(voice)} face={face} /> : null}
          <HowItWorks computer={status.computer} phone={phone} />
        </div>
      </div>
      <footer className="bg-sidebar text-muted-foreground flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3.5 text-[13px] tabular-nums sm:px-6">
        {ready ? (
          <><TickCircleFilled className="text-highlight size-4.5" aria-hidden="true" /><span>Downloaded</span></>
        ) : stopped ? (
          <>
            <span className="min-w-0 break-words">
              {status.state === "paused" ? null : <><b className="text-foreground font-medium">{stopped.title}.</b>{" "}</>}
              {stopped.line}
            </span>
            <Button type="button" size="sm" variant="secondary" onClick={() => void setup.start()}>{stopped.button}</Button>
          </>
        ) : status.state === "needed" ? (
          <span>{roughly(status.total - status.downloaded)} download, one time</span>
        ) : (
          <>
            {status.downloaded < status.total ? <span className="max-sm:hidden">Downloading</span> : null}
            <Bar share={shareOf(status)} className="max-w-33 min-w-10 flex-1" />
            <span>{amount(status)}</span>
            <span className="max-sm:hidden">{timeLeft(status)}</span>
          </>
        )}
        <span className="ml-auto">
          {ready && canTalk ? <Button type="button" onClick={setup.startTalking}>Start Talking</Button>
            : status.state === "needed" ? <Button type="button" onClick={() => void setup.start()}>Set Up Voice</Button>
            : <Button type="button" onClick={onClose}>Close</Button>}
        </span>
      </footer>
    </>
  );
}
