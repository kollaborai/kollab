// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import type { SlashCommand } from "@/api";
import { commandSecondary, webPaletteCommands } from "@/components/assistant-ui/command-surface";

// What the engine's command list returns: `surfaces` says where a command works, `screen` names its screen.
const list: SlashCommand[] = [
  { name: "providers", description: "Providers", panel: "providers", surfaces: "web", screen: "Settings › Providers" },
  { name: "agent", description: "Agents", aliases: ["ag"], panel: "agents", surfaces: "web", screen: "Agents" },
  { name: "help", description: "Help", surfaces: "both" },
  { name: "matrix", description: "Matrix rain", mode: "altview", surfaces: "terminal" },
  { name: "legacy", description: "From an older engine" },
];

describe("palette screen labels (#2676)", () => {
  it("a terminal-only command is absent from the web palette", () => {
    const names = webPaletteCommands(list).map((command) => command.name);
    expect(names).not.toContain("matrix");
    expect(names).toEqual(["providers", "agent", "help", "legacy"]);
  });

  it("a screen command shows its screen label where the alias text sits", () => {
    expect(commandSecondary(list[0]!)).toBe("Settings › Providers");
    expect(commandSecondary(list[1]!)).toBe("/ag · Agents");
  });

  it("a chat command shows only its aliases, or nothing", () => {
    expect(commandSecondary(list[2]!)).toBeUndefined();
    expect(commandSecondary({ name: "x", aliases: ["y"], surfaces: "both" })).toBe("/y");
  });
});
