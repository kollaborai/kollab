import { expect, it } from "vitest";
import { hasLucideImport } from "./icons-no-lucide-scanner-1940";

it("detects lucide imports with whitespace before the call parenthesis", () => {
  expect(hasLucideImport('const icons = await import ("lucide-react");')).toBe(true);
});

it("detects a side-effect lucide import and a lucide subpath import", () => {
  expect(hasLucideImport("import \"lucide-react\";")).toBe(true);
  expect(hasLucideImport("import { X } from \"lucide-react/dist/esm/icons/x\";")).toBe(true);
  expect(hasLucideImport("const deps = [\"lucide-react\"];")).toBe(false);
});
