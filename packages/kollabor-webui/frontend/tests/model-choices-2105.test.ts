import assert from "node:assert/strict";
import { afterEach, test, vi } from "vitest";
import type { EngineApi, ModelChoice } from "../src/api.ts";
import { POLL_MS, getModelChoices, loadModelChoices } from "../src/components/shell/model-choices.ts";

type Answer = {
  choices: ModelChoice[];
  discovery?: Record<string, { status: "ready" | "partial"; more?: boolean }>;
};

const row = (profile: string, model = ""): ModelChoice => ({ profile, provider: "acp", model, effort: "" });

function fakeApi(...answers: Answer[]) {
  const api = {
    listModelChoices: vi.fn(async () => answers[0]),
  } as unknown as EngineApi;
  return api;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("the first profile list arriving during the boot load keeps its answer and makes one request", async () => {
  vi.useFakeTimers();
  let answer!: (value: Answer) => void;
  const api = fakeApi({ choices: [row("p", "a")], discovery: { p: { status: "ready" } } });
  (api.listModelChoices as ReturnType<typeof vi.fn>).mockImplementationOnce(
    () => new Promise<Answer>((resolve) => (answer = resolve)),
  );

  const loading = loadModelChoices(api, { profiles: [] });
  const updated = loadModelChoices(api, {
    profiles: [{ name: "p", provider: "acp", choices_fingerprint: "initial" }],
  });
  answer({ choices: [row("p", "a")], discovery: { p: { status: "ready" } } });
  await vi.advanceTimersByTimeAsync(0);

  assert.deepEqual(getModelChoices(api).choices, [row("p", "a")]);
  assert.equal((api.listModelChoices as ReturnType<typeof vi.fn>).mock.calls.length, 1);
  await Promise.all([loading, updated]);
});

test("a hidden page pauses discovery polling until it becomes visible", async () => {
  vi.useFakeTimers();
  const page = new EventTarget();
  Object.defineProperty(page, "hidden", { configurable: true, value: true });
  vi.stubGlobal("document", page);
  const api = fakeApi(
    { choices: [row("p")], discovery: { p: { status: "partial", more: true } } },
    { choices: [row("p", "a")], discovery: { p: { status: "ready" } } },
  );
  (api.listModelChoices as ReturnType<typeof vi.fn>).mockImplementationOnce(async () => ({
    choices: [row("p")], discovery: { p: { status: "partial", more: true } },
  })).mockImplementationOnce(async () => ({
    choices: [row("p", "a")], discovery: { p: { status: "ready" } },
  }));
  const done = loadModelChoices(api);
  await vi.advanceTimersByTimeAsync(0);
  await vi.advanceTimersByTimeAsync(POLL_MS * 5);
  assert.equal((api.listModelChoices as ReturnType<typeof vi.fn>).mock.calls.length, 1);

  Object.defineProperty(page, "hidden", { configurable: true, value: false });
  page.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(POLL_MS);
  await done;

  assert.equal((api.listModelChoices as ReturnType<typeof vi.fn>).mock.calls.length, 2);
  assert.deepEqual(getModelChoices(api).choices, [row("p", "a")]);
});

test("an empty profile list still settles a successful first load", async () => {
  const api = fakeApi({ choices: [], discovery: {} });

  await loadModelChoices(api, { profiles: [] });

  assert.deepEqual(getModelChoices(api), {
    choices: [],
    discovering: [],
    incomplete: [],
    failed: false,
  });
});
