import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");

const shellPath = existsSync(path.join(root, "components/shell/SettingsShell.tsx"))
  ? "components/shell/SettingsShell.tsx"
  : "components/panels/SettingsShell.tsx";
const shell = read(shellPath);
const host = read("components/panels/PanelHost.tsx");
const model = read("components/panels/panel-model.ts");
const fields = read("components/panels/FieldRenderer.tsx");
const session = read("components/panels/SessionSettings.tsx");

describe("Settings shell (#1676)", () => {
  it("shows app areas in an icon menu instead of a tab row", () => {
    expect(host).toMatch(/SettingsShell\s+areas=\{appAreas\}/);
    expect(shellPath).toBe("components/shell/SettingsShell.tsx");
    expect(shell).toMatch(/aria-label="Settings areas"/);
    expect(model).toMatch(/icon:\s*"[\w-]+"/);
    expect(host).toMatch(/SETTINGS_ICONS/);
    expect(host).not.toMatch(/<TabsList[\s\S]*?aria-label="Settings sections"/);
  });

  it("shows Setup step one providers as choices rather than a select", () => {
    expect(fields).toMatch(/longChoices/);
    expect(fields).toMatch(/ProviderMark/);
    expect(fields).toMatch(/aria-pressed=\{selected\(option\)\}/);
    const providerChoices = fields.match(/options\.length <= 12 && longChoices[\s\S]*?\) : options\.length <= 12/)?.[0] ?? "";
    expect(providerChoices).toContain("ProviderMark");
    expect(providerChoices).not.toMatch(/<SelectTrigger/);
  });

  it("offers session profiles as one-tap choices rather than a dropdown", () => {
    expect(session).toMatch(/aria-label="Session profile"/);
    expect(session).toMatch(/aria-pressed=\{editProfile === profile\.name\}/);
    expect(session).not.toMatch(/<SelectTrigger/);
  });
});
