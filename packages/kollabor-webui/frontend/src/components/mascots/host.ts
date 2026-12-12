import { activitySequence, drawShapes, frameAt, resolveAnchors, type AnchorPose } from "./frames2d";
import { isCompatiblePart } from "./compatibility";
import { acquireMascotScheduler } from "./scheduler";
import type { Mascot3DBackend, ThreeMascotInstance } from "./three-host";
import type {
  MascotAssetLoader,
  MascotCharacterManifest,
  MascotCharacterItem,
  MascotHostHandle,
  MascotPartItem,
  MascotRenderInput,
} from "./types";

type Poster = { image: HTMLImageElement; url: string };

async function imageFromAsset(loader: MascotAssetLoader, manifest: MascotCharacterItem): Promise<Poster> {
  const bytes = await loader(manifest, "poster");
  const blob = bytes instanceof Blob ? bytes : new Blob([bytes], { type: "image/png" });
  if (blob.size > 512 * 1024 || (blob.type && !["image/png", "image/jpeg"].includes(blob.type))) {
    throw new Error("poster resource exceeds renderer limits");
  }
  const url = URL.createObjectURL(blob);
  const image = new Image();
  try {
    image.src = url;
    await image.decode();
    if (image.naturalWidth > 512 || image.naturalHeight > 512) throw new Error("poster dimensions exceed renderer limits");
    return { image, url };
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
}

/** Size the backing store for the screen (device pixel ratio, capped at 2 like the 3D path) and draw in CSS pixels. */
function fitCanvas(ctx: CanvasRenderingContext2D, canvas: HTMLCanvasElement): { width: number; height: number } {
  const width = Math.max(1, canvas.clientWidth || canvas.width);
  const height = Math.max(1, canvas.clientHeight || canvas.height);
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const pixelWidth = Math.round(width * ratio);
  const pixelHeight = Math.round(height * ratio);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth;
    canvas.height = pixelHeight;
  }
  ctx.setTransform(pixelWidth / width, 0, 0, pixelHeight / height, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return { width, height };
}

function drawPoster(ctx: CanvasRenderingContext2D, canvas: HTMLCanvasElement, poster: Poster | null): void {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!poster) return;
  const { width, height } = fitCanvas(ctx, canvas);
  ctx.drawImage(poster.image, 0, 0, width, height);
}

function drawFrames(input: MascotRenderInput, ctx: CanvasRenderingContext2D, canvas: HTMLCanvasElement, startedAt: number, priorAnchors: Record<string, AnchorPose>, priorActivity: { value: string | null }, elapsedMs?: number): boolean {
  const character = input.appearance.character;
  if (character.visual.format !== "frames2d") return false;
  const sequence = activitySequence(character.visual.activities, input.activity);
  if (!sequence) return false;
  const { frame } = frameAt(sequence, elapsedMs ?? performance.now() - startedAt);
  const anchors = resolveAnchors(character.visual.defaultAnchors, frame, priorAnchors, priorActivity.value !== input.activity);
  Object.assign(priorAnchors, anchors);
  priorActivity.value = input.activity;
  const { width, height } = fitCanvas(ctx, canvas);
  const busy = ["typing", "reading", "searching", "messaging", "tasking"].includes(input.activity);
  const drawPart = (part: MascotPartItem, pose: AnchorPose) => {
    if (!isCompatiblePart(character, part.slot, part) || part.visual.format !== "overlay2d") return;
    const shapes = part.visual.poses[input.activity] ?? (busy ? part.visual.poses.working : undefined) ?? part.visual.poses.default;
    drawShapes(ctx, shapes, width, height, pose);
  };
  for (const [slot, part] of Object.entries(input.appearance.parts ?? {})) {
    const slotSpec = character.slots?.[slot];
    if (!isCompatiblePart(character, slot, part) || part.visual.format !== "overlay2d" || slotSpec?.format !== "overlay2d" || slotSpec.layer !== "behind") continue;
    const anchorName = slotSpec.anchor;
    const pose = anchors[anchorName] ?? character.visual.defaultAnchors[anchorName];
    if (pose) drawPart(part, pose);
  }
  drawShapes(ctx, frame.shapes, width, height, [0, 0, 0, 1]);
  for (const [slot, part] of Object.entries(input.appearance.parts ?? {})) {
    const slotSpec = character.slots?.[slot];
    if (!isCompatiblePart(character, slot, part) || part.visual.format !== "overlay2d" || slotSpec?.format !== "overlay2d" || slotSpec.layer !== "front") continue;
    const anchorName = slotSpec.anchor;
    const pose = anchors[anchorName] ?? character.visual.defaultAnchors[anchorName];
    if (pose) drawPart(part, pose);
  }
  return true;
}

/** Mount the isolated, data-only renderer into a canvas. No package code is evaluated. */
export function mountMascotHost(
  canvas: HTMLCanvasElement,
  initial: MascotRenderInput,
  loadAsset: MascotAssetLoader,
  backend?: Mascot3DBackend,
  onAvailabilityChange?: (available: boolean) => void,
): MascotHostHandle {
  const ctx = canvas.getContext("2d");
  if (!ctx) return { update() {}, dispose() {} };
  const lease = acquireMascotScheduler();
  let input = initial;
  let poster: Poster | null = null;
  let renderer: ThreeMascotInstance | null = null;
  let dead = false;
  let generation = 0;
  let liveAbort: AbortController | null = null;
  let contextLost = false;
  let activitySince = performance.now();
  const anchors: Record<string, AnchorPose> = {};
  const anchorActivity = { value: null as string | null };
  let visible = typeof IntersectionObserver === "undefined";
  // A still (a row, reduced motion) is one drawn frame of the model with its parts; set once it is on the canvas.
  let stillDrawn = false;

  const load = async (revision: number) => {
    liveAbort?.abort();
    const attempt = new AbortController();
    liveAbort = attempt;
    if (!poster) {
      try {
        const loadedPoster = await imageFromAsset(loadAsset, input.appearance.character);
        if (dead || revision !== generation) {
          URL.revokeObjectURL(loadedPoster.url);
          return;
        }
        poster = loadedPoster;
        drawPoster(ctx, canvas, poster);
        onAvailabilityChange?.(true);
      } catch {
        // An active model may still provide a visual; report failure only after it settles.
      }
    }
    const visual = input.appearance.character.visual;
    const moving = input.presentation.live && !input.presentation.reducedMotion;
    // An offline agent without an offline clip shows its poster.
    if (visible && !contextLost && visual.format === "gltf" && !(input.activity === "offline" && !visual.activities.offline)) {
      // Stills use a separate serialized slot, draw one frame and give it back.
      // three.js loads only once a model draws, so pages without a character never download it.
      const { mountThreeMascot } = await import("./three-host");
      if (dead || revision !== generation) return;
      const mounted = await mountThreeMascot(canvas, input.appearance.character, input.appearance.parts, input.activity, loadAsset, performance.now(), backend, {
        priority: moving ? input.presentation.priority : -1,
        signal: attempt.signal,
        still: !moving,
      });
      if (dead || revision !== generation) {
        mounted?.dispose();
        return;
      }
      mounted?.updateActivity(input.activity, activitySince);
      if (input.activity === "offline" && !visual.activities.offline) {
        mounted?.dispose();
        drawPoster(ctx, canvas, poster);
        return;
      }
      if (mounted && moving) {
        renderer?.dispose();
        renderer = mounted;
        lease.scheduler.requestFrame();
        onAvailabilityChange?.(true);
      } else if (mounted) {
        // The poster shows no parts; the model's first frame does, so a picked hat shows in every row.
        try {
          mounted.draw(performance.now(), 0);
          stillDrawn = true;
          onAvailabilityChange?.(true);
        } catch {
          drawPoster(ctx, canvas, poster);
          if (!poster) onAvailabilityChange?.(false);
        } finally {
          mounted.dispose();
        }
      } else if (!poster && !attempt.signal.aborted) {
        onAvailabilityChange?.(false);
      }
    } else if (visible && visual.format === "frames2d" && !moving && Object.keys(input.appearance.parts ?? {}).length) {
      const still = { ...input, activity: "idle" as const };
      if (drawFrames(still, ctx, canvas, activitySince, anchors, anchorActivity, 0)) {
        stillDrawn = true;
        onAvailabilityChange?.(true);
      }
    } else if (!poster && !attempt.signal.aborted && visible
      && !(visual.format === "frames2d" && input.presentation.live && !input.presentation.reducedMotion)) {
      onAvailabilityChange?.(false);
    }
  };

  const view = {
    visible,
    live: input.presentation.live && !input.presentation.reducedMotion,
    reducedMotion: input.presentation.reducedMotion,
    priority: input.presentation.priority ?? 0,
    lastFrameAt: 0,
    get ready() {
      return input.appearance.character.visual.format !== "gltf" || renderer !== null;
    },
    draw(now: number, delta: number) {
      if (!visible || !input.presentation.live || input.presentation.reducedMotion
        || (contextLost && input.appearance.character.visual.format === "gltf")) return;
      try {
        if (renderer) renderer.draw(now, delta);
        else if (input.appearance.character.visual.format === "frames2d") {
          const drewFrame = drawFrames(input, ctx, canvas, activitySince, anchors, anchorActivity);
          if (drewFrame) onAvailabilityChange?.(true);
          else {
            drawPoster(ctx, canvas, poster);
            if (!poster) onAvailabilityChange?.(false);
          }
        }
      } catch {
        renderer?.dispose();
        renderer = null;
        view.live = false;
        drawPoster(ctx, canvas, poster);
        if (!poster) onAvailabilityChange?.(false);
      }
    },
  };
  const unregister = lease.scheduler.register(view);
  const onContextRestored = () => {
    contextLost = false;
    if (dead || input.appearance.character.visual.format !== "gltf") return;
    renderer?.dispose();
    renderer = null;
    stillDrawn = false;
    view.live = input.presentation.live && !input.presentation.reducedMotion;
    if (!visible) return;
    void load(++generation);
    lease.scheduler.requestFrame();
  };
  const onContextLost = () => {
    if (dead || input.appearance.character.visual.format !== "gltf") return;
    contextLost = true;
    if (!renderer) { generation += 1; liveAbort?.abort(); }
    view.live = false;
    drawPoster(ctx, canvas, poster);
  };
  window.addEventListener("mascot-webgl-context-lost", onContextLost);
  window.addEventListener("mascot-webgl-context-restored", onContextRestored);
  const observer = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver((entries) => {
    const entry = entries.find((item) => item.target === canvas);
    if (!entry) return;
    visible = entry.isIntersecting;
    view.visible = visible;
    if (visible) {
      lease.scheduler.requestFrame();
      if (!renderer && !stillDrawn) void load(++generation);
    } else {
      generation += 1;
      liveAbort?.abort();
      renderer?.dispose();
      renderer = null;
      stillDrawn = false;
      drawPoster(ctx, canvas, poster);
    }
  });
  observer?.observe(canvas);
  void load(++generation);

  return {
    update(next) {
      if (dead) return;
      const old = input;
      input = next;
      view.live = next.presentation.live && !next.presentation.reducedMotion;
      view.reducedMotion = next.presentation.reducedMotion;
      view.priority = next.presentation.priority ?? 0;
      if (old.activity !== next.activity) {
        activitySince = performance.now();
        renderer?.updateActivity(next.activity, activitySince);
      }
      if (old.appearance.character.id !== next.appearance.character.id
        || old.appearance.character.revision !== next.appearance.character.revision
        || old.appearance.character.visual !== next.appearance.character.visual
        || old.presentation.reducedMotion !== next.presentation.reducedMotion
        || old.presentation.live !== next.presentation.live
        || old.presentation.priority !== next.presentation.priority) {
        liveAbort?.abort();
        renderer?.dispose();
        renderer = null;
        stillDrawn = false;
        const revision = ++generation;
        if (old.appearance.character.id !== next.appearance.character.id
          || old.appearance.character.revision !== next.appearance.character.revision) {
          if (poster) URL.revokeObjectURL(poster.url);
          poster = null;
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.clearRect(0, 0, canvas.width, canvas.height);
        } else drawPoster(ctx, canvas, poster);
        if (visible) void load(revision);
      }
      if (old.activity !== next.activity && next.activity === "offline"
        && next.appearance.character.visual.format === "gltf" && !next.appearance.character.visual.activities.offline) {
        liveAbort?.abort();
        generation += 1;
        renderer?.dispose();
        renderer = null;
        stillDrawn = false;
        drawPoster(ctx, canvas, poster);
      }
      if (old.activity === "offline" && next.activity !== "offline" && !renderer
        && visible) void load(++generation);
      if (old.appearance.parts !== next.appearance.parts && visible) {
        renderer?.dispose();
        renderer = null;
        stillDrawn = false;
        void load(++generation);
      }
      lease.scheduler.requestFrame();
    },
    dispose() {
      if (dead) return;
      dead = true;
      generation += 1;
      liveAbort?.abort();
      observer?.disconnect();
      window.removeEventListener("mascot-webgl-context-lost", onContextLost);
      window.removeEventListener("mascot-webgl-context-restored", onContextRestored);
      unregister();
      renderer?.dispose();
      renderer = null;
      if (poster) URL.revokeObjectURL(poster.url);
      poster = null;
      lease.release();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    },
  };
}
