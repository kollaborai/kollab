export function hasLucideImport(source: string): boolean {
  return /(?:from|import\s*\(|require\s*\()\s*["']lucide-react["']/.test(source);
}
