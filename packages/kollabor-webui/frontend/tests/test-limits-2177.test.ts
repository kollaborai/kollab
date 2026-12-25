// A busy computer needs seconds for the first render of a page. A limit on a test or on a wait is there to end a hang,
// not to measure that (#2177, #2178, #2821, #2871).
import { expect, it, vi } from "vitest";
import { patient } from "./patient-waits";

it("a wait gets a minute unless it asks for something else", () => {
  const asked: unknown[] = [];
  const wait = patient((_: () => boolean, options?: number | object) => asked.push(options));
  for (const options of [undefined, { interval: 5 }, { timeout: 20 }, 20]) wait(() => true, options);
  expect(asked).toEqual([{ timeout: 60_000 }, { timeout: 60_000, interval: 5 }, { timeout: 20 }, 20]);
});

it("the waits of every test file are such waits", () => {
  for (const wait of [vi.waitFor, vi.waitUntil]) expect(String(wait)).toBe(String(patient(wait)));
});

it("a wait can still ask for a shorter limit", async () => {
  await expect(vi.waitFor(() => expect("late").toBe("here"), { timeout: 20 })).rejects.toThrow("late");
  await expect(vi.waitUntil(() => false, 20)).rejects.toThrow("Timed out");
});

it("a test outlasts its longest wait, so that a wait that fails can say why", ({ task }) => {
  expect(task.timeout).toBeGreaterThan(60_000);
});
