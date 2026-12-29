// Matches every import form of lucide-react: `from "..."`, a side-effect `import "..."`, `import("...")` and
// `require("...")` (with or without a space before the parenthesis), including subpaths like "lucide-react/dist/...".
// A bare string such as ["lucide-react"] is not an import and does not match.
export function hasLucideImport(source: string): boolean {
  return /(?:\bfrom\s*|\bimport\s*(?:\(\s*)?|\brequire\s*\(\s*)["\x27]lucide-react(?:\/[^"\x27]*)?["\x27]/.test(source);
}
