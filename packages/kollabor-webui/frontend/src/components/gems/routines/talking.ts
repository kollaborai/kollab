import type { FaceFrame } from "../gem-face";
import { TAU, bump, enter, glyph, hash01, smooth, type Routine } from "./kit";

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

/** A soft edge every drawn prop shares, so it reads on a dark page and a light one. */
function edge(f: FaceFrame) {
  f.ctx.strokeStyle = "rgba(0,0,0,0.4)";
  f.ctx.lineWidth = Math.max(0.8, f.box.s * 0.007);
}

/** Notes rising from (x, y) toward the upper left, `rate` a second. */
function notes(f: FaceFrame, u: number, x: number, y: number, rate: number, dir = -1) {
  const s = f.box.s;
  for (let i = 0; i < 3; i += 1) {
    const p = (u * rate + i / 3) % 1;
    if (u * rate < i / 3) continue;
    glyph(f, i % 2 ? "♫" : "♪", x + dir * p * s * 0.32 + Math.sin(p * 7 + i) * s * 0.03, y - p * s * 0.42, 0.1, Math.sin(p * Math.PI), tint(f, 0.55));
  }
}

/** Talking routines (speaking, messaging). 0 is Classic: the mode as it always moved. */
export const TALKING_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Smiling eyes, the mouth keeps time with the words." },
  {
    id: "hand-talker",
    label: "Hand Talker",
    idea: "Chops emphatically, pauses deadpan, then gestures wildly.",
    body: ({ u, seed }) => { const c = (u + seed) % 3.6; const wild = bump(c, 1.7, 3.4); return { roll: (0.04 * Math.sin(u * 4) + 0.22 * Math.sin(u * 12) * wild) * enter(u), squash: 0.09 * wild * Math.sin(u * 12), lift: 0.04 * wild * Math.abs(Math.sin(u * 12)) }; },
    held: (f, { u, seed }) => {
      const s = f.box.s;
      const k = enter(u, 0.35);
      for (const side of [-1, 1]) {
        const c = (u + seed) % 3.6;
        const beat = c > 1.15 && c < 1.7 ? 0 : Math.abs(Math.sin(u * (c > 1.7 ? 11 : 4.2) + (side > 0 ? 0 : 1.6) + seed));
        const x = side * (0.38 + 0.03 * Math.sin(u * 2.1 + side)) * s;
        const y = (0.3 - 0.2 * beat * k) * s;
        hand(f, x, y, side * (0.4 - 0.5 * beat));
      }
    },
  },
  {
    id: "megaphone",
    label: "Megaphone",
    idea: "Shouts through a megaphone; sound rings out of the bell.",
    body: ({ u }) => ({ roll: -0.06 * enter(u), pitch: -0.05 * enter(u), slide: 0.02 * Math.sin(u * 9) * enter(u) }),
    gaze: () => ({ x: 0.7, y: -0.1 }),
    held: (f, { u }) => {
      const { ctx } = f;
      const s = f.box.s;
      const k = smooth(u / 0.35);
      ctx.globalAlpha *= k;
      // The cone: narrow end at the mouth, bell out to the right.
      const nx = 0.1 * s;
      const ny = 0.14 * s;
      const bx = 0.46 * s;
      const by = 0.06 * s;
      const shell = ctx.createLinearGradient(nx, 0, bx, 0);
      shell.addColorStop(0, "#d9dce3");
      shell.addColorStop(1, "#f4f5f8");
      ctx.fillStyle = shell;
      edge(f);
      ctx.beginPath();
      ctx.moveTo(nx, ny - 0.035 * s);
      ctx.lineTo(bx, by - 0.13 * s);
      ctx.quadraticCurveTo(bx + 0.04 * s, by, bx, by + 0.13 * s);
      ctx.lineTo(nx, ny + 0.035 * s);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      // A red band round the bell.
      ctx.fillStyle = "#e5383b";
      ctx.beginPath();
      ctx.moveTo(bx - 0.06 * s, by - 0.112 * s);
      ctx.lineTo(bx, by - 0.13 * s);
      ctx.quadraticCurveTo(bx + 0.04 * s, by, bx, by + 0.13 * s);
      ctx.lineTo(bx - 0.06 * s, by + 0.112 * s);
      ctx.closePath();
      ctx.fill();
      hand(f, 0.2 * s, 0.25 * s, -0.6);
      ctx.strokeStyle = "#7a7f8c";
      ctx.lineWidth = Math.max(1, s * 0.022);
      ctx.beginPath();
      ctx.moveTo(0.2 * s, 0.22 * s);
      ctx.lineTo(0.2 * s, 0.13 * s);
      ctx.stroke();
      if (s < 40) return;
      // Sound rings out, three arcs at a time.
      ctx.lineCap = "round";
      for (let i = 0; i < 3; i += 1) {
        const p = (u * 1.6 + i / 3) % 1;
        ctx.strokeStyle = `rgba(255,255,255,${(0.85 * Math.sin(p * Math.PI)).toFixed(3)})`;
        ctx.lineWidth = Math.max(1, s * 0.018);
        ctx.beginPath();
        ctx.arc(bx, by, (0.1 + 0.22 * p) * s, -0.55, 0.55);
        ctx.stroke();
      }
    },
  },
  {
    id: "phone-call",
    label: "Phone Call",
    idea: "Paces on a call, freezes to listen, then recoils in disbelief.",
    body: ({ u, seed }) => {
      const k = enter(u, 0.8);
      const c = (u + seed) % 4;
      const pace = smooth(c / 1.3) - smooth((c - 2.4) / 1.2);
      return {
        slide: (0.12 * pace - 0.1 * bump(c, 2.4, 3.2)) * k,
        roll: -0.25 * bump((u + seed) % 4, 2.4, 3.2) + 0.07 * Math.sin(u * 18) * bump((u + seed) % 4, 3, 3.8),
        spin: 0.35 * (1 - 2 * pace) * k,
        lift: 0.015 * Math.abs(Math.sin(u * 3.6)) * k,
      };
    },
    gaze: ({ u }) => ({ x: 0.3 * Math.sin(u * 0.7), y: 0.35 }),
    held: (f, { u }) => {
      const { ctx } = f;
      const s = f.box.s;
      ctx.globalAlpha *= smooth(u / 0.35);
      const x = 0.33 * s;
      const y = -0.04 * s;
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(0.25);
      ctx.fillStyle = "#2a2d36";
      edge(f);
      ctx.beginPath();
      ctx.roundRect(-0.045 * s, -0.11 * s, 0.09 * s, 0.22 * s, 0.022 * s);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "rgba(160,205,255,0.85)";
      ctx.beginPath();
      ctx.roundRect(-0.034 * s, -0.092 * s, 0.068 * s, 0.17 * s, 0.012 * s);
      ctx.fill();
      ctx.restore();
      hand(f, x + 0.02 * s, y + 0.1 * s, -0.9);
    },
  },
  {
    id: "storyteller",
    label: "Storyteller",
    idea: "Wide eyes, one big sweep of the arm across the scene, leaning in.",
    eyes: () => [0.3, 0.7, 0, 0],
    body: ({ u, seed }) => {
      const c = (u + seed) % 3.2;
      const sweep = bump(c, 0.2, 2.6);
      return { pitch: (0.1 * sweep - 0.04) * enter(u), slide: 0.04 * sweep * enter(u), roll: -0.07 * sweep * enter(u) };
    },
    gaze: ({ u, seed }) => {
      const c = (u + seed) % 3.2;
      return { x: 0.8 - 1.4 * smooth((c - 0.2) / 2.2), y: -0.4 };
    },
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      const c = (u + seed) % 3.2;
      // The arm sweeps up from low right, over the top to the upper left, then drops back.
      const sweep = smooth((c - 0.2) / 2.0) * (1 - smooth((c - 2.4) / 0.8));
      const at = (a: number) => [Math.cos(a) * 0.46 * s, 0.12 * s - Math.sin(a) * 0.46 * s] as const;
      const a = -0.35 + 3.0 * sweep;
      if (s >= 40) {
        // A trail of sparkles behind the hand.
        ctx.fillStyle = "rgba(255,236,170,0.95)";
        for (let i = 1; i <= 4; i += 1) {
          const [x, y] = at(a - i * 0.22);
          ctx.globalAlpha = bump(c, 0.2, 2.3) * (1 - i / 5);
          ctx.beginPath();
          ctx.arc(x, y, s * (0.02 - i * 0.003), 0, TAU);
          ctx.fill();
        }
        ctx.globalAlpha = 1;
      }
      const [hx, hy] = at(a);
      hand(f, hx, hy, -a);
      hand(f, -0.34 * s, 0.3 * s, 0.3);
    },
  },
  {
    id: "presenter",
    label: "Presenter",
    idea: "Turned to a little chart board, tapping each bar with a pointer.",
    body: ({ u }) => ({ spin: -0.35 * enter(u), slide: 0.06 * enter(u) }),
    gaze: ({ u }) => ({ x: Math.floor(u / 1.4) % 3 === 2 ? 0.3 : -0.85, y: 0.1 }),
    fx: (f, { u }) => {
      const { ctx, box } = f;
      const s = box.s;
      const k = smooth(u / 0.4);
      ctx.globalAlpha *= k;
      const x0 = box.x - 0.2 * s;
      const x1 = box.x + 0.14 * s;
      const y0 = box.y + 0.32 * s;
      const y1 = box.y + 0.62 * s;
      // Easel legs, then the board.
      ctx.strokeStyle = "#8a6a48";
      ctx.lineWidth = Math.max(1, s * 0.014);
      ctx.beginPath();
      ctx.moveTo(x0 + 0.04 * s, y1);
      ctx.lineTo(x0 + 0.01 * s, box.y + 0.84 * s);
      ctx.moveTo(x1 - 0.04 * s, y1);
      ctx.lineTo(x1 - 0.01 * s, box.y + 0.84 * s);
      ctx.stroke();
      ctx.fillStyle = "#f4f5f8";
      edge(f);
      ctx.beginPath();
      ctx.roundRect(x0, y0, x1 - x0, y1 - y0, s * 0.015);
      ctx.fill();
      ctx.stroke();
      const which = Math.floor(u / 1.4) % 3;
      const heights = [0.12, 0.18, 0.24];
      for (let i = 0; i < 3; i += 1) {
        const h = heights[i] * s * (i === which ? 1 + 0.08 * bump(u % 1.4, 0, 0.5) : 1);
        ctx.fillStyle = i === 2 ? "#78be21" : tint(f, 0.2);
        ctx.fillRect(x0 + (0.05 + i * 0.1) * s, y1 - 0.03 * s - h, 0.065 * s, h);
      }
      // The pointer, from the gem's hand to the bar being tapped.
      const tap = bump(u % 1.4, 0.15, 0.55);
      const tx = x0 + (0.082 + which * 0.1) * s;
      const ty = y1 - 0.03 * s - heights[which] * s - 0.02 * s + tap * 0.03 * s;
      const hx = box.x + 0.3 * s;
      const hy = box.y + 0.72 * s;
      ctx.strokeStyle = "#4a3426";
      ctx.lineWidth = Math.max(1, s * 0.012);
      ctx.beginPath();
      ctx.moveTo(hx, hy);
      ctx.lineTo(tx, ty);
      ctx.stroke();
      hand(f, hx, hy, -0.6);
    },
  },
  {
    id: "speech-stream",
    label: "Speech Stream",
    idea: "Little speech bubbles full of squiggles pop out one after another.",
    body: ({ u }) => ({ roll: -0.04 * enter(u), lift: 0.01 * Math.abs(Math.sin(u * 5)) }),
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      if (s < 40) return;
      for (let i = 0; i < 3; i += 1) {
        const clock = u * 0.55 + i / 3;
        const n = Math.floor(clock);
        const p = clock - n;
        if (u * 0.55 < i / 3) continue;
        const r = hash01(n * 3 + i + seed);
        const pop = Math.min(1, p / 0.12);
        const scale = 0.6 + 0.4 * (1 - (1 - pop) ** 3);
        const x = box.x + (0.78 + 0.28 * p + 0.06 * r) * s;
        const y = box.y + (0.5 - 0.48 * p) * s;
        const w = (0.2 + 0.08 * r) * s * scale;
        const h = 0.11 * s * scale;
        ctx.save();
        ctx.globalAlpha *= Math.min(1, (1 - p) * 2.5) * pop;
        ctx.fillStyle = "rgba(255,255,255,0.95)";
        edge(f);
        ctx.beginPath();
        ctx.roundRect(x - w / 2, y - h / 2, w, h, h * 0.45);
        ctx.moveTo(x - w * 0.3, y + h / 2 - 1);
        ctx.lineTo(x - w * 0.42, y + h * 0.95);
        ctx.lineTo(x - w * 0.12, y + h / 2 - 1);
        ctx.fill();
        ctx.stroke();
        ctx.strokeStyle = tint(f, -0.1);
        ctx.lineWidth = Math.max(1, s * 0.012);
        ctx.lineCap = "round";
        ctx.beginPath();
        for (let j = 0; j <= 8; j += 1) {
          const lx = x - w * 0.34 + (w * 0.68 * j) / 8;
          const ly = y + Math.sin(j * 1.9 + r * 6) * h * 0.18;
          if (j === 0) ctx.moveTo(lx, ly);
          else ctx.lineTo(lx, ly);
        }
        ctx.stroke();
        ctx.restore();
      }
    },
  },
  {
    id: "whisper",
    label: "Whisper",
    idea: "Leans aside with a hand cupped at its mouth, a secret drifting out.",
    body: ({ u }) => ({ slide: 0.07 * enter(u, 0.8), roll: -0.16 * enter(u, 0.8), spin: 0.3 * enter(u, 0.8), pitch: 0.04 }),
    gaze: ({ u }) => ({ x: -0.7 + 0.15 * Math.sin(u * 0.8), y: 0 }),
    eyes: () => [0.75, 0, 0.25, 0],
    held: (f, { u }) => {
      const s = f.box.s;
      hand(f, 0.21 * s, 0.13 * s + 0.004 * s * Math.sin(u * 3), -1.25, 1.35);
    },
    fx: (f, { u }) => {
      const { box } = f;
      const s = box.s;
      if (s < 40) return;
      for (let i = 0; i < 2; i += 1) {
        const p = (u * 0.45 + i / 2) % 1;
        if (u * 0.45 < i / 2) continue;
        glyph(f, i ? "..." : "psst", box.x + (0.92 + 0.22 * p) * s, box.y + (0.5 - 0.25 * p) * s, 0.065, 0.75 * Math.sin(p * Math.PI));
      }
    },
  },
  {
    id: "excited-chatter",
    label: "Excited Chatter",
    idea: "Chatter accelerates, pauses for a deadpan beat, then explodes into bouncing.",
    eyes: () => [0.4, 0.6, 0, 0],
    body: ({ u, seed }) => {
      const k = enter(u, 0.3);
      const c = (u + seed) % 3.6;
      const up = c > 1.4 && c < 2 ? 0 : Math.abs(Math.sin(u * (c > 2 ? 15 : 9) + seed));
      return { lift: 0.09 * up * k, squash: (0.11 * (1 - up) ** 4 - 0.045 * up) * k, roll: 0.16 * Math.sin(u * 8 + seed) * bump(c, 2, 3.5) * k };
    },
    fx: (f, { u, seed }) => {
      const { box } = f;
      const s = box.s;
      if (s < 40) return;
      for (let i = 0; i < 2; i += 1) {
        const clock = u * 1.3 + i / 2;
        const p = clock % 1;
        if (u * 1.3 < i / 2) continue;
        const side = (Math.floor(clock) + i) % 2 ? 1 : -1;
        const r = hash01(Math.floor(clock) + seed);
        glyph(f, "!", box.x + (0.5 + side * (0.42 + 0.06 * r)) * s, box.y + (0.18 - 0.12 * p) * s, 0.11, Math.sin(p * Math.PI), "#ffc021");
      }
    },
  },
  {
    id: "finger-count",
    label: "Finger Count",
    idea: "Counts its points off on its fingers: one, two, three.",
    body: ({ u }) => ({ pitch: 0.07 * bump(u % 1.1, 0, 0.35), roll: 0.05 * enter(u) }),
    gaze: () => ({ x: 0.5, y: -0.2 }),
    held: (f, { u }) => {
      const { ctx } = f;
      const s = f.box.s;
      const n = (Math.floor(u / 1.1) % 3) + 1;
      const x = 0.36 * s;
      const y = 0.04 * s;
      // Raised fingers above the hand, one more each beat.
      ctx.fillStyle = tint(f, 0.35);
      ctx.strokeStyle = "rgba(0,0,0,0.5)";
      ctx.lineWidth = Math.max(0.9, s * 0.008);
      for (let i = 0; i < n; i += 1) {
        const grow = i === n - 1 ? smooth((u % 1.1) / 0.2) : 1;
        ctx.beginPath();
        ctx.roundRect(x - 0.034 * s + i * 0.024 * s, y - (0.02 + 0.07 * grow) * s, 0.018 * s, (0.02 + 0.07 * grow) * s, 0.009 * s);
        ctx.fill();
        ctx.stroke();
      }
      hand(f, x, y + 0.01 * s, 0);
    },
    fx: (f, { u }) => {
      const { box } = f;
      const s = box.s;
      const n = (Math.floor(u / 1.1) % 3) + 1;
      const p = (u % 1.1) / 1.1;
      glyph(f, String(n), box.x + 0.92 * s, box.y + (0.12 - 0.04 * smooth(p / 0.3)) * s, 0.13 * (1 + 0.25 * bump(p, 0, 0.3)), smooth(p / 0.15) * (1 - smooth((p - 0.85) / 0.15)), "#ffc021");
    },
  },
  {
    id: "singer",
    label: "Singer",
    idea: "Eyes shut, swaying with a mic, notes floating up.",
    eyes: () => [0.1, 0, 0.9, 0],
    body: ({ u, seed }) => ({ roll: 0.12 * Math.sin(u * 1.9 + seed) * enter(u), pitch: -0.07 * enter(u), lift: 0.012 * Math.sin(u * 3.8) }),
    held: (f, { u }) => {
      const { ctx } = f;
      const s = f.box.s;
      ctx.globalAlpha *= smooth(u / 0.35);
      const hx = 0.2 * s;
      const hy = 0.34 * s;
      const mx = 0.08 * s;
      const my = 0.17 * s;
      ctx.strokeStyle = "#2a2d36";
      ctx.lineCap = "round";
      ctx.lineWidth = Math.max(1.2, s * 0.03);
      ctx.beginPath();
      ctx.moveTo(hx, hy);
      ctx.lineTo(mx, my);
      ctx.stroke();
      const head = ctx.createRadialGradient(mx - 0.012 * s, my - 0.015 * s, 0, mx, my, 0.045 * s);
      head.addColorStop(0, "#f2f3f6");
      head.addColorStop(1, "#8f949f");
      ctx.fillStyle = head;
      edge(f);
      ctx.beginPath();
      ctx.arc(mx, my, 0.042 * s, 0, TAU);
      ctx.fill();
      ctx.stroke();
      hand(f, hx - 0.01 * s, hy - 0.01 * s, -0.9);
    },
    fx: (f, { u }) => {
      if (f.box.s < 40) return;
      notes(f, u, f.box.x + 0.4 * f.box.s, f.box.y + 0.42 * f.box.s, 0.7);
    },
  },
  {
    id: "breathless", label: "Breathless", idea: "Chatters faster, freezes, then gasps for air.",
    body: ({ u, seed }) => { const c = (u + seed) % 4; const gasp = bump(c, 2.5, 3.7); return { lift: 0.045 * Math.abs(Math.sin(u * 14)) * bump(c, 0, 2.2), squash: 0.1 * gasp, pitch: 0.15 * gasp, roll: 0.04 * Math.sin(u * 15) * gasp }; },
    eyes: ({ u, seed }) => (u + seed) % 4 > 2.4 ? [0, 1, 0, 0] : [0.4, 0.6, 0, 0],
    mouth: ({ u, seed }) => { const c = (u + seed) % 4; return { mix: [0, 0, 1, 0, 0], open: c > 2.4 ? 0.9 * bump(c, 2.4, 3.9) : 0.25 + 0.5 * Math.abs(Math.sin(u * 18)) }; },
    held: (f, { u, seed }) => { const c = (u + seed) % 4; const k = bump(c, 2.4, 3.9); hand(f, -0.32 * f.box.s, (0.28 - 0.13 * k) * f.box.s, 0.6); hand(f, 0.32 * f.box.s, (0.28 - 0.13 * k) * f.box.s, -0.6); },
    fx: (f, { u, seed }) => { const c = (u + seed) % 4; if (f.box.s >= 40 && c > 2.4) glyph(f, "!", f.box.x + 0.88 * f.box.s, f.box.y + 0.18 * f.box.s, 0.16, bump(c, 2.4, 3.6), "#ffc021"); },
  },
  {
    id: "feedback", label: "Mic Feedback", idea: "Microphone squeals; the speaker freezes and flinches.",
    body: ({ u, seed }) => { const c = (u + seed) % 4; const k = bump(c, 2, 3.2); return { roll: -0.25 * k + 0.06 * Math.sin(u * 25) * k, squash: 0.12 * k, slide: -0.08 * k }; },
    eyes: ({ u, seed }) => (u + seed) % 4 > 2 && (u + seed) % 4 < 3.2 ? [0, 0, 0, 1] : [0, 1, 0, 0],
    mouth: ({ u, seed }) => ({ mix: [0, 0, 1, 0, 0], open: 0.25 + 0.55 * bump((u + seed) % 4, 2, 3.2) }),
    held: (f, { u, seed }) => { const s = f.box.s; const k = bump((u + seed) % 4, 2, 3.2); const x = (0.16 + 0.16 * k) * s; f.ctx.strokeStyle = "#555962"; f.ctx.lineWidth = Math.max(2, s * 0.035); f.ctx.beginPath(); f.ctx.moveTo(x, 0.33 * s); f.ctx.lineTo(x, 0.12 * s); f.ctx.stroke(); f.ctx.fillStyle = "#d9dce3"; f.ctx.beginPath(); f.ctx.arc(x, 0.1 * s, 0.055 * s, 0, TAU); f.ctx.fill(); hand(f, x, 0.28 * s, -0.7); },
    fx: (f, { u, seed }) => { const k = bump((u + seed) % 4, 2, 3.2); if (f.box.s < 40 || k < 0.02) return; const { ctx, box } = f; ctx.strokeStyle = `rgba(255,192,33,${k})`; ctx.lineWidth = Math.max(1, box.s * 0.018); ctx.beginPath(); for (let i = 0; i < 7; i++) { const x = box.x + (0.7 + i * 0.06) * box.s; const y = box.y + (0.25 + (i % 2) * 0.1) * box.s; if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); } ctx.stroke(); },
  },
  {
    id: "monologue", label: "Sky Monologue", idea: "Declares a grand speech to the sky with a theatrical flourish.",
    body: ({ u, seed }) => { const k = bump((u + seed) % 4.5, 0.2, 4.2) * enter(u); return { pitch: -0.18 * k, roll: 0.16 * k * Math.sin(u * 1.5), lift: 0.04 * k }; },
    gaze: () => ({ x: 0, y: -1 }), eyes: () => [0, 0, 1, 0],
    held: (f, { u, seed }) => { const s = f.box.s; const k = bump((u + seed) % 4.5, 0.2, 4.2); for (const side of [-1, 1]) hand(f, side * (0.34 + 0.16 * k) * s, (0.3 - 0.48 * k) * s, side * 0.8); },
  },
  {
    id: "sock-puppet", label: "Sock Puppet", idea: "A tiny puppet interrupts and argues with its owner.",
    body: ({ u, seed }) => ({ roll: 0.12 * Math.sin((u + seed) * 2) * enter(u), pitch: 0.05 * Math.sin(u * 4) }),
    gaze: () => ({ x: 0.9, y: 0 }),
    held: (f, { u }) => { const { ctx, box } = f; const s = box.s; const x = 0.4 * s; const y = (0.02 + 0.035 * Math.sin(u * 7)) * s; ctx.fillStyle = "#e3e4e7"; edge(f); ctx.beginPath(); ctx.ellipse(x, y, 0.085 * s, 0.12 * s, -0.2, 0, TAU); ctx.fill(); ctx.stroke(); ctx.fillStyle = "#34363d"; ctx.beginPath(); ctx.arc(x - 0.025 * s, y - 0.035 * s, 0.01 * s, 0, TAU); ctx.arc(x + 0.025 * s, y - 0.035 * s, 0.01 * s, 0, TAU); ctx.fill(); ctx.lineWidth = Math.max(1, s * 0.01); ctx.beginPath(); ctx.moveTo(x - 0.035 * s, y + 0.03 * s); ctx.lineTo(x + 0.035 * s, y + (0.03 + 0.025 * Math.sin(u * 9)) * s); ctx.stroke(); hand(f, x, y + 0.14 * s, -0.8); },
  },
  {
    id: "self-interrupt", label: "Self Interrupt", idea: "A second little speech bubble interrupts the first; a double take follows.",
    body: ({ u, seed }) => { const c = (u + seed) % 3.6; return { roll: 0.2 * bump(c, 1.5, 2.1) - 0.2 * bump(c, 2.1, 2.7), squash: 0.08 * bump(c, 1.6, 2.2) }; },
    gaze: ({ u, seed }) => ({ x: (u + seed) % 3.6 > 1.6 ? -0.9 : 0.9, y: -0.5 }),
    fx: (f, { u, seed }) => { if (f.box.s < 40) return; const { ctx, box } = f; const s = box.s; const c = (u + seed) % 3.6; for (const [x, y, w, k] of [[0.83, 0.18, 0.3, bump(c, 0.1, 3.3)], [0.18, 0.13, 0.19, bump(c, 1.4, 3.3)]]) { if (k < 0.02) continue; ctx.save(); ctx.globalAlpha *= k; ctx.fillStyle = "#ffffff"; edge(f); ctx.beginPath(); ctx.roundRect(box.x + (x - w / 2) * s, box.y + y * s, w * s, 0.12 * s, 0.05 * s); ctx.fill(); ctx.stroke(); ctx.restore(); glyph(f, w > 0.2 ? "..." : "!", box.x + x * s, box.y + (y + 0.07) * s, 0.09, k, "#4a4d55"); } },
  },
  {
    id: "gesture-spin", label: "Gesture Spin", idea: "Talks with its hands so wildly that it spins around.",
    body: ({ u, seed }) => { const c = (u + seed) % 4; const k = enter(u); return { spin: TAU * smooth((c - 1.6) / 1.2), roll: 0.18 * Math.sin(u * 13) * bump(c, 1.1, 3.1) * k, squash: 0.1 * Math.sin(u * 13) * bump(c, 1.1, 3.1), lift: 0.04 * bump(c, 1.6, 2.8) }; },
    held: (f, { u }) => { const s = f.box.s; for (const side of [-1, 1]) hand(f, side * (0.42 + 0.06 * Math.sin(u * 12)) * s, (0.12 + 0.18 * Math.cos(u * 12 + side)) * s, side * u * 5); },
  },
];
