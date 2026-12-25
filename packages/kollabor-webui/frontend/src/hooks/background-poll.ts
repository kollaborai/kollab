/**
 * The app's background poll. `ask` runs `every` ms after its last answer, later after each failure, and not while nobody sees
 * the page. `now` is for a person who opens a list: `ask` runs at once with `fresh`, and again so until it succeeds (#2161).
 */
export function startBackgroundPoll(ask: (signal: AbortSignal, fresh: boolean) => Promise<void>, every: number) {
  const controller = new AbortController();
  const { signal } = controller;
  let fresh = false;
  let wake = () => {};
  /** Ends after `ms`, or without `ms` only when it is woken. */
  const wait = (ms?: number) =>
    new Promise<void>((resolve) => {
      const timer = ms === undefined ? undefined : setTimeout(resolve, ms);
      wake = () => {
        clearTimeout(timer);
        resolve();
      };
    });
  const hidden = () => document.visibilityState === "hidden";
  const onVisibility = () => void (hidden() || wake());
  document.addEventListener("visibilitychange", onVisibility);

  void (async () => {
    let delay = every;
    await wait(delay);
    while (!signal.aborted) {
      if (hidden()) {
        await wait();
        continue;
      }
      const forNew: boolean = fresh;
      fresh = false;
      try {
        await ask(signal, forNew);
        delay = every;
        if (fresh) continue; // a list was opened meanwhile
      } catch {
        // What is on screen stays while the engine does not answer; the longer waits avoid storms.
        fresh ||= forNew;
        delay = Math.min(delay * 2, 30_000);
      }
      if (!signal.aborted) await wait(delay);
    }
  })();

  return {
    now: () => {
      fresh = true;
      wake();
    },
    stop: () => {
      controller.abort();
      wake();
      document.removeEventListener("visibilitychange", onVisibility);
    },
  };
}
