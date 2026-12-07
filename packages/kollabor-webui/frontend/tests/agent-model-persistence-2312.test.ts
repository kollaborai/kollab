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
