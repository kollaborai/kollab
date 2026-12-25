// @vitest-environment jsdom
// #2161: when the app's background poll asks, and when it asks for new lists.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { startBackgroundPoll } from "../src/hooks/background-poll";

/** Each request: when it came, and whether it asked for new lists. The answer is what `answer` does. */
let asked: string[];
let answer: () => Promise<void>;
let signals: AbortSignal[];
let poll: ReturnType<typeof startBackgroundPoll>;
let start: number;

const page = (state: "visible" | "hidden") => {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
  document.dispatchEvent(new Event("visibilitychange"));
};
const pass = (seconds: number) => vi.advanceTimersByTimeAsync(seconds * 1000);
const down = () => Promise.reject(new Error("engine down"));

beforeEach(() => {
  vi.useFakeTimers();
  page("visible");
  [asked, signals, start, answer] = [[], [], Date.now(), async () => {}];
  poll = startBackgroundPoll((signal, fresh) => {
    signals.push(signal);
    asked.push(`${(Date.now() - start) / 1000}s${fresh ? " new" : ""}`);
    return answer();
  }, 3_000);
});
afterEach(() => {
  poll.stop();
  vi.useRealTimers();
});

it("asks a while after each answer", async () => {
  await pass(4);
  answer = () => new Promise((resolve) => void setTimeout(resolve, 2_000)); // a slow one
  await pass(8);

  expect(asked).toEqual(["3s", "6s", "11s"]);
});

it("waits longer after each failure, for half a minute at most, until an answer comes", async () => {
  answer = down;
  await pass(3 + 6 + 12 + 24 + 30);
  answer = async () => {};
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

it("asks for new lists at once when a person opens one, and once", async () => {
  await pass(4);
  poll.now();
  await pass(4);

  expect(asked).toEqual(["3s", "4s new", "7s"]);
});

it("asks for new lists right after a request that was on its way when the person opened one", async () => {
  answer = () => new Promise((resolve) => void setTimeout(resolve, 2_000));
  await pass(4);
  poll.now();
  await pass(5);

  expect(asked).toEqual(["3s", "5s new"]);
});

it("goes on asking for new lists until it has them", async () => {
  answer = down;
  poll.now();
  await pass(10);
  answer = async () => {};
  await pass(12);

  expect(asked).toEqual(["0s new", "6s new", "18s new", "21s"]);
});

it("ends with the page that started it", async () => {
  answer = () => new Promise((_, reject) => signals[0].addEventListener("abort", () => reject(signals[0].reason)));
  await pass(3);
  poll.stop();
  page("visible");
  poll.now();
  await pass(60);

  expect(asked).toEqual(["3s"]);
  expect(signals[0].aborted).toBe(true);
  expect(vi.getTimerCount()).toBe(0);
});
