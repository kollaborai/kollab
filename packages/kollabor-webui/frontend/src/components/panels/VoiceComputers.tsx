import { useId, useState, type ReactNode } from "react";
import { TickCircleFilled } from "@aliimam/icons";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { cn } from "@/lib/utils";
import { onPhone } from "@/voice/microphone";
import { Bar, useVoiceSetup } from "@/voice/setup-ring";
import {
  canBePicked, kindLine, stateLine, useVoiceComputers, withSetup, type ServerFields, type ServerKind, type VoiceComputer,
} from "@/voice/voice-computers";
import { moves, roughly, shareOf, trouble, type VoiceServer } from "@/voice/voice-setup";
import { CARD, Choice, Detail, FIELD, FIT, NOTE, Segments } from "./VoiceParts";

/** A computer or a server of the list. The one that hears and speaks shows how the setup is. */
function Row({ it, name = it.name, note, end, used, yours, off, open, onPick, children }: {
  it: VoiceComputer;
  name?: string;
  note: string;
  /** In place of how voice is on it. */
  end?: string;
  used: boolean;
  yours: boolean;
  off?: boolean;
  open?: boolean;
  onPick: () => void;
  children?: ReactNode;
}) {
  const { setup, status } = useVoiceSetup();
  const shown = used ? withSetup(it, status) : it;
  const stopped = used && status && trouble(status);
  const download = used && !["ready", "running", "unsupported"].includes(shown.state);
  return (
    <li data-computer={it.name} className="flex flex-col">
      <span className={cn("flex items-center rounded-lg", yours && download && "bg-foreground/[0.1]")}>
        <Choice
          filled
          yours={yours}
          name={name}
          note={note}
          end={used && moves(status) && !stopped ? <Progress share={shareOf(status!)} /> : download ? null : end ?? stateLine(shown)}
          off={off}
          open={open}
          onPick={onPick}
        />
        {download ? (
          <Button type="button" size="sm" variant="secondary" className="mr-3 shrink-0" onClick={() => void setup?.start()}>
            {stopped ? stopped.button : `Download, ${roughly((shown.total ?? 0) - (shown.downloaded ?? 0))}`}
          </Button>
        ) : null}
      </span>
      {download && stopped ? <span role="status" className={cn(NOTE, "px-3 pl-10 break-words")}>{stopped.title}. {stopped.line}</span> : null}
      {children}
    </li>
  );
}

/** Settings > Voice > Runs On: what hears and speaks, one of the person's computers (#904) or a server (#3685). */
export function Computers({ api, phone, onChange, onNetwork }: {
  api: EngineApi;
  phone: boolean;
  onChange: () => void;
  onNetwork: () => void;
}) {
  const { status } = useVoiceSetup();
  const computers = useVoiceComputers(api, onChange);
  const { list, wrong, pick } = computers;
  const [opened, setOpened] = useState<ServerKind | null>(null); // null: the one in use, if that is a server
  const nameOf = (id: string) => list?.computers.find((it) => it.id === id)?.name;
  const automatic = nameOf(list?.automatic ?? "");
  const serves = SERVERS.some(({ kind }) => kind === list?.choice);
  const take = (id: string) => {
    setOpened(null);
    void pick(id);
  };
  return (
    <>
      <section aria-label="Your Computers" className="flex flex-col gap-1.5">
        <h3 className="text-base font-semibold">Your Computers</h3>
        {wrong ? <p role="alert" className="text-destructive text-[13px] break-words">{wrong}</p> : null}
        {list ? (
          <ul className="-mx-3 flex flex-col gap-0.5">
            <li className="flex">
              <Choice filled yours={!list.choice} name="Automatic" note={`Takes the best one that is on.${automatic ? ` Right now that is ${automatic}` : ""}`} onPick={() => take("")} />
            </li>
            {list.computers.map((it) => (
              <Row
                key={it.id}
                it={it}
                note={kindLine(it, phone)}
                used={it.id === list.now && it.name === status?.computer} // after a pick, the setup still is about the last one
                yours={it.id === list.choice}
                off={it.id !== list.choice && !canBePicked(it)}
                onPick={() => take(it.id)}
              />
            ))}
          </ul>
        ) : <span className="flex min-h-9.5 items-center"><MetaballLoader size={16} aria-label="Looking for your computers" /></span>}
        {list && !list.automatic && !serves ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <span className={NOTE}>Voice needs a Mac with an Apple chip that is on. You can add one in Network.</span>
            <Button type="button" size="sm" variant="secondary" onClick={onNetwork}>Open Network</Button>
          </div>
        ) : null}
      </section>
      {list?.servers ? (
        <section aria-label="Somewhere Else" className="flex flex-col gap-1.5">
          <h3 className="text-base font-semibold">Somewhere Else</h3>
          <ul className="-mx-3 flex flex-col gap-0.5">
            {SERVERS.map((it) => (
              <Server
                key={it.kind}
                {...it}
                {...computers}
                saved={list.servers![it.kind]}
                yours={list.choice === it.kind}
                open={(opened ?? list.choice) === it.kind}
                onOpen={(open) => setOpened(open ? it.kind : null)}
                phone={phone}
              />
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

const SERVERS: readonly { kind: ServerKind; name: string; what: string }[] = [
  { kind: "server", name: "Your Own Server", what: "A server with a graphics card, yours or your company's" },
  { kind: "online", name: "Online Service", what: "Another company hears you and speaks" },
];
const WAYS = [["livekit", "LiveKit"], ["api", "API"], ["websocket", "WebSocket"]] as const;

type Typed = Omit<ServerFields, "way">;
const NOTHING: Typed = { address: "", speak_address: "", hearing_model: "", speaking_model: "", voice: "", key: null, secret: null };
/** Where the fields start. The service has both halves for one key, and its models are open ones that others offer too. */
const START: Record<ServerKind, ServerFields> = {
  server: { ...NOTHING, way: "api" },
  online: {
    ...NOTHING, way: "api", address: "https://openrouter.ai/api/v1",
    hearing_model: "nvidia/parakeet-tdt-0.6b-v3", speaking_model: "hexgrad/kokoro-82m", voice: "af_heart",
  },
};

type Field = readonly [name: keyof Typed, label: string, example?: string];
const MODELS_AND_VOICE: readonly Field[] = [["hearing_model", "Hearing Model"], ["speaking_model", "Speaking Model"], ["voice", "Voice"]];
/** What Kollab needs to know for each way. */
const FIELDS: Record<VoiceServer["way"], readonly Field[]> = {
  api: [["address", "Address", "https://voice.example.com/v1"], ["key", "API Key"], ...MODELS_AND_VOICE],
  websocket: [
    ["address", "Address for Hearing", "wss://voice.example.com/hear"], ["speak_address", "Address for Speaking", "wss://voice.example.com/speak"],
    ["key", "API Key"], ["voice", "Voice"],
  ],
  livekit: [["address", "Address", "wss://voice.example.com"], ["key", "API Key"], ["secret", "API Secret"], ...MODELS_AND_VOICE],
};

/** A server of the list, and under it what the person tells Kollab about it (#3685). */
function Server({ kind, name, what, list, saved, yours, open, onOpen, pick, tryOut, forget, phone }: {
  kind: ServerKind;
  name: string;
  what: string;
  saved: VoiceServer | null;
  yours: boolean;
  open: boolean;
  onOpen: (open: boolean) => void;
  phone: boolean;
} & Pick<ReturnType<typeof useVoiceComputers>, "list" | "pick" | "tryOut" | "forget">) {
  const { status } = useVoiceSetup();
  const [typed, setTyped] = useState<ServerFields | null>(null); // it stays while another row is open
  return (
    <Row
      it={{ id: kind, name: saved?.host ?? "", here: false, state: "ready" }}
      name={name}
      note={saved && !open ? saved.host : what}
      end={saved ? "" : "Not set up"}
      used={list?.now === kind && saved?.host === status?.computer}
      yours={yours}
      open={open}
      onPick={() => {
        onOpen(!!saved || !open);
        if (saved) void pick(kind);
      }}
    >
      {open ? (
        <ServerForm
          name={name}
          ways={kind === "server"}
          saved={saved}
          fields={typed ?? (saved ? { ...NOTHING, ...saved } : START[kind])}
          changed={!saved || !!typed}
          onType={setTyped}
          tryOut={(fields) => tryOut(kind, fields)}
          forget={() => forget(kind)}
          phone={phone}
        />
      ) : null}
    </Row>
  );
}

function ServerForm({ name, ways, saved, fields, changed, onType, tryOut, forget, phone }: {
  name: string;
  /** The person picks how Kollab talks to it. */
  ways: boolean;
  saved: VoiceServer | null;
  fields: ServerFields;
  /** Voice does not run on what the fields say. */
  changed: boolean;
  /** Null: the fields show what is saved again. */
  onType: (fields: ServerFields | null) => void;
  tryOut: (fields: ServerFields) => Promise<string | null>;
  forget: () => Promise<string | null>;
  phone: boolean;
}) {
  const id = useId();
  const [test, setTest] = useState<"runs" | "passed" | { wrong: string } | null>(null);
  const testing = test === "runs";
  const { way } = fields;
  const kept = { key: saved?.way === way && saved.has_key, secret: saved?.way === way && saved.has_secret };
  const type = (change: Partial<ServerFields>) => {
    if (testing) return;
    setTest(null);
    onType({ ...fields, ...change });
  };
  const run = async () => {
    if (testing) return;
    setTest("runs");
    const asked: ServerFields = { ...NOTHING, key: "", secret: "", way };
    const said = Object.fromEntries(FIELDS[way].map(([field]) => [field, fields[field] ?? (kept[field as "key"] ? null : "")]));
    const wrong = await tryOut({ ...asked, ...said });
    if (!wrong) onType(null);
    setTest(wrong ? { wrong } : "passed");
  };
  const remove = async () => {
    const wrong = await forget();
    if (!wrong) onType(null);
    setTest(wrong ? { wrong } : null);
  };
  return (
    <form
      aria-label={name}
      autoComplete="off"
      className={cn(CARD, "mx-3 mt-1.5 mb-2.5 flex flex-col gap-4.5")}
      onSubmit={(event) => {
        event.preventDefault();
        void run();
      }}
    >
      {ways ? <Detail name="Connects With"><Segments name="Connects With" options={WAYS} value={way} onPick={(next) => type({ way: next })} /></Detail>
        : <p className={NOTE}>You get an API key on the website of the service, and pay there for what you use.</p>}
      <div className={FIT.narrow}>
        {FIELDS[way].map(([field, label, example]) => {
          const hidden = field === "key" || field === "secret";
          return (
            <Detail key={field} name={label} id={`${id}-${field}`}>
              <Input
                id={`${id}-${field}`}
                type={hidden ? "password" : "text"}
                inputMode={example ? "url" : undefined}
                autoComplete={hidden ? "new-password" : "off"}
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                readOnly={testing}
                value={fields[field] ?? ""}
                placeholder={hidden ? (fields[field] === null && kept[field] ? "••••••••••" : undefined) : example}
                onChange={(event) => type({ [field]: event.target.value })}
                className={cn(FIELD, "h-8.5 pointer-coarse:h-11")}
              />
            </Detail>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2 text-[13px]">
        <Button type="submit" size="sm" variant="secondary" aria-disabled={testing}>{testing ? "Testing" : "Test"}</Button>
        <span role="status" className={cn("flex items-center gap-1.5", test !== "passed" && "text-muted-foreground")}>
          {testing ? <MetaballLoader size={16} aria-hidden="true" />
            : test === "passed" ? <><TickCircleFilled className="text-highlight size-4" aria-hidden="true" />It hears and speaks</>
            : changed && !test ? "Kollab uses it once the test passes." : null}
        </span>
        {saved ? <Button type="button" size="sm" variant="ghost" className="ml-auto" onClick={() => void remove()}>Remove</Button> : null}
        {typeof test === "object" && test ? <p role="alert" className="text-destructive basis-full break-words">{phone ? onPhone(test.wrong) : test.wrong}</p> : null}
      </div>
    </form>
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
