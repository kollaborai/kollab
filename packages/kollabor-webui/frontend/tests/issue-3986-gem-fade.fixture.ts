// The thirteen routines of #3986 on a real canvas: as they are, and with half strength set around them.
import { EYE_STYLES, HAT_STYLES, SEASONS, type FaceFrame } from "../src/components/gems/gem-face";
import { ACTIVITY_OF, ROUTINES, type ROUTINE_MODES } from "../src/components/gems/gem-routines";

const NAMES = [
  "resting/coffee-sip", "thinking/idea-orbit", "busy/speed-demon", "busy/coffee-and-code", "reading/speed-reader", "talking/storyteller",
  "done/confetti", "done/fist-pump", "done/trophy", "dreaming/sleep-mumble", "dreaming/levitate", "dreaming/moon-rock", "dreaming/sleep-talk",
];
const SIZE = 170;
const SCALE = 2;

/** Draw one moment of a routine and return how much paint is on the canvas. */
function draw(canvas: HTMLCanvasElement, name: string, u: number, strength: number) {
  const [mode, id] = name.split("/") as [(typeof ROUTINE_MODES)[number], string];
  const routine = ROUTINES[mode].find((r) => r.id === id)!;
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  canvas.width = canvas.height = SIZE * SCALE;
  ctx.scale(SCALE, SCALE);
  ctx.globalAlpha = strength;
  const s = 110;
  const frame: FaceFrame = {
    ctx, t: 100 + u, since: u, prev: "idle", box: { x: 30, y: 34, s }, anchor: { x: 0.5, y: 0.5, gap: 1.15, view: { x0: -0.2, x1: 1.2, y0: -0.3, y1: 1.1 } },
    shift: { x: 0, y: 0 }, look: { x: 0, y: 0 }, blink: 0, activity: ACTIVITY_OF[mode], style: EYE_STYLES[0].id, hat: HAT_STYLES[0].id,
    season: SEASONS[0].id, rgb: [120, 190, 33], dark: true, talk: 0.5, desk: 1, atDesk: true, bubble: 1, big: true, seed: 0.4, still: false,
    lid: 0, mouthOpen: 0.5, leave: 0, deskSide: 1, laptopSide: 1, dual: 0, hands: { drawn: 0 }, keyHands: routine.keyHands,
  };
  const at = { u, t: frame.t, seed: frame.seed, desk: 1 };
  // As gem-engine.ts does it: what a gem holds is drawn around its face, the rest around the whole gem.
  ctx.save();
  ctx.translate(frame.box.x + frame.anchor.x * s, frame.box.y + frame.anchor.y * s);
  routine.held?.({ ...frame, box: { x: -frame.anchor.x * s, y: -frame.anchor.y * s, s } }, at);
  ctx.restore();
  ctx.save();
  routine.fx?.(frame, at);
  ctx.restore();
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  let paint = 0;
  for (let i = 3; i < pixels.length; i += 4) paint += pixels[i];
  return paint;
}

const grid = document.querySelector("#grid")!;
(window as any).fadeProof = NAMES.map((name) => {
  const cell = document.createElement("figure");
  const pair = [document.createElement("canvas"), document.createElement("canvas")];
  const caption = document.createElement("figcaption");
  caption.textContent = name.split("/")[1].replaceAll("-", " ");
  cell.append(...pair, caption);
  grid.append(cell);
  // The moment with the most paint shows the most of the routine.
  let best = { u: 0, paint: 0 };
  for (let u = 0; u < 12; u += 0.4) {
    const paint = draw(pair[0], name, u, 1);
    if (paint > best.paint) best = { u, paint };
  }
  const whole = draw(pair[0], name, best.u, 1);
  return { name, whole, ratio: draw(pair[1], name, best.u, 0.5) / whole };
});
