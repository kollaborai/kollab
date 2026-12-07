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
    expect(app).toMatch(/pick\.restore\s*\?\s*\{ profile: "default"/);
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

describe("New Session keeps only a hand-picked model (#2312)", () => {
  it("passes whether the model was picked by hand as the remember flag, and shows a save warning", () => {
    expect(app).toContain("applyModelChoice(api, session, pick, pickedByHandRef.current)");
    expect(app).toContain("if (applied.pick_save_warning) setError(applied.pick_save_warning)");
  });
});
