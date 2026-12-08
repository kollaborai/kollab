export function isAnthropicApiUrl(value: string | undefined): boolean {
  if (!value) return false;
  try {
    return new URL(value).hostname.toLowerCase() === "api.anthropic.com";
  } catch {
    return false;
  }
}
