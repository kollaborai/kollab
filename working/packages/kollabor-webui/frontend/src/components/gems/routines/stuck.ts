import { WHITE, mix, rgba, type FaceFrame } from "../gem-face";
import { TAU, bump, enter, glyph, hand, hash01, puff, smooth, type Routine, type RoutineClock } from "./kit";

/** Seconds into a `period`-second loop, offset per gem so two gems stay out of step. */
const loop = (c: RoutineClock, period: number) => (c.u + (c.seed / TAU) * period) % period;
/** Frame-space point from box fractions. */
const at = (f: FaceFrame, x: number, y: number) => [f.box.x + x * f.box.s, f.box.y + y * f.box.s] as const;
/** Where the gem stands, in box fractions. */
const GROUND = 0.94;

/** A sweat drop at (x, y), r pixels. */
function drop(f: FaceFrame, x: number, y: number, r: number, alpha: number) {
  const { ctx } = f;
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.fillStyle = "rgba(150,205,255,0.95)";
  ctx.strokeStyle = "rgba(20,40,80,0.5)";
  ctx.lineWidth = Math.max(0.7, f.box.s * 0.006);
  ctx.beginPath();
  ctx.moveTo(x, y - r * 1.8);
  ctx.quadraticCurveTo(x + r, y - r * 0.4, x + r, y);
  ctx.arc(x, y, r, 0, Math.PI);
  ctx.quadraticCurveTo(x - r, y - r * 0.4, x, y - r * 1.8);
  ctx.fill();
  ctx.stroke();
  ctx.restore();
}

/** Short impact arcs, opening toward `dir` (+1 right), at (x, y). */
function knockLines(f: FaceFrame, x: number, y: number, p: number, dir = 1) {
  const { ctx } = f;
  const s = f.box.s;
  ctx.strokeStyle = `rgba(236,240,252,${(0.9 * (1 - p)).toFixed(3)})`;
  ctx.lineWidth = Math.max(1, s * 0.012);
  ctx.lineCap = "round";
  for (let i = 0; i < 2; i += 1) {
    const r = s * (0.05 + 0.04 * i + 0.05 * p);
    ctx.beginPath();
    ctx.arc(x, y, r, dir > 0 ? -0.7 : Math.PI - 0.7, dir > 0 ? 0.7 : Math.PI + 0.7);
    ctx.stroke();
  }
}

export const STUCK_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "A \"?\" badge and a small hop now and then: still waiting." },
  {
    id: "foot-tap",
    label: "Foot Tap",
    idea: "Taps impatiently, kicking up dust, with a flat side-eye.",
    body: (c) => {
      const p = loop(c, 1.6);
      const tap = p < 0.9 ? Math.abs(Math.sin((p / 0.9) * Math.PI * 3)) : 0;
      return { lift: 0.014 * tap, squash: 0.03 * (1 - tap) * (p < 0.9 ? 1 : 0), roll: -0.07 * enter(c.u) };
    },
    gaze: () => ({ x: 0.85, y: 0.05 }),
    eyes: () => [0.6, 0, 0, 0.4],
    mouth: () => ({ mix: [0, 0, 0, 1, 0], open: 0 }),
    fx: (f, c) => {
      if (f.box.s < 40) return;
      const p = loop(c, 1.6);
      for (let i = 0; i < 3; i += 1) {
        const k = (p - i * 0.3) / 0.6;
        const [x, y] = at(f, 0.7 + 0.08 * k, GROUND - 0.02 - 0.06 * k);
        puff(f, x, y, k, 0.03);
      }
    },
  },
  {
    id: "watch-check",
    hands: true,
    label: "Watch Check",
    idea: "Lifts its wrist to check the time, then lets out a deflating sigh.",
    body: (c) => {
      const p = loop(c, 4.6);
      const look = bump(p, 0.2, 2.4);
      const sigh = bump(p, 2.5, 4.2);
      return { pitch: 0.12 * look - 0.04 * sigh, squash: 0.09 * sigh, lift: -0.03 * sigh };
    },
    gaze: (c) => (bump(loop(c, 4.6), 0.2, 2.4) > 0.2 ? { x: -0.35, y: 0.55 } : null),
    eyes: (c) => {
      const p = loop(c, 4.6);
      return p > 2.6 && p < 3.9 ? [0.3, 0, 0, 0.7] : null;
    },
    mouth: (c) => {
      const p = loop(c, 4.6);
      return p > 2.6 && p < 3.9 ? { mix: [0, 0, 1, 0, 0], open: 0.35 * bump(p, 2.6, 3.9) } : { mix: [0, 0, 0, 0.7, 0.3], open: 0 };
    },
    held: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const up = bump(loop(c, 4.6), 0.1, 2.5);
      const x = -s * (0.32 - 0.2 * up);
      const y = s * (0.3 - 0.22 * up);
      hand(f, x, y, -0.6);
      if (up < 0.15) return;
      // The watch on that wrist.
      ctx.globalAlpha *= smooth((up - 0.15) / 0.3);
      ctx.fillStyle = "#2a2d35";
      ctx.fillRect(x + s * 0.022, y - s * 0.075, s * 0.036, s * 0.15);
      ctx.fillStyle = "#f4f6fb";
      ctx.strokeStyle = "#2a2d35";
      ctx.lineWidth = Math.max(0.8, s * 0.01);
      ctx.beginPath();
      ctx.arc(x + s * 0.04, y, s * 0.06, 0, TAU);
      ctx.fill();
      ctx.stroke();
      if (s >= 40) {
        const a = c.t * 2;
        ctx.lineWidth = Math.max(0.6, s * 0.006);
        ctx.beginPath();
        ctx.moveTo(x + s * 0.04, y);
        ctx.lineTo(x + s * 0.04 + Math.cos(a) * s * 0.04, y + Math.sin(a) * s * 0.04);
        ctx.moveTo(x + s * 0.04, y);
        ctx.lineTo(x + s * 0.04, y - s * 0.03);
        ctx.stroke();
      }
    },
    fx: (f, c) => {
      const p = loop(c, 4.6);
      for (let i = 0; i < 2; i += 1) {
        const k = (p - 2.7 - i * 0.25) / 1.1;
        const [x, y] = at(f, 0.62 + 0.25 * k, 0.66 + 0.05 * k);
        puff(f, x, y, k, 0.03);
      }
    },
  },
  {
    id: "wall-push",
    hands: true,
    label: "Wall Push",
    idea: "Leans into an invisible wall with both hands, straining and sweating.",
    quiet: true,
    body: (c) => {
      const e = enter(c.u, 0.8);
      const strain = bump(loop(c, 2.4), 0.3, 2.1);
      return { slide: (0.08 + 0.006 * Math.sin(c.t * 40) * strain) * e, roll: -0.16 * e, squash: 0.03 * strain * e };
    },
    eyes: () => [0, 0, 0.25, 0.75],
    mouth: () => ({ mix: [0, 0, 0, 0.5, 0.5], open: 0 }),
    held: (f, c) => {
      const s = f.box.s;
      const strain = bump(loop(c, 2.4), 0.3, 2.1);
      const push = s * 0.01 * Math.sin(c.t * 40) * strain;
      hand(f, s * 0.4 + push, -s * 0.06, 1.4);
      hand(f, s * 0.42 + push, s * 0.18, 1.6);
    },
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const [wx] = at(f, 0.93, 0);
      const e = enter(c.u, 0.8);
      // The wall: a faint pane with a glint.
      ctx.strokeStyle = `rgba(200,220,255,${(0.35 * e).toFixed(3)})`;
      ctx.lineWidth = Math.max(1, s * 0.012);
      ctx.beginPath();
      ctx.moveTo(wx, f.box.y + 0.02 * s);
      ctx.lineTo(wx, f.box.y + GROUND * s);
      ctx.stroke();
      ctx.strokeStyle = `rgba(230,240,255,${(0.5 * e).toFixed(3)})`;
      ctx.beginPath();
      ctx.moveTo(wx + s * 0.03, f.box.y + 0.2 * s);
      ctx.lineTo(wx + s * 0.03, f.box.y + 0.32 * s);
      ctx.stroke();
      if (s < 40) return;
      const p = loop(c, 1.9) / 1.9;
      const [dx, dy] = at(f, 0.2, 0.18 + 0.2 * p);
      drop(f, dx, dy, s * 0.028, Math.sin(p * Math.PI) * e);
    },
  },
  {
    id: "tangled",
    label: "Tangled",
    idea: "Wrapped up in a loose line with a knot, wriggling now and then to get free.",
    quiet: true,
    body: (c) => {
      const p = loop(c, 3.2);
      const wriggle = bump(p, 0, 1.1);
      return { roll: 0.11 * Math.sin(c.t * 13) * wriggle, squash: 0.02 * wriggle, pitch: 0.06 * enter(c.u) };
    },
    gaze: (c) => ({ x: 0.25 * Math.sin(c.u * 1.3), y: 0.75 }),
    eyes: () => [0.5, 0.5, 0, 0],
    mouth: () => ({ mix: [0, 0, 0.3, 0.2, 0.5], open: 0 }),
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const [cx, cy] = at(f, 0.5, 0.62);
      const wriggle = bump(loop(c, 3.2), 0, 1.1) * Math.sin(c.t * 13);
      ctx.globalAlpha *= enter(c.u, 0.6);
      ctx.strokeStyle = "#e5383b";
      ctx.lineWidth = Math.max(1.2, s * 0.016);
      ctx.lineCap = "round";
      for (const [tilt, rx, ry, dy] of [[0.24, 0.46, 0.1, 0.0], [-0.2, 0.45, 0.09, 0.13], [0.05, 0.42, 0.08, 0.24]]) {
        ctx.beginPath();
        ctx.ellipse(cx, cy + dy * s, rx * s, ry * s, tilt + 0.04 * wriggle, 0.15, Math.PI - 0.15);
        ctx.stroke();
      }
      // The knot and the loose end hanging off it, swinging.
      const [kx, ky] = at(f, 0.76, 0.7);
      ctx.beginPath();
      ctx.arc(kx, ky, s * 0.035, 0, TAU);
      ctx.stroke();
      const swing = 0.4 * Math.sin(c.t * 2.2 + c.seed) + 0.3 * wriggle;
      ctx.beginPath();
      ctx.moveTo(kx + s * 0.03, ky + s * 0.02);
      ctx.quadraticCurveTo(kx + s * (0.14 + 0.05 * swing), ky + s * 0.12, kx + s * (0.12 + 0.12 * swing), ky + s * 0.28);
      ctx.stroke();
    },
  },
  {
    id: "buffering",
    label: "Buffering",
    idea: "Three dots chase round a ring over its head while it watches, waiting.",
    quiet: true,
    gaze: () => ({ x: 0, y: -0.9 }),
    eyes: () => [0.5, 0.5, 0, 0],
    mouth: () => ({ mix: [0, 0, 0, 1, 0], open: 0 }),
    body: (c) => ({ pitch: -0.09 * enter(c.u), lift: 0.008 * Math.sin(c.u * 2.6) }),
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const [x, y] = at(f, 0.5, -0.1);
      const head = c.t * 1.4 + c.seed;
      ctx.globalAlpha *= enter(c.u, 0.4);
      for (let i = 0; i < 8; i += 1) {
        const a = (i / 8) * TAU - Math.PI / 2;
        const behind = (((head * 8 - i) % 8) + 8) % 8;
        const k = behind < 3 ? 1 - behind / 3 : 0;
        ctx.fillStyle = k > 0 ? rgba(mix(f.rgb, WHITE, 0.6), 0.4 + 0.6 * k) : "rgba(220,226,240,0.18)";
        ctx.beginPath();
        ctx.arc(x + Math.cos(a) * s * 0.085, y + Math.sin(a) * s * 0.085, s * (0.016 + 0.014 * k), 0, TAU);
        ctx.fill();
      }
    },
  },
  {
    id: "big-sigh",
    label: "Big Sigh",
    idea: "A huge breath in, then deflates flat with a long sigh, and slowly recovers.",
    body: (c) => {
      const p = loop(c, 5);
      const inhale = smooth(p / 1.3) * (1 - smooth((p - 1.5) / 0.4));
      const flat = smooth((p - 1.6) / 1.2) * (1 - smooth((p - 3.9) / 1.1));
      return { lift: 0.06 * inhale - 0.04 * flat, squash: -0.12 * inhale + 0.2 * flat, pitch: -0.1 * inhale + 0.16 * flat };
    },
    eyes: (c) => {
      const p = loop(c, 5);
      if (p < 1.5) return [0.4, 0.6, 0, 0];
      return p < 3.2 ? [0, 0, 0, 1] : [0.55, 0, 0, 0.45];
    },
    mouth: (c) => {
      const p = loop(c, 5);
      if (p < 1.5) return { mix: [0, 0, 1, 0, 0], open: 0.15 + 0.15 * smooth(p / 1.3) };
      if (p < 3) return { mix: [0, 0, 1, 0, 0], open: 0.45 * bump(p, 1.5, 3) };
      return { mix: [0, 0, 0, 0.4, 0.6], open: 0 };
    },
    fx: (f, c) => {
      const p = loop(c, 5);
      for (let i = 0; i < 4; i += 1) {
        const k = (p - 1.6 - i * 0.22) / 1.1;
        const [x, y] = at(f, 0.6 + 0.35 * k, 0.68 + 0.08 * k * k);
        puff(f, x, y, k, 0.025);
      }
    },
  },
  {
    id: "glass-knock",
    hands: true,
    label: "Glass Knock",
    idea: "Knocks on an invisible pane: knock, knock, knock... hello?",
    quiet: true,
    body: (c) => {
      const p = loop(c, 2.8);
      let hit = 0;
      for (const k of [0.3, 0.6, 0.9]) hit += bump(p, k - 0.08, k + 0.06);
      return { slide: (0.04 + 0.012 * hit) * enter(c.u), roll: (-0.05 - 0.03 * hit) * enter(c.u), pitch: -0.03 * enter(c.u) };
    },
    gaze: () => ({ x: 0.6, y: -0.1 }),
    eyes: () => [0.3, 0.7, 0, 0],
    mouth: (c) => ({ mix: [0, 0, 1, 0, 0], open: loop(c, 2.8) > 1.2 && loop(c, 2.8) < 2 ? 0.25 : 0.05 }),
    held: (f, c) => {
      const s = f.box.s;
      const p = loop(c, 2.8);
      let hit = 0;
      for (const k of [0.3, 0.6, 0.9]) hit += bump(p, k - 0.1, k + 0.04);
      hand(f, s * (0.34 + 0.06 * hit), -s * 0.04, 1.2);
    },
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const [wx, wy] = at(f, 0.98, 0.46);
      const p = loop(c, 2.8);
      ctx.strokeStyle = `rgba(200,220,255,${(0.3 * enter(c.u)).toFixed(3)})`;
      ctx.lineWidth = Math.max(1, s * 0.01);
      ctx.beginPath();
      ctx.moveTo(wx, f.box.y + 0.08 * s);
      ctx.lineTo(wx, f.box.y + 0.86 * s);
      ctx.stroke();
      for (const k of [0.3, 0.6, 0.9]) {
        const q = (p - k) / 0.35;
        if (q > 0 && q < 1) knockLines(f, wx, wy, q, 1);
      }
      if (s >= 40) {
        const a = smooth((p - 1.1) / 0.2) * (1 - smooth((p - 2.1) / 0.3));
        if (a > 0.01) glyph(f, "?", wx + s * 0.1, f.box.y + 0.1 * s, 0.11, a);
      }
    },
  },
  {
    id: "hand-raised",
    hands: true,
    label: "Hand Raised",
    idea: "Holds a hand up to be called on, waving it now and then.",
    body: (c) => {
      const e = enter(c.u, 0.6);
      return { lift: 0.02 * e, squash: -0.03 * e, roll: 0.09 * e + 0.03 * bump(loop(c, 4.2), 3, 4.1) * Math.sin(c.t * 16) };
    },
    eyes: () => [0.3, 0.7, 0, 0],
    gaze: () => ({ x: -0.1, y: -0.15 }),
    mouth: () => ({ mix: [0.8, 0.2, 0, 0, 0], open: 0.1 }),
    held: (f, c) => {
      const s = f.box.s;
      const up = enter(c.u, 0.6);
      const wave = bump(loop(c, 4.2), 3, 4.1) * Math.sin(c.t * 16);
      const x = -s * (0.3 + 0.05 * wave);
      const y = s * (0.28 - 0.56 * up);
      const angle = -1.4 + 0.5 * wave;
      hand(f, x, y, angle, 2.8);
      // A thumb distinguishes the raised palm from the other oval hands.
      const { ctx } = f;
      ctx.beginPath();
      ctx.ellipse(x - Math.sin(angle) * s * 0.09, y + Math.cos(angle) * s * 0.09, s * 0.045, s * 0.028, angle + 0.9, 0, TAU);
      ctx.fill();
      ctx.stroke();
    },
  },
  {
    id: "tumbleweed",
    label: "Tumbleweed",
    idea: "Nothing happening: a tumbleweed rolls slowly past and it watches it go.",
    quiet: true,
    gaze: (c) => {
      const p = loop(c, 6) / 6;
      return { x: Math.max(-1, Math.min(1, 1.3 - 2.6 * p)), y: 0.55 };
    },
    eyes: () => [0.6, 0, 0, 0.4],
    mouth: () => ({ mix: [0, 0, 0, 1, 0], open: 0 }),
    body: (c) => {
      const p = loop(c, 6) / 6;
      return { spin: (0.3 - 0.6 * p) * enter(c.u, 0.8), pitch: 0.05 * enter(c.u) };
    },
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const p = loop(c, 6) / 6;
      const x = f.box.x + (1.3 - 1.6 * p) * s;
      const hop = Math.abs(Math.sin(p * Math.PI * 5)) * s * 0.06;
      const r = s * 0.09;
      const y = f.box.y + GROUND * s - r - hop;
      const spin = -p * TAU * 3;
      ctx.globalAlpha *= smooth(p / 0.08) * smooth((1 - p) / 0.08) * enter(c.u, 0.4);
      ctx.strokeStyle = "#b08a55";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      const n = s < 40 ? 5 : 12;
      // Twigs: arcs of many sizes, each off the middle, turning with the roll.
      for (let i = 0; i < n; i += 1) {
        const a0 = spin + hash01(i + 1) * TAU;
        const off = r * 0.35 * hash01(i + 11);
        const ox = x + Math.cos(a0 * 1.3 + i) * off;
        const oy = y + Math.sin(a0 * 1.3 + i) * off;
        const rr = r * (0.3 + 0.6 * hash01(i + 7));
        ctx.beginPath();
        ctx.ellipse(ox, oy, rr, rr * (0.4 + 0.6 * hash01(i + 3)), a0, 0, Math.PI * (0.8 + hash01(i + 5)));
        ctx.stroke();
      }
    },
  },
  {
    id: "stuck-feet",
    label: "Stuck Feet",
    idea: "Tries to hop, but its base is stuck: stretches up tall and snaps back.",
    body: (c) => {
      const p = loop(c, 3.2);
      const crouch = bump(p, 0, 0.6);
      const pull = smooth((p - 0.5) / 0.45) * (p < 1 ? 1 : 0);
      const snap = p >= 1 && p < 2.2 ? Math.cos((p - 1) * 22) * Math.exp(-(p - 1) * 4) : 0;
      return { squash: 0.12 * crouch - 0.2 * pull + 0.16 * snap, lift: 0.025 * pull, pitch: -0.09 * pull, roll: 0.1 * snap };
    },
    eyes: (c) => {
      const p = loop(c, 3.2);
      if (p > 0.5 && p < 1) return [0, 0, 0, 1];
      return p >= 1 && p < 1.9 ? [0, 1, 0, 0] : null;
    },
    mouth: (c) => {
      const p = loop(c, 3.2);
      if (p > 0.5 && p < 1) return { mix: [0, 0, 0, 0.5, 0.5], open: 0 };
      return p >= 1 && p < 1.9 ? { mix: [0, 0, 1, 0, 0], open: 0.35 } : null;
    },
    fx: (f, c) => {
      if (f.box.s < 40) return;
      const { ctx } = f;
      const s = f.box.s;
      const p = loop(c, 3.2);
      const strain = smooth((p - 0.55) / 0.2) * (p < 1 ? 1 : 0);
      const boing = p >= 1 && p < 1.5 ? 1 - (p - 1) / 0.5 : 0;
      const k = Math.max(strain, boing);
      if (k < 0.01) return;
      ctx.strokeStyle = `rgba(236,240,252,${(0.8 * k).toFixed(3)})`;
      ctx.lineWidth = Math.max(1, s * 0.012);
      ctx.lineCap = "round";
      for (const side of [-1, 1]) {
        for (let i = 0; i < 2; i += 1) {
          const [x, y] = at(f, 0.5 + side * (0.3 + 0.08 * i), GROUND - 0.02);
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + side * s * 0.05, y - s * (0.04 + 0.03 * i));
          ctx.stroke();
        }
      }
    },
  },
  {
    id: "windmill", hands: true, label: "Windmill", idea: "Loses balance, windmills wildly, then freezes in relief.", quiet: true, replace: true,
    body: (c) => {const p=loop(c,5.5); const lean=bump(p,.7,2.1); const wob=bump(p,2.1,4)*Math.sin((p-2.1)*12); const e=enter(c.u); return {roll:(.23*lean+.2*wob)*e,slide:(.1*lean+.08*wob)*e,lift:.035*Math.abs(wob)*e};},
    eyes: (c) => loop(c,5.5)>1.6&&loop(c,5.5)<4?[0,1,0,0]:null,
    held: (f,c) => {const p=loop(c,5.5); const a=bump(p,1.5,4)*enter(c.u); if(a<.01)return; const s=f.box.s; for(const side of [-1,1]) hand(f,side*s*(.32+.09*a*Math.cos(p*12)),s*(.18+.13*a*Math.sin(p*12+side)),p*12);},
  },
  {
    id: "fly-swat", hands: true, label: "Fly Swat", idea: "Tracks a pesky fly, swats, misses, and stares at it.", quiet: true, replace: true,
    body: (c) => {const p=loop(c,5); const swat=bump(p,2.3,2.65); const wob=bump(p,2.6,3.4)*Math.sin(p*20); const e=enter(c.u); return {roll:(-.18*swat+.1*wob)*e,slide:.1*swat*e,lift:.05*swat*e};},
    gaze: (c) => {const p=loop(c,5); return {x:.8*Math.cos(p*2),y:-.45+.25*Math.sin(p*2)};},
    held: (f,c) => {const p=loop(c,5); const hit=bump(p,2.2,2.7)*enter(c.u); if(hit>.01)hand(f,f.box.s*(.3+.18*hit),-f.box.s*(.05+.24*hit),-1);},
    fx: (f,c) => {if(f.box.s<40)return; const p=loop(c,5); const s=f.box.s; const x=f.box.x+(.5+.47*Math.cos(p*2))*s; const y=f.box.y+(.25+.13*Math.sin(p*2))*s; f.ctx.fillStyle="rgba(240,243,250,0.95)"; f.ctx.beginPath(); f.ctx.arc(x,y,.022*s,0,TAU); f.ctx.fill();},
  },
  {
    id: "wrong-way", label: "Wrong Way", idea: "Tries one way, stops, then tries the other with a startled wobble.", quiet: true, replace: true,
    body: (c) => {const p=loop(c,5); const left=bump(p,.3,1.6); const right=bump(p,2.2,3.5); const wob=bump(p,3.4,4.3)*Math.sin(p*18); const e=enter(c.u); return {slide:(-.15*left+.15*right)*e,roll:(.2*left-.2*right+.1*wob)*e,squash:.07*(left+right)*e};},
    eyes: (c) => {const p=loop(c,5); return p>1.6&&p<2.2?[0,1,0,0]:null;},
  },
  {
    id: "tail-spin", label: "Tail Spin", idea: "Chases its own spin, stops dizzy, and wobbles to a halt.", quiet: true, replace: true,
    body: (c) => {const p=loop(c,6); const turn=smooth((p-.7)/2.3); const wob=bump(p,3,5)*Math.sin((p-3)*12); const e=enter(c.u); return {spin:TAU*turn*e,roll:.19*wob*e,slide:.08*wob*e,lift:.025*Math.abs(Math.sin(p*12))*bump(p,.7,3)*e};},
    eyes: (c) => loop(c,6)>3&&loop(c,6)<4.5?[0,1,0,0]:null,
  },
];
