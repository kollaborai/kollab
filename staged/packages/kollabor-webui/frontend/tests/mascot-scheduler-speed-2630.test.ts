import { afterEach, describe, expect, it, vi } from "vitest";
import { MascotScheduler, type ScheduledView } from "../src/components/mascots/scheduler";

describe("mascot scheduler timing", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("advances a view by the real time since its own last draw, at any display rate", () => {
    for (const hertz of [60, 120]) {
      const frames: FrameRequestCallback[] = [];
      vi.stubGlobal("document", { hidden: false, addEventListener() {}, removeEventListener() {} });
      vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => frames.push(callback));
      vi.stubGlobal("cancelAnimationFrame", () => {});
      let played = 0;
      const view: ScheduledView = {
        visible: true,
        live: true,
        reducedMotion: false,
        priority: 0,
        lastFrameAt: 0,
        draw: (_now, delta) => {
          played += delta;
        },
      };
      const scheduler = new MascotScheduler();
      scheduler.register(view);
      // Two seconds of browser ticks; the view itself draws at most 30 times a second.
      for (let now = 1000; now <= 3000; now += 1000 / hertz) frames.shift()!(now);
      expect(played, `${hertz} Hz`).toBeGreaterThan(1.9);
      expect(played, `${hertz} Hz`).toBeLessThan(2.001);
      scheduler.dispose();
    }
  });
});
