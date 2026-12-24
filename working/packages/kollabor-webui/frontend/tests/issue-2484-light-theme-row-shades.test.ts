import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const sourceRoot = new URL("../src/", import.meta.url);

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? sourceFiles(path) : [path];
  });
}

describe("theme-aware settings row shades", () => {
  it("does not use white-only translucent backgrounds in source", () => {
    const whiteOnlyShade = /bg-white\/\[0\.[0-9]+\]/;
    const offenders = sourceFiles(new URL("../src/", import.meta.url).pathname)
      .filter((file) => whiteOnlyShade.test(readFileSync(file, "utf8")))
      .map((file) => file.replace(sourceRoot.pathname, ""));

    expect(offenders).toEqual([]);
  });
});
