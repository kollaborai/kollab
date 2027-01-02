import { star, type FaceFrame } from "../gem-face";
import { TAU, bubble, bump, enter, glyph, hash01, smooth, type Routine } from "./kit";

/** A puffy white dream cloud centred at (x, y), `w` by `h` in canvas pixels, with an outline round the whole puff. */
function cloud(f: FaceFrame, x: number, y: number, w: number, h: number, alpha: number) {
  const { ctx } = f;
  const s = f.box.s;
  const puffs: [number, number, number][] = [
    [0, 0.1, 0.5], [-0.32, 0.18, 0.36], [0.32, 0.18, 0.36], [-0.18, -0.2, 0.36], [0.2, -0.18, 0.38],
  ];
  ctx.save();
  ctx.globalAlpha *= alpha;
  const each = (grow: number) => {
    ctx.beginPath();
    for (const [dx, dy, r] of puffs) {
      const rr = r * h + grow;
      ctx.moveTo(x + dx * w + rr, y + dy * h);
      ctx.arc(x + dx * w, y + dy * h, rr, 0, TAU);
    }
  };
  // A firm edge, so the white cloud still reads on a white page.
  ctx.fillStyle = "rgba(40,44,60,0.75)";
  each(Math.max(1, s * 0.012));
  ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.96)";
  each(0);
  ctx.fill();
  ctx.restore();
}

/** The two little bubbles that lead from the head up to a dream cloud. */
function trail(f: FaceFrame, x: number, y: number, alpha: number) {
  const s = f.box.s;
  bubble(f, x, y, 0.022, alpha);
  bubble(f, x + 0.05 * s, y - 0.07 * s, 0.035, alpha);
}

/** Clip to an ellipse inside a cloud, so what is dreamt stays in it. */
function clipTo(f: FaceFrame, x: number, y: number, rx: number, ry: number) {
  f.ctx.beginPath();
  f.ctx.ellipse(x, y, rx, ry, 0, 0, TAU);
  f.ctx.clip();
}

const darker = (f: FaceFrame, k: number) => {
  const [r, g, b] = f.rgb;
  return `rgb(${Math.round(r * (1 - k))},${Math.round(g * (1 - k))},${Math.round(b * (1 - k))})`;
};

/** A small z drifting up, `p` 0..1 of its climb. */
function zee(f: FaceFrame, x: number, y: number, p: number) {
  if (p <= 0 || p >= 1) return;
  glyph(f, "z", x + p * f.box.s * 0.1, y - p * f.box.s * 0.18, 0.08 + 0.05 * p, Math.sin(p * Math.PI), "rgba(200,208,232,0.95)");
}

/** Dreaming routines. 0 is Classic: the mode as it always moved. */
export const DREAMING_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Eyes shut, slow deep breaths, a trail of z's." },
  {
    id: "counting-sheep",
    label: "Counting Sheep",
    idea: "A little dream cloud where sheep hop a fence one after another.",
    quiet: true,
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      const a = enter(u, 0.6);
      const cx = box.x + 0.92 * s;
      const cy = box.y - 0.1 * s;
      const w = 0.5 * s;
      const h = 0.3 * s;
      trail(f, box.x + 0.7 * s, box.y + 0.2 * s, a);
      cloud(f, cx, cy, w, h, a);
      if (s < 40) return;
      ctx.save();
      ctx.globalAlpha *= a;
      clipTo(f, cx, cy + 0.02 * s, w * 0.42, h * 0.42);
      const ground = cy + 0.09 * s;
      ctx.strokeStyle = "rgba(120,170,90,0.9)";
      ctx.lineWidth = Math.max(0.8, s * 0.01);
      ctx.beginPath();
      ctx.moveTo(cx - w * 0.5, ground);
      ctx.lineTo(cx + w * 0.5, ground);
      ctx.stroke();
      // The fence.
      ctx.strokeStyle = "#8a5a36";
      ctx.lineWidth = Math.max(0.8, s * 0.01);
      ctx.beginPath();
      for (const dx of [-0.035, 0.035]) {
        ctx.moveTo(cx + dx * s, ground);
        ctx.lineTo(cx + dx * s, ground - 0.07 * s);
      }
      for (const dy of [0.025, 0.055]) {
        ctx.moveTo(cx - 0.055 * s, ground - dy * s);
        ctx.lineTo(cx + 0.055 * s, ground - dy * s);
      }
      ctx.stroke();
      // Sheep after sheep, each hopping the fence.
      for (let i = 0; i < 2; i += 1) {
        const p = ((u + seed * 0.3) / 1.8 + i / 2) % 1;
        const x = cx + (p - 0.5) * 0.42 * s;
        const y = ground - 0.035 * s - 0.1 * s * bump(p, 0.3, 0.7) ** 0.5;
        ctx.strokeStyle = "#2b2d36";
        ctx.lineWidth = Math.max(0.8, s * 0.008);
        ctx.beginPath();
        ctx.moveTo(x - 0.015 * s, y + 0.02 * s);
        ctx.lineTo(x - 0.015 * s, y + 0.035 * s);
        ctx.moveTo(x + 0.015 * s, y + 0.02 * s);
        ctx.lineTo(x + 0.015 * s, y + 0.035 * s);
        ctx.stroke();
        ctx.fillStyle = "#f3f3f6";
        ctx.strokeStyle = "rgba(40,44,60,0.45)";
        ctx.beginPath();
        for (const [dx, dy] of [[-0.015, 0], [0.012, -0.004], [0, -0.014]]) {
          ctx.moveTo(x + dx * s + 0.024 * s, y + dy * s);
          ctx.arc(x + dx * s, y + dy * s, 0.024 * s, 0, TAU);
        }
        ctx.stroke();
        ctx.fill();
        ctx.fillStyle = "#2b2d36";
        ctx.beginPath();
        ctx.ellipse(x + 0.036 * s, y - 0.004 * s, 0.014 * s, 0.011 * s, 0.3, 0, TAU);
        ctx.fill();
      }
      ctx.restore();
    },
  },
  {
    id: "snore-bubble",
    label: "Snore Bubble",
    idea: "A bubble swells and shrinks with each snore; every third one pops.",
    quiet: true,
    body: ({ u, seed }) => {
      const c = (u + seed) % 10.8;
      const pop = bump(c, 9.0, 9.4);
      return { lift: 0.09 * pop, pitch: -0.14 * pop, squash: -0.1 * pop + 0.08 * bump(c, 9.4, 9.9), roll: 0.1 * bump(c, 9.35, 10.1) * Math.sin(c * 20) };
    },
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      const c = (u + seed) % 10.8;
      const round = Math.floor(c / 3.6);
      const p = (c % 3.6) / 3.6;
      const big = round === 2;
      if (big && p > 0.5) {
        // Popped: a ring of droplets, then nothing till the next breath.
        const q = (p - 0.5) / 0.25;
        if (q < 1) {
          ctx.fillStyle = `rgba(200,225,255,${(0.9 * (1 - q)).toFixed(3)})`;
          for (let i = 0; i < 6; i += 1) {
            const a = (i / 6) * TAU;
            const r = (0.08 + 0.1 * q) * s;
            ctx.beginPath();
            ctx.arc(0.1 * s + Math.cos(a) * r, 0.12 * s + Math.sin(a) * r, 0.012 * s, 0, TAU);
            ctx.fill();
          }
        }
        return;
      }
      const swell = (0.5 - 0.5 * Math.cos(TAU * (big ? Math.min(p, 0.5) : p))) * enter(u, 0.6);
      const r = (0.025 + (big ? 0.13 : 0.07) * swell) * s;
      const x = 0.06 * s + r * 0.7;
      const y = 0.08 * s + r * 0.35;
      ctx.fillStyle = "rgba(200,225,255,0.5)";
      ctx.strokeStyle = "rgba(255,255,255,0.85)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.arc(x, y, r, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "rgba(255,255,255,0.8)";
      ctx.beginPath();
      ctx.ellipse(x - r * 0.35, y - r * 0.4, r * 0.25, r * 0.13, -0.6, 0, TAU);
      ctx.fill();
    },
  },
  {
    id: "sleep-mumble",
    label: "Sleep Mumble",
    idea: "Head lolls to one side, mumbling little squiggles in its sleep.",
    quiet: true,
    body: ({ u, seed }) => ({ roll: (0.12 + 0.04 * Math.sin(u * 0.6 + seed)) * enter(u, 1), pitch: 0.03 * Math.sin(u * 0.9) }),
    mouth: ({ u, seed }) => {
      const c = (u + seed) % 4;
      const talk = bump(c, 1, 3);
      return { mix: [0, 0, 0.4, 0.6, 0], open: 0.04 + 0.12 * talk * Math.abs(Math.sin(u * 7)) };
    },
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      if (s < 40) return;
      ctx.strokeStyle = "rgba(200,208,232,0.9)";
      ctx.lineWidth = Math.max(0.8, s * 0.01);
      ctx.lineCap = "round";
      const base0 = ctx.globalAlpha;
      for (let i = 0; i < 3; i += 1) {
        const p = ((u + seed) * 0.35 + i / 3) % 1;
        const x0 = box.x + (0.72 + 0.25 * p) * s;
        const y0 = box.y + (0.62 - 0.25 * p) * s;
        ctx.globalAlpha = base0 * Math.sin(p * Math.PI) * enter(u, 1);
        ctx.beginPath();
        for (let k = 0; k <= 10; k += 1) {
          const x = x0 + (k / 10) * 0.12 * s;
          const y = y0 + Math.sin(k * 1.4 + u * 6 + i) * 0.014 * s;
          if (k) ctx.lineTo(x, y);
          else ctx.moveTo(x, y);
        }
        ctx.stroke();
      }
      ctx.globalAlpha = base0;
    },
  },
  {
    id: "levitate",
    label: "Levitate",
    idea: "Floats up off the ground in its sleep, turning slowly among stars.",
    body: ({ u, seed }) => {
      const k = enter(u, 1.5);
      return { lift: (0.09 + 0.02 * Math.sin(u * 1.3 + seed)) * k, spin: 0.4 * Math.sin(u * 0.45 + seed) * k, roll: 0.04 * Math.sin(u * 0.8) * k };
    },
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      const k = enter(u, 1.5);
      const height = (0.09 + 0.02 * Math.sin(u * 1.3 + seed)) * k;
      // Its shadow left on the ground, smaller and fainter the higher it floats.
      ctx.fillStyle = `rgba(0,0,0,${(0.28 - height).toFixed(3)})`;
      ctx.beginPath();
      ctx.ellipse(box.x + 0.5 * s, box.y + 1.02 * s, s * (0.28 - height), s * 0.035, 0, 0, TAU);
      ctx.fill();
      if (s < 40) return;
      const base0 = ctx.globalAlpha;
      ctx.fillStyle = "rgba(236,240,252,0.95)";
      for (let i = 0; i < 4; i += 1) {
        const a = u * 0.5 + (i / 4) * TAU + seed;
        const tw = 0.5 + 0.5 * Math.sin(u * 3 + i * 2);
        ctx.globalAlpha = base0 * k * (0.4 + 0.6 * tw);
        star(ctx, box.x + (0.5 + 0.62 * Math.cos(a)) * s, box.y + (0.45 + 0.4 * Math.sin(a)) * s, s * 0.03 * (0.6 + 0.4 * tw));
      }
      ctx.globalAlpha = base0;
    },
  },
  {
    id: "dream-cloud",
    label: "Dream Cloud",
    idea: "Dreams of itself flying: a tiny winged gem loops inside a cloud.",
    quiet: true,
    mouth: () => ({ mix: [1, 0, 0, 0, 0], open: 0 }),
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      const a = enter(u, 0.6);
      const cx = box.x + 0.72 * s;
      const cy = box.y - 0.18 * s;
      const w = 0.55 * s;
      const h = 0.32 * s;
      trail(f, box.x + 0.56 * s, box.y + 0.12 * s, a);
      cloud(f, cx, cy, w, h, a);
      if (s < 40) return;
      ctx.save();
      ctx.globalAlpha *= a;
      clipTo(f, cx, cy, w * 0.45, h * 0.45);
      const gx = cx + 0.15 * s * Math.sin(u * 1.4 + seed);
      const gy = cy + 0.04 * s * Math.sin(u * 2.8 + seed);
      const dir = Math.cos(u * 1.4 + seed) >= 0 ? 1 : -1;
      // Wings flapping, then the little gem: a flat crown over a pointed base.
      const flap = Math.sin(u * 14);
      ctx.fillStyle = "rgba(255,255,255,0.95)";
      ctx.strokeStyle = "rgba(40,44,60,0.45)";
      ctx.lineWidth = Math.max(0.7, s * 0.006);
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.ellipse(gx + side * 0.03 * s, gy - 0.015 * s - flap * 0.008 * s, 0.028 * s, 0.012 * s, side * (0.5 + 0.4 * flap), 0, TAU);
        ctx.fill();
        ctx.stroke();
      }
      const gw = 0.032 * s;
      ctx.fillStyle = `rgb(${f.rgb.join(",")})`;
      ctx.beginPath();
      ctx.moveTo(gx - gw, gy - gw * 0.3);
      ctx.lineTo(gx - gw * 0.55, gy - gw * 0.8);
      ctx.lineTo(gx + gw * 0.55, gy - gw * 0.8);
      ctx.lineTo(gx + gw, gy - gw * 0.3);
      ctx.lineTo(gx + dir * gw * 0.1, gy + gw);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "rgba(255,255,255,0.55)";
      ctx.beginPath();
      ctx.moveTo(gx - gw * 0.5, gy - gw * 0.75);
      ctx.lineTo(gx - gw * 0.1, gy - gw * 0.75);
      ctx.lineTo(gx - gw * 0.35, gy - gw * 0.3);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#ffc021";
      for (let i = 0; i < 2; i += 1) star(ctx, cx + (i ? 0.17 : -0.16) * s, cy + (i ? -0.06 : 0.05) * s, s * 0.018 * (0.6 + 0.4 * Math.sin(u * 3 + i * 2)));
      ctx.restore();
    },
  },
  {
    id: "moon-rock",
    label: "Moon Rock",
    idea: "A crescent moon rocks gently above its head while stars twinkle.",
    quiet: true,
    mouth: () => ({ mix: [0.7, 0, 0.3, 0, 0], open: 0.04 }),
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      const a = enter(u, 0.8);
      const mx = box.x + 0.56 * s;
      const my = box.y - 0.2 * s;
      const r = 0.12 * s;
      ctx.save();
      ctx.globalAlpha *= a;
      ctx.translate(mx, my);
      ctx.rotate(-0.35 + 0.25 * Math.sin(u * 0.9 + seed));
      // The crescent: the moon's disc less a disc set off to one side.
      ctx.save();
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, TAU);
      ctx.clip();
      ctx.beginPath();
      ctx.rect(-r * 2, -r * 2, r * 4, r * 4);
      ctx.arc(r * 0.45, -r * 0.15, r * 0.85, 0, TAU);
      ctx.fillStyle = "#ffd257";
      ctx.fill("evenodd");
      ctx.restore();
      ctx.strokeStyle = "rgba(90,60,0,0.35)";
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.beginPath();
      ctx.arc(0, 0, r, Math.PI * 0.35, Math.PI * 1.65);
      ctx.stroke();
      ctx.restore();
      const base0 = ctx.globalAlpha;
      ctx.fillStyle = "rgba(236,240,252,0.95)";
      for (let i = 0; i < 5; i += 1) {
        const tw = 0.5 + 0.5 * Math.sin(u * (1.5 + hash01(i) * 2) + i * 2.1);
        ctx.globalAlpha = base0 * a * (0.25 + 0.75 * tw);
        star(ctx, box.x + (0.15 + 0.75 * hash01(i + 3)) * s, box.y + (-0.35 + 0.3 * hash01(i + 7)) * s, s * 0.025 * (0.6 + 0.5 * tw));
      }
      ctx.globalAlpha = base0;
    },
  },
  {
    id: "sleep-talk",
    label: "Sleep Talk",
    idea: "Now and then it talks in its sleep: the mouth moves and a \"...\" bubble pops up.",
    quiet: true,
    mouth: ({ u, seed }) => {
      const c = (u + seed) % 4.5;
      return c > 2.2 && c < 3.6 ? { mix: [0, 0.6, 0.4, 0, 0], open: 0.15 + 0.35 * Math.abs(Math.sin(u * 11)) } : null;
    },
    body: ({ u, seed }) => {
      const c = (u + seed) % 4.5;
      return { lift: 0.012 * bump(c, 2.2, 3.6) * Math.abs(Math.sin(u * 11)), roll: -0.05 * bump(c, 2, 3.8) };
    },
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      const c = (u + seed) % 4.5;
      const show = smooth((c - 2.2) / 0.2) * (1 - smooth((c - 3.9) / 0.3));
      if (show > 0.01) {
        const x = box.x + 0.95 * s;
        const y = box.y + 0.38 * s;
        bubble(f, x, y, 0.1, show, [box.x + 0.72 * s, box.y + 0.6 * s]);
        const base0 = ctx.globalAlpha;
        ctx.fillStyle = "#3b3f4a";
        for (let i = 0; i < 3; i += 1) {
          if (c < 2.3 + i * 0.3) continue;
          ctx.globalAlpha = base0 * show;
          ctx.beginPath();
          ctx.arc(x + (i - 1) * 0.045 * s, y, 0.014 * s, 0, TAU);
          ctx.fill();
        }
        ctx.globalAlpha = base0;
      } else {
        zee(f, box.x + 0.82 * s, box.y + 0.12 * s, ((u + seed) % 4.5) / 2.2);
      }
    },
  },
  {
    id: "nightcap",
    label: "Nightcap",
    idea: "Sleeps in a floppy nightcap whose pom-pom sways with each breath.",
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      const k = enter(u, 0.5);
      const swing = 0.04 * Math.sin(u * 1.2 + seed);
      const base = -0.36 * s;
      const tip = { x: (0.42 + swing) * s, y: (-0.4 + 0.02 * Math.sin(u * 1.2 + seed + 1)) * s };
      ctx.save();
      ctx.globalAlpha *= k;
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.strokeStyle = "rgba(0,0,0,0.35)";
      // The floppy cone, flopping over to the right.
      // Night blue, tinted by the gem's own color.
      ctx.fillStyle = `rgb(${f.rgb.map((v, i) => Math.round(v * 0.35 + [40, 52, 110][i] * 0.65)).join(",")})`;
      ctx.beginPath();
      ctx.moveTo(-0.24 * s, base);
      ctx.quadraticCurveTo(-0.02 * s, -0.86 * s, tip.x, tip.y);
      ctx.quadraticCurveTo(0.16 * s, -0.6 * s, 0.24 * s, base);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      // A stripe round the cone, and the white band at its rim.
      ctx.strokeStyle = "rgba(255,255,255,0.55)";
      ctx.lineWidth = Math.max(1, s * 0.022);
      ctx.beginPath();
      ctx.moveTo(-0.16 * s, -0.5 * s);
      ctx.quadraticCurveTo(0.02 * s, -0.56 * s, 0.17 * s, -0.48 * s);
      ctx.stroke();
      ctx.fillStyle = "#f3f2ee";
      ctx.strokeStyle = "rgba(0,0,0,0.3)";
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.beginPath();
      ctx.roundRect(-0.27 * s, base - 0.03 * s, 0.54 * s, 0.075 * s, 0.035 * s);
      ctx.fill();
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(tip.x, tip.y, 0.055 * s, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    },
  },
  {
    id: "sleep-kick",
    label: "Sleep Kick",
    idea: "Out cold, then a sudden twitch: eyes pop open a moment and it settles back.",
    body: ({ u, seed }) => {
      const c = (u + seed * 0.8) % 5.5;
      const kick = bump(c, 4.0, 4.45);
      const jerk = c > 4 && c < 4.6 ? Math.sin((c - 4) * 40) * (1 - (c - 4) / 0.6) ** 2 : 0;
      const sigh = bump(c, 4.5, 5.3);
      return { lift: 0.11 * kick, squash: -0.12 * kick + 0.09 * sigh, roll: 0.22 * jerk, pitch: -0.15 * kick };
    },
    eyes: ({ u, seed }) => {
      const c = (u + seed * 0.8) % 5.5;
      return c > 4.05 && c < 4.4 ? [0.4, 0.6, 0, 0] : [0, 0, 0, 1];
    },
    gaze: () => ({ x: 0, y: 0 }),
  },
  {
    id: "hammock",
    label: "Hammock",
    idea: "Rocks slowly in a hammock slung beneath it.",
    body: ({ u, seed }) => {
      const sw = Math.sin(u * 1.1 + seed) * enter(u, 1.2);
      return { slide: 0.12 * sw, roll: 0.16 * sw, lift: 0.03 * sw * sw - 0.02 };
    },
    fx: (f, { u, seed }) => {
      const { ctx, box } = f;
      const s = box.s;
      const sw = Math.sin(u * 1.1 + seed) * enter(u, 1.2);
      const k = enter(u, 0.6);
      const low = box.x + (0.5 + 0.06 * sw) * s;
      const lx = box.x + (0.02 + 0.03 * sw) * s;
      const rx = box.x + (0.98 + 0.03 * sw) * s;
      const ey = box.y + 0.6 * s;
      ctx.save();
      ctx.globalAlpha *= k;
      // Ropes up to where it hangs, off the top corners.
      ctx.strokeStyle = "rgba(130,96,56,0.95)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.moveTo(lx, ey);
      ctx.lineTo(box.x - 0.2 * s, box.y - 0.05 * s);
      ctx.moveTo(rx, ey);
      ctx.lineTo(box.x + 1.2 * s, box.y - 0.05 * s);
      ctx.stroke();
      // The sling, in front of the gem's lower half.
      ctx.fillStyle = "#e9dcc0";
      ctx.strokeStyle = "rgba(90,60,20,0.85)";
      ctx.beginPath();
      ctx.moveTo(lx, ey);
      ctx.quadraticCurveTo(low, box.y + 1.22 * s, rx, ey);
      ctx.quadraticCurveTo(low, box.y + 0.92 * s, lx, ey);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = darker(f, 0.1);
      ctx.lineWidth = Math.max(1, s * 0.014);
      for (const v of [1.02, 1.1]) {
        ctx.beginPath();
        ctx.moveTo(lx + 0.06 * s, ey + 0.04 * s);
        ctx.quadraticCurveTo(low, box.y + v * s, rx - 0.06 * s, ey + 0.04 * s);
        ctx.stroke();
      }
      ctx.restore();
    },
  },
  {
    id: "dream-fall", label: "Dream Fall", idea: "Falls in a dream, jolts awake, and drifts back to sleep.", quiet: true,
    body: ({u,seed}) => {const p=(u+seed*.6)%6; const fall=bump(p,2,2.8); const jolt=bump(p,2.8,3.3); const wob=bump(p,3.2,4)*Math.sin((p-3.2)*18); const e=enter(u); return {lift:(-.035*fall+.11*jolt)*e,squash:(.1*fall-.12*jolt)*e,roll:.12*wob*e};},
    eyes: ({u,seed}) => {const p=(u+seed*.6)%6; return p>2.8&&p<3.8?[0,1,0,0]:[0,0,0,1];},
    mouth: ({u,seed}) => {const p=(u+seed*.6)%6; return {mix:[0,0,1,0,0],open:.6*bump(p,2.8,3.6)};},
  },
  {
    id: "sleep-sneeze", label: "Sleep Sneeze", idea: "Sniffles twice, sneezes in its sleep, and snores on.", quiet: true,
    body: ({u,seed}) => {const p=(u+seed*.5)%6; const sniff=bump(p,1,1.4)+bump(p,1.6,2); const sneeze=bump(p,2.5,2.95); const e=enter(u); return {pitch:(-.06*sniff+.18*sneeze)*e,squash:(-.04*sniff+.15*sneeze)*e,slide:-.1*sneeze*e,roll:.08*bump(p,2.9,3.8)*Math.sin(p*18)*e};},
    eyes: () => [0,0,0,1],
  },
  {
    id: "sleep-walk", label: "Sleep Walk", idea: "Sleepwalks a few steps, pauses, then shuffles back.", quiet: true,
    body: ({u,seed}) => {const p=(u+seed*.4)%6; const e=enter(u); const pos=smooth((p-.4)/1.5)-smooth((p-3.5)/1.5); const walking=bump(p,.4,1.9)+bump(p,3.5,5); return {slide:.17*pos*e,roll:.08*Math.sin(p*7)*walking*e,lift:.02*Math.abs(Math.sin(p*7))*walking*e,pitch:.07*e};},
    eyes: () => [0,0,0,1],
  },
  {
    id: "sleepy-peek", label: "Sleepy Peek", idea: "One sleepy peek checks the room before sleep resumes.", quiet: true,
    body: ({u,seed}) => {const p=(u+seed*.5)%7; const peek=bump(p,2,4.5); const e=enter(u); return {roll:.1*peek*e,pitch:-.05*peek*e};},
    eyes: ({u,seed}) => {const p=(u+seed*.5)%7; return p>2.5&&p<4?[.4,.2,0,.4]:[0,0,0,1];},
    gaze: ({u,seed}) => ({x:Math.sin((u+seed)*1.5)*.7,y:0}),
  },
];
