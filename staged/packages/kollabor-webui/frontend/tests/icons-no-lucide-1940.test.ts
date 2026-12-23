import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { hasLucideImport } from "./icons-no-lucide-scanner-1940";

// One icon set in the web UI: @aliimam/icons Filled (#1940). This fails on any PR that brings lucide back.
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return sources(full);
    return /\.(tsx?|jsx?)$/.test(entry.name) ? [full] : [];
  });
}

describe("one icon set (#1940)", () => {
  it("no web UI source imports lucide-react", () => {
    const offenders = sources(path.join(root, "src"))
      .filter((file) => hasLucideImport(readFileSync(file, "utf8")))
      .map((file) => path.relative(root, file));
    expect(offenders).toEqual([]);
  });

  it("lucide-react is not a dependency", () => {
    const pkg = JSON.parse(readFileSync(path.join(root, "package.json"), "utf8"));
    expect({ ...pkg.dependencies, ...pkg.devDependencies }).not.toHaveProperty("lucide-react");
  });
});
