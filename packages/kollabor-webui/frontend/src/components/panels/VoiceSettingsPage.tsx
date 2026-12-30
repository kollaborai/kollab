import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { ArrowRight2Filled, TickCircleFilled } from "@aliimam/icons";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { inPhoneApp } from "@/utils/page-route";
import {
  listMicrophones, onMicrophonePick, pickedMicrophone, pickMicrophone, type DeviceMicrophone,
} from "@/voice/device-microphone";
import { listen, type Ear } from "@/voice/listen";
import { microphoneTrouble } from "@/voice/microphone";
import { troubleWith } from "@/voice/room-controller";
import { Bar, useVoiceSetup } from "@/voice/setup-ring";
import { useVoiceLevel } from "@/voice/voice-buttons";
import { Unpicked, useSound, VoiceNames, VOICES } from "@/voice/voice-names";
import { allowMicrophone, REACHABLE } from "@/voice/voice-room";
import {
  answersLine, kokoroName, modelInUse, MODELS, reasonOf, SOUND, THINKING, TONES, useVoiceSettings, whereLine,
  type Reading, type Tone, type VoiceModel, type VoiceSettings,
} from "@/voice/voice-settings";
import { moves, shareOf, size, trouble } from "@/voice/voice-setup";

type Page = ReturnType<typeof useVoiceSettings> & { settings: VoiceSettings; phone: boolean };

/** What each voice says in each way of talking. The files come with Kollab. */
const TONE_SOUNDS = import.meta.glob<string>("../../voice/tones/*.mp3", { eager: true, query: "?url", import: "default" });
const toneSound = (voice: string, tone: Tone) => TONE_SOUNDS[`../../voice/tones/${voice.toLowerCase()}-${tone}.mp3`];

const NOTE = "text-muted-foreground text-[13px]";
/** In light, buttons and fields are as gray as a card. On this one they are darker. */
const CARD = "bg-muted/50 not-dark:[--secondary:var(--input)] rounded-xl p-4";
const FIELD = "bg-foreground/[0.08] focus-visible:bg-foreground/[0.14]";

/** One setting: its name, what you change, and More for the parts that most people never need. */
function Setting({ name, title = name, more, wrong, children }: {
  name: string;
  title?: ReactNode;
  more?: ReactNode;
  wrong?: string | null;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const details = useId();
  return (
    <section aria-label={name} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-5 gap-y-1 @xl:grid-cols-[9.5rem_minmax(0,1fr)_auto]">
      <h3 className={cn("flex min-h-9 items-center gap-2 text-sm font-semibold", more && "pointer-coarse:min-h-11")}>{title}</h3>
      <div className={cn("col-span-full row-start-2 flex min-w-0 flex-col gap-1.5 @xl:col-start-2 @xl:row-start-1", more ? "@xl:col-end-3" : "@xl:col-end-4")}>
        {children}
        {wrong ? <p role="alert" className="text-destructive text-[13px] break-words">{wrong}</p> : null}
      </div>
      {more ? (
        <Button
          type="button"
          variant="ghost"
          aria-expanded={open}
          aria-controls={details}
          aria-label={`More for ${name}`}
          onClick={() => setOpen(!open)}
          className="text-muted-foreground -mr-2 gap-1.5 px-2.5 text-[13px] font-normal has-[>svg]:px-2.5 pointer-coarse:h-11"
        >
          More
          <ArrowRight2Filled aria-hidden="true" className={cn("size-3 transition-transform motion-reduce:transition-none", open && "rotate-90")} />
        </Button>
      ) : null}
      {more && open ? (
        <div id={details} className={cn(CARD, "col-span-full mt-1.5")}>{more}</div>
      ) : null}
    </section>
  );
}

const Line = ({ children }: { children: ReactNode }) => <div className="flex min-h-9 flex-wrap items-center gap-x-3 gap-y-1.5">{children}</div>;

/** A part of More. */
function Detail({ name, id, help, children }: { name: string; id?: string; help?: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-1.5">
      {id ? <Label htmlFor={id} className="text-[13px]">{name}</Label> : <span className="text-[13px] font-medium">{name}</span>}
      {children}
      {help ? <p className="text-muted-foreground text-xs">{help}</p> : null}
    </div>
  );
}

const FIT = {
  narrow: "grid gap-x-8 gap-y-4.5 grid-cols-[repeat(auto-fit,minmax(min(100%,12.5rem),1fr))]",
  wide: "grid gap-x-8 gap-y-4.5 grid-cols-[repeat(auto-fit,minmax(min(100%,17rem),1fr))]",
};

function Segments<T extends string>({ name, options, value, onPick }: {
  name: string;
  options: readonly (readonly [T, string, ...unknown[]])[];
  value: T;
  onPick: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={name} className={segmentedTrack}>
      {options.map(([id, label]) => (
        <button key={id} type="button" aria-pressed={id === value} onClick={() => onPick(id)} className={segmentedItem(id === value, "pointer-coarse:min-h-10")}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** What the person typed and did not save yet. `done` saves it, and so does closing the page. */
function useTyped(save: (typed: string) => void) {
  const [typed, setTyped] = useState<string | null>(null);
  const last = useRef(() => {});
  last.current = () => { if (typed !== null) save(typed); };
  useEffect(() => () => last.current(), []);
  return { typed, setTyped, done: useCallback(() => last.current(), []) };
}

/** Saved when the person is done with it. What does not fit stays as it was typed and is not saved. */
function NumberField({ name, help, unit, value, min, max, whole, onSave }: {
  name: string;
  help: string;
  unit?: string;
  value: number;
  min: number;
  max: number;
  whole?: boolean;
  onSave: (value: number) => void;
}) {
  const id = useId();
  const numberOf = (text: string) => {
    const number = Number(text.trim().replace(",", ".") || NaN);
    return number >= min && number <= max && (!whole || Number.isInteger(number)) ? number : null;
  };
  const { typed, setTyped, done } = useTyped((text) => {
    const number = numberOf(text);
    if (number === null) return;
    setTyped(null);
    if (number !== value) onSave(number);
  });
  return (
    <Detail name={name} id={id} help={help}>
      <span className="flex items-center gap-2 text-[13px]">
        <Input
          id={id}
          inputMode={whole ? "numeric" : "decimal"}
          autoComplete="off"
          value={typed ?? String(value)}
          aria-invalid={(typed !== null && numberOf(typed) === null) || undefined}
          onChange={(event) => setTyped(event.target.value)}
          onBlur={done}
          onKeyDown={(event) => { if (event.key === "Enter") done(); }}
          className={cn(FIELD, "h-8.5 w-20 pointer-coarse:h-11")}
        />
        {unit}
      </span>
    </Detail>
  );
}

/** What stopped a model. The setup's own words. */
function Stopped({ page, model, className }: { page: Page; model: VoiceModel; className?: string }) {
  const stopped = trouble(page.settings.models[model]);
  return stopped ? <span role="status" className={cn(NOTE, "break-words", className)}>{stopped.title}. {stopped.line}</span> : null;
}

/** How far a model is, or the button that brings it. */
function ModelDownload({ page, model, use, button = "Download", label }: {
  page: Page;
  model: VoiceModel;
  /** Voice switches over to it when it is here. */
  use: boolean;
  button?: string;
  label: string;
}) {
  const state = page.settings.models[model];
  const stopped = trouble(state);
  const bring = () => void page.send("models", `/voice/models/${model}`, "POST", JSON.stringify({ use }));
  if (moves(state) && !stopped) {
    const share = shareOf(state);
    return (
      <span role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor(100 * share)} className="text-muted-foreground flex min-h-8 items-center gap-2.5 text-[13px] tabular-nums">
        <Bar share={share} className="w-21" />
        {Math.floor(100 * share)}%
      </span>
    );
  }
  return <Button type="button" size="sm" variant="secondary" aria-label={stopped ? undefined : label} onClick={bring}>{stopped?.button ?? button}</Button>;
}

const SPEAKERS = [["vibevoice", "VibeVoice", "Sounds the most real."], ["kokoro", "Kokoro", "Lighter and faster, with 28 voices."]] as const;
type Speaker = (typeof SPEAKERS)[number][0];

function SpeaksWith({ page }: { page: Page }) {
  const { preferences, models, own_voice } = page.settings;
  const speaks = preferences.tts_engine;
  const other: Speaker = speaks === "kokoro" ? "vibevoice" : "kokoro";
  const [pressed, setPressed] = useState<Speaker | null>(null); // it does not speak yet
  const shown = pressed ?? (models[other].use ? other : speaks);
  const file = useRef<HTMLInputElement>(null);
  const pick = (next: Speaker) => {
    setPressed(next);
    if (models[next].state === "ready") void page.send("voice", `/voice/models/${next}`, "POST", JSON.stringify({ use: true })).then(() => setPressed(null));
  };
  const nameOf = (id: Speaker) => SPEAKERS.find(([it]) => it === id)![1];
  return (
    <div className={FIT.narrow}>
      <Detail name="Speaks With" help={SPEAKERS.find(([id]) => id === shown)![2]}>
        <Segments name="Speaks With" options={SPEAKERS} value={shown} onPick={pick} />
      </Detail>
      {models[shown].state !== "ready" ? (
        <Detail name={moves(models[shown]) ? `Downloading ${nameOf(shown)}` : `${nameOf(shown)} Is Not Downloaded`} help={`${nameOf(speaks)} speaks until it is here.`}>
          <Stopped page={page} model={shown} />
          <ModelDownload page={page} model={shown} use button={`Download, ${size(models[shown].total)}`} label={`Download ${nameOf(shown)}`} />
        </Detail>
      ) : shown === "kokoro" ? (
        <NumberField name="Speed" help="0.5 to 2. Higher talks faster." value={preferences.kokoro_speed} min={0.5} max={2} onSave={(kokoro_speed) => void page.save("voice", { kokoro_speed })} />
      ) : (
        <>
          <NumberField name="Steps" help="1 to 20. More sounds better and takes longer." value={preferences.vibevoice_steps} min={1} max={20} whole onSave={(vibevoice_steps) => void page.save("voice", { vibevoice_steps })} />
          <NumberField name="Guidance" help="1 to 3. Higher keeps closer to the picked voice." value={preferences.vibevoice_cfg} min={1} max={3} onSave={(vibevoice_cfg) => void page.save("voice", { vibevoice_cfg })} />
          <Detail name="Your Own Voice" help="Used in place of the seven voices.">
            <span className="flex max-w-full items-center gap-2 text-[13px]">
              {own_voice ? <span className="truncate">{own_voice}</span> : null}
              <Button type="button" size="sm" variant="secondary" onClick={() => own_voice ? void page.send("voice", "/voice/own-voice", "DELETE") : file.current?.click()}>
                {own_voice ? "Remove" : "Choose File"}
              </Button>
            </span>
            <input
              ref={file}
              type="file"
              accept=".pt"
              hidden
              aria-label="Your Own Voice"
              onChange={(event) => {
                const [voice] = event.target.files ?? [];
                event.target.value = ""; // the same file can be picked again
                if (voice) void page.send("voice", `/voice/own-voice?name=${encodeURIComponent(voice.name)}`, "POST", voice);
              }}
            />
          </Detail>
        </>
      )}
    </div>
  );
}

const BARS = [0.5, 0.9, 0.7, 1, 0.6, 0.85, 0.45, 0.75];
const TEST_MS = 10_000;

/** Bars that follow the voice of whoever talks. */
function Levels({ level }: Pick<Ear, "level">) {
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
function useMicrophoneTrouble(phone: boolean) {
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

function MicrophoneSetting({ phone }: { phone: boolean }) {
  const [list, setList] = useState<Awaited<ReturnType<typeof listMicrophones>>>(null);
  const picked = useSyncExternalStore(onMicrophonePick, pickedMicrophone);
  const [ear, setEar] = useState<Ear | null>(null);
  const there = useRef(true);
  const { failed, clear, element } = useMicrophoneTrouble(phone);
  const look = useCallback(() => void listMicrophones().then(setList, () => undefined), []);
  useEffect(() => {
    there.current = true;
    look();
    navigator.mediaDevices.addEventListener("devicechange", look);
    return () => {
      there.current = false;
      navigator.mediaDevices.removeEventListener("devicechange", look);
    };
  }, [look]);
  useEffect(() => {
    if (!ear) return;
    const over = setTimeout(() => setEar(null), TEST_MS);
    return () => {
      clearTimeout(over);
      ear.stop();
    };
  }, [ear]);
  const test = async (): Promise<boolean> => {
    clear();
    try {
      const next = await listen();
      if (!there.current) next.stop();
      else setEar(next);
      look(); // now the browser says their names
      return false;
    } catch (error) {
      return failed(error, test);
    }
  };
  const away = list && picked && !list.all.some(({ id }) => id === picked.id) ? picked : null;
  const now = picked && !away ? picked.label : list?.own;
  const device = phone ? "phone" : "computer";
  const choices: { microphone: DeviceMicrophone | null; label: string; note?: string }[] = [
    { microphone: null, label: `Same as This ${phone ? "Phone" : "Computer"}`, note: list ? `${list.own} right now` : undefined },
    ...(list?.all ?? []).map((microphone) => ({ microphone, label: microphone.label })),
    ...(away ? [{ microphone: away, label: away.label, note: "not connected" }] : []),
  ];
  return (
    <Setting
      name="Microphone"
      more={(
        <div className="flex flex-col gap-3.5">
          <div role="group" aria-label="Microphone" className="-mx-3 -mt-1 flex flex-col gap-0.5">
            {choices.map(({ microphone, label, note }) => {
              const yours = microphone?.id === picked?.id;
              return (
                <button
                  key={microphone?.id ?? ""}
                  type="button"
                  aria-pressed={yours}
                  onClick={() => {
                    pickMicrophone(microphone);
                    if (ear) void test();
                  }}
                  className="hover:bg-foreground/[0.05] focus-visible:ring-ring flex min-h-9.5 items-center gap-2.5 rounded-lg px-3 py-1 text-left text-sm outline-none focus-visible:ring-2 pointer-coarse:min-h-11"
                >
                  {yours ? <TickCircleFilled className="text-highlight size-4.5 shrink-0" aria-hidden="true" /> : <Unpicked />}
                  <span className="flex min-w-0 flex-wrap items-baseline gap-x-2.5">
                    <span className="font-medium">{label}</span>
                    {note ? <span className={NOTE}>{note}</span> : null}
                  </span>
                </button>
              );
            })}
          </div>
          <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2">
            <Button type="button" size="sm" variant="secondary" onClick={() => ear ? setEar(null) : void test()}>{ear ? "Stop" : "Test"}</Button>
            {ear ? <><Levels level={ear.level} /><span role="status" className={NOTE}>Say something. The bars follow your voice.</span></>
              : <span className={NOTE}>{list ? null : "Press Test to see the names of your microphones. "}{phone ? "This is for this phone only. Your computers use their own microphones." : "This is for this computer only. Your phone uses its own microphone."}</span>}
          </div>
          {element}
        </div>
      )}
    >
      <Line>
        <span className="text-sm">{now ?? `The one your ${device} uses`}</span>
        {away ? <span role="status" className={NOTE}>{away.label} is not connected</span>
          : now ? <span className={NOTE}>{picked ? `only on this ${phone ? "phone" : "computer"}` : `the one your ${device} uses`}</span> : null}
      </Line>
    </Setting>
  );
}

const SAVE_MS = 800;

/** Saved while the person types, and when they leave. */
function Instructions({ value, onSave }: { value: string; onSave: (text: string) => void }) {
  const id = useId();
  const { typed, setTyped, done } = useTyped((text) => { if (text !== value) onSave(text); });
  useEffect(() => {
    if (typed === null) return;
    const pause = setTimeout(done, SAVE_MS);
    return () => clearTimeout(pause);
  }, [typed, done]);
  return (
    <Detail name="Instructions" id={id} help="The agent gets this once, when you turn voice on, together with how it talks.">
      <textarea
        id={id}
        rows={4}
        value={typed ?? value}
        onChange={(event) => setTyped(event.target.value)}
        onBlur={() => {
          done();
          setTyped(null);
        }}
        className={cn(FIELD, "w-full resize-y rounded-lg px-3 py-2 text-[13px] leading-normal outline-none pointer-coarse:text-base")}
      />
    </Detail>
  );
}

/** Read aloud for a voiceprint. It has most sounds of English and lasts longer than the 30 seconds that count. */
const PASSAGE = "On quiet mornings I make coffee, open the window and listen to the birds. Then I check my notes, fix whatever broke overnight and plan the day. My favorite lunch is a warm bowl of soup with fresh bread. In the evening we walk the dog past the park, talk about the weather, and watch the sky turn orange, purple and gray before it gets dark. On weekends I drive to the lake with a thermos of tea and a good book. The water is cold, but the view is worth the trip, and nobody asks me for anything until the sun goes down. I always bring a jacket, because the wind picks up around five.";
const STEP_MS = 500;
const MOST_BYTES = 64_000; // two seconds of sound, the most that the engine takes at once
const goesOn = (reading: Reading | null) => reading?.state === "preparing" || reading?.state === "reading";

/** Record the person with this device's microphone. The engine learns from the sound and keeps none of it. */
function useReading(api: EngineApi, phone: boolean, onDone: () => void) {
  const [reading, setReading] = useState<Reading | null>(null);
  const end = useRef<(() => void) | null>(null);
  const { failed, clear, element } = useMicrophoneTrouble(phone);
  useEffect(() => () => end.current?.(), []);
  const start = async (): Promise<boolean> => {
    clear();
    let open = true;
    let ear: Ear | null = null;
    const unsent: Blob[] = [];
    const close = () => {
      open = false;
      end.current = null;
      ear?.stop();
    };
    end.current = () => {
      close();
      setReading(null);
      void api.request("/voice/voiceprint/reading", { method: "DELETE" }).catch(() => undefined);
    };
    setReading({ state: "preparing", detail: "" });
    try {
      ear = await listen((sound) => unsent.push(new Blob([sound])));
    } catch (error) {
      if (!open) return false;
      close();
      setReading(null);
      return failed(error, start);
    }
    try {
      let now = await api.json<Reading>("/voice/voiceprint", { method: "POST" });
      while (open && goesOn(now)) {
        setReading(now);
        await new Promise((next) => setTimeout(next, STEP_MS));
        const heard = new Blob(unsent.splice(0));
        const body = heard.slice(0, MOST_BYTES);
        if (heard.size > MOST_BYTES) unsent.unshift(heard.slice(MOST_BYTES));
        if (open && body.size) now = await api.json<Reading>("/voice/voiceprint/sound", { method: "POST", body, headers: SOUND });
      }
      if (!open) return false;
      setReading(now.state === "done" ? null : now);
      if (now.state === "done") onDone();
    } catch (error) {
      if (open) setReading({ state: "error", detail: reasonOf(error) });
    } finally {
      if (open) close();
      ear.stop();
    }
    return false;
  };
  return { reading, start, cancel: () => end.current?.(), element };
}

function OnlyMyVoice({ api, page }: { api: EngineApi; page: Page }) {
  const { settings, phone, refresh, save, send, wrong } = page;
  const { speaker_gate: on, speaker_threshold, context_lines } = settings.preferences;
  const { reading, start, cancel, element } = useReading(api, phone, () => void refresh());
  const going = goesOn(reading);
  return (
    <Setting
      name="Only My Voice"
      wrong={wrong?.at === "me" ? wrong.line : null}
      more={(
        <div className={FIT.wide}>
          <NumberField name="How Sure It Must Be" unit="percent" help="A line that sounds less like you is left out. Higher keeps more people out, and sometimes you." value={Math.round(100 * speaker_threshold)} min={0} max={100} whole onSave={(percent) => void save("me", { speaker_threshold: percent / 100 })} />
          <NumberField name="Lines Remembered" help={`A line that was left out is not lost. The last ${context_lines} lines go along with the next thing you say.`} value={context_lines} min={1} max={50} whole onSave={(lines) => void save("me", { context_lines: lines })} />
        </div>
      )}
    >
      <label className="flex min-h-9 items-center gap-3">
        <Switch
          aria-label="Only My Voice"
          checked={on}
          onCheckedChange={(speaker_gate) => {
            if (!speaker_gate) cancel();
            void save("me", { speaker_gate });
          }}
          className="data-[state=checked]:bg-highlight [&>span]:bg-white!"
        />
        <span className={NOTE}>Helps Kollab ignore the TV and other people.</span>
      </label>
      {!on ? null : going ? (
        <div className={cn(CARD, "flex max-w-130 flex-col gap-3")}>
          <h4 className="text-[13px] font-semibold">{reading?.state === "reading" ? "Read This Out Loud" : "Getting Ready"}</h4>
          <p className="text-[15px] leading-relaxed">{reading?.state === "reading" ? PASSAGE : "Kollab starts listening first, which can take a minute. Then you see a text here. Read it out loud, alone in a quiet room."}</p>
          <div className="flex items-center gap-3">
            {reading?.state === "reading" ? (
              <>
                <Bar share={(reading.seconds ?? 0) / (reading.target || 30)} className="flex-1" />
                <span role="status" className="text-muted-foreground text-xs tabular-nums">{Math.floor(reading.seconds ?? 0)} of {reading.target} seconds</span>
              </>
            ) : <MetaballLoader size={16} aria-hidden="true" />}
            <Button type="button" size="sm" variant="ghost" className="-my-1.5 -mr-1.5 ml-auto" onClick={cancel}>Cancel</Button>
          </div>
        </div>
      ) : (
        <>
          {reading ? <p role="alert" className="text-destructive text-[13px] break-words">{reading.state === "stopped" ? "The recording stopped, because voice was used in a chat." : reading.detail}</p> : null}
          {element}
          {!REACHABLE ? <p className={NOTE}>{settings.voiceprint ? "Kollab knows your voice. It did not keep the recording." : `Open Kollab on ${settings.computer} to record your voice.`}</p> : settings.voiceprint ? (
            <Line>
              <span className="text-[13px]">Kollab knows your voice. It did not keep the recording.</span>
              <span className="flex gap-1">
                <Button type="button" size="sm" variant="secondary" onClick={() => void start()}>Record Again</Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => void send("me", "/voice/voiceprint", "DELETE")}>Delete</Button>
              </span>
            </Line>
          ) : (
            <Line>
              <Button type="button" size="sm" variant="secondary" onClick={() => void start()}>Record Your Voice</Button>
              <span className={NOTE}>You read a short text for 30 seconds.</span>
            </Line>
          )}
        </>
      )}
    </Setting>
  );
}

/** The voice models of this computer: which are here, which are used, and the button that brings one. */
function Models({ page }: { page: Page }) {
  const { settings, send, wrong } = page;
  return (
    <>
      <p className="text-muted-foreground text-sm">{settings.computer} hears you and speaks. Your agents can be on any of your computers.</p>
      <section aria-label="Models" className="flex flex-col gap-3">
        <h3 className="text-base font-semibold">Models on {settings.computer}</h3>
        {wrong?.at === "models" ? <p role="alert" className="text-destructive text-[13px] break-words">{wrong.line}</p> : null}
        <ul className="flex flex-col gap-1.5">
          {MODELS.map(([id, name, does]) => {
            const model = settings.models[id];
            const here = model.state === "ready";
            return (
              <li key={id} data-model={id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 @xl:grid-cols-[8rem_minmax(0,1fr)_4rem_minmax(9rem,auto)]">
                <span className="col-start-1 row-start-1 text-sm font-semibold">{name}</span>
                <span className={cn(NOTE, "col-start-1 row-start-2 @xl:col-start-2 @xl:row-start-1")}>{does}<span className="@xl:hidden">, <span className="whitespace-nowrap">{size(model.total)}</span></span></span>
                <span className={cn(NOTE, "col-start-3 row-start-1 hidden tabular-nums @xl:block")}>{size(model.total)}</span>
                <span className="col-start-2 row-span-2 row-start-1 flex min-h-9 items-center justify-end text-[13px] @xl:col-start-4 @xl:row-span-1">
                  {here && modelInUse(settings, id) ? (
                    <span className="inline-flex items-center gap-1.5"><TickCircleFilled className="text-highlight size-4" aria-hidden="true" />In Use</span>
                  ) : here && id !== "match" ? (
                    <Button type="button" size="sm" variant="secondary" aria-label={`Use ${name}`} onClick={() => void send("models", `/voice/models/${id}`, "POST", JSON.stringify({ use: true }))}>Use</Button>
                  ) : here ? <span className="text-muted-foreground">Downloaded</span>
                    : <ModelDownload page={page} model={id} use={model.use} label={`Download ${name}`} />}
                </span>
                <Stopped page={page} model={id} className="col-span-full row-start-3 @xl:row-start-2" />
              </li>
            );
          })}
        </ul>
        <p className={NOTE}>Kollab looks for a model on {settings.computer} first, also in the Hugging Face folder, so nothing is downloaded twice.</p>
      </section>
    </>
  );
}

/** Settings > Voice once voice is set up. It is about the computer behind this page, whichever chat is open (#3638). */
export default function VoiceSettingsPage({ api, models, onModels, onProviders }: {
  api: EngineApi;
  /** Show the models of the computer in place of the settings. */
  models: boolean;
  onModels: () => void;
  /** Open this computer's Providers. Null while Settings show another computer's. */
  onProviders: (() => void) | null;
}) {
  const { setup } = useVoiceSetup();
  const state = useVoiceSettings(api);
  const { settings, wrong, save } = state;
  const { playing, failed, play, element } = useSound();
  const phone = inPhoneApp(window.location.pathname);
  if (!settings) {
    return wrong ? <p role="alert" className="text-muted-foreground px-4 py-4 text-sm sm:px-6">{wrong.line}</p>
      : <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;
  }
  const page: Page = { ...state, settings, phone };
  const wrongAt = (at: string) => (wrong?.at === at ? wrong.line : null);
  const { preferences, personality, own_voice } = settings;
  const kokoro = preferences.tts_engine === "kokoro";
  const say = (tone: Tone) => {
    void save("talk", { personality: tone });
    const url = !kokoro && !own_voice && toneSound(preferences.vibevoice_voice, tone);
    if (url) {
      void play(tone, url);
    } else if ("speechSynthesis" in window) {
      // Kokoro and a custom voice have no bundled tone clips. Read the example
      // aloud on this device so choosing a style still has an audible result.
      const example = TONES.find(([name]) => name === tone)?.[2];
      if (example) {
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(example));
      }
    }
  };
  return (
    <div className="@container flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2.5 pb-6 sm:px-6">
      {models ? <Models page={page} /> : (
        <>
          <Setting name="Ready" title={<><TickCircleFilled className="text-highlight size-4.5" aria-hidden="true" />Ready</>}>
            <Line><Button type="button" size="sm" variant="secondary" onClick={() => setup?.shown()}>Run Setup Again</Button></Line>
          </Setting>
          <Setting name="Agent Voice" wrong={wrongAt("voice")} more={<SpeaksWith page={page} />}>
            <VoiceNames
              names={kokoro ? settings.voices.kokoro.map(kokoroName) : settings.voices.vibevoice}
              picked={kokoro ? kokoroName(preferences.kokoro_voice) : own_voice ? null : preferences.vibevoice_voice}
              playing={kokoro ? null : playing}
              sounds={!kokoro}
              onPick={(name) => {
                if (kokoro) return void save("voice", { kokoro_voice: settings.voices.kokoro.find((id) => kokoroName(id) === name) });
                void save("voice", { vibevoice_voice: name });
                const voice = VOICES.find((it) => it.name === name);
                if (voice) void play(name, voice.url);
              }}
              className="grid-cols-[repeat(auto-fill,minmax(6.75rem,1fr))]"
            />
          </Setting>
          {REACHABLE && navigator.mediaDevices ? <MicrophoneSetting phone={phone} /> : null}
          <Setting
            name="How It Talks"
            wrong={wrongAt("talk")}
            more={(
              <div className={FIT.wide}>
                <Instructions value={settings.instructions} onSave={(instructions) => void save("talk", { instructions })} />
                <Detail name="Thinking" help="How long it thinks before it answers. Same as Chat does its best work.">
                  <Segments name="Thinking" options={THINKING} value={settings.reasoning} onPick={(reasoning) => void save("talk", { reasoning })} />
                </Detail>
              </div>
            )}
          >
            <Line><Segments name="How It Talks" options={TONES} value={personality} onPick={say} /></Line>
            <p className={NOTE}>“{TONES.find(([tone]) => tone === personality)![2]}”</p>
            {failed ? <p role="status" className={NOTE}>This sample cannot play here.</p> : null}
          </Setting>
          <OnlyMyVoice api={api} page={page} />
          <Setting name="Runs On">
            <Line>
              <span className="text-sm">{settings.computer}</span>
              <span className={NOTE}>{phone ? "your computer" : "this computer"}</span>
              <Button type="button" size="sm" variant="secondary" className="ml-auto" onClick={onModels}>Models<ArrowRight2Filled className="size-3" aria-hidden="true" /></Button>
            </Line>
          </Setting>
          <Setting name="Answers With">
            <Line>
              <span className="text-sm">The agent itself</span>
              <span className={NOTE}>{answersLine(settings)}</span>
              {onProviders ? <Button type="button" size="sm" variant="secondary" className="ml-auto" onClick={onProviders}>Change in Providers</Button> : null}
            </Line>
          </Setting>
          <p className={NOTE}>{whereLine(settings, phone)}</p>
          {element}
        </>
      )}
    </div>
  );
}
