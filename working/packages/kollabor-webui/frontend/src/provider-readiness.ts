import type { Profile } from "@/api";

/** Home, when the model a new session starts on has no provider that can answer (#3353). */
export const HOME_NEEDS_PROVIDER = "Kollab needs an AI provider before it can reply. Add one to start.";
/** The chat, when a message failed because no provider is set up. */
export const CHAT_NEEDS_PROVIDER = "No AI provider is ready to reply. Add or fix one in Providers, then send your message again.";

const KEYED_PROVIDERS = new Set(["anthropic", "openai", "openrouter", "gemini", "azure_openai"]);

/**
 * Whether the engine can reach a model with this saved provider, from what `GET /profiles` reports.
 *
 * False only when the engine says so: the shipped `default` found no key to detect a provider from
 * (`effort_provider` stays "auto"), a key provider has no key, or a ChatGPT sign-in is gone. Anything else,
 * an unlisted name included, reads as ready: the page must not hide Start Session from a setup that works.
 */
export function providerReady(profile: Profile | undefined): boolean {
  if (!profile) return true;
  if (profile.provider === "auto" && profile.effort_provider === "auto") return false;
  if (profile.sign_in_status === "not_signed_in" && profile.provider !== "acp") return false;
  if (KEYED_PROVIDERS.has(profile.provider ?? "")) return profile.api_key_set !== false || Boolean(profile.base_url);
  return true;
}

// The engine's text for a turn with no provider (`_provider_unavailable_error` in api_communication_service.py; a unit
// test there pins it). It is written for the terminal app, and a reply row carries it as plain text.
const PROVIDER_UNAVAILABLE =
  /(?:^|\n\n)Provider for profile (?:'[^\n]*'|"[^\n]*") is unavailable\. Check the profile configuration and run \/setup to reinitialize it\.\s*$/;

/** The text before the engine's "provider is unavailable" error, or null when `text` does not end in that error. */
export function beforeProviderUnavailable(text: string): string | null {
  const match = PROVIDER_UNAVAILABLE.exec(text);
  return match ? text.slice(0, match.index) : null;
}
