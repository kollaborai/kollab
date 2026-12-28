import { StrictMode, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { REDACTED_ROOT_ERROR_OPTIONS } from "@/plugins/plugin-errors";
import "../styles.css";
import { GemAvatar } from "@/components/gems/GemAvatar";
import { GEM_MOTIONS, gemEngine, type GemMotion } from "@/components/gems/gem-engine";
import { DANCE } from "@/components/gems/gem-animation";
import { ACTIVITY_OF, ROTATE, ROUTINES, ROUTINE_MODES, type RoutineMode } from "@/components/gems/gem-routines";
import { GEM_CUTS, type GemCut } from "@/components/gems/gem-specs";
import {
  EYE_STYLES,
  HAT_STYLES,
  SEASONS,
  type Activity,
  type EyeStyle,
  type HatStyle,
  type Season,
} from "@/components/gems/gem-face";

// Dev-only gem studio (vite serves /gem-lab.html; the build only takes
// index.html): compare eye styles, hats, shapes, seasons, motions and activities on the
// pool. Crowd puts the pool four times over at sidebar size, to watch the frame rate.
const POOL: [string, number[], string][] = [
  ["lapis", [30, 90, 180], "communication"], ["sapphire", [15, 82, 186], "communication"],
  ["aquamarine", [100, 200, 235], "communication"], ["zircon", [70, 130, 200], "communication"],
  ["bismuth", [200, 100, 150], "engineering"], ["peridot", [120, 190, 33], "engineering"],
  ["jasper", [210, 120, 50], "engineering"], ["nephrite", [80, 160, 80], "engineering"],
  ["ruby", [200, 30, 50], "defense"], ["garnet", [140, 20, 60], "defense"],
  ["topaz", [240, 200, 50], "defense"], ["hessonite", [200, 140, 60], "defense"],
  ["pearl", [230, 220, 240], "intelligence"], ["moonstone", [200, 210, 230], "intelligence"],
  ["opal", [180, 200, 255], "intelligence"], ["padparadscha", [240, 170, 140], "intelligence"],
  ["amethyst", [140, 80, 200], "creative"], ["quartz", [240, 150, 170], "creative"],
  ["spinel", [230, 50, 120], "creative"], ["citrine", [240, 230, 100], "creative"],
  ["diamond", [245, 245, 250], "leadership"], ["aureate", [255, 230, 50], "leadership"],
  ["cobalt", [70, 100, 200], "leadership"], ["coral", [255, 130, 170], "leadership"],
];
const SHOWCASE = ["diamond", "sapphire", "ruby", "peridot", "lapis", "amethyst"];
// ?only=lapis,ruby narrows the pool, so a motion trace runs at full speed.
const ONLY = new URLSearchParams(location.search).get("only")?.split(",");
const SHOWN = ONLY ? POOL.filter(([name]) => ONLY.includes(name)) : POOL;
// For motion traces from the console or a test script: the engine, and every routine with the least seconds it runs.
const gemRoutines = ROUTINE_MODES.flatMap((mode) => ROUTINES[mode].map((r) => ({
  id: `${mode}/${r.id}`, hands: Boolean(r.hands), least: Math.max(mode === "done" ? DANCE : ROTATE[mode][0], r.span ?? 0),
})));
Object.assign(window, { gemEngine, gemRoutines });
const ACTIVITIES: Activity[] = [
  "idle", "thinking", "typing", "reading", "speaking", "searching", "messaging",
  "tasking", "error", "waiting", "dreaming", "dance", "booting", "offline",
];
const EYE_GROUPS = [...new Set(EYE_STYLES.map((e) => e.group))];
// ?view=routines&mode=dreaming opens one mode's routines, for screenshots.
const PARAMS = new URLSearchParams(location.search);
const START_VIEW = (["routines", "hats", "seasons"] as const).find((v) => v === PARAMS.get("view")) ?? "styles";
const START_MODE = (ROUTINE_MODES as readonly string[]).includes(PARAMS.get("mode") ?? "") ? (PARAMS.get("mode") as RoutineMode) : "resting";
// Each routine tile wears a different gem, so the page reads as a roster.
const ROUTINE_GEMS = ["sapphire", "ruby", "peridot", "amethyst", "topaz", "lapis", "quartz", "jasper", "pearl", "aquamarine", "spinel", "citrine"];

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      // Lowercase ids get capitals; a label that has its own ("Fourth of July") keeps them.
      className={`rounded-md border px-2.5 py-1 text-xs transition-colors ${
        typeof children === "string" && children === children.toLowerCase() ? "capitalize" : ""
      } ${
        active ? "bg-primary text-primary-foreground border-primary" : "hover:bg-accent"
      }`}
    >
      {children}
    </button>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="mb-2 flex flex-wrap items-center gap-1.5">
      <span className="text-muted-foreground mr-1 w-16 shrink-0 text-xs">{label}</span>
      {children}
    </div>
  );
}

const MOTION_LABELS: Record<GemMotion, string> = { mood: "Mood Morph", jelly: "Jelly", cycle: "Shape Cycle" };

function Lab() {
  const [size, setSize] = useState(Number(PARAMS.get("size")) || 96);
  const [activity, setActivity] = useState<Activity>("idle");
  const [hat, setHat] = useState<HatStyle | "auto">((PARAMS.get("hat") as HatStyle | null) ?? "auto");
  const [cut, setCut] = useState<GemCut | null>(null);
  const [season, setSeason] = useState<Season | "auto">((PARAMS.get("season") as Season | null) ?? "auto");
  const [face, setFace] = useState<EyeStyle>((PARAMS.get("face") as EyeStyle | null) ?? "disney");
  const [motion, setMotion] = useState<GemMotion | null>(null);
  const [group, setGroup] = useState("All");
  const [light, setLight] = useState(false);
  const [view, setView] = useState<"styles" | "pool" | "crowd" | "routines" | "hats" | "seasons">(START_VIEW);
  const [mode, setMode] = useState<RoutineMode>(START_MODE);
  const gem = (name: string, style: EyeStyle, key: string = name, gemSize = size, routine: number | null = null) => {
    const [, color, caste] = POOL.find(([n]) => n === name)!;
    const shown = view === "routines" ? ACTIVITY_OF[mode] : activity;
    return (
      <div key={key} className="flex flex-col items-center gap-2">
        <GemAvatar
          gem={name}
          color={color}
          caste={caste}
          face={style}
          hat={hat}
          cut={cut}
          season={season}
          motion={motion}
          activity={shown === "offline" || shown === "booting" ? null : shown}
          state={shown === "booting" ? "booting" : shown === "offline" ? "" : "working"}
          live={shown !== "offline"}
          size={gemSize}
          routine={routine}
        />
        {view === "crowd" || view === "routines" ? null : <span className="text-muted-foreground text-[11px] capitalize">{name}</span>}
      </div>
    );
  };
  const styles = EYE_STYLES.filter((e) => group === "All" || e.group === group);
  return (
    <div className={light ? "" : "dark"}>
      <div className="bg-background text-foreground min-h-svh overflow-clip p-6">
        <Row label="View">
          <Chip active={view === "styles"} onClick={() => setView("styles")}>Eye Styles</Chip>
          <Chip active={view === "pool"} onClick={() => setView("pool")}>Whole Pool</Chip>
          <Chip active={view === "crowd"} onClick={() => setView("crowd")}>Crowd</Chip>
          <Chip active={view === "routines"} onClick={() => setView("routines")}>Routines</Chip>
          <Chip active={view === "hats"} onClick={() => setView("hats")}>Hats</Chip>
          <Chip active={view === "seasons"} onClick={() => setView("seasons")}>Seasons</Chip>
          <span className="mx-2" />
          {[28, 40, 64, 96, 140].map((s) => (
            <Chip key={s} active={s === size} onClick={() => setSize(s)}>{s}px</Chip>
          ))}
          <Chip active={light} onClick={() => setLight((v) => !v)}>Light</Chip>
        </Row>
        {view === "routines" ? (
          <Row label="Mode">
            {ROUTINE_MODES.map((m) => (
              <Chip key={m} active={m === mode} onClick={() => setMode(m)}>{m} {ROUTINES[m].length}</Chip>
            ))}
          </Row>
        ) : (
          <Row label="Activity">
            {ACTIVITIES.map((a) => (
              <Chip key={a} active={a === activity} onClick={() => setActivity(a)}>{a}</Chip>
            ))}
          </Row>
        )}
        <Row label="Motion">
          <Chip active={motion === null} onClick={() => setMotion(null)}>Born</Chip>
          {GEM_MOTIONS.map((m) => (
            <Chip key={m} active={m === motion} onClick={() => setMotion(m)}>{MOTION_LABELS[m]}</Chip>
          ))}
        </Row>
        <Row label="Shape">
          <Chip active={cut === null} onClick={() => setCut(null)}>Born</Chip>
          {GEM_CUTS.map((c) => (
            <Chip key={c} active={c === cut} onClick={() => setCut(c)}>{c}</Chip>
          ))}
        </Row>
        <Row label="Season">
          <Chip active={season === "auto"} onClick={() => setSeason("auto")}>Auto</Chip>
          {SEASONS.map((o) => (
            <Chip key={o.id} active={o.id === season} onClick={() => setSeason(o.id)}>{o.label}</Chip>
          ))}
        </Row>
        <Row label="Hat">
          <Chip active={hat === "auto"} onClick={() => setHat("auto")}>Auto</Chip>
          {HAT_STYLES.map((o, i) => (
            <span key={o.id} className="contents">
              {o.group !== HAT_STYLES[i - 1]?.group ? (
                <span className="text-muted-foreground ml-2 text-[10px] uppercase tracking-wide">{o.group}</span>
              ) : null}
              <Chip active={o.id === hat} onClick={() => setHat(o.id)}>{o.label}</Chip>
            </span>
          ))}
        </Row>
        {view !== "styles" ? (
          <Row label="Eyes">
            {EYE_STYLES.map((o) => (
              <Chip key={o.id} active={o.id === face} onClick={() => setFace(o.id)}>{o.label}</Chip>
            ))}
          </Row>
        ) : (
          <Row label="Eyes">
            {["All", ...EYE_GROUPS].map((g) => (
              <Chip key={g} active={g === group} onClick={() => setGroup(g)}>{g}</Chip>
            ))}
          </Row>
        )}
        {view === "seasons" ? (
          <div data-view="seasons" className="mt-6 flex flex-col gap-8">
            {([
              ["newyear", "Dec 31 – Jan 1"], ["valentines", "Feb 1 – 14"], ["stpatricks", "Mar 1 – 17"],
              ["easter", "7 days before Easter through Easter Monday"], ["july4", "Jun 27 – Jul 4"],
              ["halloween", "October"], ["thanksgiving", "Nov 1 – fourth Thursday"], ["xmas", "Dec 1 – 30"],
            ] as [Season, string][]).map(([id, window]) => {
              const look = (name: string, gemSize: number) => {
                const [, color, caste] = POOL.find(([n]) => n === name)!;
                return <GemAvatar key={name} gem={name} color={color} caste={caste} face={face} hat="auto" season={id} activity="idle" state="working" live size={gemSize} routine={0} />;
              };
              // On a phone the label sits on top and the four small gems form a 2 x 2 block, so a holiday still reads as one set.
              return (
                <div key={id} data-season={id} className="flex flex-col gap-4 border-b pb-5 sm:flex-row sm:flex-wrap sm:items-center sm:gap-5">
                  <div className="w-40 shrink-0"><div className="text-sm font-medium">{SEASONS.find((s) => s.id === id)?.label}</div><div className="text-muted-foreground text-xs">{window}</div></div>
                  <div className="grid grid-cols-2 place-items-center gap-4 self-start sm:flex sm:items-center sm:gap-5">
                    {["sapphire", "ruby", "peridot", "amethyst"].map((name) => look(name, size))}
                  </div>
                  {look("diamond", 200)}
                </div>
              );
            })}
          </div>
        ) : view === "hats" ? (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,9rem),1fr))] gap-x-4 gap-y-8 pt-6" data-view="hats">
            {HAT_STYLES.filter((o) => o.id !== "none").map((o, i) => (
              <div key={o.id} className="flex flex-col items-center gap-1 text-center" data-hat={o.id}>
                <GemAvatar
                  gem={ROUTINE_GEMS[i % ROUTINE_GEMS.length]}
                  color={POOL.find(([n]) => n === ROUTINE_GEMS[i % ROUTINE_GEMS.length])![1]}
                  face={face}
                  hat={o.id}
                  cut={cut}
                  season="none"
                  motion={motion}
                  activity={activity === "offline" || activity === "booting" ? null : activity}
                  state="working"
                  live
                  size={size}
                  routine={0}
                />
                <span className="relative text-xs font-medium" style={{ marginTop: Math.round(size * 0.3) }}>{o.label}</span>
                <span className="text-muted-foreground relative text-[10px] uppercase tracking-wide">{o.group}</span>
              </div>
            ))}
          </div>
        ) : view === "routines" ? (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,11rem),1fr))] gap-x-6 gap-y-10 pt-6" data-mode={mode}>
            <div className="flex flex-col items-center gap-1.5 text-center">
              {gem("diamond", face, `${mode}-shuffle`, size, null)}
              <span className="relative text-xs font-medium" style={{ marginTop: Math.round(size * 0.3) }}>Shuffle</span>
              <span className="text-muted-foreground relative text-[11px] leading-snug">Random pick, a new one every few seconds</span>
            </div>
            {ROUTINES[mode].map((r, i) => (
              <div key={`${mode}-${r.id}`} className="flex flex-col items-center gap-1.5 text-center" data-routine={r.id}>
                {gem(ROUTINE_GEMS[i % ROUTINE_GEMS.length], face, `${mode}-${r.id}`, size, i)}
                <span className="relative text-xs font-medium" style={{ marginTop: Math.round(size * 0.3) }}>{i}. {r.label}</span>
                <span className="text-muted-foreground relative text-[11px] leading-snug">{r.idea}</span>
              </div>
            ))}
          </div>
        ) : view === "styles" ? (
          <div className="mt-8 flex flex-col gap-10">
            {styles.map((style) => (
              <div key={style.id} className="flex flex-col items-start gap-4 sm:flex-row sm:items-center sm:gap-8">
                <div className="w-24 shrink-0">
                  <div className="text-sm font-medium">{style.label}</div>
                  <div className="text-muted-foreground text-[10px] uppercase tracking-wide">{style.group}</div>
                </div>
                <div className="flex flex-wrap gap-12">{SHOWCASE.map((name) => gem(name, style.id))}</div>
              </div>
            ))}
          </div>
        ) : view === "crowd" ? (
          <div className="flex flex-wrap gap-3 pt-6">
            {[0, 1, 2, 3].flatMap((round) => SHOWN.map(([name]) => gem(name, face, `${name}-${round}`, 28)))}
          </div>
        ) : (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,10rem),1fr))] gap-x-6 gap-y-12 pt-6">{SHOWN.map(([name]) => gem(name, face))}</div>
        )}
      </div>
    </div>
  );
}

const root = createRoot(document.getElementById("root")!, REDACTED_ROOT_ERROR_OPTIONS);
root.render(
  <StrictMode>
    <Lab />
  </StrictMode>,
);

if (import.meta.hot) import.meta.hot.dispose(() => root.unmount());
