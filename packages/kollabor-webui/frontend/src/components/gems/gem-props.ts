/**
 * What a gem works with: tools it holds for the activity at hand (a magnifier
 * for searching, a communicator for messaging, a clipboard for a task) and the
 * laptop it turns side-on to for long jobs, like Schroeder at his piano.
 * Tools are summoned out of the gem the way the Gems summon their weapons.
 */

import { frenzy } from "./gem-animation.ts";
import { BLACK, TAU, WHITE, mix, rgba, type FaceFrame } from "./gem-face.ts";
import { HELD_VISUALS } from "./gem-held/index.ts";
import { handAt } from "./gem-held/shared.ts";

const GLYPHS = ["{", "}", ";", "</>", "=>", "()", "0", "1", "[]", "&&"];
const CODE_COLORS = ["#7ee787", "#79c0ff", "#d2a8ff", "#ffa657"];

/** Whether an activity holds a tool (drawHeld), so a finished one is put away. */
export const HOLDS: ReadonlySet<FaceFrame["activity"]> = new Set(["searching", "messaging", "tasking"]);

/** Tools in hand. Drawn with the body, so they ride its moves. */
export function drawHeld(f: FaceFrame) {
  switch (f.activity) {
    case "searching":
      HELD_VISUALS.searching.paint(f);
      return;
    case "messaging":
      HELD_VISUALS.messaging.paint(f);
      return;
    case "tasking":
      if (f.since < 1.3 && f.leave === undefined) HELD_VISUALS.taskSalute.paint(f);
      else HELD_VISUALS.taskClipboard.paint(f);
  }
}

export function drawProps(f: FaceFrame) {
  if (f.desk < 0.02) return;
  const { ctx, box, t } = f;
  const s = box.s;
  const enter = (1 - f.desk) * s * 0.3;
  const X = (u: number) => box.x + u * s + enter;
  const Y = (v: number) => box.y + v * s;
  // Thinking at the laptop rests its hands; only typing taps.
  const typing = f.activity === "typing" && !f.still;
  // How hard it is going at the keys right now (gem-animation.ts frenzy).
  const m = typing ? frenzy(f.since, f.seed) : null;
  const fury = m?.hands ?? 0;
  const glow = rgba(mix(f.rgb, WHITE, 0.55));
  const hand = rgba(mix(f.rgb, BLACK, 0.15));
  const flicker = typing ? 0.92 + (0.08 + 0.1 * fury) * Math.sin(t * (5 + 20 * fury)) : 1;
  const baseTop = Y(0.86);
  const hingeX = X(1.1);
  const lidLen = s * 0.36;
  const tilt = 0.18;
  const lidTopX = hingeX + Math.sin(tilt) * lidLen;
  const lidTopY = baseTop - Math.cos(tilt) * lidLen;

  ctx.save();
  ctx.globalAlpha = Math.min(1, f.desk * 1.5);
  const base = ctx.globalAlpha;
  // Every stomp jolts the laptop on the desk.
  if (m) ctx.translate(0, m.squash * s * 0.12);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  // The screen's light falling on the gem.
  const beam = ctx.createLinearGradient(hingeX, 0, X(0.45), 0);
  beam.addColorStop(0, `rgba(175,215,255,${(0.3 * flicker).toFixed(3)})`);
  beam.addColorStop(1, "rgba(175,215,255,0)");
  ctx.fillStyle = beam;
  ctx.beginPath();
  ctx.moveTo(lidTopX - s * 0.03, lidTopY + s * 0.03);
  ctx.lineTo(hingeX - s * 0.03, baseTop - s * 0.04);
  ctx.lineTo(X(0.45), Y(0.82));
  ctx.lineTo(X(0.45), Y(0.25));
  ctx.closePath();
  ctx.fill();

  // Base with its keys.
  const shell = ctx.createLinearGradient(0, baseTop, 0, baseTop + s * 0.034);
  shell.addColorStop(0, "#e6e9ef");
  shell.addColorStop(1, "#9aa0ab");
  ctx.fillStyle = shell;
  ctx.strokeStyle = "rgba(0,0,0,0.35)";
  ctx.lineWidth = Math.max(0.8, s * 0.006);
  ctx.beginPath();
  ctx.roundRect(X(0.62), baseTop, s * 0.5, s * 0.034, s * 0.014);
  ctx.fill();
  ctx.stroke();
  for (let i = 0; i < 8; i += 1) {
    ctx.fillStyle = typing && Math.sin(t * (23 + 25 * fury) + i * 1.7) > 0.8 - 0.55 * fury ? glow : "#2a2d35";
    ctx.fillRect(X(0.66) + i * s * 0.042, baseTop - s * 0.011, s * 0.032, s * 0.011);
  }

  // Lid, leaning back, its screen toward the gem.
  ctx.save();
  ctx.translate(hingeX, baseTop);
  ctx.rotate(tilt);
  const lt = s * 0.032;
  const lid = ctx.createLinearGradient(-lt, 0, 0, 0);
  lid.addColorStop(0, "#c2c7d0");
  lid.addColorStop(1, "#eef0f4");
  ctx.fillStyle = lid;
  ctx.beginPath();
  ctx.roundRect(-lt, -lidLen, lt, lidLen, lt * 0.45);
  ctx.fill();
  ctx.stroke();
  // The lit screen, seen almost edge-on.
  ctx.fillStyle = `rgba(205,232,255,${(0.9 * flicker).toFixed(3)})`;
  ctx.beginPath();
  ctx.roundRect(-lt - s * 0.013, -lidLen + s * 0.03, s * 0.013, lidLen - s * 0.06, s * 0.006);
  ctx.fill();
  ctx.restore();

  // Hands on the keys, fading with the laptop, tapping out of step while it
  // types: pecking while it reads the screen, thrown up when it jerks back,
  // then hammering.
  [0.72, 0.88].forEach((u, i) => {
    const rate = 11 + 17 * fury;
    const lift = typing ? Math.max(0, Math.sin(t * rate + i * Math.PI)) * s * (0.02 + 0.03 * fury) : 0;
    const raise = (m?.raise ?? 0) * s * (0.09 + 0.02 * i);
    handAt(ctx, X(u) - raise * 0.4, baseTop - s * 0.026 - lift - raise, s, hand, -0.5 * (m?.raise ?? 0));
  });

  if (typing && s >= 40) {
    // Keystrokes: code glyphs float up off the keys.
    const count = 3 + Math.round(3 * fury);
    const rate = 0.8 + 2.4 * fury;
    ctx.font = `700 ${Math.round(s * 0.06)}px ui-monospace, SFMono-Regular, Menlo, monospace`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (let i = 0; i < count; i += 1) {
      const clock = t * rate + i / count;
      const n = Math.floor(clock);
      const p = clock - n;
      const r = Math.abs(Math.sin(n * 12.9898 + i * 78.233) * 43758.5453) % 1;
      ctx.globalAlpha = base * Math.sin(p * Math.PI);
      ctx.fillStyle = CODE_COLORS[(n + i) % CODE_COLORS.length];
      ctx.fillText(GLYPHS[Math.floor(r * GLYPHS.length)], X(0.66 + 0.3 * r) + p * s * 0.05, baseTop - s * 0.05 - p * s * 0.3);
    }
    ctx.globalAlpha = base;
  }
  if (f.activity === "reading" && !f.still && s >= 40) {
    // Lines of text drift off the screen into the gem's eyes.
    ctx.fillStyle = "rgba(200,225,255,0.9)";
    for (let i = 0; i < 3; i += 1) {
      const p = (t * 0.7 + i / 3) % 1;
      ctx.globalAlpha = base * Math.sin(p * Math.PI) * 0.8;
      ctx.fillRect(lidTopX - s * 0.06 - p * s * 0.3, Y(0.56 + i * 0.05) - p * s * 0.06, s * (0.05 + 0.02 * i), s * 0.01);
    }
    ctx.globalAlpha = base;
  }
  ctx.restore();
}

