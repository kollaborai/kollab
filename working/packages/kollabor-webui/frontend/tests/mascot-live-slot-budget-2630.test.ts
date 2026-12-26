import assert from "node:assert/strict";
import test from "node:test";
import { LiveSlotBudget } from "../src/components/mascots/live-slot-budget.ts";
import { MascotScheduler, type ScheduledView } from "../src/components/mascots/scheduler.ts";

test("active mascot work overtakes still-priority work when a live slot opens", async () => {
  const budget = new LiveSlotBudget(4);
  const occupied = await Promise.all([budget.acquire(), budget.acquire(), budget.acquire(), budget.acquire()]);
  const order: string[] = [];
  const still = budget.acquire(1).then((release) => {
    order.push("still");
    return release;
  });
  const active = budget.acquire(100).then((release) => {
    order.push("active");
    return release;
  });

  occupied[0]!();
  const activeRelease = await active;
  assert.deepEqual(order, ["active"]);
  occupied[1]!();
  const stillRelease = await still;
  assert.deepEqual(order, ["active", "still"]);

  activeRelease!();
  stillRelease!();
  occupied[2]!();
  occupied[3]!();
});

test("unmounted queued mascots cancel without consuming a slot", async () => {
  const budget = new LiveSlotBudget(1);
  const releaseFirst = await budget.acquire(10);
  const controller = new AbortController();
  const queued = budget.acquire(100, controller.signal);
  controller.abort();
  assert.equal(await queued, null);

  releaseFirst!();
  const releaseNext = await budget.acquire();
  assert.equal(typeof releaseNext, "function");
  releaseNext!();
});

test("active avatars also outrank still rows in the shared draw scheduler", () => {
  const originalDocument = globalThis.document;
  const originalRequest = globalThis.requestAnimationFrame;
  const originalCancel = globalThis.cancelAnimationFrame;
  const frames: FrameRequestCallback[] = [];
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { hidden: false, addEventListener() {}, removeEventListener() {} },
  });
  Object.defineProperty(globalThis, "requestAnimationFrame", {
    configurable: true,
    value: (callback: FrameRequestCallback) => { frames.push(callback); return frames.length; },
  });
  Object.defineProperty(globalThis, "cancelAnimationFrame", { configurable: true, value: () => {} });

  try {
    const drawn: string[] = [];
    const scheduler = new MascotScheduler();
    const view = (name: string, priority: number): ScheduledView => ({
      visible: true,
      live: true,
      reducedMotion: false,
      priority,
      lastFrameAt: 0,
      draw: () => { drawn.push(name); },
    });
    scheduler.register(view("still-1", 0));
    scheduler.register(view("still-2", 0));
    scheduler.register(view("still-3", 0));
    scheduler.register(view("still-4", 0));
    scheduler.register(view("active", 100));

    frames.shift()!(1000);
    assert.equal(drawn.length, 4);
    assert.ok(drawn.includes("active"));
    assert.deepEqual(drawn.filter((name) => name.startsWith("still")).sort(), ["still-1", "still-2", "still-3"]);
    scheduler.dispose();
  } finally {
    Object.defineProperty(globalThis, "document", { configurable: true, value: originalDocument });
    Object.defineProperty(globalThis, "requestAnimationFrame", { configurable: true, value: originalRequest });
    Object.defineProperty(globalThis, "cancelAnimationFrame", { configurable: true, value: originalCancel });
  }
});
