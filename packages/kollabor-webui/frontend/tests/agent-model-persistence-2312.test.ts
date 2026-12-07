import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { describe, expect, it } from "vitest";

const here = path.dirname(fileURLToPath(import.meta.url));
const app = readFileSync(path.resolve(here, "../src/App.tsx"), "utf8");

describe("sidebar Start restores the agent's last model pick (#2312)", () => {
  it("starts an offline agent asking the engine to restore its pick, not on the form's pick", () => {
    expect(app).toMatch(/restore:\s*true/);
    expect(app).toContain("restore_pick: pick.restore || undefined");
    // a hand pick in the form is New Session's, never another agent's
    expect(app).toContain("startChoiceFor(folder, Boolean(pick.restore))");
    expect(app).toContain("!forOfflineAgent && pickedByHandRef.current");
  });

  it("shows the existing pick-failure notice when the pick could not be restored", () => {
    expect(app).toMatch(/session\.pick_restore\?\.error/);
    expect(app).toMatch(/setPickFailure\(\{\s*sessionId: session\.session_id/);
    expect(app).toContain("lost.profile");
  });

  it("shows a pick that applied but could not be saved", () => {
    expect(app).toContain("if (updated.pick_save_warning) setError(updated.pick_save_warning)");
  });
});

describe("which picks are kept for the agent (#2312)", async () => {
  const { applyModelChoice } = await import("../src/components/shell/model-choice");
  const session = { session_id: "s1", profile: "alpha", model: "m", effort: "" };
  const choice = { profile: "beta", provider: "custom", model: "m-two", effort: "high" };
  const api = () => {
    const calls: unknown[][] = [];
    const panels: unknown[][] = [];
    return {
      calls,
      panels,
      api: {
        setSessionProfile: async (...args: unknown[]) => (calls.push(args), { ...session, profile: "beta", model: "m-two", effort: "high" }),
        panelAction: async (...args: unknown[]) => (panels.push(args), { ok: true }),
        getSession: async () => ({ ...session, profile: "codex", model: "m-two", effort: "high" }),
      } as never,
    };
  };

  it("a user's own pick is kept: no flag is sent", async () => {
    const rig = api();
    await applyModelChoice(rig.api, session, choice);
    expect(rig.calls[0]).toEqual(["s1", "beta", "m-two", "high"]);
  });

  it("a default or a retry is not kept: the engine is told so", async () => {
    const rig = api();
    await applyModelChoice(rig.api, session, choice, false);
    expect(rig.calls[0]).toEqual(["s1", "beta", "m-two", "high", false]);
  });

  it("the same holds for a harness model pick", async () => {
    const rig = api();
    await applyModelChoice(rig.api, session, { ...choice, provider: "acp" }, false);
    expect(rig.panels[0][3]).toMatchObject({ model: "m-two", _remember: false });
  });

  it("a harness pick that applied but could not be kept shows its warning on the returned session", async () => {
    const rig = api();
    (rig.api as { panelAction: unknown }).panelAction = async () => ({ ok: true, pick_save_warning: "not kept" });
    const shown = await applyModelChoice(rig.api, session, { ...choice, provider: "acp" });
    expect(shown.pick_save_warning).toBe("not kept");
  });
});

describe("an agent that never ran starts on its folder's default (#2312, #957)", () => {
  it("applies the folder's default only when the engine restored no saved pick, and never keeps it", () => {
    expect(app).toContain("(start.model || start.effort) && !session.pick_restore");
    expect(app).toContain("const keptByHand = !pick.restore && pickedByHandRef.current");
    expect(app).toContain('profile: start.profile || "default"');
  });
});

describe("a chosen model rides on the start, so no turn precedes it (#2312)", () => {
  it("sends the model, effort and whether it was picked by hand with the create request", () => {
    expect(app).toContain("model: start.model || undefined");
    expect(app).toContain("effort: start.effort || undefined");
    expect(app).toContain("remember: keptByHand || undefined");
    expect(app).toContain("if (session.pick_save_warning) setError(session.pick_save_warning)");
  });
});

describe("Try Again keeps what the user picked (#2312)", () => {
  it("a failed hand pick keeps on retry; a failed restore does not", () => {
    expect(app).toContain("remember: keptByHand");
    expect(app).toMatch(/remember: keptByHand, \/\/ a saved pick is already the agent's own/);
    expect(app).toContain("applyModelChoice(api, session, failed.pick, failed.remember)");
  });
});

describe("a harness profile switch writes only a pick the user made (#2312)", async () => {
  const { applyModelChoice } = await import("../src/components/shell/model-choice");
  const session = { session_id: "s1", profile: "alpha", model: "m", effort: "" };
  const harness = { profile: "claude-code", provider: "acp", model: "opus-x", effort: "max" };
  const rig = () => {
    const calls: unknown[][] = [];
    return {
      calls,
      api: {
        setSessionProfile: async (...args: unknown[]) => (calls.push(args), session),
        panelAction: async () => ({ ok: true }),
        getSession: async () => session,
      } as never,
    };
  };

  it("a default, a Learn launch or a retry switches without recording an empty model", async () => {
    const r = rig();
    await applyModelChoice(r.api, session, harness, false);
    expect(r.calls[0]).toEqual(["s1", "claude-code", undefined, undefined, false]);
  });

  it("a user's pick is recorded by the model pick, not by the bare switch before it", async () => {
    const r = rig();
    await applyModelChoice(r.api, session, harness);
    expect(r.calls[0]).toEqual(["s1", "claude-code", undefined, undefined, false]);
  });

  it("a user's pick of a harness with no model named is the switch itself, so it is recorded", async () => {
    const r = rig();
    await applyModelChoice(r.api, session, { ...harness, model: "", effort: "" });
    expect(r.calls[0]).toEqual(["s1", "claude-code", undefined, undefined]);
  });
});

describe("New Session keeps only a hand-picked model (#2312)", () => {
  it("passes whether the model was picked by hand as the remember flag, and shows a save warning", () => {
    expect(app).toContain("applyModelChoice(api, session, pick, keptByHand)");
    expect(app).toContain("if (applied.pick_save_warning) setError(applied.pick_save_warning)");
  });
});
