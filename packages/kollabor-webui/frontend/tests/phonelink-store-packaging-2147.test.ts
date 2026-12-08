import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const root = new URL("../../../../", import.meta.url);
const ios = JSON.parse(readFileSync(new URL("desktop/src-tauri/tauri.ios.conf.json", root), "utf8"));
const android = JSON.parse(readFileSync(new URL("desktop/src-tauri/tauri.android.conf.json", root), "utf8"));
const desktopGuide = readFileSync(new URL("desktop/README.md", root), "utf8");
const storeBuild = "npm --prefix ../../packages/kollabor-webui/frontend run build:store";

describe("PhoneLink store package build (#2147)", () => {
  it.each([ios, android])("builds packaged frontend assets before native packaging", (config) => {
    expect(config.build.frontendDist).toBe("../mobile");
    expect(config.build.beforeBuildCommand).toBe(storeBuild);
  });

  it("documents the store build instead of claiming it does not exist", () => {
    expect(desktopGuide).not.toContain("There are no store builds.");
    expect(desktopGuide).toContain("build:store");
  });
});
