import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { hostTooOldMessage } from "../src/phonelink/version-gate";

const loader = readFileSync(new URL("../src/phonelink/loader/main.ts", import.meta.url), "utf8");

describe("old computer update screen (#3413)", () => {
  it.each(["0.30.0", "unknown"])("offers the computer update button for %s", (version) => {
    const message = hostTooOldMessage(version);
    expect(message).toContain("Open Kollab on your computer and press Update Now, then try again.");
    expect(message).not.toMatch(/\/upgrade|command/i);
  });

  it("offers retry without a command on the old computer screen", () => {
    const branch = loader.match(/if \(gate\.outcome === "host-too-old"\) \{([\s\S]*?)\n        \} else/);
    expect(branch).not.toBeNull();
    expect(branch![1]).toContain("retry: true");
    expect(branch![1]).not.toMatch(/command|\/upgrade/i);
    expect(loader).not.toContain("Copy Command");
  });
});
