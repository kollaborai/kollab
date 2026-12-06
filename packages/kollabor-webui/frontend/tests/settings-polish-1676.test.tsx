import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { displayTitle } from "../src/components/panels/panel-model";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");

const picker = read("components/panels/PickerList.tsx");
const session = read("components/panels/SessionSettings.tsx");
const versions = read("components/panels/VersionsSection.tsx");
const shell = read("components/shell/SettingsShell.tsx");
const fields = read("components/panels/FieldRenderer.tsx");

describe("settings polish (#1676)", () => {
  it("formats custom provider action labels in title case", () => {
    expect(displayTitle("Remove Custom provider")).toBe("Remove Custom Provider");
    expect(displayTitle("Set as Default")).toBe("Set as Default");
    expect(picker).toMatch(/displayTitle\(rawLabel\)/);
  });

  it("uses the designed Versions label and effort placeholder style", () => {
    expect(versions).toMatch(/text-muted-foreground text-\[11px\] font-medium tracking-wider uppercase/);
    expect(versions).toMatch(/>VERSIONS<|>Versions<\/h4>/);
    expect(session).toContain('placeholder={session.effort || "Profile Default"}');
    expect(session).toMatch(/placeholder=\{session\.effort \|\| "Profile Default"\}[\s\S]{0,140}className="text-\[13px\]"/);
  });

  it("keeps ACP agent install commands on one ellipsized line with full text available", () => {
    expect(picker).toMatch(/row\.group === "ACP Agents"[\s\S]{0,500}text-ellipsis[\s\S]{0,250}title=\{row\.detail\}/);
  });

  it("shows the selected settings icon in the mobile page header", () => {
    const mobile = shell.slice(shell.indexOf("if (mobile)"), shell.indexOf('return <div className="grid'));
    expect(mobile).toMatch(/<h2[^>]*>\s*<CurrentIcon area=\{current\}\s*\/>\s*\{current\?\.label\}<\/h2>/);
  });

  it("uses searchable options for dropdowns with more than twelve choices", () => {
    expect(fields).toMatch(/function SearchableOptions\(/);
    expect(fields).toMatch(/role="listbox"/);
    expect(fields).toMatch(/role="option"/);
    expect(fields).toMatch(/options\.length > 12[\s\S]{0,300}<SearchableOptions/);
    expect(fields).not.toMatch(/<SelectTrigger/);
  });
});
