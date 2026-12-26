import type { Profile } from "@/api";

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

/** A Profile that runs a harness (Codex, Claude Code) through ACP. */
export const isHarness = (profile: Profile) => profile.provider?.toLowerCase() === "acp";
/** A Profile on an OpenAI- or Anthropic-format endpoint the user typed in, such as a local server. */
export const isCustom = (profile: Profile) => {
  const provider = profile.provider?.toLowerCase() ?? "";
  return provider.includes("compatible") || provider === "custom" || profile.base_url?.includes("localhost") === true ||
    (provider === "anthropic" && !!profile.base_url && !isDefaultAnthropicBaseUrl(profile.base_url));
};
