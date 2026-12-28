/**
 * The routine contract and a small drawing kit for routine authors
 * (gem-routines.ts picks and plays them). Kept apart so a routine file and
 * the table that lists it never import each other.
 */

import type { FaceFrame } from "../gem-face";

/** Body moves added to the activity's posture: body units for slide and lift, radians for the turns, squash > 0 wider and shorter. */
export type RoutineMoves = {
  slide?: number;
  roll?: number;
  pitch?: number;
  lift?: number;
  squash?: number;
  spin?: number;
  /** 0 here .. 1 walked back into the distance, about half size (real perspective: the face and hat shrink with it). */
  depth?: number;
};

export type RoutineClock = {
  /** Seconds since this routine started (for Done: since the celebration started). */
  u: number;
  /** The engine clock, seconds. */
  t: number;
  /** Stable per gem, [0, 2π): two gems on one routine stay out of step. */
  seed: number;
  /** 0..1: turned side-on to the laptop. */
  desk: number;
};

/** Pill eye mix [pill, round, happy arc, shut line]. */
export type EyeMix = readonly [number, number, number, number];
/** Mouth mix [smile, grin, round "o", flat, frown] and how open it is (0..1). */
export type MouthPose = { mix: readonly [number, number, number, number, number]; open: number };

export type Routine = {
  /** kebab-case, unique within its mode. */
  id: string;
  /** Title Case, one to three words. */
  label: string;
  /** One plain line: what the gem is doing. */
  idea: string;
  /** Replace the mode's built-in moves (typing frenzy, reading peer, thinking ponder, the dance) instead of adding to them. */
  replace?: boolean;
  /** False puts the laptop away for this routine (a book, a phone call...); true brings it out in a mode that has none (an error). */
  laptop?: boolean;
  /** How often the shuffle picks it against the mode's others (default 1). */
  weight?: number;
  /** Seconds it runs before the shuffle may move on, when its gag needs longer than the mode's ROTATE. */
  span?: number;
  /** False closes the thinking bubble for this routine. */
  bubble?: boolean;
  /** True hides the mode's own effects (the zzz, the "?" badge, the dance notes). */
  quiet?: boolean;
  /** Which laptop the gem faces, 1 right .. -1 left (eased); absent, the side picked when it sat down. */
  deskSide?: (c: RoutineClock) => number;
  /** True puts a second laptop on the other side (both stay out; the faced one gets the hands). */
  dual?: boolean;
  /** False hides the laptop's own typing hands, for a routine that draws its own (a jabbing finger, a mug). */
  keyHands?: boolean;
  /**
   * True when it draws the gem's hands (hand, rimHand): a gem whose hands are
   * already full (a phone held up) never picks it, and the laptop's typing
   * hands step aside on the frames it draws them, so a gem never shows more
   * than two hands.
   */
  hands?: boolean;
  body?: (c: RoutineClock) => RoutineMoves;
  eyes?: (c: RoutineClock) => EyeMix | null;
  mouth?: (c: RoutineClock) => MouthPose | null;
  /** Where the eyes look, -1..1 each way (y > 0 is down), or null for the activity's own. */
  gaze?: (c: RoutineClock) => { x: number; y: number } | null;
  /**
   * Drawn around the gem in frame space, after the face and props: the gem
   * fills `f.box` ({x, y, s} canvas pixels; its middle is box.x + 0.5 s,
   * box.y + 0.5 s; its head top about box.y + 0.12 s). Keep inside the
   * padded canvas: x within box.x - 0.25 s .. box.x + 1.25 s.
   */
  fx?: (f: FaceFrame, c: RoutineClock) => void;
  /**
   * Drawn in the gem's hands, riding the face as the body moves: the face's
   * middle is (0, 0) and `f.box.s` is the gem's size. Hands sit near
   * (±0.32 s, 0.28 s).
   */
  held?: (f: FaceFrame, c: RoutineClock) => void;
};


export const TAU = Math.PI * 2;
export const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
export const smooth = (x: number) => {
  const v = clamp01(x);
  return v * v * (3 - 2 * v);
};
/** 0 before `a`, rising to 1 at the middle of a..b, back to 0 at `b`; smooth at both ends. */
export const bump = (x: number, a: number, b: number) => (x <= a || x >= b ? 0 : Math.sin(((x - a) / (b - a)) * Math.PI) ** 2);
/** Eases in over the first `rise` seconds of a routine, so it never snaps on. */
export const enter = (u: number, rise = 0.5) => smooth(u / rise);
/** Fades a one-shot (Done) in over its first 8% and out over its last 20%, `p` 0..1. */
export const envelope = (p: number) => smooth(p / 0.08) * smooth((1 - p) / 0.2);
/** A stable pseudo-random 0..1 from a number. */
export const hash01 = (n: number) => {
  const x = Math.sin(n * 12.9898) * 43758.5453;
  return x - Math.floor(x);
};
/** Seconds a Done routine lasts (gem-animation.ts DANCE). */
export const DONE_SPAN = 1.8;

/** The gem's color mixed toward white (k > 0) or black (k < 0), as a CSS color. */
export function tint(f: FaceFrame, k: number, alpha = 1) {
  const [r, g, b] = f.rgb;
  const to = k > 0 ? 255 : 10;
  const a = Math.abs(k);
  return `rgba(${Math.round(r + (to - r) * a)},${Math.round(g + (to - g) * a)},${Math.round(b + (to - b) * a)},${alpha})`;
}

/** An oval hand at (x, y), a lighter tint of the gem; `size` scales it. */
export function hand(f: FaceFrame, x: number, y: number, angle = 0, size = 1) {
  const { ctx } = f;
  const s = f.box.s;
  const [r, g, b] = f.rgb;
  if (f.hands) f.hands.drawn += 1;
  // Lighter than the body with a dark rim, so a hand reads against its own fur or facets.
  ctx.fillStyle = `rgb(${Math.round(r + (255 - r) * 0.38)},${Math.round(g + (255 - g) * 0.38)},${Math.round(b + (255 - b) * 0.38)})`;
  ctx.strokeStyle = "rgba(10,12,20,0.6)";
  ctx.lineWidth = Math.max(0.8, s * 0.006);
  ctx.beginPath();
  ctx.ellipse(x, y, s * 0.042 * size, s * 0.027 * size, angle, 0, TAU);
  ctx.fill();
  ctx.stroke();
}

/** A hand with a pale rim, so it still reads where it crosses the gem's own body. */
export function rimHand(f: FaceFrame, x: number, y: number, angle = 0) {
  const s = f.box.s;
  f.ctx.strokeStyle = "rgba(255,255,255,0.8)";
  f.ctx.lineWidth = Math.max(1.5, s * 0.018);
  f.ctx.beginPath();
  f.ctx.ellipse(x, y, s * 0.042, s * 0.027, angle, 0, TAU);
  f.ctx.stroke();
  hand(f, x, y, angle);
}

/** A glyph or emoji-free symbol in a pale ink with a dark edge, readable on a dark page and a light one. */
export function glyph(f: FaceFrame, text: string, x: number, y: number, size: number, alpha = 1, fill = "rgba(236,240,252,0.95)") {
  const { ctx } = f;
  const s = f.box.s;
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.font = `800 ${Math.max(6, Math.round(s * size))}px ui-sans-serif, system-ui`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  // A firm dark edge so pale chalk still reads on a white page.
  ctx.lineWidth = Math.max(1.5, s * 0.022);
  ctx.strokeStyle = "rgba(20,24,40,0.8)";
  ctx.strokeText(text, x, y);
  ctx.fillStyle = fill;
  ctx.fillText(text, x, y);
  ctx.restore();
}

/** The firm dark edge every drawn prop shares, so a pale prop (a white bubble, a grey phone) still reads on a white page. */
export function edge(f: FaceFrame) {
  f.ctx.strokeStyle = "rgba(40,44,60,0.75)";
  f.ctx.lineWidth = Math.max(1, f.box.s * 0.012);
}

/** Strokes the current path in a light `color` over a wider dark edge, so that it reads on a light and on a dark page. */
export function edged(f: FaceFrame, color: string, width: number) {
  edge(f);
  f.ctx.lineWidth = width * 2.2;
  f.ctx.stroke();
  f.ctx.strokeStyle = color;
  f.ctx.lineWidth = width;
  f.ctx.stroke();
}

/** A round speech or thought bubble at (x, y) of radius r (in box units), white with the shared firm edge, and an optional tail toward (tx, ty). */
export function bubble(f: FaceFrame, x: number, y: number, r: number, alpha = 1, tail?: [number, number]) {
  const { ctx } = f;
  const s = f.box.s;
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.fillStyle = "rgba(255,255,255,0.95)";
  edge(f);
  ctx.beginPath();
  ctx.arc(x, y, r * s, 0, TAU);
  if (tail) {
    ctx.moveTo(x + r * s * 0.4, y + r * s * 0.8);
    ctx.lineTo(tail[0], tail[1]);
    ctx.lineTo(x - r * s * 0.1, y + r * s * 0.95);
  }
  ctx.fill();
  ctx.stroke();
  ctx.restore();
}

/**
 * Frame x for a spot at `u` (box fractions, as if the laptop were on the
 * gem's right: the laptop spans about 0.62..1.12) on whichever side the
 * laptop really is. Use it for anything drawn by the laptop (a duck, a mug,
 * a bug on the keys) so it follows a gem that sits with its laptop on the left.
 */
export function deskX(f: FaceFrame, u: number): number {
  const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
  return f.box.x + (0.5 + (u - 0.5) * side) * f.box.s;
}

/** A loose keycap at (x, y), spun `angle`, with `label` on it (blank under 40 px). */
export function keycap(f: FaceFrame, x: number, y: number, angle: number, alpha = 1, label = "?") {
  const { ctx } = f;
  const k = f.box.s * 0.032;
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.fillStyle = "#e9e9f0";
  ctx.strokeStyle = "rgba(30,30,40,0.7)";
  ctx.lineWidth = Math.max(0.8, k * 0.18);
  ctx.beginPath();
  ctx.roundRect(-k, -k, 2 * k, 2 * k, k * 0.35);
  ctx.fill();
  ctx.stroke();
  if (f.box.s >= 40) {
    ctx.fillStyle = "#3a3a48";
    ctx.font = `bold ${Math.max(6, k * 1.3)}px sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, 0, k * 0.08);
  }
  ctx.restore();
}

/** A soft grey puff of steam or smoke at (x, y), `p` 0..1 of its life, `size` in body units. */
export function puff(f: FaceFrame, x: number, y: number, p: number, size = 0.035, grey = 228) {
  if (p <= 0 || p >= 1) return;
  const { ctx } = f;
  ctx.fillStyle = `rgba(${grey - 3},${grey},${Math.min(255, grey + 8)},${(0.7 * (1 - p)).toFixed(3)})`;
  ctx.beginPath();
  ctx.arc(x, y, f.box.s * size * (0.5 + p), 0, TAU);
  ctx.fill();
}
