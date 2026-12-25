/**
 * The app's background poll: the chats and the agents, `every` ms after the last answer, later after each failure, and not
 * while nobody sees the page. `now` is for a person who opens a list of agents: what is on its way is dropped, and both are
 * read at once, the agents with `fresh`, and again so until they are there (#2161).
 */
export function startBackgroundPoll(
  readChats: (signal: AbortSignal) => Promise<void>,
  readAgents: (signal: AbortSignal, fresh: boolean) => Promise<void>,
  every: number,
) {
  let stopped = false;
  let fresh = false;
  let round = new AbortController();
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
  const works = (reading: Promise<void>) => reading.then(() => true, () => false);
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
      round = new AbortController();
      const { signal } = round;
      // Side by side: chats that take long, or never answer, keep no list of agents back.
      const agents = readAgents(signal, fresh).then(() => {
        if (!signal.aborted) fresh = false;
      });
      const answered = (await Promise.all([works(readChats(signal)), works(agents)])).every(Boolean);
      if (signal.aborted) continue;
      // What is on screen stays while the engine does not answer; the longer waits avoid storms.
      delay = answered ? every : Math.min(delay * 2, 30_000);
      await wait(delay);
    }
  })();

  const again = () => {
    round.abort();
    wake();
  };
  return {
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
