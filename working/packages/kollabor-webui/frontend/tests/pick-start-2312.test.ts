import { describe, expect, it } from "vitest";
import { ApiError } from "../src/api";
import { applyModelChoice } from "../src/components/shell/model-choice";
import { createRequestPick, createWithPick, needsFallbackApply, pickNotTaken, resolveStartChoice } from "../src/components/shell/pick-start";

const formPick = { profile: "alpha", provider: "custom", model: "m-hand", effort: "high" };
const folderDefault = { profile: "alpha", provider: "custom", model: "m-folder", effort: "" };

const choose = (over: Partial<Parameters<typeof resolveStartChoice>[0]> = {}) =>
  resolveStartChoice({
    shown: formPick,
    folder: "/work",
    startedFor: "/work",
    pickedByHand: false,
    forOfflineAgent: false,
    folderDefault: async () => folderDefault,
    ...over,
  });

describe("what a session starts on (#2312, #957)", () => {
  it("New Session starts on the form's pick when it shows this folder's default", async () => {
    expect(await choose()).toBe(formPick);
  });

  it("New Session starts on a model picked by hand, whatever folder it is for", async () => {
    expect(await choose({ pickedByHand: true, folder: "/elsewhere" })).toBe(formPick);
  });

  it("New Session asks for the folder's default when the form shows another folder's", async () => {
    expect(await choose({ folder: "/elsewhere" })).toBe(folderDefault);
  });

  it("an offline agent's Start with no saved pick starts on the folder's default, never the form's hand pick", async () => {
    expect(await choose({ forOfflineAgent: true, pickedByHand: true, startedFor: "/work" })).toBe(folderDefault);
    expect(await choose({ forOfflineAgent: true, pickedByHand: true, folder: "/elsewhere" })).toBe(folderDefault);
  });

  it("an offline agent's Start uses what the form already shows when that is this folder's default", async () => {
    expect(await choose({ forOfflineAgent: true })).toBe(formPick);
  });

  it("a folder default that cannot be read falls back to what the form shows", async () => {
    expect(await choose({ folder: "/elsewhere", folderDefault: async () => Promise.reject(new Error("offline")) })).toBe(formPick);
  });

  it("an offline agent's Start never borrows the form's hand pick when its folder default cannot be read", async () => {
    const unreadable = async () => Promise.reject(new Error("offline"));
    const start = await choose({ forOfflineAgent: true, pickedByHand: true, folder: "/elsewhere", folderDefault: unreadable });
    expect(start).toEqual({ profile: "", provider: "", model: "", effort: "" }); // the profile's own, as with no pick
    expect(createRequestPick(start, false)).toEqual({ model: undefined, effort: undefined, remember: undefined });
  });
});

describe("what rides on the create request (#2312)", () => {
  it("a hand pick is kept; a default is sent but never kept", () => {
    expect(createRequestPick(formPick, true)).toEqual({ model: "m-hand", effort: "high", remember: true });
    expect(createRequestPick(folderDefault, false)).toEqual({ model: "m-folder", effort: undefined, remember: undefined });
  });

  it("a start that carried a pick is not applied again once the engine read it back", () => {
    expect(needsFallbackApply(formPick, { pick_restore: { profile: "alpha", model: "m-hand", effort: "high" } })).toBe(false);
    expect(needsFallbackApply(formPick, {})).toBe(true);
    expect(needsFallbackApply({ ...formPick, model: "", effort: "" }, {})).toBe(false);
  });
});

describe("Try Again after a pick was not taken (#2312)", () => {
  const session = { profile: "alpha", provider: "custom", model: "m-default", effort: "" };
  const refused = (profile = "alpha") => ({ pick_restore: { profile, model: "m-hand", effort: "high", error: "alpha kept m-default." } });

  it("nothing is raised when the daemon took the pick", () => {
    expect(pickNotTaken({ ...session, pick_restore: { profile: "alpha", model: "m-hand", effort: "high" } }, true)).toBeNull();
  });

  it("a hand pick that failed is kept when Try Again applies it", async () => {
    const failed = pickNotTaken({ ...session, ...refused() }, true)!;
    expect(failed.pick).toEqual({ profile: "alpha", provider: "custom", model: "m-hand", effort: "high" });
    const calls: unknown[][] = [];
    const api = {
      setSessionProfile: async (...args: unknown[]) => (calls.push(args), { ...session, model: args[2] as string, effort: (args[3] as string) || "" }),
      getSession: async () => session,
    } as never;
    await applyModelChoice(api, { session_id: "s1", profile: "alpha" }, failed.pick, failed.remember);
    expect(calls[0]).toEqual(["s1", "alpha", "m-hand", "high"]); // no flag: the engine keeps it
  });

  it("a failed restore or default does not pin the agent when Try Again applies it", async () => {
    const failed = pickNotTaken({ ...session, ...refused() }, false)!;
    const calls: unknown[][] = [];
    const api = {
      setSessionProfile: async (...args: unknown[]) => (calls.push(args), { ...session, model: args[2] as string, effort: (args[3] as string) || "" }),
      getSession: async () => session,
    } as never;
    await applyModelChoice(api, { session_id: "s1", profile: "alpha" }, failed.pick, failed.remember);
    expect(calls[0]).toEqual(["s1", "alpha", "m-hand", "high", false]);
  });

  it("an unreadable store names no pick: Try Again re-applies what the chat runs", () => {
    const failed = pickNotTaken({ ...session, pick_restore: { profile: "", model: "", effort: "", error: "store unreadable" } }, false)!;
    expect(failed.pick).toEqual({ profile: "alpha", provider: "custom", model: "m-default", effort: "" });
  });
});

describe("a New Session start with a chosen model keeps an actionable failure (#2312)", () => {
  const made = { session_id: "s1" } as never;
  const body = { profile: "alpha", model: "m-hand", effort: "high", remember: true, identity: "lapis" };

  it("a start that works carries the pick and raises nothing", async () => {
    const seen: Record<string, unknown>[] = [];
    const out = await createWithPick(async (b) => (seen.push(b), made), body);
    expect(out).toEqual({ session: made });
    expect(seen).toEqual([body]);
  });

  const refused = (message = "daemon failed to start: model takes no reasoning effort") =>
    new ApiError(message, 503, { detail: message, pick_refused: true });

  it("a start the server says the pick broke is retried once on the profile's own and says why", async () => {
    const seen: Record<string, unknown>[] = [];
    const out = await createWithPick(async (b) => {
      seen.push(b);
      if (b.model) throw refused();
      return made;
    }, body);
    expect(out.session).toBe(made);
    expect(out.pickError).toContain("takes no reasoning effort");
    expect(seen).toHaveLength(2);
    expect(seen[1]).toEqual({ profile: "alpha", identity: "lapis" }); // no model, effort or remember
  });

  it("a saved-pick restore is never retried on a default", async () => {
    let calls = 0;
    await expect(
      createWithPick(async () => (calls++, Promise.reject(new Error("profile no longer exists"))), { ...body, restore_pick: true }),
    ).rejects.toThrow("profile no longer exists");
    expect(calls).toBe(1);
  });

  it.each([
    ["a plain error", () => new Error("hub identity in use")],
    ["a lost response", () => new TypeError("Failed to fetch")],
    ["a server error with no pick marker", () => new ApiError("daemon failed to start", 503, { detail: "daemon failed to start" })],
    ["a server error that denies the marker", () => new ApiError("boom", 500, { detail: "boom", pick_refused: false })],
  ])("%s is raised as it was and never retried, so no second agent can start", async (_n, make) => {
    let calls = 0;
    const err = make();
    await expect(createWithPick(async () => (calls++, Promise.reject(err)), body)).rejects.toBe(err);
    expect(calls).toBe(1);
  });

  it("a retry that fails too raises its own error, once", async () => {
    let calls = 0;
    await expect(
      createWithPick(async () => (calls++, Promise.reject(calls === 1 ? refused() : new Error("still down"))), body),
    ).rejects.toThrow("still down");
    expect(calls).toBe(2);
  });
});
