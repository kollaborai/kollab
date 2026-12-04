export function hasLucideImport(source: string): boolean {
  return /(?:from|import\(|require\()\s*["']lucide-react["']/.test(source);
}
