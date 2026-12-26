import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { describe, expect, it } from "vitest";

const here = path.dirname(fileURLToPath(import.meta.url));
const source = (file: string) => readFileSync(path.resolve(here, "../src/components", file), "utf8");
const picker = source("shell/WorkspacePicker.tsx");
const code = source("code/CodeEditorView.tsx");

describe("workspace folder source for Code and Git (#1945)", () => {
  it("lets the shared picker use either the engine API or a folder source", () => {
    expect(picker).toMatch(/export type FolderSource\s*=/);
    expect(picker).toMatch(/api:\s*EngineApi;\s*source\?: undefined/);
    expect(picker).toMatch(/source:\s*FolderSource/);
  });

  it("lists and browses on the agent computer and memoizes its source", () => {
    expect(code).toContain('codeFetch("/code/folders"');
    expect(code).toContain('codeFetch(`/code/folders/browse?path=${encodeURIComponent(path)}`)');
    expect(code).toMatch(/useMemo\(\(\)\s*=>\s*\(folders\s*\?\s*agentFolders/);
    expect(code).toContain('recentLabel: "Folders"');
  });

  it("keeps the agent default absolute and removes the separate folder browser", () => {
    expect(code).toContain("absolute: true");
    expect(picker).toMatch(/path === home\?\.path && !source\.absolute/);
    expect(() => readFileSync(path.resolve(here, "../src/components/code/folder-browser.tsx"))).toThrow();
  });

  it("bounds the picker popover to the viewport", () => {
    expect(picker).toContain("max-w-[calc(100vw-2rem)]");
  });
});
