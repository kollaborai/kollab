import type { Profile } from "@/api";

/** Home, when the model a new session starts on has no provider that can answer (#3353). */
export const HOME_NEEDS_PROVIDER = "Kollab needs an AI provider before it can reply. Add one to start.";
/** The chat, when a message failed because no provider is set up. */
export const CHAT_NEEDS_PROVIDER = "No AI provider is ready to reply. Add or fix one in Providers, then send your message again.";

/**
 * Whether a session can start on this saved provider with `model`: the engine's own answer in `GET /profiles`, and a
 * model to ask, the picked one or the provider's own (a harness has its own). A name the engine did not list reads as
 * ready: the page must not hide Start Session from a setup that works.
 */
export const providerReady = (profile: Profile | undefined, model: string): boolean =>
  !profile || (profile.ready !== false && Boolean(model || profile.model || profile.provider === "acp"));

// The engine's text for a turn with no provider (`_provider_unavailable_error` in api_communication_service.py; a unit
// test there pins it). It is written for the terminal app, and a reply row carries it as plain text.
const PROVIDER_UNAVAILABLE =
  /(?:^|\n\n)Provider for profile (?:'[^\n]*'|"[^\n]*") is unavailable\. Check the profile configuration and run \/setup to reinitialize it\.\s*$/;

/** The text before the engine's "provider is unavailable" error, or null when `text` does not end in that error. */
export function beforeProviderUnavailable(text: string): string | null {
  const match = PROVIDER_UNAVAILABLE.exec(text);
  return match ? text.slice(0, match.index) : null;
}
