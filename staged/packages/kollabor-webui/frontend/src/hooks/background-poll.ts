/**
 * Reads a list in the background: `every` ms after the last answer, later after each failure, and not while nobody sees the
 * page. `now` is for a person who opens that list: an answer that is on its way is dropped, and the list is read at once with
 * `fresh`, and again so until it is there (#2161).
 */
export function startBackgroundPoll(read: (signal: AbortSignal, fresh: boolean) => Promise<void>, every: number) {
  let stopped = false;
  let fresh = false;
  let request = new AbortController();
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
    while (!stopped) {
      if (hidden()) {
        await wait();
        continue;
      }
      request = new AbortController();
      const { signal } = request;
      const answered = await new Promise<boolean>((resolve) => {
        read(signal, fresh).then(() => resolve(true), () => resolve(false));
        signal.addEventListener("abort", () => resolve(false)); // also when a part of `read` goes on
      });
      if (signal.aborted) continue;
      if (answered) fresh = false;
      // What is on screen stays while the engine does not answer; the longer waits avoid storms.
      delay = answered ? every : Math.min(delay * 2, 30_000);
      await wait(delay);
    }
  })();

  const again = () => {
    request.abort();
    wake();
  };
  return {
    /** For a list that came another way: an answer that is on its way can be older, so it is asked for once more. */
    drop: () => request.abort(),
    now: () => {
      fresh = true;
      again();
    },
    stop: () => {
      stopped = true;
      again();
      document.removeEventListener("visibilitychange", onVisibility);
    },
  };
}
