import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const root = fileURLToPath(new URL("../../../../", import.meta.url));
const appDirectory = resolve(root, "desktop");

const configs = ["ios", "android"].map((platform) => ({
  platform,
  config: JSON.parse(
    readFileSync(resolve(root, `desktop/src-tauri/tauri.${platform}.conf.json`), "utf8"),
  ),
}));

describe("Tauri store build paths (#2535)", () => {
  it.each(configs)("resolves the $platform store build package from desktop/", ({ config }) => {
    const command = config.build.beforeBuildCommand as string;
    const prefix = command.match(/--prefix\s+(\S+)/)?.[1];

    expect(prefix).toBeDefined();
    expect(existsSync(resolve(appDirectory, prefix!, "package.json"))).toBe(true);
  });
});
