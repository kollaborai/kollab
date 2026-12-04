// @vitest-environment jsdom
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

const sourceRoot = join(import.meta.dirname, "../src");

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? sourceFiles(path) : /\.[jt]sx?$/.test(entry.name) ? [path] : [];
  });
}

describe("MetaballLoader", () => {
  it("replaces every spinning source indicator and uses SVG below 32 px", async () => {
    const spinningSites = sourceFiles(sourceRoot).filter((path) =>
      readFileSync(path, "utf8").includes("animate-spin"),
    );
    expect(spinningSites).toEqual([]);

    const { MetaballLoader } = await import("../src/components/ui/" + "metaball-loader");
    const markup = renderToStaticMarkup(<MetaballLoader size={16} />);
    expect(markup).toContain("<svg");
    expect(markup).not.toContain("<canvas");
  });
});
