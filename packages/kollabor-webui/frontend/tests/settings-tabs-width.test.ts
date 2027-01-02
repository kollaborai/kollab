import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/components/shell/SettingsShell.tsx"),
  "utf8",
);

describe("settings area menu layout", () => {
  it("uses a left menu and a separate mobile content screen", () => {
    expect(source).toContain('aria-label="Settings areas"');
    expect(source).toContain('grid-cols-[15rem_minmax(0,1fr)]');
    expect(source).toContain('back("Back to settings areas", () => setView("menu"))');
  });
});
