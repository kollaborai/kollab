type Waiter = {
  priority: number;
  order: number;
  signal?: AbortSignal;
  resolve: (release: (() => void) | null) => void;
  abort?: () => void;
};

/** Priority-ordered, cancellable lease pool for scarce live mascot model slots. */
export class LiveSlotBudget {
  private occupied = 0;
  private order = 0;
  private readonly waiters: Waiter[] = [];
  private readonly capacity: number;

  constructor(capacity: number) {
    this.capacity = capacity;
    if (!Number.isInteger(capacity) || capacity < 1) throw new RangeError("Live slot capacity must be positive");
  }

  acquire(priority = 0, signal?: AbortSignal): Promise<(() => void) | null> {
    if (signal?.aborted) return Promise.resolve(null);
    if (this.occupied < this.capacity && this.waiters.length === 0) {
      this.occupied += 1;
      return Promise.resolve(this.releaseHandle());
    }
    return new Promise((resolve) => {
      const waiter: Waiter = { priority, order: this.order++, signal, resolve };
      waiter.abort = () => {
        const index = this.waiters.indexOf(waiter);
        if (index >= 0) this.waiters.splice(index, 1);
        resolve(null);
      };
      signal?.addEventListener("abort", waiter.abort, { once: true });
      this.waiters.push(waiter);
      this.sortWaiters();
    });
  }

  private releaseHandle(): () => void {
    let released = false;
    return () => {
      if (released) return;
      released = true;
      this.occupied -= 1;
      this.sortWaiters();
      while (this.occupied < this.capacity && this.waiters.length) {
        const waiter = this.waiters.shift()!;
        waiter.signal?.removeEventListener("abort", waiter.abort!);
        if (waiter.signal?.aborted) {
          waiter.resolve(null);
          continue;
        }
        this.occupied += 1;
        waiter.resolve(this.releaseHandle());
      }
    };
  }

  private sortWaiters(): void {
    this.waiters.sort((a, b) => b.priority - a.priority || a.order - b.order);
  }
}
