import { useEffect, useRef, useState } from "react";

interface SequentialPollOptions {
  active: boolean;
  /** `null` runs once on activation; a number repeats after each request settles. */
  intervalMs: number | null;
  poll: (signal: AbortSignal) => Promise<void>;
}

/** Run one abortable poll at a time while its owner and the browser document are active. */
export function useSequentialPoll({ active, intervalMs, poll }: SequentialPollOptions): void {
  const [visible, setVisible] = useState(() => typeof document === "undefined" || !document.hidden);
  const request = useRef<{ promise: Promise<void>; controller: AbortController } | null>(null);

  useEffect(() => {
    const updateVisibility = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", updateVisibility);
    return () => document.removeEventListener("visibilitychange", updateVisibility);
  }, []);

  useEffect(() => {
    if (!active || !visible) return;

    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const run = async () => {
      const current = request.current;
      if (current) await current.promise;
      if (stopped) return;

      const controller = new AbortController();
      const promise = poll(controller.signal).catch(() => {});
      request.current = { promise, controller };
      await promise;
      if (request.current?.promise === promise) request.current = null;
      if (!stopped && intervalMs !== null) timer = setTimeout(() => void run(), intervalMs);
    };

    void run();
    return () => {
      stopped = true;
      if (timer !== null) clearTimeout(timer);
      request.current?.controller.abort();
    };
  }, [active, intervalMs, poll, visible]);
}
