import codex from "@/components/icons/brands/codex-color.svg";
import claude from "@/components/icons/brands/claude-color.svg";
import gemini from "@/components/icons/brands/gemini-color.svg";
import openai from "@/components/icons/brands/openai.svg";
import openrouter from "@/components/icons/brands/openrouter.svg";
import azure from "@/components/icons/brands/azure-color.svg";
import opencode from "@/components/icons/brands/opencode.svg";
import type { Profile } from "@/api";
import { isCustom, isHarness } from "@/components/panels/provider-url";
import { cn } from "@/lib/utils";

/** Vendored brand marks, see brands/README.md. Rendering them makes no request. */
export const marks = { codex, claude, gemini, openai, openrouter, azure, opencode };
type Brand = keyof typeof marks;

const names: Record<Brand, string> = {
  claude: "Claude", codex: "Codex", gemini: "Gemini", openai: "OpenAI", openrouter: "OpenRouter", azure: "Azure", opencode: "OpenCode",
};
/** One-color marks drawn in black: inverted in the dark theme so they stay visible. */
const oneColor = new Set<Brand>(["openai", "openrouter", "opencode"]);

/** Provider and harness keys that have a mark. A key missing here renders no mark. */
const brandByKey = new Map<string, Brand>([
  ["claude", "claude"], ["claude-code", "claude"], ["claude-agent-acp", "claude"], ["anthropic", "claude"],
  ["codex", "codex"], ["codex-acp", "codex"],
  ["gemini", "gemini"], ["antigravity", "gemini"],
  ["openai", "openai"], ["openai_responses", "openai"],
  ["openrouter", "openrouter"],
  ["azure", "azure"], ["azure_openai", "azure"],
  ["opencode", "opencode"],
]);

/** Whether a provider or harness key has a mark. */
export const hasMark = (id?: string | null): id is string => !!id && brandByKey.has(id);

/** The key a saved Profile's mark comes from: a harness's adapter, else its provider. A custom endpoint has none. */
export const profileMarkKey = (profile: Profile) =>
  isHarness(profile) ? profile.acp_adapter : isCustom(profile) ? undefined : profile.provider;

export function ProviderMark({ id, size = 16, decorative = false, inverse = false, className }: {
  id?: string | null;
  size?: number;
  /** Set when a visible label already names the provider, so the image is skipped by screen readers. */
  decorative?: boolean;
  /** For a tooltip or other surface with reversed foreground and background. */
  inverse?: boolean;
  className?: string;
}) {
  const brand = id ? brandByKey.get(id) : undefined;
  if (!brand) return null;
  return <img src={marks[brand]} alt={decorative ? "" : names[brand]} width={size} height={size} className={cn("shrink-0", oneColor.has(brand) && (inverse ? "invert dark:invert-0" : "dark:invert"), className)} />;
}
