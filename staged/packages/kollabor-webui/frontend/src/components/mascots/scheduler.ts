export type ScheduledView = {
  visible: boolean;
  live: boolean;
  reducedMotion: boolean;
  priority: number;
  lastFrameAt: number;
  /** False while it cannot draw yet (a 3D model waiting for a slot), so it never takes a turn from one that can. */
  ready?: boolean;
  draw(now: number, deltaSeconds: number): void;
};

/** One document scheduler for 2D composition and custom 3D avatar instances. */
export class MascotScheduler {
  private readonly views = new Set<ScheduledView>();
  private active = new Set<ScheduledView>();
  private raf = 0;
  private previousAt = 0;
  private disposed = false;
  private readonly tick = (now: number) => {
    this.raf = 0;
    if (this.disposed || document.hidden) return;
    const delta = this.previousAt ? Math.min((now - this.previousAt) / 1000, 0.1) : 0;
    this.previousAt = now;
    const active = [...this.views]
      .filter((view) => view.visible && view.live && !view.reducedMotion && view.ready !== false)
      .sort((a, b) => b.priority - a.priority || Number(this.active.has(b)) - Number(this.active.has(a)))
      .slice(0, 4);
    this.active = new Set(active);
    for (const view of active) {
      if (now - view.lastFrameAt < 1000 / 30) continue;
      // A view draws at most 30 times a second, so it advances by the time since its own last draw, not the last tick.
      const elapsed = view.lastFrameAt ? Math.min((now - view.lastFrameAt) / 1000, 0.1) : delta;
      view.lastFrameAt = now;
      try {
        view.draw(now, elapsed);
      } catch {
        view.live = false;
      }
    }
    if (active.length) this.raf = requestAnimationFrame(this.tick);
  };

  constructor() {
    document.addEventListener("visibilitychange", this.onVisibilityChange);
  }

  register(view: ScheduledView): () => void {
    this.views.add(view);
    this.schedule();
    return () => {
      this.views.delete(view);
      this.active.delete(view);
      if (!this.views.size && this.raf) cancelAnimationFrame(this.raf);
      if (!this.views.size) this.raf = 0;
    };
  }

  requestFrame(): void {
    this.schedule();
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    document.removeEventListener("visibilitychange", this.onVisibilityChange);
    this.views.clear();
    this.active.clear();
  }

  private readonly onVisibilityChange = () => {
    this.previousAt = 0;
    if (!document.hidden) this.schedule();
  };

  private schedule(): void {
    if (!this.disposed && !document.hidden && !this.raf && this.views.size) {
      this.raf = requestAnimationFrame(this.tick);
    }
  }
}

let sharedScheduler: MascotScheduler | null = null;
let schedulerUsers = 0;

export function acquireMascotScheduler(): { scheduler: MascotScheduler; release(): void } {
  sharedScheduler ??= new MascotScheduler();
  schedulerUsers += 1;
  let released = false;
  return {
    scheduler: sharedScheduler,
    release() {
      if (released) return;
      released = true;
      schedulerUsers -= 1;
      if (!schedulerUsers && sharedScheduler) {
        sharedScheduler.dispose();
        sharedScheduler = null;
      }
    },
  };
}
