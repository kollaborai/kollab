/** Whether a URL points to Anthropic's official HTTPS origin. */
export function isDefaultAnthropicBaseUrl(value: string | undefined): boolean {
  if (!value) return false;
  try {
    const url = new URL(value);
    return url.origin === "https://api.anthropic.com" && !url.username && !url.password;
  } catch {
    return false;
  }
}
