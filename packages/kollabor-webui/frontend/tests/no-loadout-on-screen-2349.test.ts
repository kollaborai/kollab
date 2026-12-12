import { parse } from "@babel/parser";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const sourceRoot = resolve(frontendRoot, "src");
const ALLOWLIST: Record<string, string> = {};

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = resolve(directory, entry.name);
    if (entry.isDirectory()) return sourceFiles(path);
    return /\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

function isUserVisibleText(text: string): boolean {
  return /loadout/i.test(text) && (/\s/.test(text) || text === "Loadout" || text === "Loadouts");
}

function findHits(node: unknown, filename: string, hits: string[]): void {
  if (Array.isArray(node)) {
    for (const child of node) findHits(child, filename, hits);
    return;
  }
  if (!node || typeof node !== "object") return;

  const current = node as {
    type?: string;
    value?: unknown;
    start?: number | null;
    loc?: { start?: { line?: number } };
    quasis?: Array<{ value?: { cooked?: string | null; raw?: string } }>;
    [key: string]: unknown;
  };
  const line = current.loc?.start?.line ?? 1;
  const check = (text: unknown) => {
    if (typeof text === "string" && isUserVisibleText(text) && !(text in ALLOWLIST)) {
      hits.push(`${filename}:${line}: ${text}`);
    }
  };

  if (current.type === "StringLiteral" || current.type === "DirectiveLiteral") check(current.value);
  if (current.type === "TemplateLiteral") {
    for (const quasi of current.quasis ?? []) check(quasi.value?.cooked ?? quasi.value?.raw);
  }
  if (current.type === "JSXText") check(current.value);
  for (const [key, value] of Object.entries(current)) {
    if (key !== "loc" && key !== "start" && key !== "end" && key !== "extra") {
      findHits(value, filename, hits);
    }
  }
}

describe("issue #2349 user-facing copy", () => {
  it("contains no user-visible loadout text in frontend source", () => {
    const hits: string[] = [];
    for (const path of sourceFiles(sourceRoot)) {
      const source = readFileSync(path, "utf8");
      if (!/loadout/i.test(source)) continue;
      const ast = parse(source, { sourceType: "unambiguous", plugins: ["typescript", "jsx"] });
      findHits(ast, relative(frontendRoot, path), hits);
    }
    expect(hits).toEqual([]);
  }, 30_000);

  it("flags visible text and lets internal names through", () => {
    const sample = [
      "const a = <p>Saved loadouts</p>;",
      "const lower = <p>loadout</p>;",
      'const b = "/loadouts";',
      "const c = `New Loadout ${x}`;",
      'const d = "loadout_name";',
      "const e = { loadout: 1 };",
    ].join("\n");
    const hits: string[] = [];
    findHits(parse(sample, { sourceType: "module", plugins: ["typescript", "jsx"] }), "sample.tsx", hits);
    expect(hits).toEqual([
      "sample.tsx:1: Saved loadouts",
      "sample.tsx:2: loadout",
      "sample.tsx:4: New Loadout ",
    ]);
  });
});
