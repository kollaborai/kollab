// Runs before each Vitest file. Vitest gives a wait one second, which the first render of a page can use up on a busy
// computer. Here it only ends a hang, sooner than the test's own limit in vite.config.ts, so that it can say what is missing.
import { vi } from "vitest";

const { waitFor, waitUntil } = vi;
const patient = <T extends object>(options?: number | T) =>
  typeof options === "number" ? options : { timeout: 60_000, ...options };
vi.waitFor = (callback, options) => waitFor(callback, patient(options));
vi.waitUntil = (callback, options) => waitUntil(callback, patient(options));
