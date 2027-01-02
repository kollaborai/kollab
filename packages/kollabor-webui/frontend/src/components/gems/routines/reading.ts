import { BLACK, eyeGap, mix, rgba, star, type FaceFrame } from "../gem-face";
import { desk as laptop, lid } from "./busy";
import { bump, clamp01, enter, glyph, hand, hash01, rimHand, smooth, type Routine } from "./kit";

const PAPER = "#f4efe2";
const INK = "rgba(70,66,60,0.55)";
const EDGE = "rgba(0,0,0,0.4)";
const COVERS = ["#b5524f", "#4f78b5", "#5e9a62", "#c49a3c", "#7d5ba6"];

/** Grey lines of text across a box, skipped when too small to read. */
function lines(f: FaceFrame, x: number, y: number, w: number, h: number, rows: number, seed = 0) {
  const s = f.box.s;
  if (s < 40) return;
  f.ctx.fillStyle = INK;
  for (let i = 0; i < rows; i += 1) {
    const len = i === rows - 1 ? 0.55 : 0.8 + 0.2 * hash01(i + seed);
    f.ctx.fillRect(x, y + (h * (i + 0.5)) / rows, w * len, Math.max(0.8, s * 0.008));
  }
}

/**
 * An open book centered on (x, y), held in both hands: `w` and `h` its
 * half-width and height. `turn` 0..1 flips the right page over to the left;
 * `open` 0..1 folds it from shut to flat.
 */
function openBook(f: FaceFrame, x: number, y: number, w: number, h: number, turn: number, open = 1, cover = COVERS[1]) {
  const { ctx } = f;
  const s = f.box.s;
  const k = 0.25 + 0.75 * open;
  ctx.save();
  ctx.lineWidth = Math.max(0.8, s * 0.007);
  ctx.strokeStyle = EDGE;
  ctx.fillStyle = cover;
  ctx.beginPath();
  ctx.roundRect(x - w * k - s * 0.012, y - h / 2 - s * 0.01, 2 * (w * k + s * 0.012), h + s * 0.02, s * 0.012);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = PAPER;
  for (const side of [-1, 1]) {
    ctx.beginPath();
    ctx.rect(side < 0 ? x - w * k : x, y - h / 2, w * k, h);
    ctx.fill();
    ctx.stroke();
    if (open > 0.9) lines(f, (side < 0 ? x - w : x) + w * 0.14, y - h / 2 + h * 0.08, w * 0.72, h * 0.84, 5, side);
  }
  if (turn > 0 && turn < 1) {
    // The turning page, from the right over to the left, shaded edge-on.
    const reach = Math.cos(turn * Math.PI) * w;
    ctx.fillStyle = `rgba(232,226,210,1)`;
    ctx.beginPath();
    ctx.moveTo(x, y - h / 2);
    ctx.lineTo(x + reach, y - h / 2 - Math.sin(turn * Math.PI) * h * 0.12);
    ctx.lineTo(x + reach, y + h / 2 - Math.sin(turn * Math.PI) * h * 0.12);
    ctx.lineTo(x, y + h / 2);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }
  ctx.strokeStyle = "rgba(0,0,0,0.25)";
  ctx.beginPath();
  ctx.moveTo(x, y - h / 2);
  ctx.lineTo(x, y + h / 2);
  ctx.stroke();
  ctx.restore();
}

/** A shut book lying flat, spine out, as it sits in a pile: (x, y) the middle of its bottom edge. */
function flatBook(f: FaceFrame, x: number, y: number, w: number, h: number, cover: string) {
  const { ctx } = f;
  const s = f.box.s;
  ctx.fillStyle = cover;
  ctx.strokeStyle = EDGE;
  ctx.lineWidth = Math.max(0.7, s * 0.006);
  ctx.beginPath();
  ctx.roundRect(x - w / 2, y - h, w, h, s * 0.006);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = PAPER;
  ctx.fillRect(x + w / 2 - w * 0.08, y - h * 0.8, w * 0.06, h * 0.6);
  ctx.fillStyle = "rgba(255,255,255,0.35)";
  ctx.fillRect(x - w * 0.3, y - h * 0.62, w * 0.4, h * 0.18);
}

/** A held thing that grows in as the routine starts. */
const growIn = (f: FaceFrame, u: number) => {
  f.ctx.globalAlpha *= smooth(u / 0.35);
};

/** Book-stack timing, seconds into an 8 second round. */
const STACK = 8;

/** Reading routines. 0 is Classic: the mode as it always moved. */
export const READING_ROUTINES: readonly Routine[] = [
  { id: "classic", label: "Classic", idea: "Face up close to the laptop, nodding along line by line." },
  {
    id: "book",
    hands: true,
    label: "Book",
    idea: "Holds an open book, eyes running down the lines, turning a page every few seconds.",
    laptop: false,
    body: ({ u }) => ({ pitch: (0.1 + 0.015 * Math.sin(u * 3)) * enter(u) }),
    gaze: ({ u, seed }) => {
      const c = (u + seed) % 3.5;
      return { x: (c < 1.75 ? -0.55 : 0.1) + 0.45 * ((c * 1.6) % 1), y: 0.75 };
    },
    held: (f, { u, seed }) => {
      const s = f.box.s;
      growIn(f, u);
      const c = (u + seed) % 3.5;
      openBook(f, 0, 0.27 * s, 0.26 * s, 0.2 * s, clamp01((c - 2.9) / 0.6), 1, rgba(mix(f.rgb, BLACK, 0.35)));
      hand(f, -0.28 * s, 0.31 * s, 0.4);
      hand(f, 0.28 * s, 0.31 * s, -0.4);
    },
  },
  {
    id: "scroll",
    hands: true,
    label: "Scroll",
    idea: "Unrolls a long parchment scroll, eyes scanning down as it opens, then rolls it up.",
    laptop: false,
    body: ({ u, seed }) => {
      const c = (u + seed) % 5;
      const open = c < 4.2 ? smooth(c / 3) : 1 - smooth((c - 4.2) / 0.8);
      return { pitch: (0.03 + 0.12 * open) * enter(u) };
    },
    gaze: ({ u, seed }) => {
      const c = (u + seed) % 5;
      const open = c < 4.2 ? smooth(c / 3) : 1 - smooth((c - 4.2) / 0.8);
      return { x: 0.3 * Math.sin(u * 5), y: 0.2 + 0.8 * open };
    },
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      growIn(f, u);
      const c = (u + seed) % 5;
      const open = c < 4.2 ? smooth(c / 3) : 1 - smooth((c - 4.2) / 0.8);
      const top = 0.14 * s;
      const len = (0.05 + 0.38 * open) * s;
      const w = 0.21 * s;
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.strokeStyle = "rgba(110,80,30,0.6)";
      ctx.fillStyle = "#efe3c2";
      ctx.fillRect(-w, top, 2 * w, len);
      ctx.strokeRect(-w, top, 2 * w, len);
      lines(f, -w * 0.8, top + s * 0.03, w * 1.6, Math.max(0, len - s * 0.05), Math.max(0, Math.floor(len / (s * 0.05))));
      for (const y of [top, top + len]) {
        ctx.fillStyle = "#8a5a2b";
        ctx.beginPath();
        ctx.roundRect(-w - s * 0.03, y - s * 0.022, 2 * w + s * 0.06, s * 0.044, s * 0.022);
        ctx.fill();
        ctx.stroke();
      }
      hand(f, -w - s * 0.03, top, 0.3);
      hand(f, w + s * 0.03, top, -0.3);
    },
  },
  {
    id: "newspaper",
    hands: true,
    label: "Newspaper",
    idea: "Hides behind a big newspaper, lowers it to peek over the top, then hides again.",
    laptop: false,
    body: ({ u, seed }) => {
      const c = (u + seed) % 6;
      const peek = smooth((c - 2.4) / 0.35) * (1 - smooth((c - 5.2) / 0.35));
      return { lift: 0.03 * peek, pitch: -0.08 * peek * enter(u), roll: 0.06 * peek * Math.sin(c * 8), squash: -0.04 * peek };
    },
    eyes: ({ u, seed }) => (bump((u + seed) % 6, 2.6, 5.3) > 0.2 ? [0.4, 0.6, 0, 0] : null),
    gaze: ({ u, seed }) => {
      const c = (u + seed) % 6;
      return c > 2.6 && c < 5.2 ? { x: 0.75 * Math.sin((c - 2.6) * 2.6), y: -0.1 } : null;
    },
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      growIn(f, u);
      const c = (u + seed) % 6;
      const peek = smooth((c - 2.4) / 0.35) * (1 - smooth((c - 5.2) / 0.35));
      const top = (-0.3 + 0.38 * peek) * s;
      const w = 0.34 * s;
      const h = 0.44 * s;
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.strokeStyle = EDGE;
      ctx.fillStyle = "#ebe9e2";
      ctx.fillRect(-w, top, 2 * w, h);
      ctx.strokeRect(-w, top, 2 * w, h);
      ctx.fillStyle = "rgba(40,40,46,0.8)";
      ctx.fillRect(-w * 0.85, top + h * 0.06, w * 1.7, h * 0.08);
      if (s >= 40) {
        ctx.fillStyle = "rgba(120,124,136,0.55)";
        ctx.fillRect(-w * 0.85, top + h * 0.2, w * 0.75, h * 0.3);
        lines(f, w * 0.05, top + h * 0.18, w * 0.8, h * 0.34, 5, 3);
        lines(f, -w * 0.85, top + h * 0.55, w * 0.75, h * 0.38, 5, 7);
        lines(f, w * 0.05, top + h * 0.55, w * 0.8, h * 0.38, 5, 11);
      }
      ctx.strokeStyle = "rgba(0,0,0,0.18)";
      ctx.beginPath();
      ctx.moveTo(0, top);
      ctx.lineTo(0, top + h);
      ctx.stroke();
      hand(f, -w, top + h * 0.45, 0.3);
      hand(f, w, top + h * 0.45, -0.3);
    },
  },
  {
    id: "speed-reader",
    label: "Speed Reader",
    idea: "Eyes zip back and forth across the screen while lines stream off it.",
    body: ({ u }) => ({ pitch: 0.015 * Math.sin(u * 28) }),
    eyes: () => [0.2, 0.8, 0, 0],
    mouth: () => ({ mix: [0, 0, 1, 0, 0], open: 0.05 }),
    fx: (f, c) => {
      const { s } = laptop(f, c);
      const { ctx } = f;
      const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
      if (s < 32) return;
      const base0 = ctx.globalAlpha;
      ctx.fillStyle = "rgba(200,225,255,0.9)";
      for (let i = 0; i < 6; i += 1) {
        const p = (c.u * 2.2 + i / 6) % 1;
        const at = lid(f, c, 0.15 + 0.12 * i);
        ctx.globalAlpha = base0 * c.desk * Math.sin(p * Math.PI) * 0.85;
        ctx.fillRect(at.x - side * p * s * 0.34, at.y - p * s * 0.08, s * (0.04 + 0.02 * (i % 3)), Math.max(1, s * 0.01));
      }
    },
  },
  {
    id: "glasses-push",
    hands: true,
    label: "Glasses Push",
    idea: "Pushes its glasses up its nose with one finger, then leans in closer.",
    body: ({ u, seed }) => {
      const c = (u + seed) % 4;
      return { slide: 0.06 * bump(c, 3.2, 4), pitch: 0.1 * bump(c, 3.2, 4) - 0.07 * bump(c, 2.6, 3.4), roll: 0.07 * bump(c, 3.2, 4) * Math.sin(c * 18) };
    },
    eyes: ({ u, seed }) => (bump((u + seed) % 4, 3.2, 3.9) > 0.3 ? [0.2, 0.8, 0, 0] : null),
    held: (f, { u, seed }) => {
      const s = f.box.s;
      const c = (u + seed) % 4;
      const k = bump(c, 2.5, 3.5);
      if (k < 0.02) return;
      f.ctx.globalAlpha *= Math.min(1, k * 2);
      const up = smooth((c - 2.85) / 0.3);
      rimHand(f, 0, (0.09 - 0.06 * up) * s, -1.5);
      if (up > 0.5 && up < 1 && s >= 40) {
        f.ctx.fillStyle = "#ffffff";
        star(f.ctx, eyeGap(f) / 2 + s * 0.04, -s * 0.06, s * 0.035 * Math.sin(up * Math.PI));
      }
    },
  },
  {
    id: "finger-trace",
    hands: true,
    label: "Finger Trace",
    idea: "Follows each line on the screen with a finger, lips moving as it reads.",
    body: ({ u }) => ({ pitch: 0.03 * bump(u % 0.8, 0.5, 0.8) }),
    mouth: ({ t }) => ({ mix: [0, 0, 0.6, 0.4, 0], open: 0.06 + 0.14 * Math.abs(Math.sin(t * 9)) }),
    fx: (f, c) => {
      const { s } = laptop(f, c);
      const i = Math.floor(c.u / 0.8) % 6;
      const p = (c.u % 0.8) / 0.8;
      const at = lid(f, c, 0.14 + 0.13 * i);
      f.ctx.globalAlpha *= c.desk * enter(c.u);
      f.ctx.strokeStyle = rgba(mix(f.rgb, BLACK, 0.15));
      f.ctx.lineCap = "round";
      f.ctx.lineWidth = Math.max(1.4, s * 0.014);
      const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
      const x = at.x + side * (-s * 0.01 + p * s * 0.02);
      f.ctx.beginPath();
      f.ctx.moveTo(x - side * s * 0.05, at.y + s * 0.01);
      f.ctx.lineTo(x, at.y);
      f.ctx.stroke();
      hand(f, x - side * s * 0.06, at.y + s * 0.015, 0.4);
    },
  },
  {
    id: "highlighter",
    hands: true,
    label: "Highlighter",
    idea: "Runs a highlighter down the screen; the marked lines float off glowing yellow.",
    mouth: () => ({ mix: [0.6, 0, 0, 0.4, 0], open: 0 }),
    fx: (f, c) => {
      const { s } = laptop(f, c);
      const { ctx } = f;
      const side = (f.deskSide ?? 1) >= 0 ? 1 : -1;
      const i = Math.floor(c.u / 0.9) % 6;
      const p = (c.u % 0.9) / 0.9;
      ctx.globalAlpha *= c.desk * enter(c.u);
      const base = ctx.globalAlpha;
      // Marked lines drift off the screen toward the eyes.
      for (let j = 0; j < 3; j += 1) {
        const q = (c.u * 0.6 + j / 3) % 1;
        const from = lid(f, c, 0.2 + 0.2 * j);
        ctx.globalAlpha = base * Math.sin(q * Math.PI) * 0.85;
        ctx.fillStyle = "rgba(255,214,40,0.9)";
        ctx.fillRect(from.x - side * (s * 0.04 + q * s * 0.3), from.y - q * s * 0.06, s * 0.07, Math.max(1.5, s * 0.022));
      }
      ctx.globalAlpha = base;
      // The marker at the screen, stroking down a line at a time.
      const at = lid(f, c, 0.14 + 0.13 * (i + p));
      ctx.save();
      ctx.translate(at.x - side * s * 0.02, at.y);
      ctx.scale(side, 1);
      ctx.rotate(-0.9);
      ctx.fillStyle = "#ffd23f";
      ctx.strokeStyle = EDGE;
      ctx.lineWidth = Math.max(0.7, s * 0.006);
      ctx.beginPath();
      ctx.roundRect(-s * 0.11, -s * 0.018, s * 0.1, s * 0.036, s * 0.01);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#3a3a40";
      ctx.fillRect(-s * 0.012, -s * 0.012, s * 0.014, s * 0.024);
      ctx.restore();
      hand(f, at.x - side * s * 0.08, at.y + s * 0.05, 0.6);
    },
  },
  {
    id: "tablet",
    hands: true,
    label: "Tablet",
    idea: "Holds a tablet, scrolling with its thumb and swiping to the next page.",
    laptop: false,
    body: ({ u }) => ({ pitch: 0.09 * enter(u), roll: 0.03 * Math.sin(u * 0.8) }),
    gaze: ({ u }) => ({ x: 0.2 * Math.sin(u * 1.3), y: 0.75 }),
    held: (f, { u, seed }) => {
      const { ctx } = f;
      const s = f.box.s;
      growIn(f, u);
      const c = (u + seed) % 3.2;
      const w = 0.23 * s;
      const h = 0.15 * s;
      const y = 0.27 * s;
      ctx.lineWidth = Math.max(0.8, s * 0.007);
      ctx.strokeStyle = EDGE;
      ctx.fillStyle = "#22252c";
      ctx.beginPath();
      ctx.roundRect(-w, y - h, 2 * w, 2 * h, s * 0.03);
      ctx.fill();
      ctx.stroke();
      const iw = w - s * 0.02;
      const ih = h - s * 0.02;
      ctx.save();
      ctx.beginPath();
      ctx.rect(-iw, y - ih, 2 * iw, 2 * ih);
      ctx.clip();
      ctx.fillStyle = "#dfe8f5";
      ctx.fillRect(-iw, y - ih, 2 * iw, 2 * ih);
      const swipe = smooth((c - 2.5) / 0.5);
      const scroll = ((u * 0.06 * s) % (s * 0.05));
      for (const page of [0, 1]) {
        const dx = (page - swipe) * 2 * iw;
        for (let r = -1; r < 7; r += 1) {
          const ry = y - ih + r * s * 0.05 - scroll + s * 0.02;
          if ((r + page) % 4 === 0) {
            ctx.fillStyle = rgba(mix(f.rgb, [255, 255, 255], 0.4), 0.9);
            ctx.fillRect(-iw * 0.85 + dx, ry, iw * 0.7, s * 0.035);
          } else if (s >= 40) {
            ctx.fillStyle = "rgba(90,100,120,0.55)";
            ctx.fillRect(-iw * 0.85 + dx, ry + s * 0.012, iw * (1.2 + 0.4 * hash01(r + page)), Math.max(0.8, s * 0.008));
          }
        }
      }
      ctx.restore();
      hand(f, -w - s * 0.005, y + s * 0.02, 0.4);
      const thumb = c > 2.3 ? w * (0.8 - 1.4 * smooth((c - 2.4) / 0.55)) : w * 0.75;
      hand(f, thumb, y + (c > 2.3 ? 0 : 0.06 * s * Math.sin(u * 2)), -0.6);
    },
  },
  {
    id: "nod-along",
    label: "Nod Along",
    idea: "Nods along in big agreeing nods, and now and then jumps back at something surprising.",
    replace: true,
    body: ({ u, seed, desk }) => {
      const c = (u + seed) % 2.2;
      const nods = bump(c, 0, 0.45) + bump(c, 0.45, 0.9);
      const wow = bump((u + seed) % 6.6, 4.4, 5.4);
      return { slide: (0.08 - 0.12 * wow) * desk, pitch: (0.04 + 0.12 * nods * (1 - wow)) * enter(u) - 0.1 * wow, lift: 0.08 * wow, squash: -0.11 * wow, roll: 0.09 * wow * Math.sin(u * 18) };
    },
    eyes: ({ u, seed }) => (bump((u + seed) % 6.6, 4.4, 5.4) > 0.2 ? [0, 1, 0, 0] : null),
    mouth: ({ u, seed }) =>
      bump((u + seed) % 6.6, 4.4, 5.4) > 0.2 ? { mix: [0, 0, 1, 0, 0], open: 0.5 } : { mix: [1, 0, 0, 0, 0], open: 0.08 },
    fx: (f, c) => {
      const { X, Y } = laptop(f, c);
      const k = bump((c.u + c.seed) % 6.6, 4.35, 5.6);
      if (k > 0.05) glyph(f, "!", X(0.34), Y(0.04) - k * f.box.s * 0.04, 0.14 * (0.7 + 0.3 * k), Math.min(1, k * 1.5), "#ffc021");
    },
  },
  {
    id: "book-stack",
    hands: true,
    label: "Book Stack",
    idea: "Takes a book off one pile, reads it, and adds it to the finished pile.",
    laptop: false,
    body: ({ u, seed }) => {
      const c = (u + seed) % STACK;
      return { slide: -0.06 * bump(c, 0, 1.5) + 0.06 * bump(c, 5.6, 7.2), pitch: 0.08 * bump(c, 1.3, 5.9) * enter(u) };
    },
    gaze: ({ u, seed }) => {
      const c = (u + seed) % STACK;
      if (c < 1.2) return { x: -0.85, y: 0.7 };
      if (c > 5.8 && c < 7) return { x: 0.85, y: 0.7 };
      return { x: -0.4 + 0.5 * ((c * 1.5) % 1), y: 0.75 };
    },
    fx: (f, c) => {
      const s = f.box.s;
      const round = Math.floor((c.u + c.seed) / STACK);
      const t = (c.u + c.seed) % STACK;
      const k = round % 3;
      const picked = t > 0.85 ? 1 : 0;
      const placed = t > 6.6 ? 1 : 0;
      const fade = (k === 2 ? 1 - smooth((t - 7.3) / 0.6) : 1) * (k === 0 ? smooth(t / 0.4) : 1);
      f.ctx.globalAlpha *= fade * smooth(c.u / 0.35);
      const left = 3 - k - picked;
      const right = k + placed;
      const y0 = f.box.y + 0.97 * s;
      const bw = 0.2 * s;
      const bh = 0.045 * s;
      for (let i = 0; i < left; i += 1) flatBook(f, f.box.x + 0.06 * s + (i % 2) * s * 0.008, y0 - i * bh, bw, bh, COVERS[i]);
      for (let i = 0; i < right; i += 1) flatBook(f, f.box.x + 0.94 * s - (i % 2) * s * 0.008, y0 - i * bh, bw, bh, COVERS[2 - i]);
    },
    held: (f, { u, seed }) => {
      const s = f.box.s;
      const t = (u + seed) % STACK;
      const round = Math.floor((u + seed) / STACK);
      const k = round % 3;
      // A book keeps its cover from the pile it leaves to the pile it joins.
      const cover = COVERS[2 - k];
      const lerp = (a: number, b: number, p: number) => a + (b - a) * smooth(p);
      const fromLeft = { x: -0.44, y: 0.47 - (3 - k) * 0.045 };
      const toRight = { x: 0.44, y: 0.47 - (k + 1) * 0.045 };
      if (t < 0.85) {
        hand(f, lerp(-0.3, fromLeft.x, t / 0.85) * s, lerp(0.3, fromLeft.y, t / 0.85) * s, 0.3);
      } else if (t < 1.5) {
        const p = (t - 0.85) / 0.65;
        const x = lerp(fromLeft.x, 0, p) * s;
        const y = lerp(fromLeft.y, 0.27, p) * s;
        flatBook(f, x, y + 0.02 * s, 0.2 * s, 0.045 * s, cover);
        hand(f, x - 0.1 * s, y, 0.3);
      } else if (t < 6.0) {
        const open = smooth((t - 1.5) / 0.3) * (1 - smooth((t - 5.7) / 0.3));
        openBook(f, 0, 0.27 * s, 0.24 * s, 0.18 * s, clamp01((t - 3.6) / 0.6), open, cover);
        hand(f, -0.27 * s, 0.31 * s, 0.4);
        hand(f, 0.27 * s, 0.31 * s, -0.4);
      } else if (t < 6.6) {
        const p = (t - 6.0) / 0.6;
        const x = lerp(0, toRight.x, p) * s;
        const y = lerp(0.27, toRight.y, p) * s;
        flatBook(f, x, y + 0.02 * s, 0.2 * s, 0.045 * s, cover);
        hand(f, x + 0.1 * s, y, -0.3);
      } else if (t < 7.3) {
        hand(f, lerp(toRight.x, 0.3, (t - 6.6) / 0.7) * s, lerp(toRight.y, 0.3, (t - 6.6) / 0.7) * s, -0.3);
      }
    },
  },
  {
    id: "plot-twist", hands: true, label: "Plot Twist", idea: "Reads calmly, freezes, then gasps at the twist.", laptop: false, replace: true,
    body: ({ u }) => { const shock = bump(u % 6, 2.8, 5.3); return { pitch: 0.08 - 0.18 * shock, lift: 0.08 * shock, squash: -0.12 * shock, roll: 0.07 * shock * Math.sin(u * 18) }; },
    eyes: ({ u }) => u % 6 > 2.8 && u % 6 < 5.3 ? [0, 1, 0, 0] : [0.8, 0.2, 0, 0],
    mouth: ({ u }) => u % 6 > 2.8 && u % 6 < 5.3 ? { mix: [0, 0, 1, 0, 0], open: 0.8 } : { mix: [0, 0, 0, 1, 0], open: 0 },
    held: (f, { u }) => { const s = f.box.s; growIn(f, u); openBook(f, 0, 0.27 * s, 0.25 * s, 0.2 * s, 0); hand(f, -0.28 * s, 0.3 * s); hand(f, 0.28 * s, 0.3 * s); },
    fx: (f, c) => { const k = bump(c.u % 6, 2.8, 4.6); if (k > 0 && f.box.s >= 40) glyph(f, "!", f.box.x + 0.8 * f.box.s, f.box.y + 0.1 * f.box.s, 0.17, k, "#ffc021"); },
  },
  {
    id: "upside-down", hands: true, label: "Upside Down", idea: "Reads a book upside down, pauses, then turns it over.", laptop: false, replace: true,
    body: ({ u }) => ({ roll: 0.12 * Math.sin(u * 1.2) * (1 - smooth(((u % 6) - 2.6) / 0.5)), pitch: 0.08 }),
    eyes: ({ u }) => u % 6 > 2.5 && u % 6 < 3.5 ? [0, 1, 0, 0] : null,
    held: (f, { u }) => { const s = f.box.s; const t = u % 6; growIn(f, u); f.ctx.save(); f.ctx.translate(0, 0.27 * s); f.ctx.rotate(Math.PI * (1 - smooth((t - 3) / 0.55))); openBook(f, 0, 0, 0.25 * s, 0.2 * s, 0); f.ctx.restore(); hand(f, -0.28 * s, 0.3 * s); hand(f, 0.28 * s, 0.3 * s); },
  },
  {
    id: "screen-squish", label: "Screen Squish", idea: "Leans closer and closer until its face squishes against the screen.", replace: true,
    body: ({ u, desk }) => { const t = u % 6; const k = smooth(t / 3) * (1 - smooth((t - 4.4) / 0.5)); return { slide: 0.13 * desk * k, pitch: 0.18 * desk * k, squash: 0.14 * k, lift: -0.02 * k }; },
    eyes: ({ u }) => u % 6 > 3 && u % 6 < 4.5 ? [0, 0, 0, 1] : [0.2, 0.8, 0, 0],
    mouth: ({ u }) => u % 6 > 3 && u % 6 < 4.5 ? { mix: [0, 0, 0, 1, 0], open: 0 } : null,
    fx: (f, c) => { const k = bump(c.u % 6, 3, 4.5); if (k > 0 && f.box.s >= 40) { const at = lid(f, c, 0.5); glyph(f, "*", at.x, at.y, 0.14, k); } },
  },
  {
    id: "page-lick", hands: true, label: "Page Lick", idea: "Licks a finger with ceremony, then turns a page.", laptop: false, replace: true,
    body: ({ u }) => ({ pitch: 0.07, roll: 0.05 * bump(u % 5, 1.5, 3.3) }),
    eyes: ({ u }) => u % 5 > 1.5 && u % 5 < 2.6 ? [0, 0, 1, 0] : null,
    mouth: ({ u }) => u % 5 > 1.5 && u % 5 < 2.6 ? { mix: [0, 0, 1, 0, 0], open: 0.2 } : null,
    held: (f, { u }) => { const s = f.box.s; const t = u % 5; const lick = bump(t, 1.4, 2.7); growIn(f, u); openBook(f, 0, 0.27 * s, 0.25 * s, 0.2 * s, clamp01((t - 2.8) / 0.6)); hand(f, -0.28 * s, 0.3 * s); hand(f, (0.28 - 0.2 * lick) * s, (0.3 - 0.2 * lick) * s, -0.5); },
  },
];
