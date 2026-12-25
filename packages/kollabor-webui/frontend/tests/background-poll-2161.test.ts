// @vitest-environment jsdom
// #2161: when the app's background poll asks, and when it asks for new lists of agents.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { startBackgroundPoll } from "../src/hooks/background-poll";

/** When the agents were asked for, and whether for new lists. */
let asked: string[];
/** What the engine does with a request for the chats and with one for the agents. */
let chats: (signal: AbortSignal) => Promise<void>;
let agents: (signal: AbortSignal) => Promise<void>;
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
  [asked, start, chats, agents] = [[], Date.now(), answers, answers];
  poll = startBackgroundPoll(
    (signal) => chats((last = signal)),
    (signal, fresh) => {
      if (!signal.aborted) asked.push(`${(Date.now() - start) / 1000}s${fresh ? " new" : ""}`);
      return agents(signal);
    },
    3_000,
  );
});
afterEach(() => {
  poll.stop();
  vi.useRealTimers();
});

it("asks a while after each answer", async () => {
  await pass(4);
  chats = slow(1);
  agents = slow(2);
  await pass(8);

  expect(asked).toEqual(["3s", "6s", "11s"]);
});

it.each(["chats", "agents"])("waits longer after each failure of the %s, for half a minute at most", async (what) => {
  if (what === "chats") chats = down;
  else agents = down;
  await pass(3 + 6 + 12 + 24 + 30);
  [chats, agents] = [answers, answers];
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

it.each(["chats", "agents"])("asks for new lists at once also while an answer about the %s is on its way", async (what) => {
  if (what === "chats") chats = slow(3600);
  else agents = slow(3600);
  await pass(4);
  const before = last;
  [chats, agents] = [answers, answers];
  poll.now();
  await pass(4);

  expect(before.aborted).toBe(true); // an old answer cannot come in after the new one
  expect(asked).toEqual([...(what === "chats" ? [] : ["3s"]), "4s new", "7s"]);
});

it("asks for new lists of agents also when no answer about the chats comes, and once", async () => {
  chats = slow(3600);
  await pass(4);
  poll.now();
  await pass(4);

  expect(asked).toEqual(["3s", "4s new"]);

  // They are there. The next round, after the chats' request was given up, wants no new ones.
  page("hidden");
  chats = down;
  await pass(3600);
  page("visible");
  await pass(0);
  expect(asked.slice(2)).toEqual(["3608s"]);
});

it("goes on asking for new lists until it has them", async () => {
  agents = down;
  poll.now();
  await pass(10);
  agents = answers;
  await pass(12);

  expect(asked).toEqual(["0s new", "6s new", "18s new", "21s"]);
});

it("does not ask again for new lists that it has, also when the chats cannot be read", async () => {
  chats = down;
  poll.now();
  await pass(10);

  expect(asked).toEqual(["0s new", "6s"]);
});

it("ends with the page that started it", async () => {
  chats = slow(3600);
  await pass(3);
  poll.stop();
  page("visible");
  poll.now();
  await pass(60);

  expect(last.aborted).toBe(true);
  expect(asked).toEqual([]);
  expect(vi.getTimerCount()).toBe(0);
});
