import type { FaceFrame } from "../gem-face";
import { desk } from "./busy";
import { TAU, bump, enter, glyph, keycap, rimHand, smooth, type Routine, type RoutineClock } from "./kit";

/** Seconds into a `period`-second loop, offset per gem so two gems stay out of step. */
const loop = (c: RoutineClock, period: number) => (c.u + (c.seed / TAU) * period) % period;

/**
 * One fist slam `x` seconds after it starts: -1 wound up high, snapping to +1 on
 * the keys at 0.12 s, then easing back to 0 by 0.34 s.
 */
function slam(x: number): number {
  if (x < 0 || x > 0.34) return 0;
  if (x < 0.12) return -smooth(x / 0.12);
  return 1 - smooth((x - 0.12) / 0.22);
}

/** Pound It: pound, pound, pound, glare; every third round one huge slam that pops a key loose. */
const POUND_PERIOD = 2.6;
const POUND_HITS = [0.1, 0.5, 0.9];
function pound(c: RoutineClock): { v: number; hit: number; mega: number; since: number } {
  const t = loop(c, POUND_PERIOD * 3);
  const round = Math.floor(t / POUND_PERIOD);
  const x = t % POUND_PERIOD;
  let v = 0;
  let since = 9;
  for (const h of POUND_HITS) {
    const s = slam(x - h);
    if (Math.abs(s) > Math.abs(v)) v = s;
    if (x >= h + 0.12) since = Math.min(since, x - h - 0.12);
  }
  // The third round: a long wind-up, then the big one.
  const mega = round === 2 ? slam((x - 1.45) / 2.2) : 0;
  const megaSince = round === 2 && x >= 1.45 + 0.26 ? x - 1.45 - 0.26 : 9;
  const big = Math.abs(mega) > Math.abs(v);
  return { v: big ? mega : v, hit: big ? 2 : 1, mega: round === 2 ? 1 : 0, since: Math.min(since, megaSince) };
}

/** Short white impact lines bursting from (x, y), `p` 0..1 of their life. */
function burst(f: FaceFrame, x: number, y: number, p: number, size: number) {
  if (p <= 0 || p >= 1) return;
  const { ctx } = f;
  const s = f.box.s * size;
  ctx.strokeStyle = `rgba(255,244,220,${(0.95 * (1 - p)).toFixed(3)})`;
  ctx.lineWidth = Math.max(1, f.box.s * 0.012);
  ctx.lineCap = "round";
  for (let i = 0; i < 5; i += 1) {
    const a = -Math.PI * (0.15 + 0.175 * i);
    const r0 = s * (0.35 + 0.6 * p);
    const r1 = s * (0.65 + 0.9 * p);
    ctx.beginPath();
    ctx.moveTo(x + Math.cos(a) * r0, y + Math.sin(a) * r0);
    ctx.lineTo(x + Math.cos(a) * r1, y + Math.sin(a) * r1);
    ctx.stroke();
  }
}


export const ERROR_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Flushed red, a frown and a red \"!\" badge, with a puff of steam." },
  {
    id: "pound-it",
    hands: true,
    label: "Pound It",
    idea: "Pound, pound, pound on the keys, a glare at the screen; every third round one huge slam pops a key loose.",
    laptop: true,
    keyHands: false,
    span: 7.8,
    body: (c) => {
      const { v, hit } = pound(c);
      const up = Math.max(0, -v);
      const down = Math.max(0, v);
      const k = enter(c.u) * c.desk;
      return {
        slide: k * 0.04,
        pitch: k * (0.13 * hit * down - 0.07 * hit * up + 0.05),
        lift: k * (0.035 * hit * up - 0.012 * down),
        squash: k * 0.1 * hit * down,
        roll: k * 0.03 * hit * down * Math.sin(c.u * 40),
      };
    },
    eyes: (c) => {
      const { v, hit } = pound(c);
      return hit === 2 && Math.abs(v) > 0.3 ? [0, 0, 0, 1] : null;
    },
    mouth: (c) => {
      const { v, hit } = pound(c);
      const yell = Math.max(0, v) * hit;
      return yell > 0.15 ? { mix: [0, 0, 0, 0.3, 0.7], open: Math.min(0.8, 0.35 * yell) } : null;
    },
    gaze: () => ({ x: 0.85, y: 0.5 }),
    fx: (f, c) => {
      const { s, X, base } = desk(f, c);
      const { ctx } = f;
      const { v, hit, mega, since } = pound(c);
      const a = enter(c.u) * c.desk;
      if (a < 0.02) return;
      ctx.save();
      ctx.globalAlpha *= a;
      const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
      // Two fists: up high while winding up, slammed flat on the keys on the hit.
      const high = Math.max(0, -v) * hit;
      for (const [i, u] of [[0, 0.74], [1, 0.96]] as const) {
        const x = X(u);
        const y = base - s * (0.04 + 0.13 * high + 0.012 * i);
        rimHand(f, x, y, side * (0.3 + 0.5 * high));
      }
      if (s >= 36) {
        // Impact lines on every hit; a BAM and a flying key on the big one.
        burst(f, X(0.85), base - s * 0.03, since / 0.3, 0.08);
        if (mega && since < 1.1) {
          const p = since / 1.1;
          burst(f, X(0.85), base - s * 0.03, since / 0.45, 0.2);
          glyph(f, "BAM", X(0.85), base - s * (0.3 + 0.08 * p), 0.11, bump(p, 0, 0.8), "#ffd23f");
          keycap(f, X(1.05) + side * s * 0.35 * p, base - s * (0.05 + 0.55 * p - 0.6 * p * p), side * p * 7, 1 - smooth((p - 0.8) / 0.2));
        }
      }
      ctx.restore();
    },
  },
  {
    id: "facepalm", hands: true, label: "Facepalm", idea: "A long look, a palm to the forehead, then a slow drag down the face.", span: 8,
    body: (c) => { const t = loop(c, 7); const drag = bump(t, 2, 5.8); return { pitch: 0.1 * drag, squash: 0.12 * drag, lift: -0.025 * drag, roll: 0.04 * drag * Math.sin(t * 6) }; },
    eyes: (c) => loop(c, 7) > 2 && loop(c, 7) < 5.5 ? [0, 0, 0, 1] : [0.7, 0, 0, 0.3],
    held: (f, c) => { const t = loop(c, 7); const k = smooth((t - 1.5) / 0.5) * (1 - smooth((t - 5.4) / 0.5)); if (k < 0.01) return; f.ctx.globalAlpha *= k * enter(c.u); rimHand(f, 0, f.box.s * (-0.13 + 0.37 * smooth((t - 2.7) / 2.5)), -0.4); },
  },
  {
    id: "hands-up", hands: true, label: "Hands Up", idea: "Stares in disbelief, throws both hands up and flops back with a wobble.", span: 7,
    body: (c) => { const t = loop(c, 6); const k = bump(t, 2, 5.5); return { pitch: -0.18 * k, lift: 0.07 * k, squash: -0.12 * k, roll: 0.19 * k * Math.sin((t - 2) * 8) }; },
    eyes: (c) => loop(c, 6) > 2.2 && loop(c, 6) < 5 ? [0, 1, 0, 0] : null,
    mouth: (c) => loop(c, 6) > 2.2 && loop(c, 6) < 5 ? { mix: [0, 0, 1, 0, 0], open: 0.85 } : null,
    held: (f, c) => { const k = bump(loop(c, 6), 1.8, 5.7); for (const side of [-1, 1]) rimHand(f, side * f.box.s * (0.3 + 0.1 * k), f.box.s * (0.25 - 0.52 * k), side * k); },
  },
  {
    id: "eye-twitch", label: "Eye Twitch", idea: "A blank stare stretches into frantic blinking and a full-body shudder.", span: 7,
    body: (c) => { const t = loop(c, 6); const k = bump(t, 2.8, 5.7); return { roll: 0.11 * k * Math.sin(t * 29), squash: 0.09 * k * Math.sin(t * 23), lift: 0.025 * k * Math.abs(Math.sin(t * 16)) }; },
    eyes: (c) => { const t = loop(c, 6); return t > 2 && t < 5.8 ? [0.25 + 0.4 * Math.abs(Math.sin(t * 17)), 0.35, 0, 0.4] : [0, 1, 0, 0]; },
    mouth: () => ({ mix: [0, 0, 0, 1, 0], open: 0 }),
    held: (f, c) => { const t = loop(c, 6); if (t > 2.6 && t < 5.7 && f.box.s >= 40) { const k = bump(t, 2.6, 5.7); glyph(f, "!", f.box.s * 0.32, -f.box.s * 0.22, 0.16, k, "#e5383b"); } },
  },
  {
    id: "rain-cloud", label: "Rain Cloud", idea: "Slumps in defeat; a tiny cloud follows and pours on its head.", span: 8,
    body: (c) => { const t = loop(c, 7); const k = bump(t, 1, 6.8); return { pitch: 0.12 * k, squash: 0.2 * k, lift: -0.035 * k, roll: 0.03 * k * Math.sin(t * 3) }; },
    eyes: (c) => loop(c, 7) > 1.5 ? [0, 0, 0, 1] : null,
    mouth: () => ({ mix: [0, 0, 0, 0, 1], open: 0.1 }),
    fx: (f, c) => { const t = loop(c, 7); const a = smooth((t - 1.3) / 0.5) * (1 - smooth((t - 6) / 0.6)) * enter(c.u); if (a < 0.01) return; const { ctx, box: { x, y, s } } = f; ctx.save(); ctx.globalAlpha *= a; ctx.fillStyle = "#aab2bf"; for (const [dx, dy, r] of [[-0.08, 0, 0.065], [0, -0.03, 0.085], [0.08, 0, 0.065]]) { ctx.beginPath(); ctx.arc(x + (0.5 + dx) * s, y + (0.06 + dy) * s, r * s, 0, TAU); ctx.fill(); } ctx.strokeStyle = "#b6d8f2"; ctx.lineWidth = Math.max(1, s * 0.012); for (let i = 0; i < 3; i++) { const q = (t * 1.2 + i / 3) % 1; ctx.beginPath(); ctx.moveTo(x + (0.43 + i * 0.07) * s, y + (0.13 + q * 0.14) * s); ctx.lineTo(x + (0.42 + i * 0.07) * s, y + (0.17 + q * 0.14) * s); ctx.stroke(); } ctx.restore(); },
  },
  {
    id: "pillow-scream", hands: true, label: "Pillow Scream", idea: "Calmly raises a pillow, then screams into it until it shakes.", span: 7,
    body: (c) => { const t = loop(c, 6); const k = bump(t, 2.3, 5.4); return { squash: 0.13 * k * Math.sin(t * 22), roll: 0.12 * k * Math.sin(t * 25), pitch: 0.12 * k }; },
    eyes: (c) => loop(c, 6) > 2.4 && loop(c, 6) < 5.3 ? [0, 0, 0, 1] : null,
    held: (f, c) => { const t = loop(c, 6); const k = smooth((t - 1.4) / 0.5) * (1 - smooth((t - 5.3) / 0.4)); if (k < 0.01) return; const { ctx, box: { s } } = f; ctx.save(); ctx.globalAlpha *= k * enter(c.u); ctx.translate(s * 0.012 * Math.sin(t * 24) * bump(t, 2.3, 5.2), s * (0.28 - 0.16 * k)); ctx.fillStyle = "#e7e8ef"; ctx.strokeStyle = "#4b5163"; ctx.lineWidth = Math.max(1, s * 0.014); ctx.beginPath(); ctx.roundRect(-s * 0.19, -s * 0.1, s * 0.38, s * 0.2, s * 0.05); ctx.fill(); ctx.stroke(); rimHand(f, -s * 0.19, 0, -0.4); rimHand(f, s * 0.19, 0, 0.4); ctx.restore(); },
  },
  {
    id: "read-recoil", hands: true, label: "Read Recoil", idea: "Squints closer at the laptop, freezes, then recoils from the error.", laptop: true, keyHands: false, span: 7,
    body: (c) => { const t = loop(c, 6); const lean = smooth(t / 2) * (1 - smooth((t - 3) / 0.25)); const back = bump(t, 3, 5.5); return { pitch: c.desk * (0.17 * lean - 0.18 * back), slide: c.desk * (0.09 * lean - 0.12 * back), squash: 0.07 * lean - 0.13 * back, lift: 0.06 * back, roll: 0.09 * back * Math.sin(t * 13) }; },
    eyes: (c) => loop(c, 6) < 3 ? [0.55, 0, 0, 0.45] : [0, 1, 0, 0],
    mouth: (c) => loop(c, 6) < 3 ? { mix: [0, 0, 0, 1, 0], open: 0 } : { mix: [0, 0, 1, 0, 0], open: 0.8 },
    fx: (f, c) => { const t = loop(c, 6); const { X, base, s } = desk(f, c); f.ctx.globalAlpha *= c.desk * enter(c.u); rimHand(f, X(0.72), base - 0.04 * s, 0.3); if (s >= 40 && t > 3 && t < 4.2) glyph(f, "!", X(0.9), base - 0.3 * s, 0.18, bump(t, 3, 4.2), "#e5383b"); },
  },
  {
    id: "sorry-pat", hands: true, label: "Sorry Pat", idea: "Rage-types, freezes in shame, then gives the laptop a gentle pat.", laptop: true, keyHands: false, span: 8,
    body: (c) => { const t = loop(c, 7); const rage = bump(t, 0, 3); const pat = bump(t, 4.2, 6.4); return { pitch: c.desk * (0.08 + 0.08 * rage * Math.abs(Math.sin(t * 18)) + 0.05 * pat), roll: 0.09 * rage * Math.sin(t * 20), squash: 0.08 * rage * Math.sin(t * 18) }; },
    eyes: (c) => loop(c, 7) > 3.2 ? [0, 0, 0, 1] : [0, 1, 0, 0],
    mouth: (c) => loop(c, 7) > 3.2 ? { mix: [0.4, 0, 0, 0.6, 0], open: 0 } : { mix: [0, 0, 0, 0, 1], open: 0.5 },
    fx: (f, c) => { const t = loop(c, 7); const { X, base, s } = desk(f, c); const side = (f.deskSide ?? 1) >= 0 ? 1 : -1; f.ctx.globalAlpha *= c.desk * enter(c.u); if (t < 3) { for (let i = 0; i < 2; i++) rimHand(f, X(0.75 + i * 0.18), base - s * (0.04 + 0.09 * Math.abs(Math.sin(t * 19 + i * 2))), side * 0.3); } else { const pat = bump(t, 4.2, 6.4); rimHand(f, X(1.08), base - s * (0.22 + 0.05 * pat * Math.abs(Math.sin(t * 7))), side * -0.5); } },
  },
  {
    id: "shake-lid", hands: true, label: "Shake It", idea: "Grabs the laptop lid, pauses, then strains to shake it furiously.", laptop: true, keyHands: false, span: 7,
    body: (c) => { const t = loop(c, 6); const k = bump(t, 2, 5.5); return { pitch: 0.08 * c.desk, roll: 0.14 * k * Math.sin(t * 22), squash: 0.1 * k * Math.sin(t * 19), lift: 0.04 * k * Math.abs(Math.sin(t * 11)) }; },
    eyes: (c) => loop(c, 6) > 2 && loop(c, 6) < 5.5 ? [0, 0, 0, 1] : null,
    mouth: (c) => ({ mix: [0, 0, 0, 0, 1], open: bump(loop(c, 6), 2, 5.5) * 0.7 }),
    fx: (f, c) => { const t = loop(c, 6); const k = bump(t, 2, 5.5); const { X, base, s } = desk(f, c); const side = (f.deskSide ?? 1) >= 0 ? 1 : -1; f.ctx.globalAlpha *= c.desk * enter(c.u); const wiggle = s * 0.035 * k * Math.sin(t * 22); rimHand(f, X(1.04) + wiggle, base - s * 0.28, side * -0.7); rimHand(f, X(1.13) + wiggle, base - s * 0.3, side * 0.6); if (s >= 40 && k > 0.1) burst(f, X(1.05), base - s * 0.32, (t * 4) % 1, 0.12); },
  },
  {
    id: "duck-blame", hands: true, label: "Duck Blame", idea: "Eyes the rubber duck, points accusingly, then the duck bobs in protest.", laptop: true, keyHands: false, span: 8,
    body: (c) => { const t = loop(c, 7); const k = bump(t, 2.5, 5.7); return { roll: 0.12 * k * Math.sin(t * 7), pitch: 0.1 * k, squash: 0.09 * k, lift: 0.025 * k }; },
    gaze: () => ({ x: 0.9, y: 0.6 }),
    mouth: (c) => ({ mix: [0, 0, 0, 0, 1], open: 0.5 * bump(loop(c, 7), 2.5, 5.7) }),
    fx: (f, c) => { const t = loop(c, 7); const { ctx } = f; const { X, base, s } = desk(f, c); const side = (f.deskSide ?? 1) >= 0 ? 1 : -1; const hop = bump(t, 4.5, 5.3); const x = X(1.14), y = base - s * (0.04 + 0.08 * hop); ctx.save(); ctx.globalAlpha *= c.desk * enter(c.u); ctx.fillStyle = "#ffd23f"; ctx.strokeStyle = "#896518"; ctx.lineWidth = Math.max(1, s * 0.006); ctx.beginPath(); ctx.ellipse(x, y, s * 0.055, s * 0.035, 0, 0, TAU); ctx.fill(); ctx.stroke(); ctx.beginPath(); ctx.arc(x - side * s * 0.025, y - s * 0.04, s * 0.027, 0, TAU); ctx.fill(); ctx.stroke(); ctx.fillStyle = "#ff9f1c"; ctx.fillRect(x - side * s * 0.055 - s * 0.012, y - s * 0.045, s * 0.024, s * 0.012); const point = bump(t, 2, 5.7); rimHand(f, X(0.68 + 0.23 * point), base - s * (0.15 + 0.04 * point), side * -0.2); if (s >= 40 && hop > 0.1) glyph(f, "!", x, y - s * 0.14, 0.12, hop); ctx.restore(); },
  },
  {
    id: "deep-breath", label: "Deep Breath", idea: "Takes a huge calming breath, holds it, then blows a furious gust.", span: 7,
    body: (c) => { const t = loop(c, 6); const inhale = smooth(t / 2) * (1 - smooth((t - 3) / 0.3)); const exhale = bump(t, 3, 5); return { squash: -0.12 * inhale + 0.2 * exhale, lift: 0.05 * inhale - 0.02 * exhale, roll: 0.1 * exhale * Math.sin(t * 17) }; },
    eyes: (c) => loop(c, 6) < 3 ? [0, 0, 0, 1] : [0, 1, 0, 0],
    mouth: (c) => ({ mix: [0, 0, 1, 0, 0], open: 0.2 + 0.7 * bump(loop(c, 6), 3, 5) }),
    held: (f, c) => { const k = bump(loop(c, 6), 3, 5); if (k < 0.02 || f.box.s < 40) return; const { ctx, box: { s } } = f; ctx.save(); ctx.globalAlpha *= k; ctx.strokeStyle = "#e8efff"; ctx.lineWidth = Math.max(1, s * 0.012); for (let i = 0; i < 3; i++) { ctx.beginPath(); ctx.moveTo(s * 0.13, s * (0.15 + i * 0.035)); ctx.quadraticCurveTo(s * 0.31, s * (0.08 + i * 0.035), s * 0.48, s * (0.12 + i * 0.035)); ctx.stroke(); } ctx.restore(); },
  },
];
