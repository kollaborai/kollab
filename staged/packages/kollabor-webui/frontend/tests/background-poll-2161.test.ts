// @vitest-environment jsdom
// #2161: when the app's background polls ask, and when they ask for new lists.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { startBackgroundPoll } from "../src/hooks/background-poll";

/** When the list was asked for, and whether for a new one. */
let asked: string[];
/** What the engine does with a request. */
let engine: (signal: AbortSignal) => Promise<void>;
let last: AbortSignal;
let poll: ReturnType<typeof startBackgroundPoll>;
let start: number;

const page = (state: "visible" | "hidden") => {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
  document.dispatchEvent(new Event("visibilitychange"));
};
const pass = (seconds: number) => vi.advanceTimersByTimeAsync(seconds * 1000);
const answers = async () => {};
const down = () => Promise.reject(new Error("engine down"));
/** An answer that takes `seconds`, unless the page gives up on it. */
const slow = (seconds: number) => (signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, seconds * 1000);
    signal.addEventListener("abort", () => (clearTimeout(timer), reject(signal.reason)));
  });

beforeEach(() => {
  vi.useFakeTimers();
  page("visible");
  [asked, start, engine] = [[], Date.now(), answers];
  poll = startBackgroundPoll((signal, fresh) => {
    last = signal;
    asked.push(`${(Date.now() - start) / 1000}s${fresh ? " new" : ""}`);
    return engine(signal);
  }, 3_000);
});
afterEach(() => {
  poll.stop();
  vi.useRealTimers();
});

it("asks a while after each answer", async () => {
  await pass(4);
  engine = slow(2);
  await pass(8);

  expect(asked).toEqual(["3s", "6s", "11s"]);
});

it("waits longer after each failure, for half a minute at most, until an answer comes", async () => {
  engine = down;
  await pass(3 + 6 + 12 + 24 + 30);
  engine = answers;
  await pass(30 + 3);

  expect(asked).toEqual(["3s", "9s", "21s", "45s", "75s", "105s", "108s"]);
});

it("asks nothing for a page that nobody sees, and at once when it shows again", async () => {
  page("hidden");
  await pass(60);
  expect(asked).toEqual([]);

  page("visible");
  await pass(0);
  expect(asked).toEqual(["60s"]);
});

it("asks for a new list at once when a person opens one, and once", async () => {
  await pass(4);
  poll.now();
  await pass(4);

  expect(asked).toEqual(["3s", "4s new", "7s"]);
});

it("asks for a new list at once also while an answer is on its way", async () => {
  engine = slow(3600);
  await pass(4);
  const before = last;
  engine = answers;
  poll.now();
  await pass(4);

  expect(before.aborted).toBe(true); // an old answer cannot come in after the new one
  expect(asked).toEqual(["3s", "4s new", "7s"]);
});

it("waits for no request that goes on after it was given up", async () => {
  engine = () => new Promise(() => {}); // such as one that renews the page's sign-in first
  await pass(4);
  engine = answers;
  poll.now();
  await pass(4);

  expect(asked).toEqual(["3s", "4s new", "7s"]);
});

it("goes on asking for a new list until it has one", async () => {
  engine = down;
  poll.now();
  await pass(10);
  engine = answers;
  await pass(12);

  expect(asked).toEqual(["0s new", "6s new", "18s new", "21s"]);
});

it("drops an answer that is on its way when a person got a newer list in between", async () => {
  engine = slow(2);
  await pass(4);
  const before = last;
  engine = answers;
  poll.drop();
  await pass(1);

  expect(before.aborted).toBe(true);
  expect(asked).toEqual(["3s", "4s"]);

  poll.drop(); // nothing is on its way now, so there is nothing to ask again
  await pass(1);
  expect(asked).toEqual(["3s", "4s"]);
});

it("ends with the page that started it", async () => {
  engine = slow(3600);
  await pass(3);
  poll.stop();
  page("visible");
  poll.now();
  await pass(60);

  expect(last.aborted).toBe(true);
  expect(asked).toEqual(["3s"]);
  expect(vi.getTimerCount()).toBe(0);
});
