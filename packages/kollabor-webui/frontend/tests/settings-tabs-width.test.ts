import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// Settings areas use a vertical menu instead of a horizontal tab strip.
const source = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/proto/SettingsShell.tsx"),
  "utf8",
);

describe("settings area menu layout", () => {
  it("uses a vertical, scrollable menu with a filled active row", () => {
    expect(source).toContain('aria-label="Settings areas"');
    // The menu sits in a full-height sidebar that scrolls on its own.
    expect(source).toContain("flex min-h-0 flex-col overflow-y-auto bg-sidebar");
    expect(source).toContain('aria-current={active ? "page" : undefined}');
    expect(source).toContain("bg-white/[0.1] font-medium text-foreground");
  });

  it("shows the mobile back button and current area title", () => {
    expect(source).toContain("Back to settings areas");
    expect(source).toContain("{current.label}");
  });
});
