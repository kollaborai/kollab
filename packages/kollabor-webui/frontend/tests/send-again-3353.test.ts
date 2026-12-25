// #3353: the chat says "Add or fix one in Providers, then send your message again." The message sent again has to be
// answered in that same chat, whether the provider was added or the chat's own one was fixed.
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, type EngineApi, type Profile, type Session } from "../src/api";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import { takeReadyProvider } from "../src/components/shell/model-choice";

const ENGINE_ERROR =
  "Provider for profile 'default' is unavailable. Check the profile configuration and run /setup to reinitialize it.";

vi.setConfig({ testTimeout: 60_000 }); // it only ends a hang, as the limits below
const inTime = { timeout: 50_000 };

const stores: LiveChatStore[] = [];
afterEach(() => {
  for (const store of stores.splice(0)) store.dispose();
});

const row = (id: string, kind: ChatRow["kind"], status: string, text: string): ChatRow => ({
  id, seq: 1, kind, role: kind === "input" ? "user" : "assistant", turn_id: "turn-1", status,
  parts: [{ type: "text", text }], created_at: "2026-12-24T00:00:00Z",
});

/** A chat that shows `rows`. `calls` is what reached the engine, in order; a call to `beforeResend` counts too. `sent` holds the messages' ids. */
async function chat(rows: ChatRow[], beforeResend: (signal: AbortSignal) => Promise<void> = async () => {}, resendWaitMs?: number) {
  const calls: string[] = [];
  const sent: string[] = [];
  let emit: ((event: unknown) => void) | undefined;
  const transport = {
    request: vi.fn(async (path: string, init: RequestInit) => {
      calls.push(path);
      sent.push(JSON.parse(String(init.body)).id);
      return new Response(null, { status: 202 });
    }),
    streamChatEvents: (_id: string, _cursor: unknown, signal?: AbortSignal, onEvent?: (event: unknown) => void, onOpen?: () => void) =>
      new Promise<void>((_resolve, reject) => {
        emit = onEvent;
        onOpen?.();
        signal?.addEventListener("abort", () => reject(new Error("closed")));
      }),
  } as unknown as ChatTransport;
  const store = new LiveChatStore(transport, "s1", {
    retryBaseMs: 0,
    resendWaitMs,
    beforeResend: async (signal) => {
      calls.push("beforeResend");
      await beforeResend(signal);
    },
  });
  stores.push(store);
  store.start();
  await vi.waitFor(() => expect(emit).toBeDefined(), inTime);
  emit?.({
    seq: 1, conversation_uid: "conv-1", generation: "daemon-1", type: "snapshot",
    data: { rows, next_seq: 2, older: null, turns: [], inputs: [] },
  });
  await vi.waitFor(() => expect(store.getSnapshot().rows).toHaveLength(rows.length), inTime);
  return { store, calls, sent };
}

const failed = [row("in-1", "input", "complete", "hello"), row("out-1", "reply", "failed", ENGINE_ERROR)];

describe("a message sent again", () => {
  it("moves the chat to a provider that can answer before it goes out", async () => {
    const { store, calls } = await chat(failed);
    await store.send({ id: "in-2", text: "hello again" });
    expect(calls).toEqual(["beforeResend", "/sessions/s1/inputs"]);
  });

  it("shows at once, while the chat is still being moved", async () => {
    let moved = () => {};
    const { store, calls } = await chat(failed, () => new Promise<void>((resolve) => { moved = resolve; }));
    const sent = store.send({ id: "in-2", text: "hello again" });
    await vi.waitFor(() => expect(calls).toEqual(["beforeResend"]), inTime);
    expect(store.getSnapshot().rows.at(-1)).toMatchObject({ id: "in-2", status: "pending" });
    moved();
    await sent;
    expect(calls).toEqual(["beforeResend", "/sessions/s1/inputs"]);
  });

  it("still goes out when the chat could not be moved", async () => {
    const { store, calls } = await chat(failed, async () => { throw new Error("engine down"); });
    await store.send({ id: "in-2", text: "hello again" });
    expect(calls).toEqual(["beforeResend", "/sessions/s1/inputs"]);
  });

  it("still goes out when the engine never says whether the chat was moved", async () => {
    let waiting: AbortSignal | undefined;
    const { store, calls } = await chat(failed, (signal) => {
      waiting = signal;
      return new Promise<void>(() => {});
    }, 1);
    await store.send({ id: "in-2", text: "hello again" });
    expect(calls).toEqual(["beforeResend", "/sessions/s1/inputs"]);
    expect(waiting?.aborted).toBe(true);
  });

  it("waits once for two messages, and sends them in their order", async () => {
    const moved: (() => void)[] = [];
    const { store, calls, sent } = await chat(failed, () => new Promise<void>((resolve) => { moved.push(resolve); }));
    const both = [store.send({ id: "in-2", text: "first" }), store.send({ id: "in-3", text: "second" })];
    await vi.waitFor(() => expect(moved.length).toBeGreaterThan(0), inTime);
    moved.at(-1)!(); // the last wait ends first: if it were the second message's own, that one would overtake
    await vi.waitFor(() => expect(sent.length).toBeGreaterThan(0), inTime);
    for (const done of moved) done();
    await Promise.all(both);
    expect(sent).toEqual(["in-2", "in-3"]);
    expect(calls).toEqual(["beforeResend", "/sessions/s1/inputs", "/sessions/s1/inputs"]);
  });

  it("leaves the chat alone while the message sent again waits for its answer", async () => {
    const { store, calls } = await chat([...failed, row("in-2", "input", "complete", "hello again")]);
    await store.send({ id: "in-3", text: "and one more" });
    expect(calls).toEqual(["/sessions/s1/inputs"]);
  });

  it("leaves a chat that can answer, or failed for another reason, on its model", async () => {
    for (const last of [row("out-1", "reply", "complete", "Hi."), row("out-1", "reply", "failed", "Rate limit reached.")]) {
      const { store, calls } = await chat([failed[0], last]);
      await store.send({ id: "in-2", text: "next" });
      expect(calls).toEqual(["/sessions/s1/inputs"]);
    }
    const answeredSince = await chat([...failed, row("in-2", "input", "complete", "again"), row("out-2", "reply", "complete", "Hi.")]);
    await answeredSince.store.send({ id: "in-3", text: "next" });
    expect(answeredSince.calls).toEqual(["/sessions/s1/inputs"]);
  });
});

const NO_KEY: Profile = { name: "default", provider: "auto", effort_provider: "auto", ready: false };
const SERVER: Profile = { name: "My Server", provider: "custom", base_url: "http://localhost:1234/v1", ready: true };
const DEFAULT_JOB = { name: "echo", profile: "My Server", provider: "custom", model: "echo-1", effort: "" };

/** An engine with one chat. `refuses` names the profiles its agent cannot switch to. */
function engine(session: Partial<Session>, listed: { profiles: Profile[]; active?: string; default_loadout?: typeof DEFAULT_JOB | null }, refuses: string[] = []) {
  const record = { session_id: "s1", workspace: "/work", ...session } as Session;
  const setSessionProfile = vi.fn(async (_id: string, name: string, model?: string, effort?: string) => {
    if (refuses.includes(name)) throw new ApiError("provider activation failed; previous profile was restored", 400, null);
    return { ...record, profile: name, model, effort } as Session;
  });
  const listProfiles = vi.fn(async () => listed);
  const api = { getSession: vi.fn(async () => record), listProfiles, setSessionProfile } as unknown as EngineApi;
  return { api, listProfiles, setSessionProfile };
}

describe("takeReadyProvider", () => {
  it("takes the Default of the chat's folder after the first provider is added", async () => {
    const { api, listProfiles, setSessionProfile } = engine({ profile: "default" }, { profiles: [NO_KEY, SERVER], active: "default", default_loadout: DEFAULT_JOB });
    await takeReadyProvider(api, "s1");
    expect(listProfiles).toHaveBeenCalledWith("/work", "");
    // The last argument: not a model the person picked, so it is not kept as the agent's own.
    expect(setSessionProfile.mock.calls).toEqual([["s1", "My Server", "echo-1", "", false]]);
  });

  it("puts the chat back on its own provider once that one is fixed", async () => {
    const fixed: Profile = { name: "work", provider: "openai", ready: true };
    const { api, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt", effort: "high" }, { profiles: [fixed, SERVER], default_loadout: DEFAULT_JOB });
    await takeReadyProvider(api, "s1");
    // Without a model: the agent keeps one that was chosen for this chat, and else takes the one saved since.
    expect(setSessionProfile.mock.calls).toEqual([["s1", "work", undefined, "", false]]);
  });

  it("counts a model that only the chat has, when its provider is saved without one", async () => {
    const saved: Profile = { name: "work", provider: "openai", model: "", ready: true };
    const own = { profile: "work", provider: "openai" };
    for (const [model, tried] of [["gpt", ["work"]], ["", ["My Server"]]] as const) {
      const { api, setSessionProfile } = engine({ ...own, model }, { profiles: [saved, SERVER], default_loadout: DEFAULT_JOB });
      await takeReadyProvider(api, "s1");
      expect(setSessionProfile.mock.calls.map((call) => call[1])).toEqual(tried);
    }
  });

  it("asks for nothing more when the chat itself could only be read too late", async () => {
    const { api, listProfiles } = engine({ profile: "work", provider: "openai" }, { profiles: [SERVER] });
    await takeReadyProvider(api, "s1", AbortSignal.abort());
    expect(listProfiles).not.toHaveBeenCalled();
  });

  it.each([
    { model: "gpt-env", model_override_env: "KOLLAB_WORK_MODEL" },
    { effort: "low", effort_override_env: "KOLLAB_WORK_EFFORT" },
  ])("stays on its own fixed provider when the environment sets the model or effort (%o)", async (runs) => {
    const fixed: Profile = { name: "work", provider: "openai", ready: true };
    const own = { profile: "work", provider: "openai", model: "gpt", effort: "high" };
    const { api, setSessionProfile } = engine(own, { profiles: [fixed, SERVER], default_loadout: DEFAULT_JOB });
    setSessionProfile.mockResolvedValueOnce({ session_id: "s1", ...own, ...runs } as Session);
    await takeReadyProvider(api, "s1");
    expect(setSessionProfile.mock.calls.map((call) => call[1])).toEqual(["work"]);
  });

  it.each([new ApiError("daemon unreachable: timed out", 502, null), new TypeError("Failed to fetch")])(
    "stays on its own fixed provider when the answer to the switch is lost (%s)",
    async (lost) => {
      const fixed: Profile = { name: "work", provider: "openai", ready: true };
      const { api, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt" }, { profiles: [fixed, SERVER], default_loadout: DEFAULT_JOB });
      setSessionProfile.mockRejectedValueOnce(lost); // it may have applied
      await takeReadyProvider(api, "s1");
      expect(setSessionProfile.mock.calls.map((call) => call[1])).toEqual(["work"]);
    },
  );

  it("takes the Default when the chat's own provider still refuses", async () => {
    const own: Profile = { name: "work", provider: "openai", ready: true };
    const { api, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt" }, { profiles: [own, SERVER], default_loadout: DEFAULT_JOB }, ["work"]);
    await takeReadyProvider(api, "s1");
    expect(setSessionProfile.mock.calls.map((call) => call[1])).toEqual(["work", "My Server"]);
  });

  it("switches to nothing more once the message went out without it", async () => {
    const own: Profile = { name: "work", provider: "openai", ready: true };
    const { api, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt" }, { profiles: [own, SERVER], default_loadout: DEFAULT_JOB });
    const wait = new AbortController();
    setSessionProfile.mockImplementationOnce(async () => {
      wait.abort();
      throw new ApiError("provider activation failed; previous profile was restored", 400, null);
    });
    await takeReadyProvider(api, "s1", wait.signal);
    expect(setSessionProfile.mock.calls.map((call) => call[1])).toEqual(["work"]);
  });

  it("picks no model on a harness that came up after the message went out", async () => {
    const harness: Profile = { name: "work", provider: "acp", ready: true };
    const asDefault = { name: "work", profile: "work", provider: "acp", model: "opus", effort: "high" };
    const { api, setSessionProfile } = engine({ profile: "default" }, { profiles: [NO_KEY, harness], default_loadout: asDefault });
    const panelAction = vi.fn(async () => ({ ok: true }));
    Object.assign(api, { panelAction });
    const wait = new AbortController();
    setSessionProfile.mockImplementationOnce(async () => {
      wait.abort();
      return { session_id: "s1", profile: "work", provider: "acp" } as Session;
    });
    await takeReadyProvider(api, "s1", wait.signal);
    expect(setSessionProfile).toHaveBeenCalledTimes(1);
    expect(panelAction).not.toHaveBeenCalled();
  });

  it("starts the harness that the chat's own provider was saved as since", async () => {
    const harness: Profile = { name: "work", provider: "acp", ready: true };
    const asDefault = { name: "work", profile: "work", provider: "acp", model: "", effort: "" };
    const { api, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt" }, { profiles: [harness], default_loadout: asDefault });
    await takeReadyProvider(api, "s1");
    expect(setSessionProfile.mock.calls).toEqual([["s1", "work", undefined, undefined, false]]);
  });

  it("leaves the chat on a provider that was picked while it looked for one", async () => {
    const own: Profile = { name: "work", provider: "openai", ready: true };
    const listed = { profiles: [own, SERVER], default_loadout: null };
    const { api, listProfiles, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt" }, listed);
    listProfiles.mockImplementationOnce(async () => {
      const picked = { session_id: "s1", workspace: "/work", profile: "My Server", provider: "custom", model: "echo-1" } as Session;
      vi.mocked(api.getSession).mockResolvedValue(picked);
      return listed;
    });
    await takeReadyProvider(api, "s1");
    expect(setSessionProfile).not.toHaveBeenCalled();
  });

  it("leaves the chat on a provider that was picked while its own one was refused", async () => {
    const own: Profile = { name: "work", provider: "openai", ready: true };
    const other: Profile = { name: "other", provider: "custom", base_url: "http://localhost:4321/v1", ready: true };
    const { api, setSessionProfile } = engine({ profile: "work", provider: "openai", model: "gpt" }, { profiles: [own, other, SERVER], default_loadout: DEFAULT_JOB });
    setSessionProfile.mockImplementationOnce(async () => {
      vi.mocked(api.getSession).mockResolvedValue({ session_id: "s1", workspace: "/work", profile: "other", provider: "custom", model: "m" } as Session);
      throw new ApiError("provider activation failed; previous profile was restored", 400, null);
    });
    await takeReadyProvider(api, "s1");
    expect(setSessionProfile.mock.calls.map((call) => call[1])).toEqual(["work"]);
  });

  it("changes nothing while no provider can answer", async () => {
    const { api, setSessionProfile } = engine({ profile: "default" }, { profiles: [NO_KEY], active: "default", default_loadout: null });
    await takeReadyProvider(api, "s1");
    expect(setSessionProfile).not.toHaveBeenCalled();
  });

  it("asks the agent's own computer for its providers", async () => {
    const { api, listProfiles } = engine({ profile: "default", device: "laptop" }, { profiles: [NO_KEY] });
    await takeReadyProvider(api, "s1");
    expect(listProfiles).toHaveBeenCalledWith("/work", "s1");
  });
});

it("every chat the page opens moves this way", () => {
  // App.tsx is not unit-tested, so this reads its source.
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  expect(app).toMatch(/new LiveChatStore\(engine, sessionId, \{[^}]*beforeResend: \(signal\) => takeReadyProvider\(engine, sessionId, signal\)/);
});
