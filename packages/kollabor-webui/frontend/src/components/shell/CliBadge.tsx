import { Code1Filled, DriverFilled, Routing2Filled } from "@aliimam/icons";
import { ClaudeAI, GoogleGemini, OpenAI } from "@aliimam/logos";
import codex from "@/components/icons/brands/codex-color.svg";
import claude from "@/components/icons/brands/claude-color.svg";
import gemini from "@/components/icons/brands/gemini-color.svg";
import { cn, onOffIcon } from "@/lib/utils";
import type { CliHarness } from "@/utils/cli-harness";

export const marks = { codex, claude, gemini };

/**
 * The mark beside a provider choice (Setup's provider list): the brand's logo from @aliimam/logos, or a
 * filled icon for a gateway or local server (the pack has no OpenRouter or Ollama logo). In colour when
 * picked, gray when not.
 * ponytail: matched on the choice's label, since panel options are plain strings; an icon id per option
 * from the engine would remove the name match.
 */
export function ProviderMark({ label, on }: { label: string; on: boolean }) {
  const name = label.toLowerCase();
  // "Custom / Local (OpenAI-compatible)" names OpenAI too, so a local server is matched first.
  const local = /custom|local/.test(name);
  const Logo = local ? null : /anthropic|claude/.test(name) ? ClaudeAI : /gemini/.test(name) ? GoogleGemini : /openai/.test(name) ? OpenAI : null;
  // OpenAI's logo draws in the text colour; the coloured logos go grayscale when off.
  if (Logo) {
    return <Logo aria-hidden="true" className={cn("size-4 shrink-0 transition", on ? "text-foreground" : "text-muted-foreground opacity-70 grayscale")} />;
  }
  const Icon = local ? DriverFilled : /openrouter/.test(name) ? Routing2Filled : null;
  return Icon ? <Icon aria-hidden="true" className={cn("size-4 shrink-0 transition-colors", onOffIcon(on))} /> : null;
}

export function CliBadge({ harness, className }: { harness: CliHarness | null; className?: string }) {
  if (!harness) return null;
  return (
    <span
      className={cn("inline-flex min-w-0 items-center gap-1.5 whitespace-nowrap", className)}
      title={harness.label}
      aria-label={harness.label}
    >
      {harness.brand ? (
        <img src={marks[harness.brand]} alt="" className="size-3.5 shrink-0" />
      ) : (
        <Code1Filled className="size-3.5 shrink-0" aria-hidden="true" />
      )}
      <span className="truncate">{harness.label}</span>
    </span>
  );
}
