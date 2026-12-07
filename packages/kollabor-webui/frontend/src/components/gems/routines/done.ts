import { star, type FaceFrame } from "../gem-face";
import { DONE_SPAN, TAU, bump, envelope, hash01, smooth, type Routine } from "./kit";

/** How far through the celebration, 0..1, or null once it is over (Gem Lab's rest between loops). */
const at = (u: number) => {
  const p = u / DONE_SPAN;
  return p >= 0 && p < 1 ? p : null;
};

/** The gem's color mixed toward white (k > 0) or black (k < 0), as a CSS color. */
function tint(f: FaceFrame, k: number, alpha = 1) {
  const [r, g, b] = f.rgb;
  const to = k > 0 ? 255 : 10;
  const a = Math.abs(k);
  return `rgba(${Math.round(r + (to - r) * a)},${Math.round(g + (to - g) * a)},${Math.round(b + (to - b) * a)},${alpha})`;
}

/** A hand lighter than the gem with a dark rim, so it reads against its own body and its fur. */
function hand(f: FaceFrame, x: number, y: number, angle = 0, size = 1) {
  const { ctx } = f;
  const s = f.box.s;
  ctx.fillStyle = tint(f, 0.35);
  ctx.strokeStyle = "rgba(0,0,0,0.5)";
  ctx.lineWidth = Math.max(0.9, s * 0.008);
  ctx.beginPath();
  ctx.ellipse(x, y, s * 0.046 * size, s * 0.03 * size, angle, 0, TAU);
  ctx.fill();
  ctx.stroke();
}

/** A burst of star sparkles round (x, y), `k` 0..1 through it. */
function burst(f: FaceFrame, x: number, y: number, k: number, reach: number, colors: readonly string[], count = 8) {
  if (k <= 0 || k >= 1) return;
  const { ctx } = f;
  const s = f.box.s;
  ctx.save();
  ctx.globalAlpha *= 1 - k * k;
  for (let i = 0; i < count; i += 1) {
    const a = (i / count) * TAU + 0.3;
    const d = reach * s * (1 - (1 - k) ** 3);
    ctx.fillStyle = colors[i % colors.length];
    star(ctx, x + Math.cos(a) * d, y + Math.sin(a) * d + k * k * 0.06 * s, s * 0.028 * (1 - 0.5 * k));
  }
  ctx.restore();
}

const HAPPY = [0, 0, 1, 0] as const;

/** Done routines (the celebration after a long stretch of work). 0 is Classic: the mode as it always moved. */
export const DONE_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Four bounces, a sway each way, one spin, notes rising." },
  {
    id: "victory-jump",
    label: "Victory Jump",
    idea: "Crouches, waits, leaps and wobbles on the landing.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      const air = p > 0.2 && p < 0.78 ? Math.sin((Math.PI * (p - 0.2)) / 0.58) : 0;
      return { lift: 0.16 * air, squash: 0.15 * bump(p, 0, 0.24) + 0.16 * bump(p, 0.74, 0.96) - 0.08 * air, pitch: -0.08 * air, roll: 0.16 * Math.sin(p * 48) * bump(p, 0.72, 1) };
    },
    eyes: ({ u }) => (at(u) === null ? null : HAPPY),
    mouth: ({ u }) => {
      const p = at(u);
      return p === null ? null : { mix: [0, 1, 0, 0, 0], open: 0.6 * envelope(p) };
    },
    held: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const s = f.box.s;
      const up = smooth((p - 0.15) / 0.15) * (1 - smooth((p - 0.78) / 0.15));
      for (const side of [-1, 1]) hand(f, side * (0.38 - 0.12 * up) * s, (0.28 - 0.72 * up) * s, side * (0.3 + 1.0 * up));
    },
    fx: (f, { u }) => {
      const p = at(u);
      if (p === null || f.box.s < 40) return;
      const { box } = f;
      burst(f, box.x + 0.5 * box.s, box.y + 0.02 * box.s, (p - 0.4) / 0.45, 0.42, [tint(f, 0.6), "#ffc021", "#ffffff"], 10);
    },
  },
  {
    id: "spin-and-pose",
    label: "Spin and Pose",
    idea: "Twirl, dramatic pose, then an overbalanced wobble.",
    replace: true,
    quiet: true,
    body: ({ u, seed }) => {
      const p = at(u);
      if (p === null) return {};
      const dir = seed < Math.PI ? 1 : -1;
      const pose = smooth((p - 0.52) / 0.1) * (1 - smooth((p - 0.86) / 0.14));
      return {
        spin: dir * TAU * smooth((p - 0.06) / 0.46),
        lift: 0.07 * bump(p, 0.04, 0.56),
        roll: (0.2 * pose + 0.1 * Math.sin(p * 45) * bump(p, 0.6, 0.95)) * dir,
        pitch: -0.07 * pose,
        squash: 0.06 * bump(p, 0.48, 0.62),
      };
    },
    eyes: ({ u }) => {
      const p = at(u);
      return p !== null && p > 0.5 && p < 0.92 ? HAPPY : null;
    },
    held: (f, { u, seed }) => {
      const p = at(u);
      if (p === null) return;
      const s = f.box.s;
      const dir = seed < Math.PI ? 1 : -1;
      const pose = smooth((p - 0.52) / 0.1) * (1 - smooth((p - 0.86) / 0.14));
      if (pose < 0.02) return;
      f.ctx.globalAlpha *= pose;
      hand(f, dir * 0.4 * s, -0.22 * s, -dir * 0.9);
      hand(f, -dir * 0.36 * s, 0.3 * s, dir * 0.5);
    },
    fx: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx, box } = f;
      const k = bump(p, 0.56, 0.86);
      if (k < 0.02) return;
      ctx.fillStyle = "#ffffff";
      ctx.globalAlpha *= k;
      star(ctx, box.x + 0.74 * box.s, box.y + 0.3 * box.s, box.s * 0.07 * k);
    },
  },
  {
    id: "confetti",
    label: "Confetti",
    idea: "Pops a party popper; confetti flies up and flutters down over it.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      const pop = bump(p, 0.08, 0.3);
      return { lift: 0.05 * pop, squash: -0.04 * pop, roll: -0.08 * envelope(p), pitch: -0.08 * envelope(p) };
    },
    eyes: ({ u }) => (at(u) === null ? null : HAPPY),
    held: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx } = f;
      const s = f.box.s;
      ctx.globalAlpha *= smooth(p / 0.06) * (1 - smooth((p - 0.8) / 0.18));
      // The popper: a cone pointing up and out, a band round its mouth.
      ctx.save();
      ctx.translate(0.36 * s, 0.2 * s);
      ctx.rotate(0.6);
      ctx.fillStyle = "#ffc021";
      ctx.strokeStyle = "rgba(0,0,0,0.45)";
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.beginPath();
      ctx.moveTo(-0.012 * s, 0.06 * s);
      ctx.lineTo(-0.05 * s, -0.12 * s);
      ctx.lineTo(0.05 * s, -0.12 * s);
      ctx.lineTo(0.012 * s, 0.06 * s);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#e5383b";
      ctx.fillRect(-0.046 * s, -0.11 * s, 0.092 * s, 0.025 * s);
      ctx.restore();
      hand(f, 0.36 * s, 0.24 * s, -0.5);
    },
    fx: (f, { u, seed }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx, box } = f;
      const s = box.s;
      const tau = (p - 0.12) * DONE_SPAN;
      if (tau <= 0) return;
      const colors = ["#ffc021", "#e5383b", "#ffffff", tint(f, 0.45)];
      const x0 = box.x + 0.88 * s;
      const y0 = box.y + 0.6 * s;
      ctx.globalAlpha *= 1 - smooth((p - 0.78) / 0.22);
      const count = s < 40 ? 8 : 18;
      for (let i = 0; i < count; i += 1) {
        const r1 = hash01(i * 7.1 + seed);
        const r2 = hash01(i * 3.7 + seed * 2);
        const vx = (-0.75 + 0.75 * r1) * s;
        const vy = (0.9 + 0.45 * r2) * s;
        // Up fast, then drifting down slowly with a flutter, like paper.
        const fall = Math.min(tau, 0.6);
        const drift = Math.max(0, tau - 0.6);
        const x = x0 + vx * fall + vx * 0.25 * drift + Math.sin(tau * 7 + i) * 0.03 * s;
        const y = y0 - vy * fall + 0.8 * s * fall * fall + 0.28 * s * drift;
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(tau * (4 + 6 * r2) + i);
        ctx.fillStyle = colors[i % colors.length];
        ctx.fillRect(-0.018 * s, -0.008 * s, 0.036 * s, 0.016 * s * Math.abs(Math.cos(tau * 9 + i)) + 0.004 * s);
        ctx.restore();
      }
      // The pop itself.
      const flash = bump(p, 0.1, 0.22);
      if (flash > 0.02) {
        ctx.fillStyle = "#ffffff";
        ctx.globalAlpha = flash;
        star(ctx, box.x + 0.95 * s, box.y + 0.5 * s, s * 0.08 * flash);
      }
    },
  },
  {
    id: "fist-pump",
    label: "Fist Pump",
    idea: "Two pumps, a beat of restraint, then one oversized victory pump.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      const pump = bump(p, 0.1, 0.26) + bump(p, 0.28, 0.44) + 1.35 * bump(p, 0.59, 0.85);
      return { lift: 0.035 * pump, squash: -0.03 * pump, pitch: 0.07 * pump, roll: 0.06 * envelope(p) };
    },
    eyes: ({ u }) => (at(u) === null ? null : HAPPY),
    mouth: ({ u }) => {
      const p = at(u);
      return p === null ? null : { mix: [0, 1, 0, 0, 0], open: 0.45 * envelope(p) };
    },
    held: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const s = f.box.s;
      const pump = bump(p, 0.1, 0.26) + bump(p, 0.28, 0.44) + 1.35 * bump(p, 0.59, 0.85);
      const ready = smooth(p / 0.1) * (1 - smooth((p - 0.82) / 0.15));
      hand(f, 0.4 * s, (0.28 - 0.12 * ready - 0.4 * pump) * s, -0.2 - 0.9 * pump, 1.25);
      hand(f, -0.36 * s, 0.3 * s, 0.3);
      if (s >= 40 && pump > 0.6) {
        f.ctx.fillStyle = "#ffc021";
        f.ctx.globalAlpha *= (pump - 0.6) / 0.4;
        star(f.ctx, 0.52 * s, (0.08 - 0.42) * s, s * 0.035);
      }
    },
  },
  {
    id: "moonwalk",
    label: "Moonwalk",
    idea: "Glides backward one way, turns, and glides backward home.",
    replace: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      const e = envelope(p);
      return {
        slide: -0.15 * Math.sin(Math.PI * p) * e,
        spin: 0.6 * Math.cos(Math.PI * p) * e,
        lift: 0.016 * Math.abs(Math.sin(6 * Math.PI * p)) * e,
        roll: 0.05 * Math.sin(6 * Math.PI * p) * e,
      };
    },
    fx: (f, { u }) => {
      const p = at(u);
      if (p === null || f.box.s < 40) return;
      const { ctx, box } = f;
      const s = box.s;
      // Speed lines trailing the glide.
      const v = Math.cos(Math.PI * p);
      const k = Math.abs(v) * envelope(p);
      const side = v > 0 ? 1 : -1;
      const x = box.x + (0.5 - 0.15 * Math.sin(Math.PI * p) * 0.45 + side * 0.44) * s;
      ctx.strokeStyle = `rgba(255,255,255,${(0.6 * k).toFixed(3)})`;
      ctx.lineWidth = Math.max(1, s * 0.012);
      ctx.lineCap = "round";
      for (let i = 0; i < 3; i += 1) {
        const y = box.y + (0.55 + i * 0.1) * s;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + side * (0.08 + 0.04 * (i % 2)) * s, y);
        ctx.stroke();
      }
    },
  },
  {
    id: "trophy",
    label: "Trophy",
    idea: "Hoists a gold trophy overhead and looks up at it, glinting.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      const up = smooth((p - 0.08) / 0.25) * (1 - smooth((p - 0.82) / 0.16));
      return { pitch: -0.13 * up, lift: 0.04 * up + 0.015 * Math.abs(Math.sin(p * 14)) * up, squash: 0.05 * bump(p, 0.02, 0.14) };
    },
    gaze: ({ u }) => (at(u) === null ? null : { x: 0, y: -1 }),
    eyes: ({ u }) => (at(u) === null ? null : HAPPY),
    held: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx } = f;
      const s = f.box.s;
      const up = smooth((p - 0.08) / 0.25) * (1 - smooth((p - 0.82) / 0.16));
      ctx.globalAlpha *= smooth(p / 0.06) * (1 - smooth((p - 0.9) / 0.1));
      const x = 0;
      const y = (0.22 - 0.8 * up) * s;
      // Drawn a third bigger than the hands' scale, so the cup reads at sidebar sizes.
      ctx.translate(x, y);
      ctx.scale(1.35, 1.35);
      ctx.translate(-x, -y);
      const gold = ctx.createLinearGradient(x - 0.1 * s, 0, x + 0.1 * s, 0);
      gold.addColorStop(0, "#c8901a");
      gold.addColorStop(0.45, "#ffe08a");
      gold.addColorStop(1, "#d79a1c");
      ctx.fillStyle = gold;
      ctx.strokeStyle = "rgba(90,60,0,0.6)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      // Handles, then the cup, stem and base.
      ctx.beginPath();
      ctx.arc(x - 0.1 * s, y - 0.06 * s, 0.035 * s, 0.5 * Math.PI, 1.5 * Math.PI);
      ctx.moveTo(x + 0.1 * s, y - 0.095 * s);
      ctx.arc(x + 0.1 * s, y - 0.06 * s, 0.035 * s, -0.5 * Math.PI, 0.5 * Math.PI);
      ctx.lineWidth = Math.max(1.2, s * 0.018);
      ctx.strokeStyle = "#d79a1c";
      ctx.stroke();
      ctx.strokeStyle = "rgba(90,60,0,0.6)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.moveTo(x - 0.11 * s, y - 0.12 * s);
      ctx.lineTo(x + 0.11 * s, y - 0.12 * s);
      ctx.quadraticCurveTo(x + 0.1 * s, y + 0.02 * s, x + 0.02 * s, y + 0.03 * s);
      ctx.lineTo(x + 0.02 * s, y + 0.08 * s);
      ctx.lineTo(x + 0.07 * s, y + 0.11 * s);
      ctx.lineTo(x - 0.07 * s, y + 0.11 * s);
      ctx.lineTo(x - 0.02 * s, y + 0.08 * s);
      ctx.lineTo(x - 0.02 * s, y + 0.03 * s);
      ctx.quadraticCurveTo(x - 0.1 * s, y + 0.02 * s, x - 0.11 * s, y - 0.12 * s);
      ctx.fill();
      ctx.stroke();
      hand(f, x - 0.09 * s, y + 0.1 * s, 0.9);
      hand(f, x + 0.09 * s, y + 0.1 * s, -0.9);
      if (s >= 40) {
        const glint = bump((p * 3) % 1, 0.2, 0.8) * up;
        ctx.fillStyle = "#ffffff";
        ctx.globalAlpha = glint;
        star(ctx, x + 0.06 * s, y - 0.08 * s, s * 0.04 * glint);
      }
    },
  },
  {
    id: "backflip",
    label: "Backflip",
    idea: "Crouches, springs up and flips all the way over, sticks the landing.",
    replace: true,
    quiet: true,
    body: ({ u, seed }) => {
      const p = at(u);
      if (p === null) return {};
      const air = p > 0.18 && p < 0.8 ? Math.sin((Math.PI * (p - 0.18)) / 0.62) : 0;
      return {
        lift: 0.16 * air,
        pitch: -TAU * smooth((p - 0.24) / 0.48),
        squash: 0.11 * bump(p, 0, 0.22) + 0.1 * bump(p, 0.76, 0.96) - 0.04 * air,
        roll: 0.03 * Math.sin(seed) * air,
      };
    },
    eyes: ({ u }) => {
      const p = at(u);
      if (p === null) return null;
      return p > 0.22 && p < 0.74 ? [0, 0, 0, 1] : p >= 0.74 ? HAPPY : null;
    },
    fx: (f, { u }) => {
      const p = at(u);
      if (p === null || f.box.s < 40) return;
      const { ctx, box } = f;
      const s = box.s;
      const k = bump(p, 0.26, 0.72);
      if (k < 0.02) return;
      // A swoosh round the flip.
      const a = -Math.PI / 2 - TAU * smooth((p - 0.24) / 0.48);
      ctx.strokeStyle = `rgba(255,255,255,${(0.7 * k).toFixed(3)})`;
      ctx.lineWidth = Math.max(1, s * 0.016);
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.arc(box.x + 0.5 * s, box.y + 0.42 * s, 0.5 * s, a, a + 1.4);
      ctx.stroke();
    },
  },
  {
    id: "thumbs-up",
    label: "Thumbs Up",
    idea: "A thumbs up and a nod, while a gold check pops up by its head.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      return { pitch: 0.09 * bump(p, 0.2, 0.46), roll: 0.08 * envelope(p) };
    },
    eyes: ({ u }) => (at(u) === null ? null : HAPPY),
    mouth: ({ u }) => {
      const p = at(u);
      return p === null ? null : { mix: [0.4, 0.6, 0, 0, 0], open: 0.25 * envelope(p) };
    },
    held: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx } = f;
      const s = f.box.s;
      const show = smooth((p - 0.04) / 0.14) * (1 - smooth((p - 0.84) / 0.14));
      if (show < 0.02) return;
      const x = 0.4 * s;
      const y = (0.3 - 0.2 * show) * s;
      ctx.globalAlpha *= show;
      // The thumb, sticking up from the fist.
      ctx.fillStyle = tint(f, 0.35);
      ctx.strokeStyle = "rgba(0,0,0,0.5)";
      ctx.lineWidth = Math.max(0.9, s * 0.008);
      ctx.beginPath();
      ctx.roundRect(x - 0.016 * s, y - 0.1 * s, 0.032 * s, 0.09 * s, 0.016 * s);
      ctx.fill();
      ctx.stroke();
      hand(f, x, y, 0, 1.25);
    },
    fx: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx, box } = f;
      const s = box.s;
      const t = (p - 0.18) / 0.14;
      if (t <= 0) return;
      const pop = Math.min(1, t);
      const k = (1 - (1 - pop) ** 3) * (1 + 0.25 * Math.sin(Math.min(1, pop) * Math.PI)) * (1 - smooth((p - 0.84) / 0.16));
      const x = box.x + 0.9 * s;
      const y = box.y + 0.1 * s;
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(k, k);
      ctx.fillStyle = "#ffc021";
      ctx.strokeStyle = "rgba(0,0,0,0.25)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.arc(0, 0, s * 0.09, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = Math.max(1.4, s * 0.022);
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      ctx.moveTo(-0.04 * s, 0);
      ctx.lineTo(-0.01 * s, 0.03 * s);
      ctx.lineTo(0.045 * s, -0.03 * s);
      ctx.stroke();
      ctx.restore();
    },
  },
  {
    id: "dust-off",
    label: "Dust Off",
    idea: "Two brisk claps, dust puffing off its hands, then a satisfied nod.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      const clap = bump(p, 0.1, 0.3) + bump(p, 0.3, 0.5);
      return { pitch: 0.12 * bump(p, 0.55, 0.88) + 0.03 * clap, squash: 0.02 * clap };
    },
    eyes: ({ u }) => {
      const p = at(u);
      return p !== null && p > 0.52 && p < 0.92 ? HAPPY : null;
    },
    mouth: ({ u }) => {
      const p = at(u);
      return p !== null && p > 0.52 ? { mix: [1, 0, 0, 0, 0], open: 0.1 } : null;
    },
    held: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx } = f;
      const s = f.box.s;
      const clap = bump(p, 0.1, 0.3) + bump(p, 0.3, 0.5);
      const show = smooth(p / 0.08) * (1 - smooth((p - 0.55) / 0.15));
      if (show > 0.02) {
        ctx.save();
        ctx.globalAlpha *= show;
        for (const side of [-1, 1]) hand(f, side * (0.36 - 0.31 * clap) * s, 0.3 * s, side * (0.2 + 1.2 * clap), 1.15);
        ctx.restore();
      }
      if (s < 40) return;
      // A puff of dust off each clap.
      for (const c of [0.2, 0.4]) {
        const k = (p - c) / 0.28;
        if (k <= 0 || k >= 1) continue;
        ctx.fillStyle = `rgba(210,205,195,${(0.75 * (1 - k)).toFixed(3)})`;
        for (let i = 0; i < 5; i += 1) {
          const a = -Math.PI / 2 + (i - 2) * 0.55;
          const d = (0.04 + 0.12 * k) * s;
          ctx.beginPath();
          ctx.arc(Math.cos(a) * d, 0.3 * s + Math.sin(a) * d * 0.7, (0.02 + 0.025 * k) * s, 0, TAU);
          ctx.fill();
        }
      }
    },
  },
  {
    id: "fireworks",
    label: "Fireworks",
    idea: "Looks up in wonder as three little fireworks burst around it.",
    replace: true,
    quiet: true,
    body: ({ u }) => {
      const p = at(u);
      if (p === null) return {};
      return { pitch: -0.1 * envelope(p), lift: 0.03 * bump(p, 0.05, 0.3) };
    },
    eyes: ({ u }) => (at(u) === null ? null : [0.3, 0.7, 0, 0]),
    mouth: ({ u }) => {
      const p = at(u);
      return p === null ? null : { mix: [0, 0, 1, 0, 0], open: 0.3 * envelope(p) };
    },
    gaze: ({ u }) => {
      const p = at(u);
      if (p === null) return null;
      const x = p < 0.3 ? -0.8 : p < 0.55 ? 0.8 : 0;
      return { x, y: -0.9 };
    },
    fx: (f, { u }) => {
      const p = at(u);
      if (p === null) return;
      const { ctx, box } = f;
      const s = box.s;
      const spots = [
        [0.02, 0.14, 0.04, "#ffc021"],
        [0.98, 0.08, 0.28, "#e5383b"],
        [0.5, -0.06, 0.52, tint(f, 0.55)],
      ] as const;
      for (const [fx0, fy0, start, color] of spots) {
        const k = (p - start) / 0.42;
        if (k <= 0 || k >= 1) continue;
        const x = box.x + fx0 * s;
        const y = box.y + fy0 * s;
        if (k < 0.22) {
          // The rocket climbing to its spot.
          const r = k / 0.22;
          ctx.strokeStyle = `rgba(255,240,200,${(0.9 * r).toFixed(3)})`;
          ctx.lineWidth = Math.max(1, s * 0.012);
          ctx.lineCap = "round";
          ctx.beginPath();
          ctx.moveTo(x, y + (0.35 - 0.3 * r) * s);
          ctx.lineTo(x, y + (0.35 - 0.35 * r) * s + 0.06 * s);
          ctx.stroke();
          continue;
        }
        const b = (k - 0.22) / 0.78;
        ctx.save();
        ctx.globalAlpha *= 1 - b * b;
        ctx.strokeStyle = color;
        ctx.lineWidth = Math.max(1, s * 0.014);
        ctx.lineCap = "round";
        const reach = 0.16 * s * (1 - (1 - b) ** 3);
        for (let i = 0; i < 10; i += 1) {
          const a = (i / 10) * TAU;
          const droop = b * b * 0.05 * s;
          ctx.beginPath();
          ctx.moveTo(x + Math.cos(a) * reach * 0.55, y + Math.sin(a) * reach * 0.55 + droop);
          ctx.lineTo(x + Math.cos(a) * reach, y + Math.sin(a) * reach + droop);
          ctx.stroke();
        }
        ctx.restore();
      }
    },
  },
  {
    id: "worm", label: "The Worm", idea: "A rolling body wave with an awkward, delighted finish.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const e = envelope(p); return { slide: 0.12 * Math.sin(p * TAU) * e, roll: 0.25 * Math.sin(p * 5 * Math.PI) * e, pitch: 0.15 * Math.cos(p * 5 * Math.PI) * e, squash: 0.14 * Math.sin(p * 5 * Math.PI) * e, lift: 0.08 * Math.abs(Math.sin(p * 5 * Math.PI)) * e }; },
    eyes: ({ u }) => at(u) === null ? null : HAPPY,
  },
  {
    id: "slow-victory", label: "Slow Victory", idea: "A slow heroic rise, a long triumphant hold, and a gentle landing.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const k = smooth(p / 0.42) * (1 - smooth((p - 0.7) / 0.3)); return { lift: 0.13 * k, squash: -0.06 * k, pitch: -0.12 * k }; },
    eyes: ({ u }) => at(u) === null ? null : HAPPY,
    held: (f, { u }) => { const p = at(u); if (p === null) return; const k = smooth(p / 0.42) * (1 - smooth((p - 0.7) / 0.3)); for (const side of [-1, 1]) hand(f, side * (0.35 + 0.08 * k) * f.box.s, (0.3 - 0.58 * k) * f.box.s, side * k); },
  },
  {
    id: "mic-drop", label: "Mic Drop", idea: "Holds a deadpan pose, drops the mic, and flinches at the thud.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const thud = bump(p, 0.55, 0.78); return { squash: 0.1 * thud, roll: -0.16 * thud + 0.08 * Math.sin(p * 60) * bump(p, 0.7, 0.95) }; },
    eyes: ({ u }) => { const p = at(u); return p === null ? null : p > 0.55 && p < 0.78 ? [0, 1, 0, 0] : [1, 0, 0, 0]; },
    fx: (f, { u }) => { const p = at(u); if (p === null) return; const { ctx, box } = f; const s = box.s; const drop = smooth((p - 0.35) / 0.26); const x = box.x + 0.84 * s; const y = box.y + (0.55 + 0.32 * drop) * s; ctx.save(); ctx.globalAlpha *= envelope(p); ctx.strokeStyle = "#d9dce3"; ctx.lineWidth = Math.max(2, 0.035 * s); ctx.lineCap = "round"; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + 0.045 * s, y - 0.08 * s); ctx.stroke(); ctx.fillStyle = "#999da5"; ctx.beginPath(); ctx.arc(x + 0.045 * s, y - 0.08 * s, 0.035 * s, 0, TAU); ctx.fill(); if (s >= 40) burst(f, x, y, (p - 0.59) / 0.3, 0.15, ["#ffffff", "#ffc021"], 6); ctx.restore(); },
  },
  {
    id: "air-bump", label: "Air Bump", idea: "Charges for a chest bump, hits empty air, then wobbles back.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const lunge = bump(p, 0.28, 0.66); const wobble = bump(p, 0.6, 0.98); return { slide: 0.16 * lunge, pitch: -0.18 * lunge + 0.1 * wobble, roll: 0.22 * Math.sin(p * 38) * wobble, squash: -0.08 * lunge + 0.12 * wobble }; },
    eyes: ({ u }) => { const p = at(u); return p === null ? null : p > 0.5 ? [0, 1, 0, 0] : HAPPY; },
    held: (f, { u }) => { const p = at(u); if (p === null) return; const k = envelope(p); for (const side of [-1, 1]) hand(f, side * (0.36 + 0.08 * k) * f.box.s, (0.3 - 0.18 * k) * f.box.s, side * 0.6); },
  },
  {
    id: "cartwheel", label: "Cartwheel", idea: "Cartwheels across the frame, then rocks back into place.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const e = envelope(p); return { slide: 0.24 * Math.sin(Math.PI * p) * e, roll: TAU * smooth((p - 0.12) / 0.62), lift: 0.11 * bump(p, 0.12, 0.76), squash: 0.1 * bump(p, 0.72, 0.94) }; },
    eyes: ({ u }) => at(u) === null ? null : HAPPY,
  },
  {
    id: "trip-landing", label: "Nailed It", idea: "Sticks the landing, pauses proudly, then trips and recovers.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const jump = bump(p, 0.04, 0.42); const trip = bump(p, 0.57, 0.86); return { lift: 0.1 * jump, squash: 0.12 * bump(p, 0.35, 0.48) + 0.11 * trip, roll: 0.28 * trip - 0.13 * Math.sin(p * 45) * bump(p, 0.78, 1), slide: 0.1 * trip }; },
    eyes: ({ u }) => { const p = at(u); return p === null ? null : p > 0.57 ? [0, 1, 0, 0] : HAPPY; },
    fx: (f, { u }) => { const p = at(u); if (p === null || f.box.s < 40) return; const k = bump(p, 0.58, 0.84); if (k > 0) { f.ctx.fillStyle = "#ffc021"; f.ctx.globalAlpha *= k; star(f.ctx, f.box.x + 0.9 * f.box.s, f.box.y + 0.24 * f.box.s, 0.06 * f.box.s * k); } },
  },
  {
    id: "curtsy", label: "Tiny Curtsy", idea: "A tiny, overly formal bow with an extravagant flourish.", replace: true, quiet: true,
    body: ({ u }) => { const p = at(u); if (p === null) return {}; const k = bump(p, 0.18, 0.84); return { pitch: 0.18 * k, squash: 0.1 * k, roll: 0.08 * k }; },
    eyes: ({ u }) => { const p = at(u); return p === null ? null : p > 0.25 && p < 0.75 ? [0, 0, 0, 1] : HAPPY; },
    held: (f, { u }) => { const p = at(u); if (p === null) return; const k = bump(p, 0.1, 0.92); const s = f.box.s; hand(f, -0.38 * s, (0.3 - 0.16 * k) * s, 0.5); hand(f, (0.36 + 0.13 * k) * s, (0.3 - 0.28 * k) * s, -1.2 * k); },
  },
];

