import { cloneElement, useEffect, type ComponentProps, type ReactElement, type ReactNode } from "react";
import { Microphone2Filled, MicrophoneSlashFilled, TickCircleFilled } from "@aliimam/icons";
import type { MascotAvatar } from "@/components/agents/Avatar";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { inPhoneApp } from "@/utils/page-route";
import { Bar, useVoiceSetup } from "@/voice/setup-ring";
import { CrossMark } from "@/voice/voice-buttons";
import { useSound, VoiceNames, VOICES } from "@/voice/voice-names";
import { voiceLine } from "@/voice/voice-settings";
import { amount, elsewhere, goesTo, roughly, shareOf, timeLeft, trouble, type Away, type VoiceSetupStatus } from "@/voice/voice-setup";

const SAMPLE_LINE = "This is how I sound. What are we building today?";

export type VoiceFace = ReactElement<ComponentProps<typeof MascotAvatar>>;

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3.5 max-lg:gap-3">
      <h4 className="text-base font-semibold">{title}</h4>
      {children}
    </section>
  );
}

function PickVoice({ picked, onPick, face }: { picked: string | null; onPick: (voice: string) => void; face?: VoiceFace }) {
  const mobile = useIsMobile();
  const { playing, failed, play, element } = useSound();
  return (
    <Part title="Pick a Voice">
      <VoiceNames
        names={VOICES.map(({ name }) => name)}
        picked={picked}
        playing={playing}
        onPick={(name) => {
          onPick(name);
          void play(name, VOICES.find((voice) => voice.name === name)!.url);
        }}
        className="grid-cols-2 sm:grid-cols-[repeat(auto-fill,minmax(6.75rem,1fr))]"
      />
      <div className="flex items-center gap-3 sm:pt-2">
        {face ? <span className="-ml-3 flex shrink-0 sm:-ml-5">{cloneElement(face, { size: mobile ? 96 : 184, state: playing ? "speaking" : "idle" })}</span> : null}
        <p role="status" className={cn("bg-foreground/[0.06] min-w-0 rounded-2xl px-4 py-3 text-[15px]", !playing && "text-muted-foreground")}>
          {failed ? "This sample cannot play here." : playing ? SAMPLE_LINE : "Press a name to hear it."}
        </p>
      </div>
      {element}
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

function HowItWorks({ status, phone, onChoose }: { status: VoiceSetupStatus; phone: boolean; onChoose?: () => void }) {
  return (
    <Part title="How It Works">
      <ul className="flex flex-col gap-4 text-sm max-lg:gap-3">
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
        {voiceLine(goesTo(status, phone))}{" "}
        Only the words go to the agent's model, the same as when you type.
      </p>
      {onChoose ? <Button type="button" size="sm" variant="secondary" className="self-start" onClick={onChoose}>Choose Where It Runs</Button> : null}
    </Part>
  );
}

function headline(status: VoiceSetupStatus, phone: boolean, canTalk: boolean): string {
  const other = elsewhere(status);
  if (status.state === "ready") return canTalk ? "Press Start Talking. That is all." : "Open a chat and press its microphone. That is all.";
  if (status.state === "needed") return `Talk to your agents instead of typing.${other ? ` ${other} hears you and speaks.` : ""}`;
  if (status.state === "running") {
    if (status.downloaded >= status.total) return "Everything is here. Kollab gets it ready now.";
    if (other) {
      const what = status.server ? `${phone ? "your" : "this"} computer` : "both computers";
      return `${other} hears you and speaks. Kollab gets ${what} ready, only this once. ${status.voice ? "Pick a voice meanwhile, or close this." : "You can close this meanwhile."}`;
    }
    return phone
      ? `Voice downloads to ${status.computer}, not to this phone. Pick a voice meanwhile, or close this.`
      : `Kollab is downloading voice, ${roughly(status.total)}, only this once. Pick a voice meanwhile, or close this and keep working.`;
  }
  return status.downloaded < status.total ? "The download is paused." : "Everything is here, but voice did not start.";
}

const WHY_AWAY: Record<Away, [string, string]> = {
  off: ["Is Off", "Turn it on, or pick another computer."],
  closed: ["Is Closed to Other Computers", "In Kollab on that computer, open Settings, then Network, and set Trust to Open. Or pick another computer."],
  old: ["Needs a Newer Kollab", "Update Kollab there, or pick another computer."],
};

/** No computer hears and speaks for this one: it cannot run voice itself, or the other one does not answer (#904). */
function Nowhere({ status, phone, onChoose }: { status: VoiceSetupStatus; phone: boolean; onChoose: () => void }) {
  const [why, help] = WHY_AWAY[status.problem?.kind as Away] ?? WHY_AWAY.off;
  const away = status.state === "away";
  return (
    <div className="flex min-h-0 flex-1 flex-col items-start gap-4 overflow-y-auto px-4 pt-1 pb-6 sm:px-6">
      <div>
        <h3 className="text-2xl font-semibold tracking-tight break-words">{away ? `${status.computer} ${why}` : `Voice Cannot Run on ${phone ? "Your" : "This"} Computer`}</h3>
        <p className="text-muted-foreground mt-1.5 text-sm">
          {away ? `Voice runs there. ${help}` : "It needs a Mac with an Apple chip. Another of your computers can hear you and speak, or a server."}
        </p>
      </div>
      <Button type="button" onClick={onChoose}>Choose Where It Runs</Button>
    </div>
  );
}

/** The whole first setup on one page, in Settings > Voice (#2976). */
export default function VoiceSetupPage({ face, onClose }: { face?: VoiceFace; onClose: () => void }) {
  const { setup, status, canTalk } = useVoiceSetup();
  const phone = inPhoneApp(window.location.pathname);
  const nowhere = status?.state === "away" || status?.state === "unsupported";
  useEffect(() => {
    if (!nowhere) setup?.shown();
  }, [setup, nowhere]);
  if (!setup || !status) return null;
  if (nowhere) return <Nowhere status={status} phone={phone} onChoose={setup.chooseComputer} />;
  const ready = status.state === "ready";
  const stopped = trouble(status);
  return (
    <>
      <div className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-4 pt-1 pb-6 sm:px-6 max-lg:gap-4">
        <div>
          <h3 className="text-2xl font-semibold tracking-tight">{ready ? "Voice Is Ready" : "Set Up Voice"}</h3>
          <p className="text-muted-foreground mt-1.5 text-sm">{headline(status, phone, canTalk)}</p>
        </div>
        <div className="grid gap-x-11 gap-y-7 max-lg:gap-y-4 xl:grid-cols-2">
          {status.voice ? <PickVoice picked={status.voice} onPick={(voice) => void setup.pick(voice)} face={face} /> : null}
          <HowItWorks status={status} phone={phone} onChoose={ready ? undefined : setup.chooseComputer} />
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
