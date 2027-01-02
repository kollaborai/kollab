import type { FaceFrame } from "../gem-face";
import { TAU, bump, enter, glyph, hand, smooth, type Routine } from "./kit";

/** A rising note beside the gem, `p` 0..1 of its climb. */
function note(f: FaceFrame, x: number, y: number, p: number, text = "♪") {
  if (p <= 0 || p >= 1) return;
  glyph(f, text, x + Math.sin(p * TAU) * f.box.s * 0.03, y - p * f.box.s * 0.3, 0.11, Math.sin(p * Math.PI));
}

/** A small ball, lit from the top left. */
function ball(f: FaceFrame, x: number, y: number, r: number, color: string) {
  const { ctx } = f;
  ctx.fillStyle = color;
  ctx.strokeStyle = "rgba(0,0,0,0.35)";
  ctx.lineWidth = Math.max(0.7, f.box.s * 0.006);
  ctx.beginPath();
  ctx.arc(x, y, r, 0, TAU);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "rgba(255,255,255,0.55)";
  ctx.beginPath();
  ctx.arc(x - r * 0.35, y - r * 0.35, r * 0.3, 0, TAU);
  ctx.fill();
}

const lighter = (f: FaceFrame, k: number) => {
  const [r, g, b] = f.rgb;
  return `rgb(${Math.round(r + (255 - r) * k)},${Math.round(g + (255 - g) * k)},${Math.round(b + (255 - b) * k)})`;
};

// Juggling: one ball's full round (a throw each way) in seconds.
const JUGGLE = 1.5;
/** Where juggled ball `i` is, in face units: a cascade from hand to hand over the head. */
function juggled(u: number, i: number, seed: number) {
  const q = ((u + seed * 0.2) / JUGGLE + i / 3) % 1;
  const half = (q * 2) % 1;
  const x = q < 0.5 ? -0.28 + 0.56 * half : 0.28 - 0.56 * half;
  return { x, y: 0.26 - 0.72 * Math.sin(Math.PI * half), half };
}

// Paper plane: seconds a round takes, and the stretch of it in flight.
const PLANE = 5;
const FLY = [0.5, 3.8] as const;
/** The plane's place on its loop, as an angle round the loop's middle, or null while it rests in the hand. */
function planeAngle(u: number): number | null {
  const c = u % PLANE;
  if (c < FLY[0] || c > FLY[1]) return null;
  return 1.0 - TAU * smooth((c - FLY[0]) / (FLY[1] - FLY[0]));
}

/** Resting routines (idle). 0 is Classic: the mode as it always moved. */
export const RESTING_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Breathes, blinks, glances around, smiles at the pointer." },
  {
    id: "big-yawn",
    label: "Big Yawn",
    idea: "Stretches up tall, a huge yawn with eyes shut, then sags back down.",
    body: ({ u, seed }) => {
      const c = (u + seed * 0.4) % 6;
      const up = bump(c, 0.2, 2.4);
      const sag = bump(c, 2.2, 3.4);
      return { lift: (0.075 * up - 0.02 * sag) * enter(u), squash: (-0.14 * up + 0.12 * sag) * enter(u), pitch: (-0.15 * up + 0.07 * sag) * enter(u) };
    },
    eyes: ({ u, seed }) => (bump((u + seed * 0.4) % 6, 0.5, 2.3) > 0.3 ? [0, 0, 0, 1] : null),
    mouth: ({ u, seed }) => {
      const k = bump((u + seed * 0.4) % 6, 0.5, 2.3);
      return k > 0.05 ? { mix: [0, 0, 1, 0, 0], open: 0.9 * k } : null;
    },
  },
  {
    id: "yo-yo",
    hands: true,
    label: "Yo-Yo",
    idea: "Flicks a yo-yo down and back, eyes following it.",
    gaze: ({ u }) => ({ x: 0.45, y: Math.sin(((u % 1.6) / 1.6) * Math.PI) * 1.2 - 0.2 }),
    body: ({ u }) => ({ pitch: 0.06 * Math.sin(((u % 1.6) / 1.6) * TAU) * enter(u), lift: 0.008 * Math.sin(u * 7.8) }),
    held: (f, { u }) => {
      const { ctx } = f;
      const s = f.box.s;
      const p = (u % 1.6) / 1.6;
      const drop = Math.sin(p * Math.PI);
      const hx = 0.34 * s;
      const hy = 0.22 * s - 0.04 * s * bump(p, 0.85, 1);
      const yy = hy + drop * 0.5 * s;
      ctx.strokeStyle = "rgba(235,235,245,0.9)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.moveTo(hx, hy);
      ctx.lineTo(hx, yy);
      ctx.stroke();
      const r = 0.07 * s * smooth(u / 0.3);
      ball(f, hx, yy, r, "#e5383b");
      if (s >= 40) {
        // The spin: a groove turning on the yo-yo's face.
        ctx.strokeStyle = "rgba(255,255,255,0.7)";
        ctx.beginPath();
        ctx.arc(hx, yy, r * 0.55, u * 14, u * 14 + 2);
        ctx.stroke();
      }
      hand(f, hx, hy - 0.01 * s, -0.3);
    },
  },
  {
    id: "hum-along",
    label: "Hum Along",
    idea: "Sways side to side with happy eyes, humming a little tune.",
    body: ({ u, seed }) => {
      const k = enter(u);
      return { roll: 0.12 * Math.sin(u * 2.4 + seed) * k, lift: 0.014 * Math.abs(Math.sin(u * 2.4 + seed)) * k, slide: 0.03 * Math.sin(u * 2.4 + seed) * k };
    },
    eyes: () => [0.1, 0, 0.9, 0],
    mouth: ({ u }) => ({ mix: [0.7, 0, 0.3, 0, 0], open: 0.05 + 0.04 * Math.sin(u * 5) }),
    fx: (f, { u, seed }) => {
      const { box } = f;
      const s = box.s;
      for (let i = 0; i < 3; i += 1) {
        const p = ((u + seed) * 0.45 + i / 3) % 1;
        const side = i % 2 ? 1 : -1;
        note(f, box.x + (0.5 + side * 0.42) * s, box.y + 0.35 * s, p * enter(u, 1), i === 1 ? "♫" : "♪");
      }
    },
  },
  {
    id: "juggle",
    hands: true,
    label: "Juggle",
    idea: "Juggles three little balls over its head, eyes on the highest one.",
    replace: true,
    gaze: ({ u, seed }) => {
      let top = juggled(u, 0, seed);
      for (const i of [1, 2]) {
        const b = juggled(u, i, seed);
        if (b.y < top.y) top = b;
      }
      return { x: Math.max(-1, Math.min(1, top.x * 2.2)), y: -0.55 };
    },
    eyes: () => [0.6, 0.4, 0, 0],
    body: ({ u }) => ({ pitch: -0.1 * enter(u), lift: 0.008 * Math.abs(Math.sin((u / JUGGLE) * TAU * 1.5)) }),
    held: (f, { u, seed }) => {
      const s = f.box.s;
      const colors = [lighter(f, 0.45), "#ffc021", "#e5383b"];
      const grow = smooth(u / 0.4);
      for (let i = 0; i < 3; i += 1) {
        const b = juggled(u, i, seed);
        ball(f, b.x * s, b.y * s, 0.065 * s * grow, colors[i]);
      }
      // Hands dip to catch and pop up to throw.
      const beat = Math.sin(((u + seed * 0.2) / JUGGLE) * TAU * 1.5);
      hand(f, -0.29 * s, (0.28 + 0.025 * beat) * s, 0.3);
      hand(f, 0.29 * s, (0.28 - 0.025 * beat) * s, -0.3);
    },
  },
  {
    id: "bubblegum",
    label: "Bubblegum",
    idea: "Blows a pink bubblegum bubble until it pops, then flinches.",
    mouth: ({ u, seed }) => {
      const c = (u + seed * 0.5) % 5;
      return c < 3 ? { mix: [0, 0, 1, 0, 0], open: 0.15 } : null;
    },
    eyes: ({ u, seed }) => {
      const c = (u + seed * 0.5) % 5;
      if (c > 3 && c < 3.35) return [0, 0, 0, 1];
      return c < 3 ? [0.4, 0.6, 0, 0] : null;
    },
    gaze: ({ u, seed }) => ((u + seed * 0.5) % 5 < 3 ? { x: 0, y: 0.7 } : null),
    body: ({ u, seed }) => {
      const c = (u + seed * 0.5) % 5;
      const jolt = bump(c, 3, 3.45);
      return { lift: 0.09 * jolt, squash: -0.12 * jolt + 0.08 * bump(c, 3.4, 4), pitch: -0.16 * jolt, roll: 0.12 * bump(c, 3.3, 4.1) * Math.sin(c * 20) };
    },
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      const c = (u + seed * 0.5) % 5;
      const my = 0.14 * s;
      if (c < 3) {
        const grow = smooth(c / 3) * enter(u, 0.3);
        const r = (0.02 + 0.13 * grow) * s;
        const wob = 1 + 0.04 * Math.sin(c * 9);
        ctx.fillStyle = "rgba(255,140,190,0.88)";
        ctx.strokeStyle = "rgba(170,40,100,0.6)";
        ctx.lineWidth = Math.max(0.8, s * 0.008);
        ctx.beginPath();
        ctx.ellipse(0, my + r * 0.75, r * wob, r / wob, 0, 0, TAU);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "rgba(255,255,255,0.6)";
        ctx.beginPath();
        ctx.ellipse(-r * 0.35, my + r * 0.4, r * 0.25, r * 0.15, -0.5, 0, TAU);
        ctx.fill();
      } else if (c < 3.6) {
        // Pop: a ring of shreds flying out, then gone.
        const p = (c - 3) / 0.6;
        ctx.strokeStyle = `rgba(255,140,190,${(1 - p).toFixed(3)})`;
        ctx.lineWidth = Math.max(1, s * 0.014);
        for (let i = 0; i < 7; i += 1) {
          const a = (i / 7) * TAU;
          const r0 = (0.1 + 0.12 * p) * s;
          ctx.beginPath();
          ctx.moveTo(Math.cos(a) * r0, my + 0.1 * s + Math.sin(a) * r0);
          ctx.lineTo(Math.cos(a) * (r0 + 0.04 * s), my + 0.1 * s + Math.sin(a) * (r0 + 0.04 * s));
          ctx.stroke();
        }
        // Gum left stuck round the mouth.
        ctx.fillStyle = "rgba(255,140,190,0.85)";
        ctx.beginPath();
        ctx.ellipse(0, my + 0.01 * s, 0.09 * s * (1 - p * 0.5), 0.03 * s, 0, 0, TAU);
        ctx.fill();
      }
    },
  },
  {
    id: "coast-check",
    label: "Coast Check",
    idea: "Peeks left, then right, leaning out like checking the coast is clear.",
    eyes: () => [0.55, 0.45, 0, 0],
    gaze: ({ u, seed }) => {
      const side = coastSide((u + seed * 0.6) % 5);
      return { x: side * 1.0, y: 0.05 };
    },
    body: ({ u, seed }) => {
      const side = coastSide((u + seed * 0.6) % 5) * enter(u);
      return { spin: -0.5 * side, slide: 0.08 * side, roll: -0.12 * side, pitch: 0.04 * Math.abs(side) };
    },
  },
  {
    id: "pirouette",
    label: "Pirouette",
    idea: "A slow showboat spin on its tip, then a wobble to steady itself.",
    eyes: ({ u, seed }) => {
      const c = (u + seed * 0.7) % 5.5;
      return c > 0.3 && c < 2.1 ? [0.1, 0, 0.9, 0] : null;
    },
    body: ({ u, seed }) => {
      const c = (u + seed * 0.7) % 5.5;
      const k = enter(u);
      const turn = smooth((c - 0.4) / 1.5);
      const up = bump(c, 0.2, 2.1);
      const wob = c > 1.9 && c < 3.6 ? Math.sin((c - 1.9) * 11) * (1 - (c - 1.9) / 1.7) ** 2 : 0;
      return { spin: TAU * turn * k, lift: 0.06 * up * k, squash: -0.06 * up * k, roll: 0.14 * wob * k };
    },
  },
  {
    id: "coffee-sip",
    hands: true,
    label: "Coffee Sip",
    idea: "Holds a warm mug, takes a slow sip with eyes shut, sighs happily.",
    eyes: ({ u, seed }) => {
      const c = (u + seed * 0.5) % 6;
      if (c > 1.5 && c < 3.1) return [0, 0, 0, 1];
      return c >= 3.1 && c < 4.5 ? [0.1, 0, 0.9, 0] : null;
    },
    mouth: ({ u, seed }) => {
      const c = (u + seed * 0.5) % 6;
      return c > 1.5 && c < 3.1 ? { mix: [0, 0, 1, 0, 0], open: 0.08 } : { mix: [1, 0, 0, 0, 0], open: 0 };
    },
    body: ({ u, seed }) => {
      const c = (u + seed * 0.5) % 6;
      const sip = bump(c, 1.2, 3.3);
      const sigh = bump(c, 3.1, 4.3);
      return { pitch: -0.1 * sip * enter(u), squash: 0.05 * sigh, lift: -0.015 * sigh };
    },
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      const c = (u + seed * 0.5) % 6;
      const k = smooth(bump(c, 1.0, 3.4) * 1.6);
      const mx = (0.3 - 0.16 * k) * s;
      const my = (0.26 - 0.1 * k) * s;
      const tilt = -0.5 * k;
      const grow = enter(u, 0.35);
      ctx.save();
      ctx.translate(mx, my);
      ctx.rotate(tilt);
      ctx.scale(grow, grow);
      const w = 0.11 * s;
      const h = 0.12 * s;
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.strokeStyle = "rgba(0,0,0,0.4)";
      // Handle, body, coffee.
      ctx.beginPath();
      ctx.ellipse(w * 0.55, 0, w * 0.22, h * 0.24, 0, -Math.PI / 2, Math.PI / 2);
      ctx.lineWidth = Math.max(1.2, s * 0.016);
      ctx.strokeStyle = "#e8e4dc";
      ctx.stroke();
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.strokeStyle = "rgba(0,0,0,0.4)";
      ctx.fillStyle = "#f2efe9";
      ctx.beginPath();
      ctx.roundRect(-w / 2, -h / 2, w, h, w * 0.18);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = lighter(f, 0.1);
      ctx.fillRect(-w / 2, -h * 0.05, w, h * 0.22);
      ctx.fillStyle = "#5b3a24";
      ctx.beginPath();
      ctx.ellipse(0, -h / 2 + s * 0.006, w * 0.42, h * 0.08, 0, 0, TAU);
      ctx.fill();
      ctx.restore();
      hand(f, mx + 0.02 * s, my + 0.06 * s, -0.4);
      if (s >= 40) {
        // Steam curling up off the mug.
        const base0 = ctx.globalAlpha;
        ctx.strokeStyle = "rgba(235,238,250,0.7)";
        ctx.lineWidth = Math.max(0.8, s * 0.008);
        for (let i = 0; i < 2; i += 1) {
          const p = (u * 0.6 + i * 0.5) % 1;
          ctx.globalAlpha = base0 * Math.sin(p * Math.PI) * (1 - k) * grow;
          const x0 = mx + (i ? 0.02 : -0.02) * s;
          const y0 = my - 0.08 * s - p * 0.14 * s;
          ctx.beginPath();
          ctx.moveTo(x0, y0 + 0.05 * s);
          ctx.quadraticCurveTo(x0 + 0.03 * s * Math.sin(u * 3 + i), y0 + 0.025 * s, x0, y0);
          ctx.stroke();
        }
        ctx.globalAlpha = base0;
      }
    },
  },
  {
    id: "paper-plane",
    hands: true,
    label: "Paper Plane",
    idea: "Throws a paper plane that loops round its head and lands back in its hand.",
    gaze: ({ u }) => {
      const a = planeAngle(u);
      return a === null ? { x: 0.6, y: 0.6 } : { x: Math.cos(a) * 1.1, y: Math.sin(a) * 0.9 };
    },
    eyes: ({ u }) => (planeAngle(u) === null ? null : [0.5, 0.5, 0, 0]),
    body: ({ u }) => {
      const c = u % PLANE;
      const toss = bump(c, 0.25, 0.75);
      const catchIt = bump(c, 3.7, 4.2);
      return { pitch: 0.08 * toss - 0.05 * catchIt, roll: -0.1 * toss + 0.06 * catchIt, lift: 0.02 * catchIt };
    },
    fx: (f, { u }) => {
      const { ctx, box } = f;
      const s = box.s;
      const a = planeAngle(u);
      const cx = box.x + 0.55 * s;
      const cy = box.y + 0.35 * s;
      const rx = 0.55 * s;
      const ry = 0.48 * s;
      let x: number;
      let y: number;
      let heading: number;
      if (a === null) {
        x = box.x + 0.85 * s;
        y = box.y + 0.72 * s;
        heading = -0.3;
      } else {
        x = cx + rx * Math.cos(a);
        y = cy + ry * Math.sin(a);
        // Flying round with the angle falling: the heading is the loop's tangent that way.
        heading = Math.atan2(-ry * Math.cos(a), rx * Math.sin(a));
      }
      const grow = enter(u, 0.3);
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(heading);
      ctx.scale(grow, grow);
      const l = 0.17 * s;
      ctx.lineJoin = "round";
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.strokeStyle = "rgba(30,34,52,0.55)";
      ctx.fillStyle = "#f5f6fa";
      ctx.beginPath();
      ctx.moveTo(l * 0.6, 0);
      ctx.lineTo(-l * 0.4, -l * 0.35);
      ctx.lineTo(-l * 0.25, 0);
      ctx.lineTo(-l * 0.4, l * 0.35);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = "rgba(30,34,52,0.35)";
      ctx.beginPath();
      ctx.moveTo(l * 0.6, 0);
      ctx.lineTo(-l * 0.25, 0);
      ctx.stroke();
      ctx.restore();
      if (a !== null && s >= 40) {
        // A faint trail behind it.
        ctx.strokeStyle = "rgba(235,238,250,0.35)";
        ctx.lineWidth = Math.max(0.6, s * 0.005);
        ctx.setLineDash([s * 0.02, s * 0.025]);
        ctx.beginPath();
        ctx.ellipse(cx, cy, rx, ry, 0, a, a + 0.9);
        ctx.stroke();
        ctx.setLineDash([]);
      }
    },
    held: (f, { u }) => {
      const s = f.box.s;
      const c = u % PLANE;
      const reach = bump(c, 0.2, 0.8) + bump(c, 3.5, 4.1);
      hand(f, (0.32 + 0.05 * reach) * s, (0.24 - 0.06 * reach) * s, -0.4);
    },
  },
  {
    id: "whistle",
    label: "Whistle",
    idea: "Whistles a tune looking up at nothing in particular, all innocent.",
    eyes: () => [0.8, 0.2, 0, 0],
    mouth: ({ u }) => ({ mix: [0, 0, 1, 0, 0], open: 0.12 + 0.04 * Math.sin(u * 6) }),
    gaze: ({ u, seed }) => {
      const c = (u + seed) % 6;
      // Now and then a sideways glance: did anyone notice?
      return c > 4.2 && c < 5 ? { x: 0.9, y: 0 } : { x: -0.35 + 0.25 * Math.sin(u * 0.7), y: -0.8 };
    },
    body: ({ u, seed }) => ({ roll: 0.06 * Math.sin(u * 1.3 + seed) * enter(u), pitch: -0.06 * enter(u), slide: 0.02 * Math.sin(u * 1.3 + seed) }),
    fx: (f, { u, seed }) => {
      const { box } = f;
      const s = box.s;
      for (let i = 0; i < 2; i += 1) {
        const p = ((u + seed) * 0.4 + i / 2) % 1;
        note(f, box.x + (0.86 + p * 0.22) * s, box.y + 0.56 * s, p * enter(u, 1), i ? "♫" : "♪");
      }
    },
  },
  {
    id: "sneeze", label: "Sneeze", idea: "Two little inhales, a long pause, then a sneeze blows it backward.",
    body: ({u, seed}) => { const t=(u+seed*.5)%5; const a=bump(t,.3,1)+bump(t,1.1,1.8); const hit=bump(t,2.2,2.65); const wob=bump(t,2.6,3.6)*Math.sin((t-2.6)*20); const e=enter(u); return {pitch:(-.07*a+.16*hit)*e, squash:(-.055*a+.14*hit)*e, slide:-.12*hit*e, roll:.11*wob*e}; },
    eyes: ({u,seed}) => { const t=(u+seed*.5)%5; return t>2.1&&t<2.65 ? [0,0,0,1] : t>1.8&&t<2.1 ? [0,1,0,0] : null; },
    mouth: ({u,seed}) => { const t=(u+seed*.5)%5; return {mix:[0,0,1,0,0],open:.15+.7*bump(t,2.15,2.65)}; },
  },
  {
    id: "nod-off", label: "Nod Off", idea: "Nods asleep mid-pose, catches itself, and pretends nothing happened.",
    body: ({u,seed}) => {const t=(u+seed*.6)%6; const sleep=smooth((t-1)/1.4)*(1-smooth((t-3.2)/.18)); const j=bump(t,3.15,3.65); const w=bump(t,3.5,4.3)*Math.sin((t-3.5)*18); const e=enter(u); return {pitch:(.18*sleep-.15*j)*e,lift:.09*j*e,squash:(.07*sleep-.1*j)*e,roll:(.1*sleep+.1*w)*e};},
    eyes: ({u,seed}) => {const t=(u+seed*.6)%6; return t>1.7&&t<3.2?[0,0,0,1]:t>=3.2&&t<4?[0,1,0,0]:null;},
  },
  {
    id: "hiccups", label: "Hiccups", idea: "Tries to sit still between three escalating hiccups.",
    body: ({u,seed}) => {const t=(u+seed*.4)%5; const h=bump(t,1,1.25)+bump(t,1.6,1.85)+1.3*bump(t,2.3,2.6); const e=enter(u); return {lift:.065*h*e,squash:-.075*h*e,pitch:-.08*h*e,roll:.035*h*e};},
    mouth: ({u,seed}) => {const t=(u+seed*.4)%5; const h=bump(t,1,1.25)+bump(t,1.6,1.85)+bump(t,2.3,2.6); return {mix:[0,0,1,0,0],open:.08+.65*h};},
  },
  {
    id: "caught-peeking", label: "Caught Peeking", idea: "Peeks at the viewer, freezes, then innocently looks away.",
    body: ({u,seed}) => {const t=(u+seed*.5)%5.5; const peek=smooth((t-.5)/.5)*(1-smooth((t-3)/.25)); const recoil=bump(t,3,3.45); const e=enter(u); return {roll:(.12*peek-.13*recoil)*e,slide:(.07*peek-.07*recoil)*e,pitch:-.05*recoil*e};},
    gaze: ({u,seed}) => {const t=(u+seed*.5)%5.5; return t>1&&t<3?{x:0,y:0}:{x:.85,y:-.55};},
    eyes: ({u,seed}) => {const t=(u+seed*.5)%5.5; return t>2.7&&t<3.6?[0,1,0,0]:null;},
  },
];

/** Coast check: -1 peeking left, 1 right, 0 front, `c` seconds into a 5 s round. */
function coastSide(c: number): number {
  if (c < 0.6) return -smooth(c / 0.6);
  if (c < 1.6) return -1;
  if (c < 2.4) return -1 + 2 * smooth((c - 1.6) / 0.8);
  if (c < 3.4) return 1;
  if (c < 4) return 1 - smooth((c - 3.4) / 0.6);
  return 0;
}
