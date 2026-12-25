import { afterEach, expect, it, vi } from "vitest";
import { gemEngine, type GemProps } from "../src/components/gems/gem-engine";
import { DANCE } from "../src/components/gems/gem-animation";

afterEach(() => vi.restoreAllMocks());

it("finishes the selected celebration when work resumes", () => {
  const engine = gemEngine as any;
  const canvas = {} as HTMLCanvasElement;
  const avatar = {
    activity: "idle", activitySince: 10, prev: "typing", queued: null, queuedAt: 0,
    danceAt: 10, busySince: 0, desk: 0, blinkAt: 100, blinked: 10,
    moves: {}, carry: {}, seed: 1, props: { size: 80, routine: 1 },
    routine: { mode: null, index: 0, since: 0, until: 0 },
  };
  engine.byCanvas.set(canvas, avatar);
  vi.spyOn(engine, "identify").mockImplementation(() => {});
  vi.spyOn(engine, "resize").mockImplementation(() => {});
  vi.spyOn(engine, "kick").mockImplementation(() => {});
  const now = vi.spyOn(performance, "now").mockReturnValue(10500);
  const frame = (t: number) => {
    const activity = engine.shownActivity(avatar, t);
    return { activity, play: engine.routineOf(avatar, activity, t) };
  };
  const first = frame(10.2);
  expect(first.play.r.id).not.toBe("classic");
  engine.update(canvas, { size: 80, activity: "typing", routine: 1 } as GemProps);
  const resumed = frame(10.8);
  expect(resumed.activity).toBe("dance");
  expect(resumed.play.r.id).toBe(first.play.r.id);
  expect(resumed.play.c.u).toBeCloseTo(0.8);
  now.mockReturnValue(11000);
  engine.update(canvas, { size: 80, activity: "typing", routine: 1 } as GemProps);
  expect(frame(11).play.c.u).toBeCloseTo(1);
  expect(frame(10 + DANCE).activity).toBe("typing");
  engine.byCanvas.delete(canvas);
});

it("does not restart a celebration when another work burst ends during it", () => {
  const engine = gemEngine as any;
  const avatar = {
    activity: "typing", activitySince: 10.5, prev: "typing", queued: null, queuedAt: 0,
    danceAt: 10, busySince: 0, desk: 0, blinkAt: 100, blinked: 10,
    moves: {}, carry: {}, seed: 1, props: { size: 80, routine: 1 },
    routine: { mode: "done", index: 2, since: 10, until: 11.8 },
  };

  engine.changeActivity(avatar, "idle", 11);

  expect(avatar.danceAt).toBe(10);
});
