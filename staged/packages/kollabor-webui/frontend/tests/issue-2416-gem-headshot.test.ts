// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { gemEngine } from "../src/components/gems/gem-engine";
import { captureHeadshot } from "../src/components/gems/gem-headshot";

it("saves a prop-free portrait during a short idle visit", async () => {
  const engine = gemEngine as any;
  const original = {
    ensureRenderer: engine.ensureRenderer, advance: engine.advance, render3d: engine.render3d,
    paint2d: engine.paint2d, renderer: engine.renderer, atlasCopy: engine.atlasCopy,
  };
  const canvas = document.createElement("canvas");
  const context = { canvas, clearRect() {}, drawImage() {} };
  vi.spyOn(canvas, "getContext").mockReturnValue(context as never);
  vi.spyOn(Math, "random").mockReturnValue(0.99);
  vi.spyOn(performance, "now").mockReturnValue(1000);
  vi.stubGlobal("requestAnimationFrame", () => 1);
  vi.stubGlobal("cancelAnimationFrame", () => {});
  const create = document.createElement.bind(document);
  vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
    const el = create(tag);
    if (tag === "canvas") {
      vi.spyOn(el as HTMLCanvasElement, "getContext").mockReturnValue(context as never);
      vi.spyOn(el as HTMLCanvasElement, "toBlob").mockImplementation((cb) => cb(new Blob(["png"], { type: "image/png" })));
    }
    return el;
  }) as typeof document.createElement);
  const api = { saveGemHeadshot: vi.fn(async () => {}) };
  const props = { gem: "lapis", size: 32 };
  const painted: number[] = [];
  engine.ensureRenderer = () => true;
  engine.renderer = { domElement: canvas, getContext: () => ({ isContextLost: () => false }) };
  engine.atlasCopy = context;
  engine.advance = (avatar: any, activity: any, t: number) => { avatar.play = engine.routineOf(avatar, activity, t); };
  engine.render3d = (avatar: any, _activity: any, t: number) => ({ avatar, frame: { t }, sy: 0 });
  engine.paint2d = (pending: any) => painted.push(pending.avatar.routine.index);
  try {
    expect(gemEngine.mount(canvas, props, () => captureHeadshot(api as never, "issue-2416", props, canvas))).toBe(true);
    engine.byCanvas.get(canvas).visible = true;
    engine.tick(1000);
    engine.tick(1700);
    await vi.waitFor(() => expect(api.saveGemHeadshot).toHaveBeenCalledTimes(1));
    expect(painted).toEqual([0, 0]);
  } finally {
    gemEngine.unmount(canvas);
    Object.assign(engine, original);
  }
});

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });
