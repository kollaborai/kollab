import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";

registerHooks({
  resolve: (specifier, context, next) => {
    try {
      return next(specifier, context);
    } catch (error) {
      if (!specifier.startsWith(".")) throw error;
      return next(`${specifier}.ts`, context);
    }
  },
});

const { HAT_STYLES, EYE_STYLES } = await import("../src/components/gems/gem-face.ts");
const { GEM_EYES } = await import("../src/components/gems/gem-eyes/index.ts");
const { GEM_HATS } = await import("../src/components/gems/gem-hats/index.ts");
const { GEM_COATS } = await import("../src/components/gems/gem-coats/index.ts");
const { GEM_CUT_MODULES } = await import("../src/components/gems/gem-cuts/index.ts");
const { GEM_MOTION_MODULES } = await import("../src/components/gems/gem-motions/index.ts");
const { GEM_CUTS } = await import("../src/components/gems/gem-specs.ts");
const { SHAPES, homeWeights } = await import("../src/components/gems/gem-blob.ts");
const { drawGemOverlayPart, resolveGemCoatPart, validateGemOverlayPart } = await import("../src/components/gems/gem-parts.ts");
const { HELD_VISUALS } = await import("../src/components/gems/gem-held/index.ts");
const { drawHeld } = await import("../src/components/gems/gem-props.ts");
const engineCatalogResponse = JSON.parse(
  readFileSync(new URL("./fixtures/issue-1674-engine-catalog-response.json", import.meta.url), "utf8"),
) as { items: Array<Record<string, unknown>> };
const hamburgerExample = JSON.parse(
  readFileSync(new URL("../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json", import.meta.url), "utf8"),
) as Record<string, unknown>;

function canvasContext() {
  const calls: string[] = [];
  const canvas = { width: 320, height: 200 };
  const context = new Proxy({ canvas, globalAlpha: 1 }, {
    get(target, property) {
      if (property in target) return target[property as keyof typeof target];
      if (property === "createLinearGradient" || property === "createRadialGradient") return () => ({ addColorStop() {} });
      return (..._args: unknown[]) => calls.push(String(property));
    },
    set(_target, property, _value) {
      calls.push(`set:${String(property)}`);
      return true;
    },
  }) as unknown as CanvasRenderingContext2D;
  return { context, calls };
}

test("each existing hat option resolves to its own metadata, fit and paint module", () => {
  const options = Object.keys(GEM_HATS) as (keyof typeof GEM_HATS)[];
  assert.deepEqual(options, HAT_STYLES.map(({ id }) => id).filter((id) => id !== "none"));
  assert.deepEqual(Object.keys(GEM_HATS), options);
  for (const option of options) {
    const hat = GEM_HATS[option];
    assert.equal(hat.id, option);
    assert.equal(hat.slot, "headwear");
    assert.equal(hat.profile, "gem.crown.v1");
    assert.equal(hat.format, "overlay2d");
    assert.ok(hat.fit.band > 0 && hat.fit.fit > 0 && hat.fit.rise > 0);
    const { context, calls } = canvasContext();
    hat.paint({ ctx: context, rgb: [60, 120, 210] } as never, { x: 160, y: 80, angle: 0.1, k: 80, squash: 1, ears: { lx: 80, ly: 90, rx: 240, ry: 90, tx: 160, ty: 35 } });
    assert.ok(calls.includes("save"), option);
    assert.ok(calls.includes("restore"), option);
  }
});

test("each existing eye option resolves to measured-face metadata and shared expression paint", () => {
  assert.deepEqual(Object.keys(GEM_EYES), EYE_STYLES.map(({ id }) => id));
  for (const id of Object.keys(GEM_EYES) as (keyof typeof GEM_EYES)[]) {
    const eye = GEM_EYES[id];
    assert.equal(eye.id, id);
    assert.equal(eye.slot, "eyes");
    assert.equal(eye.profile, "gem.face.v1");
    assert.equal(eye.format, "overlay2d");
    assert.deepEqual(eye.fit, { anchor: "measured-face", expressionAware: true });
    let painted = false;
    eye.paint(() => { painted = true; });
    assert.equal(painted, true);
  }
});

test("each selectable gem cut owns its fit and shared mesh weight painter", () => {
  assert.deepEqual(Object.keys(GEM_CUT_MODULES), GEM_CUTS);
  for (const cut of GEM_CUTS) {
    const variant = GEM_CUT_MODULES[cut];
    assert.equal(variant.id, cut);
    assert.equal(variant.slot, "body");
    assert.equal(variant.profile, "gem.cut.v1");
    assert.equal(variant.format, "mesh3d");
    const weights = variant.paint(SHAPES);
    assert.deepEqual(weights, homeWeights(cut));
    assert.equal(weights.length, SHAPES.length);
    assert.ok(weights.some((weight) => weight > 0));
  }
});

test("mood, jelly and cycle motion modules keep their renderer fit and motion rules", () => {
  assert.deepEqual(Object.keys(GEM_MOTION_MODULES), ["mood", "jelly", "cycle"]);
  for (const motion of Object.values(GEM_MOTION_MODULES)) {
    assert.equal(motion.slot, "body-motion");
    assert.equal(motion.profile, "gem.motion.v1");
    assert.equal(motion.format, "procedural");
    assert.equal(motion.fit.renderer, "shared-gem-body");
  }
  const shapes = { brilliant: 0, crystal: 1, dome: 2, cloud: 3 } as const;
  const goal = [0, 0, 0, 0];
  const pull = (shape: number, amount: number) => {
    for (let i = 0; i < goal.length; i += 1) goal[i] *= 1 - amount;
    goal[shape] += amount;
  };
  const rolls = [0.2, 0.5];
  const base = {
    activity: "idle" as const, still: false, t: 8, near: false, stir: 0.5, home: [0, 0, 1, 0], goal,
    shapeOf: (shape: keyof typeof shapes) => shapes[shape], pull, strollAt: 4, stroll: 0,
    setStroll: (at: number, shape: number) => { frame.strollAt = at; frame.stroll = shape; }, random: () => rolls.shift() ?? 0,
  };
  const frame = { ...base };
  GEM_MOTION_MODULES.cycle.paint(frame);
  assert.equal(frame.strollAt, 24);
  assert.equal(frame.stroll, shapes.cloud);
  GEM_MOTION_MODULES.cycle.paint({ ...frame, t: 25 });
  assert.equal(goal[shapes.cloud], 0.7);
});

test("the one-file hamburger hat validates and paints only bounded primitives", () => {
  const installedHat = engineCatalogResponse.items.find((item) => item.id === "local.hamburger-hat");
  assert.ok(installedHat);
  const { source, revision, ...installedManifest } = installedHat;
  assert.equal(source, "local");
  assert.match(String(revision), /^[0-9a-f]{64}$/);
  assert.deepEqual(installedManifest, hamburgerExample);
  assert.equal(validateGemOverlayPart(installedManifest), true);
  const { context, calls } = canvasContext();
  const painted = drawGemOverlayPart(
    context,
    installedManifest,
    { activity: "idle", box: { x: 0, y: 0, s: 1 } } as never,
    { x: 160, y: 91, angle: -0.04, scale: 148 },
  );
  assert.equal(painted, true);
  assert.equal(calls.filter((name) => name === "fill").length, (installedManifest.visual as { poses: { default: unknown[] } }).poses.default.length);
  assert.ok(calls.includes("clip"));
  const invalid = structuredClone(hamburgerExample) as { visual: { poses: { default: unknown[] } } };
  (invalid.visual.poses.default as unknown[])[0] = { shape: "ellipse", cx: 4, cy: 0, rx: 0.2, ry: 0.1, fill: "#fff" };
  assert.equal(validateGemOverlayPart(invalid), false);
  assert.equal(drawGemOverlayPart(context, invalid, { activity: "idle", box: { x: 0, y: 0, s: 1 } } as never, { x: 0, y: 0, angle: 0, scale: 10 }), false);
});

test("coat adapters only use a named shipped recipe and the existing bounded knobs", () => {
  const part = {
    schemaVersion: 1,
    kind: "part",
    id: "local.curly-coat",
    label: "Curly Coat",
    slot: "hair",
    profile: "gem.coat.v1",
    visual: { format: "coat", preset: "short", overrides: { length: 0.5 } },
  } as const;
  assert.equal(resolveGemCoatPart(part)?.style.length, 0.5);
  assert.equal(resolveGemCoatPart({ ...part, visual: { ...part.visual, preset: "not-a-recipe" } }), null);
  assert.equal(resolveGemCoatPart({ ...part, visual: { ...part.visual, overrides: { length: 40 } } }), null);
});

test("coat variants keep their authored slot, fit and shared paint callback together", () => {
  assert.equal(Object.keys(GEM_COATS).length, 20);
  for (const definition of Object.values(GEM_COATS)) {
    assert.equal(definition.profile, "gem.coat.v1");
    assert.equal(definition.format, "coat");
    assert.ok(definition.fit.crown >= 0 && definition.fit.press >= 0);
    let paintedStyle: unknown;
    definition.paint((...args) => { paintedStyle = args[2]; }, {} as never, {} as never, undefined, { weights: [], rest: 0, face: 0, unitPx: 1 });
    assert.equal(paintedStyle, definition.style);
  }
});

test("activity-held visuals remain independent metadata and painters", () => {
  assert.deepEqual(Object.keys(HELD_VISUALS), ["searching", "messaging", "taskSalute", "taskClipboard"]);
  for (const visual of Object.values(HELD_VISUALS)) {
    assert.equal(visual.slot, "hands");
    assert.equal(visual.profile, "gem.hand.v1");
    assert.equal(visual.format, "typed");
    assert.equal(typeof visual.paint, "function");
  }
});

test("the existing activity names still dispatch to their extracted held painters", () => {
  const frame = (activity: "searching" | "messaging" | "tasking", since = 2) => ({
    ctx: canvasContext().context,
    t: 1,
    since,
    prev: "idle",
    box: { x: 40, y: 30, s: 120 },
    anchor: { x: 0, y: 0, gap: 0.6 },
    shift: { x: 0, y: 0 },
    look: { x: 0, y: 0 },
    blink: 1,
    activity,
    style: "pill",
    hat: "none",
    season: "none",
    rgb: [70, 120, 200],
    dark: false,
    talk: 0,
    desk: 0,
    atDesk: false,
    bubble: 0,
    big: true,
    seed: 0.5,
    still: true,
    eyeShape: [0, 1],
    lid: 0,
    mouthShape: [1, 0],
    mouthOpen: 0,
  });
  for (const activity of ["searching", "messaging"] as const) drawHeld(frame(activity) as never);
  drawHeld(frame("tasking", 0.5) as never);
  drawHeld(frame("tasking", 2) as never);
});
