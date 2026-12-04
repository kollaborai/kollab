import { expect, it } from "vitest";
import { hasLucideImport } from "./icons-no-lucide-scanner-1940";

it("detects lucide imports with whitespace before the call parenthesis", () => {
  expect(hasLucideImport('const icons = await import ("lucide-react");')).toBe(true);
});
