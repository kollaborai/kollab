/**
 * The gem's face, drawn in 2D over the 3D render: eyes in many styles, brows,
 * and a mouth that talks while the agent streams. Held tools and the laptop
 * live in gem-props.ts; hats, seasonal dressing and effects in gem-dress.ts.
 * Everything is vector paths, so it stays crisp from a 32px sidebar row to
 * the hero gem.
 */

export type EyeStyle =
  | "pill"
  | "dot"
  | "disney"
  | "kawaii"
  | "diamond"
  | "heart"
  | "triclops"
  | "shades"
  | "visor"
  | "googly"
  | "pixel"
  | "lantern"
  | "hollow"
  | "buttons"
  | "spider"
  | "coal"
  | "sparkle"
  | "gleam"
  | "bean"
  | "smile"
  | "drowsy";

export type HatStyle =
  | "none"
  | "party"
  | "top"
  | "beanie"
  | "crown"
  | "wizard"
  | "cap"
  | "headphones"
  | "hardhat"
  | "beret"
  | "sailor"
  | "chef"
  | "cowboy"
  | "bucket"
  | "boater"
  | "graduate"
  | "aviator"
  | "flower"
  | "halo"
  | "propeller"
  | "witch"
  | "horns"
  | "pumpkin"
  | "santa"
  | "antlers"
  | "elf"
  | "heartband"
  | "rose"
  | "leprechaun"
  | "shamrock"
  | "bunny"
  | "eggshell"
  | "starsstripes"
  | "liberty"
  | "pilgrim"
  | "leafcrown"
  | "newyearhat"
  | "tiara";

export type Season = "none" | "halloween" | "xmas" | "valentines" | "stpatricks" | "easter" | "july4" | "thanksgiving" | "newyear";

export type Activity =
  | "idle"
  | "thinking"
  | "reading"
  | "typing"
  | "speaking"
  | "searching"
  | "messaging"
  | "tasking"
  | "error"
  | "waiting"
  | "dreaming"
  | "dance"
  | "booting"
  | "offline";

type Option<T> = { id: T; label: string; group: string };

export const EYE_STYLES: Option<EyeStyle>[] = [
  { id: "pill", label: "Pill", group: "Classic" },
  { id: "gleam", label: "Gleam", group: "Friendly" },
  { id: "bean", label: "Bean", group: "Friendly" },
  { id: "smile", label: "Smile", group: "Friendly" },
  { id: "drowsy", label: "Drowsy", group: "Friendly" },
  { id: "dot", label: "Adventure", group: "Classic" },
  { id: "disney", label: "Storybook", group: "Classic" },
  { id: "kawaii", label: "Kawaii", group: "Classic" },
  { id: "diamond", label: "Diamond", group: "Gem" },
  { id: "heart", label: "Hearts", group: "Gem" },
  { id: "triclops", label: "Third Eye", group: "Gem" },
  { id: "shades", label: "Shades", group: "Gem" },
  { id: "visor", label: "Visor", group: "Fun" },
  { id: "googly", label: "Googly", group: "Fun" },
  { id: "pixel", label: "Pixel", group: "Fun" },
  { id: "lantern", label: "Lantern", group: "Halloween" },
  { id: "hollow", label: "Hollow", group: "Halloween" },
  { id: "buttons", label: "Buttons", group: "Halloween" },
  { id: "spider", label: "Spider", group: "Halloween" },
  { id: "coal", label: "Snowman", group: "Christmas" },
  { id: "sparkle", label: "Sparkle", group: "Christmas" },
];

export const HAT_STYLES: Option<HatStyle>[] = [
  { id: "none", label: "None", group: "Everyday" },
  { id: "party", label: "Party", group: "Everyday" },
  { id: "top", label: "Top Hat", group: "Everyday" },
  { id: "beanie", label: "Beanie", group: "Everyday" },
  { id: "crown", label: "Crown", group: "Everyday" },
  { id: "wizard", label: "Wizard", group: "Everyday" },
  { id: "cap", label: "Cap", group: "Everyday" },
  { id: "headphones", label: "Headphones", group: "Everyday" },
  { id: "hardhat", label: "Hard Hat", group: "Everyday" },
  { id: "beret", label: "Beret", group: "Everyday" },
  { id: "sailor", label: "Sailor", group: "Everyday" },
  { id: "chef", label: "Chef", group: "Everyday" },
  { id: "cowboy", label: "Cowboy", group: "Everyday" },
  { id: "bucket", label: "Bucket", group: "Everyday" },
  { id: "boater", label: "Boater", group: "Everyday" },
  { id: "graduate", label: "Graduate", group: "Everyday" },
  { id: "aviator", label: "Aviator", group: "Everyday" },
  { id: "flower", label: "Flower", group: "Everyday" },
  { id: "halo", label: "Halo", group: "Everyday" },
  { id: "propeller", label: "Propeller", group: "Everyday" },
  { id: "heartband", label: "Heart Springs", group: "Valentine's Day" },
  { id: "rose", label: "Rose", group: "Valentine's Day" },
  { id: "leprechaun", label: "Leprechaun", group: "St. Patrick's Day" },
  { id: "shamrock", label: "Shamrock Band", group: "St. Patrick's Day" },
  { id: "bunny", label: "Bunny Ears", group: "Easter" },
  { id: "eggshell", label: "Eggshell", group: "Easter" },
  { id: "starsstripes", label: "Stars and Stripes", group: "Fourth of July" },
  { id: "liberty", label: "Liberty Crown", group: "Fourth of July" },
  { id: "pilgrim", label: "Pilgrim", group: "Thanksgiving" },
  { id: "leafcrown", label: "Autumn Leaves", group: "Thanksgiving" },
  { id: "newyearhat", label: "New Year Top Hat", group: "New Year" },
  { id: "tiara", label: "Glitter Tiara", group: "New Year" },
  { id: "witch", label: "Witch", group: "Halloween" },
  { id: "horns", label: "Horns", group: "Halloween" },
  { id: "pumpkin", label: "Pumpkin", group: "Halloween" },
  { id: "santa", label: "Santa", group: "Christmas" },
  { id: "antlers", label: "Antlers", group: "Christmas" },
  { id: "elf", label: "Elf", group: "Christmas" },
];

/**
 * Hair and fur grow from the gem in 3D (gem-fur.ts), apart from its hat, which
 * sits on top. A gem can wear both: fur all over, hair on its head.
 */
export type HairStyle = "short" | "long" | "spiky" | "mohawk" | "buzz" | "crop" | "fringe" | "bob" | "page" | "mane" | "plume" | "crest" | "quiff" | "halo";
export type FurStyle = "short" | "shaggy" | "velvet" | "plush" | "long" | "flowing";
export const HAIR_STYLES: { id: HairStyle; label: string }[] = [
  { id: "short", label: "Short" },
  { id: "long", label: "Long" },
  { id: "spiky", label: "Spiky" },
  { id: "mohawk", label: "Mohawk" },
  { id: "buzz", label: "Buzz" },
  { id: "crop", label: "Tight Coils" },
  { id: "fringe", label: "Fringe" },
  { id: "bob", label: "Loose Curls" },
  { id: "page", label: "Page" },
  { id: "mane", label: "Soft Waves" },
  { id: "plume", label: "Plume" },
  { id: "crest", label: "Crest" },
  { id: "quiff", label: "Quiff" },
  { id: "halo", label: "Halo" },
];
export const FUR_STYLES: { id: FurStyle; label: string }[] = [
  { id: "short", label: "Short" },
  { id: "shaggy", label: "Shaggy" },
  { id: "velvet", label: "Velvet" },
  { id: "plush", label: "Plush" },
  { id: "long", label: "Long" },
  { id: "flowing", label: "Flowing" },
];
/** What a coat's look turns on (gem-fur.ts CoatStyle), set over its style's own; `hair` marks the knobs only hair has. */
export type CoatKnob = "dark" | "tip" | "length" | "lie" | "sway" | "clump" | "fall" | "bangs" | "gloss" | "hairline" | "back" | "strip";
export type CoatKnobs = Partial<Record<CoatKnob, number>>;
export const COAT_KNOBS: { key: CoatKnob; label: string; min: number; max: number; step: number; hair?: true }[] = [
  { key: "dark", label: "Root Darkness", min: 0, max: 1, step: 0.01 },
  { key: "tip", label: "Tip Lightness", min: 0, max: 1, step: 0.01 },
  { key: "length", label: "Length", min: 0.05, max: 0.8, step: 0.01 },
  { key: "lie", label: "Lie Flat", min: 0, max: 5, step: 0.05 },
  { key: "sway", label: "Sway", min: 0, max: 1, step: 0.01 },
  { key: "clump", label: "Clump", min: 0, max: 1, step: 0.01 },
  { key: "fall", label: "Fall", min: 0, max: 2, step: 0.01 },
  { key: "bangs", label: "Bangs", min: 0, max: 1, step: 0.01, hair: true },
  { key: "gloss", label: "Sheen", min: 0, max: 1, step: 0.01 },
  { key: "hairline", label: "Hairline", min: 0, max: 1, step: 0.01, hair: true },
  { key: "back", label: "Drop At Back", min: 0, max: 1.2, step: 0.01, hair: true },
  { key: "strip", label: "Strip Width", min: 0, max: 0.6, step: 0.01, hair: true },
];
/** Natural hair shades, darkest first; a gem born with hair wears one (the engine's roll uses the same). */
export const HAIR_COLORS: { label: string; rgb: [number, number, number] }[] = [
  { label: "Black", rgb: [30, 26, 24] },
  { label: "Brown", rgb: [95, 60, 35] },
  { label: "Auburn", rgb: [150, 60, 35] },
  { label: "Blonde", rgb: [225, 190, 120] },
  { label: "Gray", rgb: [170, 170, 175] },
  { label: "White", rgb: [235, 232, 225] },
];

/** Auras around a gem (gem-aura.ts), any mix of them, in one aura color. */
export type Aura = "glow" | "flames" | "orbit";
export const AURAS: { id: Aura; label: string }[] = [
  { id: "glow", label: "Glow" },
  { id: "flames", label: "Flames" },
  { id: "orbit", label: "Orbit" },
];
/** How much a gem sparkles; unpicked, it twinkles as it always has (more when it dances). */
export type Sparkle = "none" | "few" | "lots";
export const SPARKLES: { id: Sparkle; label: string }[] = [
  { id: "none", label: "None" },
  { id: "few", label: "Few" },
  { id: "lots", label: "Lots" },
];

export const SEASONS: Option<Season>[] = [
  { id: "none", label: "None", group: "" },
  { id: "valentines", label: "Valentine's Day", group: "" },
  { id: "stpatricks", label: "St. Patrick's Day", group: "" },
  { id: "easter", label: "Easter", group: "" },
  { id: "july4", label: "Fourth of July", group: "" },
  { id: "halloween", label: "Halloween", group: "" },
  { id: "thanksgiving", label: "Thanksgiving", group: "" },
  { id: "newyear", label: "New Year", group: "" },
  { id: "xmas", label: "Christmas", group: "" },
];

export type Rgb = [number, number, number];
export const TAU = Math.PI * 2;
export const WHITE: Rgb = [255, 255, 255];
export const BLACK: Rgb = [10, 12, 20];
export const rgba = ([r, g, b]: Rgb, a = 1) => `rgba(${r},${g},${b},${a})`;
export const mix = (a: Rgb, b: Rgb, k: number): Rgb => [
  Math.round(a[0] + (b[0] - a[0]) * k),
  Math.round(a[1] + (b[1] - a[1]) * k),
  Math.round(a[2] + (b[2] - a[2]) * k),
];

export function hue([r, g, b]: Rgb): number {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  if (max === min) return 0;
  const d = max - min;
  let h = 0;
  if (max === r) h = ((g - b) / d) % 6;
  else if (max === g) h = (b - r) / d + 2;
  else h = (r - g) / d + 4;
  return (h * 60 + 360) % 360;
}

/** A four-point sparkle, filled with the current fill style. */
export function star(ctx: CanvasRenderingContext2D, x: number, y: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x, y - r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.quadraticCurveTo(x, y, x, y + r);
  ctx.quadraticCurveTo(x, y, x - r, y);
  ctx.quadraticCurveTo(x, y, x, y - r);
  ctx.fill();
}

export function line(ctx: CanvasRenderingContext2D, x1: number, y1: number, x2: number, y2: number) {
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
}

const CASTE_HATS: Record<string, HatStyle> = {
  leadership: "crown",
  engineering: "hardhat",
  creative: "beret",
  intelligence: "wizard",
  communication: "headphones",
  defense: "cap",
};

const SEASON_HATS: Record<Exclude<Season, "none">, HatStyle[]> = {
  valentines: ["heartband", "rose"],
  stpatricks: ["leprechaun", "shamrock"],
  easter: ["bunny", "eggshell"],
  july4: ["starsstripes", "liberty"],
  thanksgiving: ["pilgrim", "leafcrown"],
  newyear: ["newyearhat", "tiara"],
  halloween: ["witch", "horns", "pumpkin"],
  xmas: ["santa", "antlers", "elf"],
};

/** Gregorian Easter, in local calendar days (avoids DST-length arithmetic). */
function easterSunday(year: number): Date {
  const a = year % 19, b = Math.floor(year / 100), c = year % 100;
  const d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3), h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4), j = c % 4, l = (32 + 2 * e + 2 * i - h - j) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const n = h + l - 7 * m + 114;
  return new Date(year, Math.floor(n / 31) - 1, n % 31 + 1);
}

export function seasonFor(date = new Date()): Season {
  const year = date.getFullYear(), month = date.getMonth(), day = date.getDate();
  if ((month === 11 && day === 31) || (month === 0 && day === 1)) return "newyear";
  if (month === 1 && day <= 14) return "valentines";
  if (month === 2 && day <= 17) return "stpatricks";
  const easter = easterSunday(year);
  const ordinal = Date.UTC(year, month, day);
  const easterOrdinal = Date.UTC(year, easter.getMonth(), easter.getDate());
  if (ordinal >= easterOrdinal - 7 * 86400000 && ordinal <= easterOrdinal + 86400000) return "easter";
  if ((month === 5 && day >= 27) || (month === 6 && day <= 4)) return "july4";
  if (month === 9) return "halloween";
  if (month === 10) {
    const fourthThursday = 1 + (4 - new Date(year, 10, 1).getDay() + 7) % 7 + 21;
    if (day <= fourthThursday) return "thanksgiving";
  }
  return month === 11 ? "xmas" : "none";
}

/**
 * "auto" dresses each gem for its caste (leaders get crowns, engineers hard
 * hats), or, in season, in a seasonal hat picked by its seed so a roster mixes.
 */
export function autoHat(caste: string | null | undefined, season: Season, seed: number): HatStyle {
  if (season !== "none") {
    const hats = SEASON_HATS[season];
    return hats[Math.floor((seed / TAU) * hats.length) % hats.length];
  }
  return (caste && CASTE_HATS[caste.toLowerCase()]) || "none";
}

/** `view` is the layout box in fractions of the frame: the room a hat, bat or thread has. */
export type FaceAnchor = {
  x: number;
  y: number;
  gap: number;
  view: { x0: number; x1: number; y0: number; y1: number };
};

export type FaceFrame = {
  ctx: CanvasRenderingContext2D;
  t: number;
  /** Seconds since the current activity started; drives escalation. */
  since: number;
  /** The activity before this one, for transitions such as the poof. */
  prev: Activity;
  /** The square the gem is rendered into, in canvas pixels. */
  box: { x: number; y: number; s: number };
  anchor: FaceAnchor;
  /** Body sway in canvas pixels, so the face rides along with the gem. */
  shift: { x: number; y: number };
  /** Gaze toward the pointer, -1..1 on each axis. */
  look: { x: number; y: number };
  /** 1 open, 0 shut. */
  blink: number;
  activity: Activity;
  style: EyeStyle;
  hat: HatStyle;
  season: Season;
  /** Gem color as sRGB 0-255. */
  rgb: Rgb;
  dark: boolean;
  /** Mouth openness while talking, 0..1. */
  talk: number;
  /** 0..1: how far the gem has turned side-on to its laptop. */
  desk: number;
  /** Thinking at the laptop between tool calls, rather than with a thought bubble alone. */
  atDesk: boolean;
  /** 0..1: how far the thought bubble is open. */
  bubble: number;
  /** A hero-sized gem (welcome, studio): room for the season's bats and snow. */
  big: boolean;
  /** Stable per-gem value in [0, 2π), for variety across a roster. */
  seed: number;
  still: boolean;
  /** The pill eyes' shape mix (see eyeShape), sprung by the engine so it morphs. */
  eyeShape?: readonly number[];
  /** 0..1: how far angry lids cut across the pill eyes. */
  lid?: number;
  /** The shared mouth's shape mix (see mouthShape), sprung by the engine. */
  mouthShape?: readonly number[];
  /** 0..1: how open the shared mouth is. */
  mouthOpen?: number;
  /** 0..1 while a finished activity's tool goes back into the gem (gem-props.ts). */
  leave?: number;
  /** Which side the laptop is on, 1 right .. -1 left, and how far a second laptop is out on the other side (0..1). */
  deskSide?: number;
  /** The side of the laptop that is there without Super Mode, whichever way the gem faces. */
  laptopSide?: number;
  dual?: number;
  /** False when a routine draws its own hands at the laptop. */
  keyHands?: boolean;
  /** Hands a routine drew this frame (routines/kit.ts hand), shared by the frame's copies so the laptop can step aside. */
  hands?: { drawn: number };
  /** Where a routine (gem-routines.ts) points the eyes, over the activity's own. */
  gaze?: { x: number; y: number };
  /** A routine set the eye mix: every eye style reads shut, happy and wide from it, not from the activity. */
  eyesFromMix?: boolean;
  /** A routine hides the activity's own effects (the zzz, the "?" badge, the notes). */
  quiet?: boolean;
};

/**
 * What a working gem has out: the laptop for tools (reading, typing) and the
 * thought bubble while thinking. Thinking between two tool calls stays at the
 * laptop (`atDesk`), so the gem does not turn away and back on every call.
 */
export function workPhase(activity: Activity, atDesk = false) {
  const thinking = activity === "thinking";
  return { bubble: thinking, laptop: activity === "reading" || activity === "typing" || (thinking && atDesk) };
}

const EYE_GAP: Record<EyeStyle, number> = {
  pill: 0.14,
  gleam: 0.17,
  bean: 0.17,
  smile: 0.18,
  drowsy: 0.18,
  dot: 0.2,
  disney: 0.19,
  kawaii: 0.17,
  diamond: 0.19,
  heart: 0.19,
  triclops: 0.25,
  shades: 0.14,
  visor: 0.14,
  googly: 0.2,
  pixel: 0.17,
  lantern: 0.22,
  hollow: 0.2,
  buttons: 0.2,
  spider: 0.15,
  coal: 0.2,
  sparkle: 0.19,
};

/** Big white eyes with an iris that moves inside the white. */
const BIG_EYES: ReadonlySet<EyeStyle> = new Set(["disney", "diamond", "heart", "triclops", "sparkle"]);

export function eyeGap(f: FaceFrame): number {
  return f.box.s * EYE_GAP[f.style] * f.anchor.gap;
}

type FaceMood = {
  closed: boolean;
  happy: boolean;
  angry: boolean;
  gaze: { x: number; y: number };
  squint: number;
  wide: number;
  ink: string;
};

/** Where the eyes look for each activity; otherwise they follow the pointer. */
export function gazeFor(f: Pick<FaceFrame, "activity" | "look" | "t" | "desk" | "deskSide">): { x: number; y: number } {
  const { activity, look, t } = f;
  if (f.desk > 0.5) {
    // Side-on at the laptop (on its right or its left): on the screen, scanning down lines while reading.
    const side = f.deskSide ?? 1;
    return activity === "reading" ? { x: 0.8 * side, y: -0.2 + 0.55 * ((t * 0.55) % 1) } : { x: 0.85 * side, y: 0.3 };
  }
  switch (activity) {
    case "thinking":
      return { x: 0.55, y: -0.8 };
    case "waiting":
      return { x: 0, y: 0 };
    case "searching":
      return { x: 0.45 + 0.35 * Math.sin(t * 1.6), y: 0.1 };
    case "messaging":
      return { x: 0.35 * Math.sin(t * 0.8), y: -0.3 };
    case "tasking":
      return { x: 0.15 + 0.3 * Math.sin(t * 0.9), y: 0.8 };
    default:
      return look;
  }
}

export function drawFace(f: FaceFrame) {
  const { ctx, box, anchor, shift, activity, style } = f;
  const s = box.s;
  const ax = box.x + anchor.x * s + shift.x;
  const ay = box.y + anchor.y * s + shift.y;
  const offline = activity === "offline";
  const angry = activity === "error";
  const mixed = f.eyesFromMix && f.eyeShape ? f.eyeShape : null;
  const m: FaceMood = {
    closed: mixed ? mixed[3] > 0.5 : offline || activity === "dreaming" || activity === "booting",
    happy: mixed ? mixed[2] > 0.5 : activity === "dance",
    angry,
    gaze: f.gaze ?? gazeFor(f),
    squint: angry ? 0.72 : 1,
    wide: mixed ? 1 + 0.2 * mixed[1] : activity === "waiting" ? 1.15 : 1,
    ink: offline ? "rgba(120,124,136,0.9)" : f.dark ? "rgba(236,242,255,0.95)" : "rgba(8,10,18,0.92)",
  };
  const gap = eyeGap(f);

  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  switch (style) {
    case "visor":
      drawVisor(f, ax, ay, m);
      break;
    case "shades":
      drawShades(f, ax, ay, m);
      break;
    case "lantern":
      drawLantern(f, ax, ay, gap, m);
      break;
    case "spider":
      drawSpiderEyes(f, ax, ay, m);
      break;
    case "triclops": {
      // Garnet's three eyes: smaller, with the third set between and above.
      const k = 0.66 * Math.min(1, anchor.gap);
      drawEye(f, ax - gap / 2, ay, -1, k, m);
      drawEye(f, ax + gap / 2, ay, 1, k, m);
      drawEye(f, ax, ay - s * 0.05, 0, k, m);
      break;
    }
    default:
      drawEye(f, ax - gap / 2, ay, -1, 1, m);
      drawEye(f, ax + gap / 2, ay, 1, 1, m);
  }
  drawBrows(f, ax, ay, gap, m);

  const plain = style !== "visor" && style !== "shades" && style !== "lantern" && style !== "spider";
  if (f.season === "xmas" && !m.closed && plain && style !== "kawaii" && style !== "hollow" && style !== "buttons") {
    // Rosy cheeks.
    ctx.fillStyle = "rgba(255,105,140,0.38)";
    for (const side of [-1, 1]) {
      ctx.beginPath();
      ctx.ellipse(ax + side * (gap / 2 + s * 0.03), ay + s * 0.085, s * 0.04, s * 0.022, 0, 0, TAU);
      ctx.fill();
    }
  }
  if (activity === "reading" && plain) drawGlasses(f, ax, ay, gap);
  if (style === "coal") {
    // A carrot nose.
    ctx.fillStyle = "#f07a1a";
    ctx.beginPath();
    ctx.moveTo(ax - s * 0.012, ay + s * 0.048);
    ctx.lineTo(ax + s * 0.09, ay + s * 0.066);
    ctx.lineTo(ax - s * 0.008, ay + s * 0.078);
    ctx.closePath();
    ctx.fill();
  }
  if (f.hat === "antlers" && !offline) {
    // Antlers come with a red nose.
    const ny = ay + s * (BIG_EYES.has(style) ? 0.11 : 0.07);
    const glow = ctx.createRadialGradient(ax, ny, 0, ax, ny, s * 0.06);
    glow.addColorStop(0, `rgba(255,60,60,${f.still ? 0.35 : (0.25 + 0.15 * Math.sin(f.t * 4)).toFixed(3)})`);
    glow.addColorStop(1, "rgba(255,60,60,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(ax - s * 0.06, ny - s * 0.06, s * 0.12, s * 0.12);
    ctx.fillStyle = "#e3262f";
    ctx.beginPath();
    ctx.arc(ax, ny, s * 0.028, 0, TAU);
    ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,0.7)";
    ctx.beginPath();
    ctx.arc(ax - s * 0.009, ny - s * 0.01, s * 0.008, 0, TAU);
    ctx.fill();
  }
  const mouthOffset = style === "triclops" || style === "coal" ? 0.13 : BIG_EYES.has(style) ? 0.155 : plain ? 0.12 : 0.16;
  drawMouth(f, ax, ay + s * mouthOffset, m.ink);
  ctx.restore();
}

function drawEye(f: FaceFrame, ex: number, ey: number, side: -1 | 0 | 1, k: number, m: FaceMood) {
  const { ctx, box, style } = f;
  const s = box.s;
  if (style === "pill") {
    morphEye(f, ex, ey, side, k, m);
    return;
  }
  if (m.closed && style !== "buttons") {
    ctx.strokeStyle = m.ink;
    ctx.lineWidth = Math.max(1, s * 0.022 * Math.max(0.7, k));
    ctx.beginPath();
    if (f.activity === "offline") {
      ctx.moveTo(ex - s * 0.04 * k, ey + s * 0.01);
      ctx.lineTo(ex + s * 0.04 * k, ey + s * 0.01);
    } else ctx.arc(ex, ey, s * 0.05 * k, 0.15 * Math.PI, 0.85 * Math.PI);
    ctx.stroke();
    return;
  }
  if (m.happy && style !== "buttons") {
    ctx.strokeStyle = BIG_EYES.has(style) ? "rgba(8,10,18,0.92)" : m.ink;
    ctx.lineWidth = Math.max(1.2, s * 0.03 * Math.max(0.7, k));
    ctx.beginPath();
    ctx.arc(ex, ey + s * 0.025 * k, s * 0.045 * k, 1.15 * Math.PI, 1.85 * Math.PI);
    ctx.stroke();
    return;
  }
  const { gaze, squint, wide, ink } = m;
  switch (style) {
    case "gleam":
    case "bean": {
      // Compact, high-contrast eyes with a single soft glint.
      const rx = s * (style === "gleam" ? 0.047 : 0.039) * wide;
      const ry = s * (style === "gleam" ? 0.054 : 0.064) * Math.max(0.12, f.blink) * squint;
      const x = ex + gaze.x * s * 0.012;
      const y = ey + gaze.y * s * 0.01;
      ctx.fillStyle = ink;
      ctx.beginPath();
      ctx.ellipse(x, y, rx, ry, 0, 0, TAU);
      ctx.fill();
      if (f.blink > 0.55) {
        ctx.fillStyle = f.dark ? "rgba(20,24,40,0.8)" : "rgba(255,255,255,0.95)";
        ctx.beginPath();
        ctx.arc(x - rx * 0.3, y - ry * 0.32, rx * 0.25, 0, TAU);
        ctx.fill();
      }
      return;
    }
    case "smile": {
      // Upward arches read as relaxed closed smiles even in the sidebar.
      ctx.strokeStyle = ink;
      ctx.lineWidth = Math.max(1, s * 0.025);
      ctx.beginPath();
      ctx.arc(ex, ey + s * 0.02, s * 0.045, 1.12 * Math.PI, 1.88 * Math.PI);
      ctx.stroke();
      return;
    }
    case "drowsy": {
      // A soft lid over a small rounded eye, with a glint when open.
      const rx = s * 0.045;
      const ry = s * 0.038 * Math.max(0.12, f.blink) * squint;
      ctx.fillStyle = ink;
      ctx.beginPath();
      ctx.ellipse(ex + gaze.x * s * 0.01, ey + s * 0.01, rx, ry, 0, 0, TAU);
      ctx.fill();
      ctx.strokeStyle = ink;
      ctx.lineWidth = Math.max(1, s * 0.018);
      line(ctx, ex - rx * 1.1, ey - s * 0.014, ex + rx * 1.1, ey - s * 0.014);
      if (f.blink > 0.55) {
        ctx.fillStyle = f.dark ? "rgba(20,24,40,0.8)" : "rgba(255,255,255,0.95)";
        ctx.beginPath();
        ctx.arc(ex - rx * 0.25, ey, rx * 0.2, 0, TAU);
        ctx.fill();
      }
      return;
    }
    case "dot": {
      const r = s * 0.033 * wide;
      const x = ex + gaze.x * s * 0.02;
      const y = ey + s * 0.015 + gaze.y * s * 0.015;
      ctx.fillStyle = ink;
      if (f.blink < 0.35) {
        ctx.strokeStyle = ink;
        ctx.lineWidth = Math.max(1, s * 0.018);
        line(ctx, x - r, y, x + r, y);
      } else {
        ctx.beginPath();
        ctx.ellipse(x, y, r, r * f.blink * squint, 0, 0, TAU);
        ctx.fill();
      }
      return;
    }
    case "kawaii": {
      const rx = s * 0.042 * wide;
      const ry = s * 0.058 * wide * Math.max(0.12, f.blink) * squint;
      const x = ex + gaze.x * s * 0.02;
      const y = ey + gaze.y * s * 0.018;
      ctx.fillStyle = "#0b0c12";
      ctx.beginPath();
      ctx.ellipse(x, y, rx, ry, 0, 0, TAU);
      ctx.fill();
      if (f.blink > 0.5) {
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(x - rx * 0.35, y - ry * 0.4, rx * 0.42, 0, TAU);
        ctx.fill();
        ctx.beginPath();
        ctx.arc(x + rx * 0.35, y + ry * 0.35, rx * 0.18, 0, TAU);
        ctx.fill();
      }
      ctx.fillStyle = "rgba(255,110,150,0.45)";
      ctx.beginPath();
      ctx.ellipse(ex + side * s * 0.05, ey + s * 0.075, s * 0.04, s * 0.022, 0, 0, TAU);
      ctx.fill();
      return;
    }
    case "googly": {
      const r = s * 0.068 * wide;
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = "#0b0c12";
      ctx.lineWidth = Math.max(1, s * 0.013);
      ctx.beginPath();
      ctx.arc(ex, ey, r, 0, TAU);
      ctx.fill();
      ctx.stroke();
      // A loose pupil swinging under gravity, only loosely aimed.
      const t = f.still ? 0 : f.t;
      const swing = Math.sin(t * 4.3 + side * 1.9) * 0.6 + Math.sin(t * 7.7 + side * 3.1) * 0.18;
      const pr = r * 0.5;
      const reach = r - pr - s * 0.005;
      ctx.fillStyle = "#0b0c12";
      ctx.beginPath();
      ctx.arc(
        ex + (Math.sin(swing) * 0.7 + gaze.x * 0.3) * reach,
        ey + (Math.cos(swing) * 0.7 + gaze.y * 0.3) * reach,
        pr,
        0,
        TAU,
      );
      ctx.fill();
      // Glare on the plastic dome.
      ctx.fillStyle = "rgba(255,255,255,0.85)";
      ctx.beginPath();
      ctx.ellipse(ex - r * 0.38, ey - r * 0.42, r * 0.22, r * 0.12, -0.6, 0, TAU);
      ctx.fill();
      return;
    }
    case "pixel": {
      // Snapped to a pixel grid, so the eyes move in whole pixels.
      const p = Math.max(1, Math.round(s * 0.028));
      const x0 = Math.round(ex / p) * p - p + Math.round(gaze.x * 1.2) * p;
      const y0 = Math.round(ey / p) * p - 2 * p + Math.round(gaze.y) * p;
      ctx.fillStyle = ink;
      if (f.blink < 0.4) {
        ctx.fillRect(x0, y0 + p, p * 2, p);
        return;
      }
      const rows = squint < 0.8 ? 2 : 3;
      const top = y0 + (3 - rows) * p;
      ctx.fillRect(x0, top, p * 2, p * rows);
      if (s >= 48) {
        ctx.fillStyle = f.dark ? "rgba(20,24,40,0.85)" : "#ffffff";
        ctx.fillRect(x0, top, p, p);
      }
      return;
    }
    case "hollow": {
      // Empty sockets with a pinprick of red light that follows you.
      const rx = s * 0.06 * wide;
      const ry = s * 0.075 * wide * Math.max(0.12, f.blink) * squint;
      const g = ctx.createRadialGradient(ex, ey, 0, ex, ey, rx * 1.25);
      g.addColorStop(0, "rgba(0,0,0,1)");
      g.addColorStop(0.7, "rgba(0,0,0,0.95)");
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.ellipse(ex, ey, rx * 1.25, ry * 1.25, 0, 0, TAU);
      ctx.fill();
      if (f.blink > 0.4 && f.activity !== "offline") {
        const flare = m.angry ? 1.7 : 1;
        const px = ex + gaze.x * rx * 0.45;
        const py = ey + gaze.y * ry * 0.4;
        const r = s * 0.035 * flare;
        const halo = ctx.createRadialGradient(px, py, 0, px, py, r);
        halo.addColorStop(0, "rgba(255,42,42,0.55)");
        halo.addColorStop(1, "rgba(255,42,42,0)");
        ctx.fillStyle = halo;
        ctx.fillRect(px - r, py - r, r * 2, r * 2);
        ctx.fillStyle = "#ff3b3b";
        ctx.beginPath();
        ctx.arc(px, py, Math.max(0.8, s * 0.011 * flare), 0, TAU);
        ctx.fill();
      }
      return;
    }
    case "buttons": {
      // Sewn-on buttons. They never blink and never look away.
      const r = s * 0.05;
      const dim = f.activity === "offline";
      ctx.fillStyle = dim ? "#3a3c44" : "#17151f";
      ctx.strokeStyle = dim ? "#55585f" : "#3b3550";
      ctx.lineWidth = Math.max(1, s * 0.012);
      ctx.beginPath();
      ctx.arc(ex, ey, r, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,255,0.18)";
      ctx.beginPath();
      ctx.arc(ex, ey, r * 0.78, 1.1 * Math.PI, 1.6 * Math.PI);
      ctx.stroke();
      const h = r * 0.34;
      ctx.fillStyle = "rgba(0,0,0,0.85)";
      for (const [dx, dy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
        ctx.beginPath();
        ctx.arc(ex + dx * h, ey + dy * h, r * 0.11, 0, TAU);
        ctx.fill();
      }
      ctx.strokeStyle = "#d8cdb4";
      ctx.lineWidth = Math.max(0.8, s * 0.009);
      line(ctx, ex - h, ey - h, ex + h, ey + h);
      line(ctx, ex + h, ey - h, ex - h, ey + h);
      return;
    }
    case "coal": {
      // Lumps of coal: irregular and matte, with one dull glint.
      const r = s * 0.034 * wide;
      const open = Math.max(0.15, f.blink) * squint;
      const x = ex + gaze.x * s * 0.015;
      const y = ey + gaze.y * s * 0.012;
      ctx.fillStyle = "#16161a";
      ctx.beginPath();
      for (let i = 0; i < 7; i += 1) {
        const a = (i / 7) * TAU;
        const lump = 0.8 + 0.25 * Math.abs(Math.sin(i * 2.7 + side * 1.3 + f.seed));
        const px = x + Math.cos(a) * r * lump;
        const py = y + Math.sin(a) * r * lump * open;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,0.35)";
      ctx.beginPath();
      ctx.arc(x - r * 0.35, y - r * 0.35 * open, r * 0.2, 0, TAU);
      ctx.fill();
      return;
    }
    default: {
      // Big white eyes: Storybook, Diamond, Hearts, Third Eye, Sparkle.
      const rx = s * 0.085 * wide * k;
      const ry = s * 0.1 * wide * k;
      const open = Math.max(0.06, f.blink) * Math.max(0.7, squint);
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = "rgba(10,12,20,0.4)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.ellipse(ex, ey, rx, ry * open, 0, 0, TAU);
      ctx.fill();
      ctx.stroke();
      if (open <= 0.3) return;
      ctx.save();
      ctx.beginPath();
      ctx.ellipse(ex, ey, rx, ry * open, 0, 0, TAU);
      ctx.clip();
      drawPupil(f, side, ex + gaze.x * rx * 0.42, ey + gaze.y * ry * 0.38, s * k);
      ctx.restore();
    }
  }
}

function rhombus(ctx: CanvasRenderingContext2D, x: number, y: number, rx: number, ry: number) {
  ctx.beginPath();
  ctx.moveTo(x, y - ry);
  ctx.lineTo(x + rx, y);
  ctx.lineTo(x, y + ry);
  ctx.lineTo(x - rx, y);
  ctx.closePath();
}

function heart(ctx: CanvasRenderingContext2D, x: number, y: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x, y + r * 0.9);
  ctx.bezierCurveTo(x - r * 1.3, y + r * 0.1, x - r * 0.9, y - r, x, y - r * 0.35);
  ctx.bezierCurveTo(x + r * 0.9, y - r, x + r * 1.3, y + r * 0.1, x, y + r * 0.9);
  ctx.closePath();
}

/** `s` is the gem size already scaled for this eye. */
function drawPupil(f: FaceFrame, side: -1 | 0 | 1, ix: number, iy: number, s: number) {
  const { ctx, style } = f;
  switch (style) {
    case "diamond": {
      // Diamond-cut irises, like Homeworld's Diamonds.
      ctx.fillStyle = rgba(mix(f.rgb, BLACK, 0.25));
      rhombus(ctx, ix, iy, s * 0.055, s * 0.075);
      ctx.fill();
      ctx.fillStyle = "#07080d";
      rhombus(ctx, ix, iy, s * 0.026, s * 0.036);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(ix - s * 0.02, iy - s * 0.028, s * 0.014, 0, TAU);
      ctx.fill();
      return;
    }
    case "heart": {
      ctx.fillStyle = rgba(mix(f.rgb, [255, 60, 130], 0.65));
      heart(ctx, ix, iy, s * 0.05);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(ix - s * 0.018, iy - s * 0.016, s * 0.012, 0, TAU);
      ctx.fill();
      return;
    }
    case "sparkle": {
      ctx.fillStyle = rgba(mix(f.rgb, BLACK, 0.3));
      ctx.beginPath();
      ctx.arc(ix, iy, s * 0.064, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#07080d";
      ctx.beginPath();
      ctx.arc(ix, iy, s * 0.032, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      star(ctx, ix - s * 0.02, iy - s * 0.024, s * 0.03 * (f.still ? 1 : 0.85 + 0.15 * Math.sin(f.t * 3)));
      ctx.beginPath();
      ctx.arc(ix + s * 0.022, iy + s * 0.022, s * 0.01, 0, TAU);
      ctx.fill();
      return;
    }
    default: {
      // Storybook and Third Eye: the iris takes the gem's color, sapphire
      // gets blue eyes; the Third Eye's outer irises are Sapphire blue and
      // Ruby red, as on Garnet.
      const iris: Rgb =
        style === "triclops" && side !== 0 ? (side < 0 ? [60, 110, 230] : [225, 45, 70]) : mix(f.rgb, BLACK, 0.35);
      ctx.fillStyle = rgba(iris);
      ctx.beginPath();
      ctx.arc(ix, iy, s * 0.06, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#07080d";
      ctx.beginPath();
      ctx.arc(ix, iy, s * 0.034, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(ix - s * 0.022, iy - s * 0.026, s * 0.02, 0, TAU);
      ctx.fill();
      ctx.beginPath();
      ctx.arc(ix + s * 0.02, iy + s * 0.02, s * 0.009, 0, TAU);
      ctx.fill();
    }
  }
}

function drawBrows(f: FaceFrame, ax: number, ay: number, gap: number, m: FaceMood) {
  const { ctx, box, style, activity } = f;
  const s = box.s;
  if (m.closed || style === "lantern") return;
  const big = BIG_EYES.has(style);
  const banded = style === "visor" || style === "shades";
  const browY =
    ay -
    s *
      (style === "triclops"
        ? 0.1
        : big
          ? 0.115
          : banded || style === "googly"
            ? 0.1
            : style === "spider"
              ? 0.13
              : 0.085);
  const browGap = banded ? s * 0.22 * f.anchor.gap : gap;
  const color = big ? "rgba(8,10,18,0.95)" : m.ink;
  if (m.angry && style !== "pill") {
    // Brows slanting down toward the middle.
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1.4, s * 0.03);
    for (const side of [-1, 1] as const) {
      const ex = ax + (side * browGap) / 2;
      line(ctx, ex + side * s * 0.055, browY - s * 0.03, ex - side * s * 0.03, browY + s * 0.012);
    }
  } else if (activity === "thinking" && f.desk < 0.5 && !big && style !== "visor") {
    // One raised brow.
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1, s * 0.018);
    ctx.beginPath();
    ctx.arc(ax + browGap / 2, browY + s * 0.035, s * 0.04, 1.2 * Math.PI, 1.8 * Math.PI);
    ctx.stroke();
  }
}

function drawVisor(f: FaceFrame, ax: number, ay: number, m: FaceMood) {
  const { ctx, box, t } = f;
  const s = box.s;
  const w = s * 0.5 * Math.max(0.8, f.anchor.gap);
  const h = s * 0.15;
  const x = ax - w / 2;
  const y = ay - h / 2;
  const band = ctx.createLinearGradient(x, y, x, y + h);
  band.addColorStop(0, "#1d2433");
  band.addColorStop(1, "#06080e");
  ctx.fillStyle = band;
  ctx.strokeStyle = "rgba(255,255,255,0.28)";
  ctx.lineWidth = Math.max(0.8, s * 0.008);
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, h / 2);
  ctx.fill();
  ctx.stroke();
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  line(ctx, x + h * 0.5, y + h * 0.22, x + w - h * 0.5, y + h * 0.22);

  const led = m.angry ? "#ff3b30" : rgba(mix(f.rgb, WHITE, 0.55));
  ctx.save();
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, h / 2);
  ctx.clip();
  ctx.fillStyle = led;
  ctx.strokeStyle = led;
  ctx.lineWidth = Math.max(1.2, s * 0.022);
  if (f.activity === "thinking" && f.desk < 0.5) {
    // A scanner sweeping the visor.
    const sweep = (Math.sin(t * 3.2) * 0.5 + 0.5) * (w - h) + x + h / 2;
    ctx.beginPath();
    ctx.roundRect(sweep - s * 0.05, y + h * 0.3, s * 0.1, h * 0.4, h * 0.2);
    ctx.fill();
  } else {
    for (const side of [-1, 1] as const) {
      const ex = ax + side * w * 0.24 + m.gaze.x * w * 0.12;
      const ey = ay + m.gaze.y * h * 0.18;
      if (m.closed) {
        line(ctx, ex - s * 0.04, ey, ex + s * 0.04, ey);
      } else if (m.happy) {
        ctx.beginPath();
        ctx.arc(ex, ey + s * 0.02, s * 0.035, 1.15 * Math.PI, 1.85 * Math.PI);
        ctx.stroke();
      } else if (m.angry) {
        const r = s * 0.028;
        line(ctx, ex - r, ey - r, ex + r, ey + r);
        line(ctx, ex + r, ey - r, ex - r, ey + r);
      } else {
        const lh = Math.max(s * 0.012, h * 0.42 * f.blink);
        ctx.beginPath();
        ctx.roundRect(ex - s * 0.045, ey - lh / 2, s * 0.09, lh, lh / 2);
        ctx.fill();
      }
    }
  }
  ctx.restore();
}

/** Garnet's shades: one wraparound lens, a passing glint, future vision behind. */
function drawShades(f: FaceFrame, ax: number, ay: number, m: FaceMood) {
  const { ctx, box, t } = f;
  const s = box.s;
  const w = s * 0.42 * Math.max(0.8, f.anchor.gap);
  const h = s * 0.11;
  const x = ax - w / 2;
  const y = ay - h / 2 - (m.happy ? s * 0.012 : 0);
  const lens = () => {
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + w, y);
    ctx.lineTo(x + w * 0.97, y + h * 0.82);
    ctx.quadraticCurveTo(x + w * 0.76, y + h * 1.12, x + w * 0.56, y + h * 0.66);
    ctx.lineTo(x + w * 0.44, y + h * 0.66);
    ctx.quadraticCurveTo(x + w * 0.24, y + h * 1.12, x + w * 0.03, y + h * 0.82);
    ctx.closePath();
  };
  const fill = ctx.createLinearGradient(x, y, x, y + h);
  fill.addColorStop(0, "#3d2f63");
  fill.addColorStop(0.45, "#141022");
  fill.addColorStop(1, "#05040a");
  ctx.fillStyle = fill;
  ctx.strokeStyle = "rgba(0,0,0,0.6)";
  ctx.lineWidth = Math.max(0.8, s * 0.008);
  lens();
  ctx.fill();
  ctx.stroke();
  ctx.save();
  lens();
  ctx.clip();
  const cycle = f.still ? 0.2 : (t * 0.4 + f.seed) % 1;
  if (cycle < 0.3) {
    const gx = x - w * 0.2 + (cycle / 0.3) * w * 1.4;
    ctx.fillStyle = "rgba(255,255,255,0.5)";
    ctx.beginPath();
    ctx.moveTo(gx, y);
    ctx.lineTo(gx + w * 0.07, y);
    ctx.lineTo(gx - w * 0.05, y + h);
    ctx.lineTo(gx - w * 0.12, y + h);
    ctx.closePath();
    ctx.fill();
  }
  if ((f.activity === "thinking" && f.desk < 0.5) || m.angry) {
    // Thinking lights the third eye behind the lens; anger floods it red.
    const pulse = f.still ? 1 : 0.55 + 0.45 * Math.sin(t * 3);
    const color = m.angry ? "255,60,60" : "255,110,220";
    const g = ctx.createRadialGradient(ax, y + h * 0.4, 0, ax, y + h * 0.4, s * (m.angry ? 0.2 : 0.07));
    g.addColorStop(0, `rgba(${color},${(0.85 * pulse).toFixed(3)})`);
    g.addColorStop(1, `rgba(${color},0)`);
    ctx.fillStyle = g;
    ctx.fillRect(x, y, w, h);
  }
  ctx.restore();
  ctx.strokeStyle = "rgba(255,255,255,0.28)";
  ctx.lineWidth = Math.max(0.7, s * 0.006);
  line(ctx, x + w * 0.04, y + s * 0.006, x + w * 0.96, y + s * 0.006);
}

function flicker(f: FaceFrame) {
  return f.still ? 1 : 0.84 + 0.09 * Math.sin(f.t * 13 + f.seed) + 0.07 * Math.sin(f.t * 29 + f.seed * 2);
}

/** Candlelight through a carved shape, or a dark hole when the candle is out. */
function carved(f: FaceFrame, x: number, y: number, r: number, lit: boolean): string | CanvasGradient {
  if (!lit) return "#2a1405";
  const g = f.ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, "#fff4a8");
  g.addColorStop(0.45, "#ffb02e");
  g.addColorStop(1, "#d4500e");
  return g;
}

function candle(f: FaceFrame, lit: boolean) {
  if (lit) f.ctx.globalAlpha *= 0.75 + 0.25 * flicker(f);
}

function drawLantern(f: FaceFrame, ax: number, ay: number, gap: number, m: FaceMood) {
  const { ctx, box } = f;
  const s = box.s;
  const lit = !m.closed;
  if (lit) {
    // Candlelight spilling out through the carving.
    const glow = ctx.createRadialGradient(ax, ay + s * 0.05, 0, ax, ay + s * 0.05, s * 0.26);
    glow.addColorStop(0, `rgba(255,150,40,${(0.32 * flicker(f)).toFixed(3)})`);
    glow.addColorStop(1, "rgba(255,150,40,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(ax - s * 0.26, ay - s * 0.21, s * 0.52, s * 0.52);
  }
  for (const side of [-1, 1] as const) {
    const w = s * 0.07;
    const h = s * 0.085 * Math.max(0.3, f.blink) * m.squint;
    ctx.save();
    candle(f, lit);
    ctx.translate(ax + (side * gap) / 2, ay);
    if (m.angry) ctx.rotate(side * 0.35);
    ctx.fillStyle = carved(f, 0, m.happy ? -h * 0.2 : h * 0.2, w * 1.1, lit);
    ctx.beginPath();
    if (m.happy) {
      ctx.moveTo(-w, -h / 2);
      ctx.lineTo(w, -h / 2);
      ctx.lineTo(0, h / 2);
    } else {
      ctx.moveTo(-w, h / 2);
      ctx.lineTo(w, h / 2);
      ctx.lineTo(0, -h / 2);
    }
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  ctx.save();
  candle(f, lit);
  ctx.fillStyle = carved(f, ax, ay + s * 0.075, s * 0.03, lit);
  ctx.beginPath();
  ctx.moveTo(ax, ay + s * 0.055);
  ctx.lineTo(ax + s * 0.022, ay + s * 0.09);
  ctx.lineTo(ax - s * 0.022, ay + s * 0.09);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

// Two big front eyes and six small ones, as offsets from the face anchor in
// fractions of the gem box, with radii.
const SPIDER_EYES: [number, number, number][] = [
  [-0.075, 0, 0.048],
  [0.075, 0, 0.048],
  [-0.035, -0.082, 0.02],
  [0.035, -0.082, 0.02],
  [-0.115, -0.065, 0.017],
  [0.115, -0.065, 0.017],
  [-0.152, -0.005, 0.013],
  [0.152, -0.005, 0.013],
];

function drawSpiderEyes(f: FaceFrame, ax: number, ay: number, m: FaceMood) {
  const { ctx, box, t, anchor } = f;
  const s = box.s;
  SPIDER_EYES.forEach(([u, v, r], i) => {
    const x = ax + u * s * anchor.gap;
    const y = ay + v * s;
    const big = i < 2;
    if (m.closed) {
      ctx.strokeStyle = m.ink;
      ctx.lineWidth = Math.max(0.8, s * (big ? 0.02 : 0.01));
      line(ctx, x - r * s, y, x + r * s, y);
      return;
    }
    if (m.happy && big) {
      ctx.strokeStyle = m.ink;
      ctx.lineWidth = Math.max(1.2, s * 0.026);
      ctx.beginPath();
      ctx.arc(x, y + s * 0.02, s * 0.04, 1.15 * Math.PI, 1.85 * Math.PI);
      ctx.stroke();
      return;
    }
    // Each small eye blinks on its own clock.
    const own = f.still ? 0.5 : (t * 0.35 + i * 0.137 + f.seed) % 1;
    const open = (big ? f.blink : own < 0.035 ? 0.15 : 1) * m.squint;
    ctx.fillStyle = "#07070a";
    ctx.strokeStyle = "rgba(255,255,255,0.16)";
    ctx.lineWidth = Math.max(0.6, s * 0.005);
    ctx.beginPath();
    ctx.ellipse(x, y, r * s, Math.max(0.5, r * s * open), 0, 0, TAU);
    ctx.fill();
    if (big) ctx.stroke();
    if (open > 0.5) {
      ctx.fillStyle = m.angry ? "rgba(255,70,70,0.95)" : "rgba(255,255,255,0.9)";
      ctx.beginPath();
      ctx.arc(
        x - r * s * 0.3 + m.gaze.x * r * s * 0.25,
        y - r * s * 0.35 + m.gaze.y * r * s * 0.2,
        r * s * (big ? 0.28 : 0.32),
        0,
        TAU,
      );
      ctx.fill();
    }
  });
}

function drawGlasses(f: FaceFrame, ax: number, ay: number, gap: number) {
  const { ctx, box } = f;
  const s = box.s;
  const r = s * (BIG_EYES.has(f.style) ? 0.1 : 0.065);
  ctx.strokeStyle = "rgba(20,20,26,0.95)";
  ctx.lineWidth = Math.max(1, s * 0.016);
  ctx.fillStyle = "rgba(190,230,255,0.18)";
  for (const side of [-1, 1] as const) {
    ctx.beginPath();
    ctx.arc(ax + (side * gap) / 2, ay, r, 0, TAU);
    ctx.fill();
    ctx.stroke();
  }
  ctx.beginPath();
  ctx.moveTo(ax - gap / 2 + r, ay);
  ctx.quadraticCurveTo(ax, ay - r * 0.4, ax + gap / 2 - r, ay);
  ctx.stroke();
}

function teeth(ctx: CanvasRenderingContext2D, mx: number, my: number, s: number) {
  ctx.fillStyle = "#ffffff";
  ctx.strokeStyle = "rgba(8,10,18,0.9)";
  ctx.lineWidth = Math.max(1, s * 0.012);
  ctx.beginPath();
  ctx.roundRect(mx - s * 0.05, my - s * 0.018, s * 0.1, s * 0.036, s * 0.012);
  ctx.fill();
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(mx - s * 0.05, my);
  ctx.lineTo(mx + s * 0.05, my);
  for (let i = -1; i <= 1; i += 1) {
    ctx.moveTo(mx + i * s * 0.025, my - s * 0.018);
    ctx.lineTo(mx + i * s * 0.025, my + s * 0.018);
  }
  ctx.stroke();
}

function fangs(ctx: CanvasRenderingContext2D, mx: number, y: number, s: number) {
  ctx.fillStyle = "#ffffff";
  ctx.strokeStyle = "rgba(8,10,18,0.6)";
  ctx.lineWidth = Math.max(0.6, s * 0.005);
  for (const side of [-1, 1]) {
    const x = mx + side * s * 0.018;
    ctx.beginPath();
    ctx.moveTo(x - s * 0.007, y);
    ctx.lineTo(x + s * 0.007, y);
    ctx.lineTo(x, y + s * 0.02);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }
}

function drawMouth(f: FaceFrame, mx: number, my: number, ink: string) {
  const { ctx, box, activity, style, t } = f;
  const s = box.s;
  if (style === "lantern") {
    carvedMouth(f, mx, my);
    return;
  }
  const visor = style === "visor";
  const stroke = visor ? rgba(mix(f.rgb, WHITE, 0.55)) : BIG_EYES.has(style) ? "rgba(8,10,18,0.92)" : ink;
  ctx.strokeStyle = stroke;
  ctx.fillStyle = stroke;
  ctx.lineWidth = Math.max(1, s * 0.017);
  const vampire = f.season === "halloween" && !visor;
  const work = workPhase(activity, f.atDesk);

  if (work.laptop) {
    // Reading, or weighing the next call at the keys: lips pressed. Typing: tongue out.
    if (activity !== "typing") line(ctx, mx - s * 0.015, my, mx + s * 0.015, my);
    else {
      // Tongue out in concentration.
      line(ctx, mx - s * 0.022, my, mx + s * 0.02, my);
      ctx.fillStyle = "#ff7a93";
      ctx.beginPath();
      ctx.ellipse(mx + s * 0.022, my + s * 0.009, s * 0.012, s * 0.009, 0.3, 0, TAU);
      ctx.fill();
    }
    return;
  }
  if (style === "pixel" && pixelMouth(f, mx, my, stroke)) return;
  if (style === "coal" && coalMouth(f, mx, my)) return;
  const talking = activity === "speaking" || activity === "messaging";
  if (visor && talking) {
    // An equalizer reading the speech.
    for (let i = -2; i <= 2; i += 1) {
      const level = 0.25 + 0.75 * Math.abs(Math.sin(t * (9 + i * 1.7) + i));
      const bh = s * 0.06 * level * (0.4 + f.talk);
      ctx.fillRect(mx + i * s * 0.026 - s * 0.008, my - bh / 2, s * 0.016, bh);
    }
    return;
  }
  if (activity === "error" && BIG_EYES.has(style)) {
    teeth(ctx, mx, my, s);
    return;
  }
  const cheerful = talking || activity === "dance" || activity === "idle" || activity === "tasking";
  if (style === "kawaii" && (activity === "idle" || activity === "tasking")) {
    // A cat mouth.
    ctx.beginPath();
    ctx.arc(mx - s * 0.013, my - s * 0.004, s * 0.013, 0.1 * Math.PI, 0.9 * Math.PI);
    ctx.arc(mx + s * 0.013, my - s * 0.004, s * 0.013, 0.1 * Math.PI, 0.9 * Math.PI);
    ctx.stroke();
    if (vampire) fangs(ctx, mx, my + s * 0.006, s);
    return;
  }
  const top = morphMouth(f, mx + (activity === "thinking" ? s * 0.02 : 0), my, stroke);
  if (vampire && cheerful) fangs(ctx, mx, top, s);
}

/* Morphing outlines. Every eye and mouth shape is a closed path resampled to
   the same points (over the top left to right, then back underneath), so two
   shapes blend point by point and an eye can melt from a pill into a smile. */

const RES = 24;
type Outline = Float32Array;

/** Resamples a closed path ([x, y, ...]) into an Outline, split at its leftmost and rightmost points. */
function outline(path: number[]): Outline {
  const n = path.length / 2;
  let area = 0;
  for (let i = 0; i < n; i += 1) {
    const j = (i + 1) % n;
    area += path[2 * i] * path[2 * j + 1] - path[2 * j] * path[2 * i + 1];
  }
  const pt = (i: number) => {
    const k = ((area >= 0 ? i : n - 1 - i) % n + n) % n;
    return [path[2 * k], path[2 * k + 1]] as const;
  };
  let lo = Infinity;
  let hi = -Infinity;
  for (let i = 0; i < n; i += 1) {
    lo = Math.min(lo, pt(i)[1]);
    hi = Math.max(hi, pt(i)[1]);
  }
  const mid = (lo + hi) / 2;
  let left = 0;
  let right = 0;
  for (let i = 0; i < n; i += 1) {
    const [x, y] = pt(i);
    if (x + 1e-3 * Math.abs(y - mid) < pt(left)[0] + 1e-3 * Math.abs(pt(left)[1] - mid)) left = i;
    if (x - 1e-3 * Math.abs(y - mid) > pt(right)[0] - 1e-3 * Math.abs(pt(right)[1] - mid)) right = i;
  }
  const out = new Float32Array(RES * 4);
  const half = (from: number, to: number, at: number) => {
    const pts: (readonly [number, number])[] = [];
    for (let i = from; ; i += 1) {
      pts.push(pt(i));
      if ((i - to) % n === 0) break;
    }
    const lengths = [0];
    for (let i = 1; i < pts.length; i += 1) {
      lengths.push(lengths[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    }
    const total = lengths[lengths.length - 1] || 1;
    let seg = 1;
    for (let k = 0; k < RES; k += 1) {
      const want = (total * k) / (RES - 1);
      while (seg < pts.length - 1 && lengths[seg] < want) seg += 1;
      const u = (want - lengths[seg - 1]) / (lengths[seg] - lengths[seg - 1] || 1);
      out[at + 2 * k] = pts[seg - 1][0] + (pts[seg][0] - pts[seg - 1][0]) * u;
      out[at + 2 * k + 1] = pts[seg - 1][1] + (pts[seg][1] - pts[seg - 1][1]) * u;
    }
  };
  half(left, right < left ? right + n : right, 0);
  half(right, left < right ? left + n : left, RES * 2);
  return out;
}

function oval(cx: number, cy: number, rx: number, ry: number): Outline {
  const path: number[] = [];
  for (let i = 0; i < 64; i += 1) path.push(cx + rx * Math.cos((i / 64) * TAU), cy + ry * Math.sin((i / 64) * TAU));
  return outline(path);
}

/** A rounded box with half-sizes (hw, hh) and the roundest corners that fit. */
function stadium(hw: number, hh: number): Outline {
  const r = Math.min(hw, hh);
  const path: number[] = [];
  for (const [cx, cy, a] of [
    [hw - r, hh - r, 0],
    [r - hw, hh - r, 0.25],
    [r - hw, r - hh, 0.5],
    [hw - r, r - hh, 0.75],
  ]) {
    for (let i = 0; i <= 12; i += 1) {
      const t = (a + i / 48) * TAU;
      path.push(cx + r * Math.cos(t), cy + r * Math.sin(t));
    }
  }
  return outline(path);
}

/** A curved stroke: the arc of radius `rad` around (cx, cy) from angle a0 to a1, half-thickness `th`, round ends. */
function band(cx: number, cy: number, rad: number, a0: number, a1: number, th: number): Outline {
  const path: number[] = [];
  const dir = Math.sign(a1 - a0);
  const at = (r: number, a: number) => path.push(cx + r * Math.cos(a), cy + r * Math.sin(a));
  for (let i = 0; i <= 24; i += 1) at(rad + th, a0 + ((a1 - a0) * i) / 24);
  for (let i = 1; i < 12; i += 1) {
    // The end cap, from the outer edge round the tip to the inner edge.
    const p = (i / 12) * Math.PI;
    const ex = cx + rad * Math.cos(a1);
    const ey = cy + rad * Math.sin(a1);
    path.push(
      ex + th * (Math.cos(a1) * Math.cos(p) - dir * Math.sin(a1) * Math.sin(p)),
      ey + th * (Math.sin(a1) * Math.cos(p) + dir * Math.cos(a1) * Math.sin(p)),
    );
  }
  for (let i = 0; i <= 24; i += 1) at(rad - th, a1 + ((a0 - a1) * i) / 24);
  for (let i = 1; i < 12; i += 1) {
    const p = (i / 12) * Math.PI;
    const ex = cx + rad * Math.cos(a0);
    const ey = cy + rad * Math.sin(a0);
    path.push(
      ex - th * (Math.cos(a0) * Math.cos(p) - dir * Math.sin(a0) * Math.sin(p)),
      ey - th * (Math.sin(a0) * Math.cos(p) + dir * Math.cos(a0) * Math.sin(p)),
    );
  }
  return outline(path);
}

/** An open mouth: a flat top over a half-ellipse. */
function dee(rx: number, top: number, depth: number): Outline {
  const path: number[] = [-rx, top, rx, top];
  for (let i = 1; i < 32; i += 1) path.push(rx * Math.cos((i / 32) * Math.PI), top + depth * Math.sin((i / 32) * Math.PI));
  return outline(path);
}

function blend(shapes: Outline[], mix: readonly number[], out: Float32Array): Float32Array {
  let total = 0;
  for (let i = 0; i < shapes.length; i += 1) total += Math.max(0, mix[i] ?? 0);
  out.fill(0);
  shapes.forEach((shape, i) => {
    const k = Math.max(0, mix[i] ?? 0) / (total || 1);
    if (k) for (let j = 0; j < out.length; j += 1) out[j] += shape[j] * k;
  });
  if (!total) out.set(shapes[0]);
  return out;
}

/** Traces an Outline as a smooth closed curve: each point is a control point between midpoints. */
function trace(ctx: CanvasRenderingContext2D, o: Outline) {
  const n = o.length / 2;
  const mx = (i: number) => (o[(2 * i) % o.length] + o[(2 * i + 2) % o.length]) / 2;
  const my = (i: number) => (o[(2 * i + 1) % o.length] + o[(2 * i + 3) % o.length]) / 2;
  ctx.beginPath();
  ctx.moveTo(mx(n - 1), my(n - 1));
  for (let i = 0; i < n; i += 1) ctx.quadraticCurveTo(o[2 * i], o[2 * i + 1], mx(i), my(i));
  ctx.closePath();
}

const SHUT = [0, 0, 0, 1];
const HAPPY = [0.1, 0, 0.9, 0];

/**
 * The pill eye's shape mix for an activity: pill, round, happy arc, shut line.
 * `cheer` (0..1) is a smile on the way: the celebration, or a hello when the
 * pointer comes close.
 */
export function eyeShape(activity: Activity, cheer = 0): readonly number[] {
  switch (activity) {
    case "offline":
    case "dreaming":
    case "booting":
      return SHUT;
    case "thinking":
      return [0.35, 0.65, 0, 0];
    case "waiting":
      return [0.5, 0.5, 0, 0];
    case "dance":
      return HAPPY;
    case "speaking":
    case "messaging":
      // Smiling eyes while it talks, held, not flickering.
      return [0.72, 0, 0.28, 0];
    default:
      return [1 - 0.9 * cheer, 0, 0.9 * cheer, 0];
  }
}

/** The shared mouth's shape mix (smile, grin, round "o", flat line, frown) and how open it is. */
export function mouthShape(activity: Activity, t: number, talk: number, cheer = 0): { mix: readonly number[]; open: number } {
  switch (activity) {
    case "speaking":
    case "messaging":
      // Vowels: mostly an open "ah", every third beat an "o".
      return { mix: Math.floor(t * 4) % 3 === 0 ? [0, 0.2, 0.8, 0, 0] : [0, 0.8, 0.2, 0, 0], open: talk };
    case "dance":
      return { mix: [0, 1, 0, 0, 0], open: 0.5 };
    case "error":
      return { mix: [0, 0, 0, 0.4, 0.6], open: 0 };
    case "thinking":
      return { mix: [0, 0, 0.6, 0.4, 0], open: 0.05 };
    case "searching":
    case "waiting":
      return { mix: [0, 0, 1, 0, 0], open: 0 };
    case "dreaming":
    case "booting":
      return { mix: [0, 0, 1, 0, 0], open: 0.1 + 0.06 * Math.sin(t * 1.1) };
    case "offline":
      return { mix: [0, 0, 0, 1, 0], open: 0 };
    default:
      return { mix: [1 - cheer, cheer, 0, 0, 0], open: 0.25 * cheer };
  }
}

let eyeOutlines: Outline[] | null = null;
let mouthOutlines: Outline[] | null = null;
const shapeBuffer = new Float32Array(RES * 4);

/** The pill eye, in units of a tenth of the box: a dark pill with an iris, pupil and catchlights that morphs between moods. */
function morphEye(f: FaceFrame, ex: number, ey: number, side: -1 | 0 | 1, k: number, m: FaceMood) {
  const { ctx, box } = f;
  const s = box.s;
  eyeOutlines ??= [
    stadium(0.36, 0.62),
    oval(0, 0, 0.56, 0.56),
    band(0, 0.3, 0.52, 1.5 * Math.PI - 1.05, 1.5 * Math.PI + 1.05, 0.12),
    stadium(0.48, 0.1),
  ];
  const weights = f.eyeShape ?? eyeShape(f.activity);
  const shape = blend(eyeOutlines, weights, shapeBuffer);
  // Blinks squash the eye; a fast dart is handled by the face's stretch.
  const shut = 1 - f.blink;
  const unit = s * 0.1 * k;
  const sx = unit * m.wide * (1 + shut * 0.2);
  const sy = unit * m.wide * (1 - shut * 0.9) * (m.angry ? 1 : m.squint);
  const lid = f.lid ?? (m.angry ? 0.5 : 0);
  ctx.save();
  ctx.translate(ex + m.gaze.x * s * 0.015, ey + m.gaze.y * s * 0.012);
  ctx.scale(sx, sy);
  if (lid > 0.01 && side) {
    // Angry lids: keep what lies below a line slanting down toward the nose.
    const a = side * -0.55;
    const c = 1.2 - 1.6 * lid;
    const nx = Math.sin(a);
    const ny = -Math.cos(a);
    const px = c * nx;
    const py = c * ny;
    ctx.beginPath();
    ctx.moveTo(px + 3 * ny, py - 3 * nx);
    ctx.lineTo(px - 3 * ny, py + 3 * nx);
    ctx.lineTo(px - 3 * ny - 3 * nx, py + 3 * nx - 3 * ny);
    ctx.lineTo(px + 3 * ny - 3 * nx, py - 3 * nx - 3 * ny);
    ctx.closePath();
    ctx.clip();
  }
  trace(ctx, shape);
  ctx.fillStyle = m.ink;
  ctx.fill();
  let total = 0;
  for (const w of weights) total += Math.max(0, w);
  const open = (Math.max(0, weights[0]) + Math.max(0, weights[1])) / (total || 1);
  if (open > 0.05 && s >= 40 && f.activity !== "offline") {
    // An iris in the gem's own color; the pupil travels further than the
    // iris, which reads as depth.
    ctx.clip();
    ctx.globalAlpha *= open;
    const gx = m.gaze.x * 0.17;
    const gy = m.gaze.y * 0.26;
    const dot = (x: number, y: number, r: number, color: string) => {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, TAU);
      ctx.fill();
    };
    dot(gx, gy, 0.3, rgba(mix(f.rgb, BLACK, 0.45)));
    dot(gx * 1.2, gy * 1.2, 0.14, "rgba(4,5,9,0.95)");
    dot(gx * 0.5 - 0.14, gy * 0.5 - 0.26, 0.11, "rgba(255,255,255,0.95)");
    dot(gx * 0.5 + 0.12, gy * 0.5 + 0.06, 0.05, "rgba(255,255,255,0.8)");
  }
  ctx.restore();
}

/** The shared mouth, morphing between shapes; returns the y of its top edge at the middle, for fangs. */
function morphMouth(f: FaceFrame, mx: number, my: number, color: string): number {
  const { ctx, box } = f;
  const s = box.s;
  const target = f.mouthShape ? { mix: f.mouthShape, open: f.mouthOpen ?? 0 } : mouthShape(f.activity, f.t, f.talk);
  const open = Math.max(0, Math.min(1, target.open));
  mouthOutlines ??= [
    band(0, -0.03, 0.042, 0.78 * Math.PI, 0.22 * Math.PI, 0.0085),
    dee(0.045, -0.008, 0.022),
    oval(0, 0.004, 0.019, 0.019),
    stadium(0.03, 0.0075),
    band(0, 0.045, 0.04, 1.2 * Math.PI, 1.8 * Math.PI, 0.0085),
  ];
  const shapes = [...mouthOutlines];
  if (open > 0) {
    shapes[1] = dee(0.045 - 0.008 * open, -0.008, 0.022 + 0.035 * open);
    shapes[2] = oval(0, 0.004, 0.019 + 0.006 * open, 0.019 + 0.028 * open);
  }
  const shape = blend(shapes, target.mix, shapeBuffer);
  ctx.save();
  ctx.translate(mx, my);
  ctx.scale(s, s);
  trace(ctx, shape);
  ctx.fillStyle = color;
  ctx.fill();
  let total = 0;
  for (const w of target.mix) total += Math.max(0, w);
  const gape = ((Math.max(0, target.mix[1] ?? 0) + Math.max(0, target.mix[2] ?? 0)) / (total || 1)) * open;
  if (gape > 0.04) {
    ctx.clip();
    ctx.globalAlpha *= Math.min(1, gape * 4);
    ctx.fillStyle = "#ff7a93";
    ctx.beginPath();
    ctx.arc(0, 0.011 + 0.045 * open, 0.0128 + 0.017 * open, 0, TAU);
    ctx.fill();
  }
  ctx.restore();
  return my + shape[RES + 1] * s;
}

/** The pixel style's mouths; false hands the activity to the shared mouths. */
function pixelMouth(f: FaceFrame, mx: number, my: number, color: string): boolean {
  const { ctx, box, activity } = f;
  const p = Math.max(1, Math.round(box.s * 0.028));
  const x0 = Math.round(mx / p) * p - p;
  const y0 = Math.round(my / p) * p;
  const px = (cx: number, cy: number, w = 1, h = 1) => ctx.fillRect(x0 + cx * p, y0 + cy * p, w * p, h * p);
  ctx.fillStyle = color;
  switch (activity) {
    case "speaking":
    case "messaging":
      px(0, -1, 3, 1 + Math.round(f.talk * 2));
      return true;
    case "error":
      px(-1, 1);
      px(3, 1);
      px(0, 0, 3, 1);
      return true;
    case "idle":
    case "dance":
    case "tasking":
      px(-1, -1);
      px(3, -1);
      px(0, 0, 3, 1);
      return true;
    default:
      return false;
  }
}

/** A snowman's coal smile; false hands the activity to the shared mouths. */
function coalMouth(f: FaceFrame, mx: number, my: number): boolean {
  const { ctx, box, activity } = f;
  const s = box.s;
  const dot = (x: number, y: number, r: number) => {
    ctx.beginPath();
    ctx.arc(x, y, Math.max(0.6, s * r), 0, TAU);
    ctx.fill();
  };
  ctx.fillStyle = "#16161a";
  if (activity === "speaking" || activity === "messaging") {
    const r = s * (0.018 + f.talk * 0.014);
    for (let i = 0; i < 6; i += 1) {
      const a = (i / 6) * TAU;
      dot(mx + Math.cos(a) * r, my + Math.sin(a) * r * 0.8, 0.007);
    }
    return true;
  }
  if (activity === "idle" || activity === "dance" || activity === "error" || activity === "tasking") {
    const flip = activity === "error" ? -1 : 1;
    for (let i = -2; i <= 2; i += 1) dot(mx + i * s * 0.022, my + flip * (s * 0.012 - i * i * s * 0.004), 0.009);
    return true;
  }
  return false;
}

/** A jack-o'-lantern's jagged grin, lit by the same candle as the eyes. */
function carvedMouth(f: FaceFrame, mx: number, my: number) {
  const { ctx, box, activity } = f;
  const s = box.s;
  const lit = !(activity === "offline" || activity === "dreaming" || activity === "booting");
  const open = activity === "speaking" || activity === "messaging" ? 0.6 + f.talk * 0.7 : 1;
  const w = s * 0.1;
  const h = s * 0.06 * open;
  ctx.save();
  candle(f, lit);
  ctx.translate(mx, my);
  if (activity === "error") ctx.scale(1, -1);
  ctx.fillStyle = carved(f, 0, 0, w, lit);
  ctx.beginPath();
  ctx.moveTo(-w, -h * 0.3);
  ctx.quadraticCurveTo(0, h * 0.25, w, -h * 0.3);
  ctx.lineTo(w * 0.75, h * 0.2);
  ctx.lineTo(w * 0.5, h * 0.05);
  ctx.lineTo(w * 0.3, h * 0.55);
  ctx.lineTo(0, h * 0.7);
  ctx.lineTo(-w * 0.3, h * 0.55);
  ctx.lineTo(-w * 0.5, h * 0.05);
  ctx.lineTo(-w * 0.75, h * 0.2);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}
