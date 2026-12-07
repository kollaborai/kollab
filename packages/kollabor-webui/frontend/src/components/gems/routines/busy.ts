import { BLACK, WHITE, mix, rgba, star, type FaceFrame } from "../gem-face";
import { TAU, bump, deskX, enter, glyph, hand, hash01, keycap, puff, smooth, type Routine, type RoutineClock } from "./kit";

/**
 * Where the laptop is this frame (gem-props.ts drawProps): `X`/`Y` map box
 * fractions to canvas pixels and slide in with the laptop as it comes out.
 */
export function desk(f: FaceFrame, c: RoutineClock) {
  const s = f.box.s;
  const shift = (1 - c.desk) * s * 0.3;
  const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
  const X = (u: number) => deskX(f, u) + side * shift;
  const Y = (v: number) => f.box.y + v * s;
  return { s, X, Y, base: Y(0.86), key: (i: number) => X(0.676 + i * 0.042) };
}

/** The lid's screen side at `k` (0 top .. 1 hinge), canvas pixels. */
export function lid(f: FaceFrame, c: RoutineClock, k: number) {
  const { s, X, base } = desk(f, c);
  const hx = X(1.1);
  const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
  const tx = hx + side * Math.sin(0.18) * s * 0.36;
  const ty = base - Math.cos(0.18) * s * 0.36;
  return { x: tx + (hx - tx) * k - side * s * 0.035, y: ty + (base - ty) * k };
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

/** Typing of its own (for routines that replace the frenzy): leaned in, nodding onto the keys. */
const typing = (u: number, desk: number, rate = 14) => ({
  slide: 0.05 * desk,
  pitch: (0.05 + 0.03 * Math.abs(Math.sin(u * rate))) * desk,
  lift: 0.006 * Math.abs(Math.sin(u * rate)),
});

/** a + (b - a) k, key by key. */
const blend = (a: Record<string, number>, b: Record<string, number>, k: number) => {
  const out: Record<string, number> = {};
  for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) out[key] = (a[key] ?? 0) + ((b[key] ?? 0) - (a[key] ?? 0)) * k;
  return out;
};

/** A small save icon: a square body, a shutter at the top, a label below. */
function saveIcon(f: FaceFrame, x: number, y: number, r: number, alpha: number) {
  const { ctx } = f;
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.fillStyle = "rgba(236,240,252,0.95)";
  ctx.strokeStyle = "rgba(20,24,40,0.6)";
  ctx.lineWidth = Math.max(0.8, r * 0.12);
  ctx.beginPath();
  ctx.roundRect(x - r, y - r, 2 * r, 2 * r, r * 0.25);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "rgba(60,66,84,0.9)";
  ctx.fillRect(x - r * 0.45, y - r, r * 0.9, r * 0.7);
  ctx.fillStyle = "rgba(236,240,252,0.95)";
  ctx.fillRect(x + r * 0.15, y - r * 0.9, r * 0.2, r * 0.5);
  ctx.fillStyle = "rgba(160,170,190,0.9)";
  ctx.fillRect(x - r * 0.6, y + r * 0.15, r * 1.2, r * 0.65);
  ctx.restore();
}

/** Busy routines (typing). 0 is Classic: the mode as it always moved. */
export const BUSY_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Nose to the screen, jerks back, then hammers the keys." },
  {
    id: "hunt-and-peck",
    keyHands: false,
    label: "Hunt And Peck",
    idea: "Hovers a finger over the keys, finds one, jabs it, hunts for the next.",
    replace: true,
    body: ({ u, desk }) => {
      const jab = bump(u % 1.1, 0.75, 1.05);
      return { slide: 0.06 * desk * enter(u), pitch: (0.09 + 0.1 * jab) * desk * enter(u), lift: -0.015 * jab, roll: 0.03 * Math.sin(u * 1.3) };
    },
    eyes: () => [0.55, 0.45, 0, 0],
    mouth: () => ({ mix: [0, 0, 0, 1, 0], open: 0 }),
    fx: (f, c) => {
      const { s, base, key } = desk(f, c);
      const n = Math.floor(c.u / 1.1);
      const p = c.u % 1.1;
      const k = Math.floor(hash01(n + c.seed) * 8);
      const dip = p < 0.75 ? 0 : p < 0.85 ? smooth((p - 0.75) / 0.1) : 1 - smooth((p - 0.85) / 0.2);
      const hunt = p < 0.75 ? Math.sin(p * 9) * s * 0.03 * ((f.deskSide ?? 1) >= 0 ? 1 : -1) : 0;
      const x = key(k) + hunt;
      const y = base - s * (0.14 - 0.11 * dip);
      f.ctx.globalAlpha *= c.desk;
      if (dip > 0.8) {
        f.ctx.fillStyle = rgba(mix(f.rgb, WHITE, 0.7));
        f.ctx.fillRect(x - s * 0.016, base - s * 0.011, s * 0.032, s * 0.011);
        if (s >= 40) {
          f.ctx.fillStyle = "#ffffff";
          star(f.ctx, x + s * 0.03, base - s * 0.05, s * 0.025);
        }
      }
      f.ctx.strokeStyle = rgba(mix(f.rgb, BLACK, 0.15));
      f.ctx.lineCap = "round";
      f.ctx.lineWidth = Math.max(1.5, s * 0.016);
      f.ctx.beginPath();
      f.ctx.moveTo(x, y);
      f.ctx.lineTo(x, y + s * 0.03);
      f.ctx.stroke();
      hand(f, x, y - s * 0.01, -1.3);
    },
  },
  {
    id: "speed-demon",
    label: "Speed Demon",
    idea: "Types so fast the keys blur and a bead of sweat flies off.",
    body: ({ u }) => ({ roll: 0.025 * Math.sin(u * 37), lift: 0.008 * Math.sin(u * 29) }),
    eyes: () => [0.2, 0.8, 0, 0],
    mouth: () => ({ mix: [0, 0.3, 0, 0.7, 0], open: 0 }),
    fx: (f, c) => {
      const { s, X, Y, base } = desk(f, c);
      const { ctx } = f;
      ctx.globalAlpha *= c.desk;
      ctx.strokeStyle = "rgba(225,236,255,0.95)";
      ctx.lineCap = "round";
      ctx.lineWidth = Math.max(1.2, s * 0.014);
      for (let i = 0; i < 5; i += 1) {
        const p = (c.u * 3.5 + i / 5) % 1;
        const y = base - s * (0.03 + 0.03 * i);
        const x0 = X(1.05 - 0.3 * p);
        ctx.globalAlpha = c.desk * Math.sin(p * Math.PI);
        ctx.beginPath();
        ctx.moveTo(x0, y);
        ctx.lineTo(x0 - ((f.deskSide ?? 1) >= 0 ? 1 : -1) * s * (0.12 + 0.06 * hash01(i)), y);
        ctx.stroke();
      }
      // A bead of sweat flicks off the head every couple of seconds.
      const p = ((c.u + c.seed) % 1.9) / 0.9;
      if (p < 1 && s >= 32) {
        const x = X(0.42) - p * s * 0.28;
        const y = Y(0.2) - Math.sin(p * Math.PI) * s * 0.14 + p * p * s * 0.1;
        ctx.globalAlpha = c.desk * (1 - p * p);
        ctx.fillStyle = "rgba(170,215,255,0.95)";
        ctx.strokeStyle = "rgba(30,60,110,0.55)";
        ctx.lineWidth = Math.max(0.7, s * 0.006);
        const r = s * 0.04;
        ctx.beginPath();
        ctx.moveTo(x + r * 1.6, y - r * 0.3);
        ctx.quadraticCurveTo(x, y - r * 1.2, x - r, y);
        ctx.arc(x, y, r, Math.PI, Math.PI * 2.4, true);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
    },
  },
  {
    id: "coffee-and-code",
    label: "Coffee And Code",
    idea: "Types a while, sits back for a slow sip of coffee, then back to it.",
    replace: true,
    body: ({ u, desk }) => {
      const c = u % 7;
      const sip = smooth((c - 4) / 0.5) * smooth((6.2 - c) / 0.5);
      return blend(typing(u, desk), { slide: -0.05, pitch: -0.14, lift: 0.012 }, sip);
    },
    eyes: ({ u }) => (bump(u % 7, 4.1, 6.1) > 0.4 ? [0, 0, 1, 0] : null),
    mouth: ({ u }) => (bump(u % 7, 4.1, 6.1) > 0.4 ? { mix: [0, 0, 1, 0, 0], open: 0.08 } : null),
    held: (f, { u }) => {
      const { ctx } = f;
      const s = f.box.s;
      const c = u % 7;
      const sip = smooth((c - 4) / 0.5) * smooth((6.2 - c) / 0.5);
      const x = (-0.3 + 0.3 * sip) * s;
      const y = (0.3 - 0.16 * sip) * s;
      const w = s * 0.11;
      const h = s * 0.12;
      ctx.save();
      ctx.globalAlpha *= smooth(u / 0.4);
      ctx.translate(x, y);
      ctx.rotate(-0.5 * sip);
      ctx.strokeStyle = "rgba(0,0,0,0.4)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.arc(-w * 0.55, 0, h * 0.25, Math.PI * 0.5, Math.PI * 1.5);
      ctx.lineWidth = Math.max(1.4, s * 0.018);
      ctx.strokeStyle = "#e8eaef";
      ctx.stroke();
      ctx.fillStyle = "#f2f3f6";
      ctx.strokeStyle = "rgba(0,0,0,0.4)";
      ctx.lineWidth = Math.max(0.8, s * 0.008);
      ctx.beginPath();
      ctx.roundRect(-w / 2, -h / 2, w, h, s * 0.016);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = rgba(f.rgb);
      ctx.fillRect(-w / 2, -h * 0.1, w, h * 0.22);
      ctx.restore();
      if (sip < 0.3 && s >= 40) {
        ctx.strokeStyle = "rgba(235,238,245,0.6)";
        ctx.lineWidth = Math.max(0.8, s * 0.008);
        for (const i of [0, 1]) {
          const p = (u * 0.6 + i * 0.5) % 1;
          ctx.globalAlpha = Math.sin(p * Math.PI) * (1 - sip / 0.3);
          ctx.beginPath();
          for (let k = 0; k <= 6; k += 1) {
            const yy = y - h * 0.6 - p * s * 0.12 - k * s * 0.012;
            const xx = x + (i - 0.5) * s * 0.03 + Math.sin(k * 1.2 + u * 3) * s * 0.012;
            if (k) ctx.lineTo(xx, yy);
            else ctx.moveTo(xx, yy);
          }
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }
      rimHand(f, x + w * 0.55, y + h * 0.2, 0.4);
    },
  },
  {
    id: "in-the-zone",
    label: "In The Zone",
    idea: "Eyes shut, head bopping to the beat while the fingers fly.",
    replace: true,
    body: ({ u, desk }) => {
      const bop = Math.abs(Math.sin((Math.PI * u) / 0.5)) ** 2;
      return { slide: 0.04 * desk, pitch: (0.03 + 0.08 * bop) * enter(u), roll: 0.06 * Math.sin((Math.PI * u) / 1) * enter(u), lift: 0.01 * bop };
    },
    eyes: () => [0, 0, 1, 0],
    mouth: () => ({ mix: [1, 0, 0, 0, 0], open: 0.1 }),
    fx: (f, c) => {
      if (f.box.s < 32) return;
      const { X, Y } = desk(f, c);
      for (let i = 0; i < 3; i += 1) {
        const p = (c.u * 0.5 + i / 3) % 1;
        glyph(f, i % 2 ? "♫" : "♪", X(0.3 - 0.12 * p + 0.05 * Math.sin(p * 9)), Y(0.12 - 0.25 * p), 0.11, Math.sin(p * Math.PI) * 0.9,
          rgba(mix(f.rgb, WHITE, 0.55)));
      }
    },
  },
  {
    id: "sticky-notes",
    label: "Sticky Notes",
    idea: "Stops mid-line to slap a sticky note on the screen, then another.",
    body: ({ u }) => {
      const c = u % 3;
      const reach = bump(c, 1.8, 2.8);
      return { slide: 0.07 * reach, pitch: -0.05 * reach, lift: 0.035 * reach, squash: 0.1 * bump(c, 2.35, 2.65), roll: 0.07 * reach * Math.sin(c * 16) };
    },
    fx: (f, c) => {
      const { s, base, X } = desk(f, c);
      const { ctx } = f;
      const cycle = c.u % 15;
      const shown = Math.min(4, Math.floor((cycle + 0.7) / 3));
      const fade = 1 - smooth((cycle - 14.2) / 0.8);
      ctx.globalAlpha *= c.desk;
      const base0 = ctx.globalAlpha;
      for (let i = 0; i < shown; i += 1) {
        const born = i * 3 + 2.3;
        const pop = cycle - born < 0.25 ? 1 + 0.4 * Math.sin(((cycle - born) / 0.25) * Math.PI) : 1;
        const at = lid(f, c, 0.12 + i * 0.2);
        const r = s * 0.04 * pop;
        ctx.save();
        ctx.globalAlpha = base0 * fade;
        ctx.translate(at.x, at.y);
        ctx.rotate((hash01(i + c.seed) - 0.5) * 0.5);
        ctx.fillStyle = "#ffe27a";
        ctx.strokeStyle = "rgba(90,70,0,0.45)";
        ctx.lineWidth = Math.max(0.7, s * 0.006);
        ctx.beginPath();
        ctx.rect(-r, -r, 2 * r, 2 * r);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#ffd23f";
        ctx.fillRect(-r, -r, 2 * r, r * 0.45);
        if (s >= 48) {
          ctx.fillStyle = "rgba(90,70,0,0.5)";
          ctx.fillRect(-r * 0.6, -r * 0.1, r * 1.2, r * 0.14);
          ctx.fillRect(-r * 0.6, r * 0.3, r * 0.8, r * 0.14);
        }
        ctx.restore();
      }
      // The slapping hand, out from the keys to the next note and back.
      const p = c.u % 3;
      const k = bump(p, 1.8, 2.8);
      if (k > 0.02 && shown < 4) {
        const at = lid(f, c, 0.12 + shown * 0.2);
        hand(f, X(0.85) + (at.x - X(0.85)) * k, base + (at.y - base) * k, -0.8);
      }
    },
  },
  {
    id: "bug-squash",
    label: "Bug Squash",
    idea: "A bug crawls across the keys; it squints, tracks it, and pounds it flat.",
    replace: true,
    body: ({ u, desk }) => {
      const c = u % 5.5;
      const slam = bump(c, 2.5, 3.1);
      const recoil = bump(c, 3.1, 3.8);
      const hunt = smooth(c / 0.4) * (1 - smooth((c - 2.4) / 0.2));
      return { slide: (0.04 + 0.04 * hunt) * desk, pitch: (0.06 + 0.06 * hunt + 0.16 * slam) * desk, squash: 0.16 * slam - 0.06 * recoil, lift: -0.025 * slam + 0.025 * recoil, roll: 0.08 * recoil * Math.sin(c * 19) };
    },
    eyes: ({ u }) => {
      const c = u % 5.5;
      return c < 2.6 ? [0.5, 0, 0, 0.42] : c < 4.6 ? [0, 0, 1, 0] : null;
    },
    mouth: ({ u }) => {
      const c = u % 5.5;
      return c < 2.6 ? { mix: [0, 0, 0, 0.6, 0.4], open: 0 } : c < 4.6 ? { mix: [0, 1, 0, 0, 0], open: 0.3 } : null;
    },
    fx: (f, c) => {
      const { s, X, base } = desk(f, c);
      const { ctx } = f;
      const t = c.u % 5.5;
      const bx = X(1.06 - 0.32 * smooth(t / 2.6));
      const by = base + s * 0.016;
      ctx.globalAlpha *= c.desk;
      if (t < 2.75) {
        // The bug, legs going.
        ctx.strokeStyle = "rgba(30,30,36,0.9)";
        ctx.lineWidth = Math.max(0.7, s * 0.006);
        if (s >= 40) {
          for (const side of [-1, 1]) {
            for (let i = 0; i < 3; i += 1) {
              const wig = Math.sin(t * 30 + i * 2 + side) * s * 0.006;
              const lx = bx + (i - 1) * s * 0.018;
              ctx.beginPath();
              ctx.moveTo(lx, by);
              ctx.lineTo(lx + wig, by + side * s * 0.026);
              ctx.stroke();
            }
          }
        }
        ctx.fillStyle = "#2f6b2a";
        ctx.strokeStyle = "rgba(10,20,10,0.9)";
        ctx.beginPath();
        ctx.ellipse(bx, by, s * 0.032, s * 0.017, 0, 0, TAU);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#121a11";
        ctx.beginPath();
        ctx.arc(bx - s * 0.032, by, s * 0.011, 0, TAU);
        ctx.fill();
      } else {
        // The splat, fading.
        const fade = 1 - smooth((t - 3.8) / 1.2);
        ctx.globalAlpha *= fade;
        ctx.fillStyle = "#3f7d3a";
        ctx.beginPath();
        ctx.ellipse(bx, by + s * 0.004, s * 0.034, s * 0.006, 0, 0, TAU);
        ctx.fill();
        for (let i = 0; i < 4; i += 1) {
          ctx.beginPath();
          ctx.arc(bx + (hash01(i) - 0.5) * s * 0.09, by - hash01(i + 9) * s * 0.012, s * 0.005, 0, TAU);
          ctx.fill();
        }
        if (t < 3.1 && s >= 32) {
          ctx.fillStyle = "#ffffff";
          star(ctx, bx, by - s * 0.03, s * 0.05 * Math.sin(((t - 2.75) / 0.35) * Math.PI));
        }
      }
      // The hand comes down on it.
      const drop = t < 2.4 ? 0 : t < 2.75 ? smooth((t - 2.4) / 0.35) : t < 3.1 ? 1 : 1 - smooth((t - 3.1) / 0.4);
      if (drop > 0.01) hand(f, bx, by - s * 0.03 - (1 - drop) * s * 0.22, 0);
    },
  },
  {
    id: "save-spam",
    label: "Save Spam",
    idea: "Types a burst, then taps save again and again, just to be sure.",
    replace: true,
    body: ({ u, desk }) => {
      const c = u % 4.2;
      if (c < 2.4) return typing(u, desk);
      const tap = [2.5, 2.9, 3.3, 3.7].reduce((m, at) => Math.max(m, bump(c, at, at + 0.3)), 0);
      return { slide: 0.05 * desk, pitch: (0.05 + 0.08 * tap) * desk };
    },
    eyes: ({ u }) => (u % 4.2 > 2.4 ? [0.3, 0.7, 0, 0] : null),
    mouth: ({ u }) => (u % 4.2 > 2.4 ? { mix: [0, 0, 0, 0.5, 0.5], open: 0 } : null),
    fx: (f, c) => {
      const { s, X, Y, base, key } = desk(f, c);
      const t = c.u % 4.2;
      f.ctx.globalAlpha *= c.desk;
      [2.5, 2.9, 3.3, 3.7].forEach((at, i) => {
        const p = (t - at - 0.15) / 0.9;
        if (p > 0 && p < 1) saveIcon(f, X(0.9 + 0.05 * (i % 2)), Y(0.68) - p * s * 0.28, s * 0.04, Math.sin(p * Math.PI));
      });
      if (t > 2.4) {
        const tap = [2.5, 2.9, 3.3, 3.7].reduce((m, at) => Math.max(m, bump(t, at, at + 0.3)), 0);
        hand(f, key(7), base - s * (0.07 - 0.05 * tap), -1.2);
      }
    },
  },
  {
    id: "knuckle-crack",
    label: "Knuckle Crack",
    idea: "Sits back, laces its fingers and cracks its knuckles, then dives back in.",
    replace: true,
    body: ({ u, desk }) => {
      const c = u % 5.5;
      const back = smooth(c / 0.4) * (1 - smooth((c - 1.7) / 0.2));
      const dive = bump(c, 1.8, 2.4);
      const m = blend(typing(u, desk, 22), { slide: -0.05, pitch: -0.08 }, back);
      return { ...m, slide: m.slide + 0.06 * dive * desk, lift: m.lift + 0.04 * dive, squash: -0.09 * dive, roll: 0.06 * dive * Math.sin(c * 20) };
    },
    eyes: ({ u }) => (bump(u % 5.5, 0.4, 1.8) > 0.3 ? [0, 0, 1, 0] : null),
    mouth: ({ u }) => (bump(u % 5.5, 0.4, 1.8) > 0.3 ? { mix: [0, 1, 0, 0, 0], open: 0.2 } : null),
    held: (f, { u }) => {
      const s = f.box.s;
      const c = u % 5.5;
      const k = smooth((c - 0.2) / 0.3) * (1 - smooth((c - 1.6) / 0.25));
      if (k < 0.02) return;
      const push = 0.04 * Math.max(0, Math.sin((c - 0.5) * 9));
      f.ctx.globalAlpha *= k;
      const x = (0.34 + push) * s;
      const y = 0.2 * s;
      rimHand(f, x, y - s * 0.012, 0.3);
      rimHand(f, x + s * 0.01, y + s * 0.014, -0.3);
      if (s >= 40) {
        f.ctx.fillStyle = "#ffffff";
        for (const at of [0.9, 1.2, 1.5]) {
          const p = (c - at) / 0.25;
          if (p > 0 && p < 1) star(f.ctx, x + s * (0.07 + 0.04 * p), y - s * (0.04 + 0.07 * p), s * 0.05 * Math.sin(p * Math.PI));
        }
      }
    },
  },
  {
    id: "lean-back",
    label: "Lean Back",
    idea: "Types a stretch, then leans way back with arms overhead and a yawn.",
    replace: true,
    body: ({ u, desk }) => {
      const c = u % 7;
      const k = smooth((c - 4) / 0.6) * (1 - smooth((c - 5.9) / 0.6));
      return blend(typing(u, desk), { slide: -0.07, pitch: -0.18, lift: 0.04, squash: -0.07 }, k);
    },
    eyes: ({ u }) => (bump(u % 7, 4.1, 6.4) > 0.3 ? [0, 0, 0, 1] : null),
    mouth: ({ u }) => {
      const k = bump(u % 7, 4.1, 6.4);
      return k > 0.2 ? { mix: [0, 0, 1, 0, 0], open: 0.7 * k } : null;
    },
    held: (f, { u }) => {
      const s = f.box.s;
      const c = u % 7;
      const k = smooth((c - 4.1) / 0.6) * (1 - smooth((c - 5.8) / 0.6));
      if (k < 0.02) return;
      f.ctx.globalAlpha *= Math.min(1, k * 2);
      for (const side of [-1, 1]) {
        rimHand(f, side * s * (0.3 - 0.12 * k), s * (0.25 - 0.72 * k), side * (0.6 + 0.6 * k));
      }
    },
  },
  {
    id: "rubber-duck",
    label: "Rubber Duck",
    idea: "A rubber duck sits by the laptop; now and then it stops to explain and nods.",
    body: ({ u }) => {
      const c = (u + 1) % 4.5;
      return { pitch: 0.08 * (bump(c, 2.8, 3.2) + bump(c, 3.25, 3.65)), slide: -0.03 * bump(c, 2.5, 3.9) };
    },
    mouth: ({ u, t }) =>
      bump((u + 1) % 4.5, 2.5, 3.9) > 0.2 ? { mix: [0, 0.6, 0.4, 0, 0], open: 0.15 + 0.2 * Math.abs(Math.sin(t * 11)) } : null,
    fx: (f, c) => {
      const { s, X, base } = desk(f, c);
      const { ctx } = f;
      const cyc = (c.u + 1) % 4.5;
      const hop = bump(cyc, 3.7, 4.1);
      const x = X(1.16);
      const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
      const y = base + s * 0.025 - hop * s * 0.05;
      ctx.globalAlpha *= c.desk * smooth(c.u / 0.4);
      ctx.strokeStyle = "rgba(90,60,0,0.55)";
      ctx.lineWidth = Math.max(0.7, s * 0.007);
      ctx.fillStyle = "#ffd23f";
      ctx.beginPath();
      ctx.ellipse(x, y - s * 0.03, s * 0.05, s * 0.032, 0, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x - side * s * 0.02, y - s * 0.075, s * 0.026, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#ff9f1c";
      ctx.beginPath();
      ctx.ellipse(x - side * s * 0.05, y - s * 0.07, s * 0.016, s * 0.008, 0.1, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#1b1b22";
      ctx.beginPath();
      ctx.arc(x - side * s * 0.028, y - s * 0.082, Math.max(0.8, s * 0.005), 0, TAU);
      ctx.fill();
      if (hop > 0.4 && s >= 40) glyph(f, "!", x, y - s * 0.15, 0.07, hop);
    },
  },
  {
    id: "super-mode",
    label: "Super Mode",
    idea: "Whips between two laptops faster and faster until they steam and spit keys, strikes a victory pose, then a falling key bonks it.",
    dual: true,
    keyHands: false,
    replace: true,
    weight: 3,
    span: 10.4,
    // 0-8 s the whip, switching every 1.2 s, then 0.6, 0.3, then a 0.12 s blur; 8-10 s the pose and the bonk.
    deskSide: ({ u }) => {
      const t = u % 10;
      if (t >= 8) return 0;
      const n = t < 2.4 ? t / 1.2 : t < 4.8 ? 2 + (t - 2.4) / 0.6 : t < 6 ? 6 + (t - 4.8) / 0.3 : 10 + (t - 6) / 0.12;
      return Math.floor(n) % 2 ? -1 : 1;
    },
    body: ({ u }) => {
      const t = u % 10;
      if (t >= 8) {
        // Arms-up pose, then the bonk squashes it flat and it wobbles back up.
        const bonk = bump(t, 9.15, 9.75);
        return { lift: 0.03 * bump(t, 8, 9.1) - 0.02 * bonk, squash: 0.2 * bonk, roll: 0.12 * bonk * Math.sin(t * 30), pitch: -0.06 * bump(t, 8, 9.1) };
      }
      const go = enter(u);
      const heat = smooth((t - 4.5) / 2.5);
      return {
        roll: go * (0.09 + 0.07 * heat) * Math.sin(u * 27),
        squash: go * (0.06 + 0.04 * heat) * Math.sin(u * 23),
        lift: go * (0.012 + 0.02 * heat) * Math.abs(Math.sin(u * 32)),
        pitch: go * 0.09,
      };
    },
    eyes: ({ u }) => {
      const t = u % 10;
      return t < 8 ? [0, 1, 0, 0] : t < 9.15 ? [0, 0, 1, 0] : t < 9.6 ? [0, 0, 0, 1] : [0, 1, 0, 0];
    },
    mouth: ({ u }) => {
      const t = u % 10;
      return t < 8 ? { mix: [0, 1, 0, 0, 0], open: 0.55 } : t < 9.15 ? { mix: [0.4, 0.6, 0, 0, 0], open: 0.3 } : { mix: [0, 0, 1, 0, 0], open: 0.45 };
    },
    fx: (f, c) => {
      const { ctx, box: { x, y, s } } = f;
      const t = c.u % 10;
      const big = s >= 40;
      // Both laptops' keyboards, frame pixels.
      const pads = [-1, 1].map((d) => [x + (0.5 + d * 0.62) * s, y + 0.84 * s] as const);
      if (t >= 8) {
        // Smoke pours off both laptops; a keycap drops out of the sky onto its head.
        const smoke = (t - 8) / 1.6;
        for (const [px, py] of pads) for (let i = 0; i < 3; i += 1) puff(f, px + (i - 1) * s * 0.05, py - s * (0.12 + 0.35 * smoke + 0.06 * i), smoke + i * 0.12, 0.05, 150);
        const fall = smooth((t - 8.75) / 0.4);
        const bounce = Math.max(0, t - 9.15);
        if (t > 8.75) keycap(f, x + 0.5 * s + bounce * s * 0.5, y + (-0.15 + 0.29 * fall) * s - Math.sin(Math.min(1, bounce / 0.5) * Math.PI) * s * 0.18 + bounce * bounce * s * 0.9, bounce * 9, 1 - smooth((t - 9.7) / 0.3), "Z");
        if (big && t > 9.15) glyph(f, "!", x + 0.78 * s, y + 0.05 * s, 0.12, bump(t, 9.15, 9.9), "#ffd23f");
        return;
      }
      ctx.save();
      ctx.globalAlpha *= enter(c.u) * c.desk;
      const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
      for (let i = 0; i < 2; i += 1) hand(f, x + (0.5 + side * (0.3 + 0.12 * i)) * s, y + (0.85 - 0.025 * Math.abs(Math.sin(c.u * 28 + i))) * s, side * 0.3);
      const heat = smooth((t - 4.5) / 2.5);
      if (heat > 0) {
        // Steam off both laptops, keys spitting loose, the gem shaking with it.
        for (const [d, [px, py]] of pads.entries()) {
          for (let i = 0; i < 3; i += 1) puff(f, px + (i - 1) * s * 0.04, py - s * (0.1 + 0.3 * ((c.u * 1.3 + i / 3 + d * 0.5) % 1)), (c.u * 1.3 + i / 3 + d * 0.5) % 1, 0.045 * (0.6 + heat), 240);
          for (let i = 0; i < 2; i += 1) {
            const p = (c.u * 1.8 + i * 0.5 + d * 0.25) % 1;
            const out = d ? 1 : -1;
            keycap(f, px + out * s * 0.3 * p, py - s * (0.5 * p - 0.55 * p * p) * (0.7 + 0.3 * heat), out * p * 8, heat * (1 - smooth((p - 0.75) / 0.25)), ["A", "Q", "Z", "K"][(i + d * 2) % 4]);
          }
        }
      }
      if (!big) {
        ctx.restore();
        return;
      }
      const sweat = (c.u * 1.7) % 1;
      ctx.fillStyle = "rgba(170,215,255,0.9)";
      ctx.beginPath();
      ctx.ellipse(x + (0.5 - side * (0.3 + 0.23 * sweat)) * s, y + (0.2 - 0.1 * Math.sin(sweat * Math.PI) + 0.1 * sweat) * s, s * 0.025, s * 0.04, side * 0.6, 0, TAU);
      ctx.fill();
      for (let i = 0; i < 5; i += 1) {
        const p = (c.u * 2 + i / 5) % 1;
        const d = i % 2 ? 1 : -1;
        glyph(f, ["<", ">", "*", "/", "+"][i], x + (0.5 + d * (0.28 + 0.36 * p)) * s, y + (0.18 + 0.4 * ((i * 0.29 + p * 0.5) % 1)) * s, 0.1, Math.sin(p * Math.PI), i % 2 ? "#ffc021" : "#e8efff");
        ctx.strokeStyle = "rgba(220,235,255,0.7)";
        ctx.lineWidth = Math.max(1, s * 0.01);
        ctx.beginPath();
        ctx.moveTo(x + (0.5 + d * 0.42) * s, y + (0.3 + i * 0.08) * s);
        ctx.lineTo(x + (0.5 + d * 0.57) * s, y + (0.3 + i * 0.08) * s);
        ctx.stroke();
      }
      ctx.restore();
    },
  },
  {
    id: "dual-wield", label: "Dual Wield", idea: "Types on both laptops at once, checking each screen in turn.",
    dual: true, keyHands: false, replace: true, deskSide: () => 0,
    body: ({ u }) => ({ roll: 0.09 * Math.sin(u * 4), pitch: 0.04 + 0.025 * Math.sin(u * 18), lift: 0.008 * Math.abs(Math.sin(u * 18)) }),
    gaze: ({ u }) => ({ x: Math.sin(u * 4) > 0 ? 0.9 : -0.9, y: 0.55 }),
    fx: (f, c) => { const { ctx, box: { x, y, s } } = f; ctx.globalAlpha *= c.desk; ctx.strokeStyle = rgba(mix(f.rgb, BLACK, 0.15)); ctx.lineWidth = Math.max(1.5, s * 0.025); ctx.lineCap = "round"; for (const side of [-1, 1]) { const hx = x + (0.5 + side * 0.32) * s; const hy = y + (0.83 - 0.035 * Math.abs(Math.sin(c.u * 19 + side))) * s; ctx.beginPath(); ctx.moveTo(x + (0.5 + side * 0.17) * s, y + 0.68 * s); ctx.lineTo(hx, hy); ctx.stroke(); hand(f, hx, hy, side * 0.3); } },
  },
  {
    id: "keyboard-fire", label: "Keyboard Fire", idea: "Types through a keyboard fire, notices, then panics.",
    replace: true, body: ({ u, desk }) => { const t = u % 6; const panic = bump(t, 3.3, 5.5); return { ...typing(u, desk, 22), lift: 0.07 * panic, squash: -0.1 * panic, roll: 0.12 * panic * Math.sin(u * 22) }; },
    eyes: ({ u }) => u % 6 > 3.2 ? [0, 1, 0, 0] : [0.6, 0, 0, 0.4], mouth: ({ u }) => u % 6 > 3.2 ? { mix: [0, 0, 1, 0, 0], open: 0.8 } : { mix: [0, 0, 0, 1, 0], open: 0 },
    fx: (f, c) => { if (f.box.s < 40) return; const t = c.u % 6; const k = smooth(t / 1.5) * (1 - smooth((t - 5.2) / 0.7)); const { s, X, base } = desk(f, c); for (let i = 0; i < 4; i++) glyph(f, i % 2 ? "!" : "*", X(0.72 + i * 0.08), base - s * (0.06 + 0.07 * Math.abs(Math.sin(c.u * 8 + i))), 0.12, k, i % 2 ? "#e5383b" : "#ffc021"); },
  },
  {
    id: "sleep-typing", label: "Sleep Typing", idea: "Falls asleep on the keyboard while a stream of z's types itself.",
    replace: true, body: ({ u, desk }) => { const k = smooth(((u % 6) - 1.3) / 0.8) * (1 - smooth(((u % 6) - 5) / 0.7)); return { slide: 0.07 * desk, pitch: (0.06 + 0.14 * k) * desk, squash: 0.1 * k, lift: -0.025 * k }; },
    eyes: ({ u }) => u % 6 > 2 && u % 6 < 5 ? [0, 0, 0, 1] : null,
    mouth: ({ u }) => u % 6 > 2 && u % 6 < 5 ? { mix: [0, 0, 1, 0, 0], open: 0.2 } : null,
    fx: (f, c) => { const t = c.u % 6; if (t < 2 || t > 5 || f.box.s < 40) return; const { X, Y } = desk(f, c); for (let i = 0; i < 4; i++) { const p = (t - 2 - i * 0.35) / 2; if (p > 0 && p < 1) glyph(f, "z", X(0.83 + 0.25 * p), Y(0.67 - 0.32 * p), 0.09, Math.sin(Math.PI * p)); } },
  },
];
