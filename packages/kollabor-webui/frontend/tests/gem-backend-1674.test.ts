// Run: node --test tests/gem-backend-1674.test.ts (Node 24 strips the types).
import assert from "node:assert/strict";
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

const { gemEngineMascotBackend } = await import("../src/components/gems/gem-engine.ts");

function fakeOutput(width: number, height: number) {
  const canvas = { width, height } as HTMLCanvasElement;
  const cleared: number[][] = [];
  let saves = 0;
  let restores = 0;
  const output = {
    canvas,
    save() { saves += 1; },
    restore() { restores += 1; },
    setTransform() {},
    clearRect(...bounds: number[]) { cleared.push(bounds); },
    drawImage() { assert.fail("invalid dimensions must not draw"); },
    globalAlpha: 1,
    globalCompositeOperation: "source-over",
  } as unknown as CanvasRenderingContext2D;
  return { canvas, output, cleared, saves: () => saves, restores: () => restores };
}

test("shared backend rejects mismatched physical bounds and clears prior pixels", () => {
  const fixture = fakeOutput(32, 32);
  assert.throws(
    () => gemEngineMascotBackend.render({} as never, {} as never, fixture.output, fixture.canvas, 31, 32),
    /exceed canvas or atlas/,
  );
  assert.deepEqual(fixture.cleared.at(-1), [0, 0, 32, 32]);
  assert.equal(fixture.saves(), 1);
  assert.equal(fixture.restores(), 1);
});

test("shared backend rejects nonphysical dimensions before creating a WebGL renderer", () => {
  const fixture = fakeOutput(32, 32);
  assert.throws(
    () => gemEngineMascotBackend.render({} as never, {} as never, fixture.output, fixture.canvas, 32.5, 32),
    /exceed canvas or atlas/,
  );
  assert.deepEqual(fixture.cleared.at(-1), [0, 0, 32, 32]);
  assert.equal(fixture.saves(), 1);
  assert.equal(fixture.restores(), 1);
});

test("shared backend rejects a physical rectangle larger than the existing atlas", () => {
  const fixture = fakeOutput(1025, 1025);
  assert.throws(
    () => gemEngineMascotBackend.render({} as never, {} as never, fixture.output, fixture.canvas, 1025, 1025),
    /exceed canvas or atlas/,
  );
  assert.deepEqual(fixture.cleared.at(-1), [0, 0, 1025, 1025]);
  assert.equal(fixture.saves(), 1);
  assert.equal(fixture.restores(), 1);
});
