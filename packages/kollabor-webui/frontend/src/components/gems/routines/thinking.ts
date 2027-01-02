import { WHITE, mix, rgba, star, type FaceFrame } from "../gem-face";
import { TAU, bump, enter, glyph, hand, smooth, type Routine, type RoutineClock } from "./kit";

/** Seconds into a `period`-second loop, offset per gem so two gems stay out of step. */
const loop = (c: RoutineClock, period: number) => (c.u + (c.seed / TAU) * period) % period;
/** Frame-space point from box fractions. */
const at = (f: FaceFrame, x: number, y: number) => [f.box.x + x * f.box.s, f.box.y + y * f.box.s] as const;
const AMBER = "#ffc021";
const CHALK = "rgba(240,243,250,0.95)";

/** A cog of `teeth` teeth at (x, y), radius r (pixels), turned `rot`. */
function cog(f: FaceFrame, x: number, y: number, r: number, teeth: number, rot: number) {
  const { ctx } = f;
  const n = teeth * 4;
  ctx.beginPath();
  for (let k = 0; k <= n; k += 1) {
    const a = rot + (k / n) * TAU;
    const rr = k % 4 < 2 ? r : r * 0.74;
    if (k === 0) ctx.moveTo(x + Math.cos(a) * rr, y + Math.sin(a) * rr);
    else ctx.lineTo(x + Math.cos(a) * rr, y + Math.sin(a) * rr);
  }
  ctx.moveTo(x + r * 0.3, y);
  ctx.arc(x, y, r * 0.3, 0, TAU, true);
  ctx.fillStyle = rgba(mix(f.rgb, WHITE, 0.55));
  ctx.strokeStyle = "rgba(20,24,40,0.55)";
  ctx.lineWidth = Math.max(0.8, f.box.s * 0.008);
  ctx.lineJoin = "round";
  ctx.fill("evenodd");
  ctx.stroke();
}

/** Where the n-th air-math symbol is written, in box fractions. */
const MATH = ["x²", "Σ", "√", "π", "∫", "=?", "+1", "Δ"];
const SPOTS: readonly (readonly [number, number])[] = [
  [-0.08, 0.1], [1.06, 0.02], [-0.14, 0.42], [1.1, 0.36], [0.04, -0.14], [0.98, -0.16],
];
const MATH_BEAT = 1.1;

export const THINKING_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Thought bubble, rolls its head and nods along." },
  {
    id: "chin-stroke",
    hands: true,
    label: "Chin Stroke",
    idea: "Hand on its chin, slow nods, eyes up and to the left.",
    gaze: () => ({ x: -0.6, y: -0.75 }),
    body: (c) => ({ pitch: (0.04 + 0.04 * Math.sin(loop(c, 3.2) / 3.2 * TAU)) * enter(c.u), roll: -0.06 * enter(c.u) }),
    mouth: () => ({ mix: [0, 0, 0.3, 0.7, 0], open: 0 }),
    held: (f, c) => {
      const s = f.box.s;
      const stroke = Math.sin(loop(c, 1.4) / 1.4 * TAU);
      hand(f, s * (0.05 + 0.03 * stroke), s * (0.27 + 0.01 * Math.abs(stroke)), -0.4);
    },
  },
  {
    id: "lightbulb",
    label: "Lightbulb",
    idea: "A dim bulb flickers over its head, then lights with a ding; it perks up.",
    bubble: false,
    body: (c) => {
      const k = bump(loop(c, 4.5), 2.1, 3.1);
      return { lift: 0.1 * k, squash: -0.11 * k + 0.07 * bump(loop(c, 4.5), 3, 3.5), pitch: -0.14 * k - 0.04 * enter(c.u), roll: 0.1 * bump(loop(c, 4.5), 3, 3.7) * Math.sin(c.u * 19) };
    },
    eyes: (c) => {
      const p = loop(c, 4.5);
      return p > 2.15 && p < 3.7 ? [0.2, 0.8, 0, 0] : null;
    },
    mouth: (c) => {
      const p = loop(c, 4.5);
      return p > 2.15 && p < 3.7 ? { mix: [0, 1, 0, 0, 0], open: 0.45 } : null;
    },
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const p = loop(c, 4.5);
      const lit = smooth((p - 2.1) / 0.12) * (1 - smooth((p - 3.6) / 0.8));
      const flick = p < 2.1 ? 0.35 + 0.25 * Math.max(0, Math.sin(c.t * 23) * Math.sin(c.t * 7.3)) : 0.35;
      const [x, y] = at(f, 0.5, -0.12);
      const r = s * 0.075;
      ctx.globalAlpha *= enter(c.u, 0.4);
      if (lit > 0.01) {
        const glow = ctx.createRadialGradient(x, y, 0, x, y, r * 3.2);
        glow.addColorStop(0, `rgba(255,200,60,${(0.55 * lit).toFixed(3)})`);
        glow.addColorStop(1, "rgba(255,200,60,0)");
        ctx.fillStyle = glow;
        ctx.fillRect(x - r * 3.2, y - r * 3.2, r * 6.4, r * 6.4);
        // Rays on the ding.
        ctx.strokeStyle = `rgba(255,192,33,${(0.9 * lit).toFixed(3)})`;
        ctx.lineWidth = Math.max(1, s * 0.014);
        ctx.lineCap = "round";
        for (let i = 0; i < 7; i += 1) {
          const a = Math.PI + (i / 6) * Math.PI;
          const r0 = r * 1.45;
          const r1 = r * (1.85 + 0.35 * bump(p, 2.1, 2.7));
          ctx.beginPath();
          ctx.moveTo(x + Math.cos(a) * r0, y + Math.sin(a) * r0);
          ctx.lineTo(x + Math.cos(a) * r1, y + Math.sin(a) * r1);
          ctx.stroke();
        }
      }
      // Glass.
      ctx.fillStyle = lit > 0.01 ? `rgba(255,${Math.round(226 - 20 * lit)},${Math.round(150 - 90 * lit)},${(0.6 + 0.4 * lit).toFixed(3)})` : `rgba(205,210,222,${flick.toFixed(3)})`;
      ctx.strokeStyle = "rgba(20,24,40,0.5)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.arc(x, y, r, Math.PI * 0.8, Math.PI * 2.2);
      ctx.lineTo(x + r * 0.45, y + r * 1.15);
      ctx.lineTo(x - r * 0.45, y + r * 1.15);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      // Screw base.
      ctx.fillStyle = "#9aa0ab";
      ctx.fillRect(x - r * 0.45, y + r * 1.15, r * 0.9, r * 0.45);
      ctx.strokeRect(x - r * 0.45, y + r * 1.15, r * 0.9, r * 0.45);
      if (s >= 40) {
        ctx.strokeStyle = lit > 0.3 ? "rgba(255,255,255,0.9)" : "rgba(90,80,60,0.7)";
        ctx.beginPath();
        ctx.moveTo(x - r * 0.3, y + r * 0.9);
        ctx.lineTo(x - r * 0.15, y);
        ctx.lineTo(x, y + r * 0.3);
        ctx.lineTo(x + r * 0.15, y);
        ctx.lineTo(x + r * 0.3, y + r * 0.9);
        ctx.stroke();
      }
    },
  },
  {
    id: "gears",
    label: "Gears",
    idea: "Two cogs turn over its head and puff steam now and then.",
    bubble: false,
    eyes: () => [0.7, 0, 0, 0.3],
    mouth: () => ({ mix: [0, 0, 0, 1, 0], open: 0 }),
    body: (c) => ({ pitch: 0.05 * enter(c.u), roll: 0.015 * Math.sin(c.u * 9 + c.seed) }),
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const [x, y] = at(f, 0.42, -0.1);
      const turn = c.t * 1.6 + c.seed;
      ctx.globalAlpha *= enter(c.u, 0.4);
      cog(f, x, y, s * 0.11, 8, turn);
      cog(f, x + s * 0.16, y - s * 0.07, s * 0.072, 6, -turn * (8 / 6) + 0.25);
      if (s < 40) return;
      // A puff of steam every few seconds.
      const p = loop(c, 3.4);
      if (p < 1.4) {
        const k = p / 1.4;
        ctx.fillStyle = `rgba(235,237,244,${(0.75 * (1 - k)).toFixed(3)})`;
        for (let i = 0; i < 3; i += 1) {
          ctx.beginPath();
          ctx.arc(x + s * (0.2 + 0.03 * i), y - s * (0.1 + 0.2 * k + 0.04 * i), s * (0.02 + 0.03 * k), 0, TAU);
          ctx.fill();
        }
      }
    },
  },
  {
    id: "pacing",
    label: "Pacing",
    idea: "Walks left and right, eyes on the floor, turning at each end.",
    bubble: false,
    body: (c) => {
      const a = (loop(c, 4.4) / 4.4) * TAU;
      const e = enter(c.u, 0.8);
      return {
        slide: 0.2 * Math.sin(a) * e,
        spin: 0.4 * Math.cos(a) * e,
        lift: 0.016 * Math.abs(Math.sin(a * 4)) * e,
        pitch: 0.08 * e,
      };
    },
    gaze: (c) => ({ x: 0.5 * Math.cos((loop(c, 4.4) / 4.4) * TAU), y: 0.55 }),
    mouth: () => ({ mix: [0, 0, 0.4, 0.6, 0], open: 0 }),
  },
  {
    id: "air-math",
    label: "Air Math",
    idea: "Writes chalk symbols in the air beside it, eyes following each one.",
    bubble: false,
    gaze: (c) => {
      const n = Math.floor(loop(c, MATH_BEAT * 24) / MATH_BEAT);
      const [sx, sy] = SPOTS[n % SPOTS.length];
      return { x: Math.max(-1, Math.min(1, (sx - 0.5) / 0.55)), y: Math.max(-1, Math.min(1, (sy - 0.4) / 0.5)) };
    },
    body: (c) => {
      const n = Math.floor(loop(c, MATH_BEAT * 24) / MATH_BEAT);
      const side = SPOTS[n % SPOTS.length][0] < 0.5 ? 1 : -1;
      const nod = bump(loop(c, MATH_BEAT * 24) % MATH_BEAT, 0, 0.35);
      return { roll: 0.07 * side * enter(c.u), pitch: 0.05 * nod };
    },
    mouth: () => ({ mix: [0, 0, 0.6, 0.4, 0], open: 0.05 }),
    fx: (f, c) => {
      const clock = loop(c, MATH_BEAT * 24);
      const now = Math.floor(clock / MATH_BEAT);
      for (let back = 0; back < 4; back += 1) {
        const n = now - back;
        if (n < 0 && c.u < MATH_BEAT * 24) continue;
        const age = clock - n * MATH_BEAT;
        const alpha = smooth(age / 0.3) * (1 - smooth((age - 3) / 1.2));
        if (alpha <= 0.01) continue;
        const k = ((n % 48) + 48) % 48;
        const [sx, sy] = SPOTS[k % SPOTS.length];
        const [x, y] = at(f, sx, sy);
        glyph(f, MATH[(k * 3 + Math.floor(c.seed * 2)) % MATH.length], x, y, 0.11, alpha * enter(c.u, 0.3), CHALK);
      }
    },
  },
  {
    id: "head-scratch",
    hands: true,
    label: "Head Scratch",
    idea: "Scratches the side of its head, squinting with a puzzled tilt.",
    bubble: false,
    body: (c) => ({ roll: 0.13 * enter(c.u), pitch: -0.03 * enter(c.u) }),
    eyes: () => [0.55, 0, 0, 0.45],
    gaze: () => ({ x: 0.4, y: -0.5 }),
    mouth: () => ({ mix: [0, 0, 0.2, 0.5, 0.3], open: 0 }),
    held: (f, c) => {
      const s = f.box.s;
      const p = loop(c, 2.6);
      const busy = bump(p, 0, 1.8);
      const jig = Math.sin(c.t * 38) * busy;
      hand(f, -s * (0.31 + 0.015 * jig), -s * (0.3 + 0.02 * jig), 0.9);
      if (s >= 40 && busy > 0.3) {
        // A few scratch marks.
        const { ctx } = f;
        ctx.strokeStyle = "rgba(236,240,252,0.8)";
        ctx.lineWidth = Math.max(0.8, s * 0.008);
        ctx.lineCap = "round";
        for (let i = 0; i < 3; i += 1) {
          const a = -2.4 + i * 0.35;
          ctx.beginPath();
          ctx.moveTo(-s * 0.31 + Math.cos(a) * s * 0.08, -s * 0.3 + Math.sin(a) * s * 0.08);
          ctx.lineTo(-s * 0.31 + Math.cos(a) * s * 0.12, -s * 0.3 + Math.sin(a) * s * 0.12);
          ctx.stroke();
        }
      }
    },
  },
  {
    id: "temple-tap",
    hands: true,
    label: "Temple Tap",
    idea: "Eyes shut, taps a finger on its temple: hmm, hmm.",
    bubble: false,
    eyes: () => [0, 0, 0, 1],
    mouth: () => ({ mix: [0, 0, 0.3, 0.7, 0], open: 0 }),
    body: (c) => {
      const p = loop(c, 0.55);
      return { pitch: 0.025 * bump(p, 0, 0.2) - 0.03 * enter(c.u), roll: -0.07 * enter(c.u) };
    },
    held: (f, c) => {
      const s = f.box.s;
      const tap = bump(loop(c, 0.55), 0, 0.2);
      hand(f, -s * (0.36 - 0.035 * tap), s * 0.0, 0.2);
    },
    fx: (f, c) => {
      if (f.box.s < 40) return;
      const p = loop(c, 3);
      const a = smooth(p / 0.3) * (1 - smooth((p - 1.6) / 0.5));
      const [x, y] = at(f, 0.92, 0.50 - 0.06 * smooth(p / 2));
      glyph(f, "hmm", x, y, Math.max(12 / f.box.s, 0.17), a * enter(c.u, 0.4));
    },
  },
  {
    id: "idea-orbit",
    label: "Idea Orbit",
    idea: "Little sparks orbit its head, speeding up, then pop into one bright star.",
    bubble: false,
    gaze: (c) => {
      const p = loop(c, 5);
      const a = TAU * (0.6 * p + 0.35 * p * p);
      return { x: 0.7 * Math.cos(a), y: -0.45 + 0.2 * Math.sin(a) };
    },
    body: (c) => {
      const p = loop(c, 5);
      const a = TAU * (0.6 * p + 0.35 * p * p);
      return { roll: 0.05 * Math.cos(a) * enter(c.u), pitch: -0.05 * enter(c.u), lift: 0.04 * bump(p, 4.4, 5) };
    },
    eyes: (c) => (bump(loop(c, 5), 4.4, 5) > 0.3 ? [0.2, 0.8, 0, 0] : null),
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const p = loop(c, 5);
      const [cx, cy] = at(f, 0.5, 0.3);
      const out = smooth(p / 0.6) * (1 - smooth((p - 4.2) / 0.4));
      const base = TAU * (0.6 * p + 0.35 * p * p);
      const base0 = ctx.globalAlpha;
      const colors = [AMBER, rgba(mix(f.rgb, WHITE, 0.65)), "#ffffff"];
      for (let i = 0; i < 3; i += 1) {
        const a = base + (i * TAU) / 3;
        const depth = Math.sin(a);
        const tilt = 0.3 * (i - 1);
        const ex = Math.cos(a) * s * 0.52 * out;
        const ey = depth * s * 0.14 * out;
        const x = cx + ex * Math.cos(tilt) - ey * Math.sin(tilt);
        const y = cy + ex * Math.sin(tilt) + ey * Math.cos(tilt);
        ctx.fillStyle = colors[i];
        ctx.globalAlpha = base0 * (0.55 + 0.45 * (depth + 1) / 2) * out;
        ctx.beginPath();
        ctx.arc(x, y, s * (0.042 + 0.014 * depth), 0, TAU);
        ctx.fill();
      }
      ctx.globalAlpha = base0;
      const pop = bump(p, 4.4, 5);
      if (pop > 0.01) {
        ctx.fillStyle = AMBER;
        star(ctx, cx, cy - s * 0.45, s * 0.15 * pop);
        ctx.fillStyle = "#ffffff";
        star(ctx, cx, cy - s * 0.45, s * 0.07 * pop);
      }
    },
  },
  {
    id: "loader-ring",
    label: "Loader Ring",
    idea: "A small spinner turns over its head; its eyes go round with it.",
    bubble: false,
    gaze: (c) => {
      const a = c.t * TAU * 0.9 + c.seed;
      return { x: 0.35 * Math.cos(a), y: -0.85 + 0.15 * Math.sin(a) };
    },
    body: (c) => {
      const a = c.t * TAU * 0.9 + c.seed;
      return { pitch: -0.09 * enter(c.u), roll: 0.035 * Math.cos(a) * enter(c.u) };
    },
    mouth: () => ({ mix: [0, 0, 1, 0, 0], open: 0.05 }),
    fx: (f, c) => {
      const { ctx } = f;
      const s = f.box.s;
      const [x, y] = at(f, 0.5, -0.1);
      const r = s * 0.075;
      const a = c.t * TAU * 0.9 + c.seed;
      const len = 0.6 + 0.9 * (0.5 + 0.5 * Math.sin(c.t * 2.3));
      ctx.globalAlpha *= enter(c.u, 0.4);
      ctx.lineCap = "round";
      ctx.lineWidth = Math.max(1.5, s * 0.024);
      ctx.strokeStyle = "rgba(220,226,240,0.25)";
      ctx.beginPath();
      ctx.arc(x, y, r, 0, TAU);
      ctx.stroke();
      ctx.strokeStyle = rgba(mix(f.rgb, WHITE, 0.6));
      ctx.beginPath();
      ctx.arc(x, y, r, a, a + len);
      ctx.stroke();
    },
  },
  {
    id: "eureka",
    hands: true,
    label: "Eureka",
    idea: "Muses quietly, then jolts up with a raised finger and a bright \"!\".",
    bubble: false,
    gaze: (c) => (loop(c, 5.5) > 3.5 && loop(c, 5.5) < 4.9 ? { x: 0.1, y: -0.2 } : { x: -0.5, y: -0.6 }),
    body: (c) => {
      const p = loop(c, 5.5);
      const jolt = bump(p, 3.45, 4.3);
      const muse = enter(c.u) * (1 - bump(p, 3.4, 5.2));
      return {
        lift: 0.12 * jolt,
        squash: -0.14 * jolt + 0.1 * bump(p, 4.15, 4.6),
        roll: 0.06 * Math.sin(c.u * 0.9 + c.seed) * muse,
        pitch: 0.05 * muse - 0.1 * jolt,
      };
    },
    eyes: (c) => {
      const p = loop(c, 5.5);
      return p > 3.45 && p < 4.9 ? [0, 1, 0, 0] : null;
    },
    mouth: (c) => {
      const p = loop(c, 5.5);
      return p > 3.45 && p < 4.9 ? { mix: [0, 0.6, 0.4, 0, 0], open: 0.6 } : { mix: [0, 0, 0.4, 0.6, 0], open: 0 };
    },
    held: (f, c) => {
      const s = f.box.s;
      const p = loop(c, 5.5);
      const up = smooth((p - 3.45) / 0.25) * (1 - smooth((p - 4.7) / 0.5));
      if (up < 0.02) return;
      f.ctx.globalAlpha *= Math.min(1, up * 2);
      hand(f, s * 0.36, s * (0.26 - 0.66 * up), -1.3);
    },
    fx: (f, c) => {
      const p = loop(c, 5.5);
      const a = smooth((p - 3.45) / 0.12) * (1 - smooth((p - 4.6) / 0.4));
      if (a < 0.01) return;
      const k = 1 + 0.35 * bump(p, 3.45, 3.85);
      const [x, y] = at(f, 0.86, 0.0);
      glyph(f, "!", x, y, 0.2 * k, a, AMBER);
    },
  },
  {
    id: "walk-away", label: "Walk Away", idea: "Turns away, walks into the distance to ponder, then returns.",
    bubble: false, laptop: false, replace: true,
    body: (c) => {const p=loop(c,9); const out=smooth((p-.55)/2.5); const back=smooth((p-6.05)/2.45); const walking=(smooth((p-.5)/.2)*(1-smooth((p-2.95)/.2)))+(smooth((p-6)/.2)*(1-smooth((p-8.4)/.2))); const e=enter(c.u); return {spin:Math.PI*(smooth(p/.5)-smooth((p-5.45)/.5))*e,depth:.85*(out-back)*e,lift:.018*Math.abs(Math.sin(p*14))*walking*e,roll:(.025*Math.sin(p*7)*walking+.025*Math.sin(p*1.6)*(1-walking))*e};},
  },
  {
    id: "wander-off", label: "Wander Off", idea: "Wanders aside, pauses, double-takes, and hurries back.",
    bubble: false, laptop: false, replace: true,
    body: (c) => {const p=loop(c,7); const out=smooth((p-.4)/2); const back=smooth((p-4.4)/1.1); const pos=out-back; const walk=(smooth((p-.4)/.2)*(1-smooth((p-2.3)/.2)))+(smooth((p-4.4)/.1)*(1-smooth((p-5.5)/.2))); const take=bump(p,3.3,3.55)+bump(p,3.75,4); const e=enter(c.u); return {slide:.3*pos*e,depth:.4*pos*e,spin:(-.7*walk+.45*take)*e,roll:(.06*Math.sin(p*13)*walk-.14*take)*e,lift:(.018*Math.abs(Math.sin(p*13))*walk+.04*take)*e};},
    eyes: (c) => {const p=loop(c,7); return p>3.3&&p<4.2?[0,1,0,0]:null;},
    gaze: (c) => ({x:loop(c,7)>3.3&&loop(c,7)<4.2?-1:.7,y:0}),
  },
  {
    id: "lost-thought", label: "Lost Thought", idea: "An idea arrives, vanishes, and leaves a baffled double-take.", bubble: false, replace: true,
    body: (c) => {const p=loop(c,5.5); const idea=bump(p,1.4,2); const take=bump(p,2.8,3.1)+bump(p,3.3,3.6); const e=enter(c.u); return {lift:(.07*idea+.035*take)*e,roll:(.09*idea-.15*take)*e,squash:(-.07*idea+.06*take)*e};},
    eyes: (c) => {const p=loop(c,5.5); return p>1.4&&p<3.8?[0,1,0,0]:[.7,0,0,.3];},
    fx: (f,c) => {if(f.box.s<40)return; const p=loop(c,5.5); const a=bump(p,1.3,2.7)*enter(c.u); if(a>0)glyph(f,"!",f.box.x+.85*f.box.s,f.box.y+.02*f.box.s,.17,a,AMBER);},
  },
  {
    id: "brain-freeze", label: "Brain Freeze", idea: "Thinks intensely, freezes, then shakes its thoughts loose.", bubble: false, replace: true,
    body: (c) => {const p=loop(c,5); const strain=bump(p,.4,2); const shake=bump(p,2.8,3.7)*Math.sin((p-2.8)*25); const e=enter(c.u); return {squash:(-.09*strain+.06*Math.abs(shake))*e,roll:.16*shake*e,pitch:.1*strain*e};},
    eyes: (c) => {const p=loop(c,5); return p>2&&p<2.8?[0,1,0,0]:p>2.8&&p<3.7?[0,0,0,1]:[.7,0,0,.3];},
  },
];
