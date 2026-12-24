import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  observers: [] as Array<{ callback: IntersectionObserverCallback; targets: Set<Element> }>,
  renderers: [] as Array<{
    canvas: EventTarget & { width: number; height: number };
    domElement: EventTarget & { width: number; height: number };
    scissorTest: boolean;
    contextLost: boolean;
    clearStates: boolean[];
    setScissorTest: ReturnType<typeof vi.fn>;
    setClearColor: ReturnType<typeof vi.fn>;
    setSize: ReturnType<typeof vi.fn>;
    clear: ReturnType<typeof vi.fn>;
    render: ReturnType<typeof vi.fn>;
  }>,
  rafs: new Map<number, FrameRequestCallback>(),
  nextRaf: 1,
}));

vi.mock("three", async (original) => {
  const actual = await original<typeof import("three")>();
  class MockWebGLRenderer {
    domElement: any;
    canvas: any;
    autoClear = true;
    outputColorSpace = "";
    scissorTest = false;
    contextLost = false;
    clearStates: boolean[] = [];
    setPixelRatio = vi.fn();
    setClearColor = vi.fn();
    setSize = vi.fn((w: number, h: number) => {
      this.canvas.width = w;
      this.canvas.height = h;
    });
    setViewport = vi.fn();
    setScissor = vi.fn();
    setScissorTest = vi.fn((enabled: boolean) => {
      this.scissorTest = enabled;
    });
    clear = vi.fn(() => {
      this.clearStates.push(this.scissorTest);
    });
    render = vi.fn();
    getContext = () => ({
      isContextLost: () => this.contextLost,
    });
    constructor(options: { canvas: any }) {
      this.canvas = options.canvas;
      this.domElement = options.canvas;
      // Match Three.js's real WebGLRenderer: registered before caller listeners,
      // onContextRestore calls initGLContext() which resets WebGLState (scissorTest = false).
      this.canvas.addEventListener("webglcontextlost", () => {
        this.contextLost = true;
      });
      this.canvas.addEventListener("webglcontextrestored", () => {
        this.contextLost = false;
        this.scissorTest = false;
      });
      state.renderers.push(this);
    }
  }
  return { ...actual, WebGLRenderer: MockWebGLRenderer };
});

function mockCanvas() {
  const target: any = new EventTarget();
  target.width = 0;
  target.height = 0;
  target.getBoundingClientRect = () => ({ left: 0, top: 0, width: 64, height: 64 });
  const baseCtx: Record<string, any> = {
    canvas: target,
    globalAlpha: 1,
    globalCompositeOperation: "source-over",
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    lineCap: "butt",
    lineJoin: "miter",
    font: "",
    textAlign: "start",
    textBaseline: "alphabetic",
    clearRect: vi.fn(),
    createRadialGradient: () => ({ addColorStop: vi.fn() }),
    createLinearGradient: () => ({ addColorStop: vi.fn() }),
    measureText: () => ({ width: 10 }),
  };
  const ctx: any = new Proxy(baseCtx, {
    get(obj, prop) {
      if (prop in obj) return obj[prop as string];
      if (typeof prop === "string") {
        obj[prop] = vi.fn();
        return obj[prop];
      }
      return undefined;
    },
  });
  target.ctx = ctx;
  target.getContext = () => ctx;
  return target;
}

describe("gemEngine WebGL context loss and restore", () => {
  beforeEach(() => {
    vi.resetModules();
    state.observers.length = 0;
    state.renderers.length = 0;
    state.rafs.clear();
    state.nextRaf = 1;

    const win: any = new EventTarget();
    win.devicePixelRatio = 1;
    win.matchMedia = () => ({ matches: false, addEventListener: vi.fn() });
    const doc: any = new EventTarget();
    doc.hidden = false;
    doc.createElement = () => mockCanvas();

    vi.stubGlobal("window", win);
    vi.stubGlobal("document", doc);
    vi.stubGlobal("Path2D", class { rect() {} moveTo() {} lineTo() {} closePath() {} });
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      const id = state.nextRaf++;
      state.rafs.set(id, cb);
      return id;
    });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => {
      state.rafs.delete(id);
    });
    vi.stubGlobal("IntersectionObserver", class {
      callback: IntersectionObserverCallback;
      targets = new Set<Element>();
      constructor(cb: IntersectionObserverCallback) {
        this.callback = cb;
        state.observers.push(this);
      }
      observe(target: Element) {
        this.targets.add(target);
      }
      unobserve(target: Element) {
        this.targets.delete(target);
      }
      disconnect() {
        this.targets.clear();
      }
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("re-enables scissor testing after webglcontextrestored so multi-gem clears never wipe earlier atlas slots", async () => {
    let clock = 1000;
    vi.spyOn(performance, "now").mockImplementation(() => clock);
    const runRaf = (now: number) => {
      clock = now;
      const callbacks = [...state.rafs.values()];
      state.rafs.clear();
      for (const cb of callbacks) cb(now);
    };
    const { gemEngine } = await import("../src/components/gems/gem-engine");
    const c1 = mockCanvas();
    const c2 = mockCanvas();
    expect(gemEngine.mount(c1, { gem: "lapis", size: 36, state: "idle", live: true, routine: 0 })).toBe(true);
    expect(gemEngine.mount(c2, { gem: "sapphire", size: 36, state: "idle", live: true, routine: 0 })).toBe(true);

    const observer = state.observers[0];
    observer.callback(
      [
        { target: c1, isIntersecting: true } as IntersectionObserverEntry,
        { target: c2, isIntersecting: true } as IntersectionObserverEntry,
      ],
      {} as IntersectionObserver,
    );

    const renderer = state.renderers[0];
    expect(renderer.scissorTest).toBe(true);

    // Initial tick renders both gems with scissor test on.
    runRaf(1000);
    expect(renderer.clearStates).toEqual([true, true]);

    // Context loss prevents default, cancels queued frames, and blocks painting.
    renderer.clearStates.length = 0;
    const lost = new Event("webglcontextlost", { cancelable: true });
    renderer.canvas.dispatchEvent(lost);
    expect(lost.defaultPrevented).toBe(true);
    expect(state.rafs.size).toBe(0);

    // Context restore resets WebGLState inside Three.js; GemEngine must re-enable scissor test
    // and clear color before repainting every visible gem.
    renderer.setScissorTest.mockClear();
    renderer.setClearColor.mockClear();
    renderer.canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(renderer.scissorTest).toBe(true);
    expect(renderer.setScissorTest).toHaveBeenCalledWith(true);
    expect(renderer.setClearColor).toHaveBeenCalledWith(0x000000, 0);

    runRaf(2000);
    expect(renderer.clearStates).toEqual([true, true]);

    gemEngine.unmount(c1);
    gemEngine.unmount(c2);
  }, 15_000);

  it("skips rendering and atlas flush when getContext().isContextLost() is true synchronously", async () => {
    let clock = 1000;
    vi.spyOn(performance, "now").mockImplementation(() => clock);
    const runRaf = (now: number) => {
      clock = now;
      const callbacks = [...state.rafs.values()];
      state.rafs.clear();
      for (const cb of callbacks) cb(now);
    };
    const { gemEngine } = await import("../src/components/gems/gem-engine");
    const c1 = mockCanvas();
    expect(gemEngine.mount(c1, { gem: "lapis", size: 36, state: "idle", live: true, routine: 0 })).toBe(true);
    state.observers[0].callback(
      [{ target: c1, isIntersecting: true } as IntersectionObserverEntry],
      {} as IntersectionObserver,
    );

    const renderer = state.renderers[0];
    runRaf(1000);
    c1.ctx.clearRect.mockClear();
    renderer.render.mockClear();

    // Context becomes lost synchronously before the async DOM event arrives.
    renderer.contextLost = true;
    runRaf(1500);
    expect(renderer.render).not.toHaveBeenCalled();
    expect(c1.ctx.clearRect).not.toHaveBeenCalled();

    gemEngine.unmount(c1);
  }, 15_000);
});
