import type { Frames2DActivity, MascotActivities, MascotActivity, MascotFrame, OverlayShape } from "./types";

export type AnchorPose = readonly [number, number, number, number];

export function frameAt(sequence: Frames2DActivity, elapsedMs: number): { frame: MascotFrame; index: number } {
  const frames = sequence.frames;
  const total = frames.reduce((sum, frame) => sum + frame.durationMs, 0);
  const time = sequence.loop && total ? elapsedMs % total : Math.min(elapsedMs, total);
  let cursor = 0;
  for (let index = 0; index < frames.length; index += 1) {
    cursor += frames[index]!.durationMs;
    if (time < cursor || index === frames.length - 1) return { frame: frames[index]!, index };
  }
  return { frame: frames.at(-1)!, index: frames.length - 1 };
}

export function activitySequence(
  activities: MascotActivities<Frames2DActivity>,
  activity: MascotActivity,
): Frames2DActivity | null {
  return activities[activity]
    ?? (["typing", "reading", "searching", "messaging", "tasking"].includes(activity) ? activities.working : undefined)
    ?? (activity === "offline" ? undefined : activities.idle)
    ?? null;
}

export function drawShapes(
  ctx: CanvasRenderingContext2D,
  shapes: readonly OverlayShape[],
  width: number,
  height: number,
  anchor: AnchorPose = [0.5, 0.5, 0, 1],
): void {
  const [ax, ay, angle, scale] = anchor;
  ctx.save();
  ctx.translate(ax * width, ay * height);
  ctx.rotate(angle);
  ctx.scale(scale * width, scale * height);
  for (const shape of shapes) {
    ctx.fillStyle = shape.fill;
    ctx.beginPath();
    if (shape.shape === "ellipse") {
      ctx.ellipse(shape.cx, shape.cy, shape.rx, shape.ry, 0, 0, Math.PI * 2);
    } else if (shape.shape === "roundedRect") {
      ctx.roundRect(shape.x, shape.y, shape.width, shape.height, shape.radius);
    } else {
      shape.points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
      ctx.closePath();
    }
    ctx.fill();
  }
  ctx.restore();
}

export function resolveAnchors(
  defaults: Readonly<Record<string, AnchorPose>>,
  frame: MascotFrame,
  previous: Readonly<Record<string, AnchorPose>>,
  first: boolean,
): Record<string, AnchorPose> {
  const result: Record<string, AnchorPose> = { ...defaults, ...(first ? {} : previous), ...frame.anchors };
  return result;
}

/** A frame's anchors from its sequence alone: the defaults, then each anchor set up to and including that frame. */
export function anchorsAt(
  defaults: Readonly<Record<string, AnchorPose>>,
  sequence: Frames2DActivity,
  index: number,
): Record<string, AnchorPose> {
  return sequence.frames
    .slice(0, index + 1)
    .reduce<Record<string, AnchorPose>>((held, frame, at) => resolveAnchors(defaults, frame, held, at === 0), {});
}
