import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");
const appSidebar = read("components/shell/AppSidebar.tsx");
const permissionTool = read("components/PermissionTool.tsx");
const sidebar = read("components/ui/sidebar.tsx");
const thread = read("components/assistant-ui/thread.tsx");
const timing = read("components/assistant-ui/message-timing.tsx");
const tooltipButton = read("components/assistant-ui/tooltip-icon-button.tsx");

describe("chat thread touch targets (#1418)", () => {
  it("enlarges shared icon buttons for code copy, message actions and scroll", () => {
    expect(tooltipButton).toContain("pointer-coarse:size-11");
    expect(thread).toContain('tooltip="Copy"');
    expect(thread).toContain('tooltip="More"');
    expect(thread).toContain('tooltip="Scroll to Bottom"');
  });

  it("keeps the sidebar toggle and Session Options target at least 44px", () => {
    expect(sidebar).toMatch(/className=\{cn\("size-7[^\"]*pointer-coarse:size-11/);
    const sessionOptions = /data-testid="new-session-options"[\s\S]{0,180}?className="([^"]+)"/.exec(appSidebar);
    expect(sessionOptions?.[1]).toContain("pointer-coarse:size-11");
  });

  it("keeps permission decisions at least 44px high", () => {
    const decisionButtons = permissionTool.match(/<Button[\s\S]*?\n\s*<\/Button>/g) ?? [];
    for (const label of ["Allow once", "Allow session", "Deny"]){
      const button = decisionButtons.find((source) => source.includes(label));
      expect(button, label).toContain("pointer-coarse:min-h-11");
    }
  });

  it("keeps the response timing chip at least 44px in both dimensions", () => {
    expect(timing).toContain("pointer-coarse:min-h-11");
    expect(timing).toContain("pointer-coarse:min-w-11");
  });
});
