import { Code1Filled, DriverFilled, Routing2Filled } from "@aliimam/icons";
import { ProviderMark as BrandMark } from "@/components/icons/ProviderMark";
import { cn, onOffIcon } from "@/lib/utils";
import type { CliHarness } from "@/utils/cli-harness";

export { marks } from "@/components/icons/ProviderMark";

/**
 * The mark beside a provider choice in Setup. Existing brand assets cover Codex, Claude and Gemini;
 * Filled icons mark OpenAI-compatible, gateway and local providers. In color when picked, gray when not.
 */
export function ProviderMark({ label, on }: { label: string; on: boolean }) {
  const name = label.toLowerCase();
  const local = /custom|local/.test(name);
  const brand = /codex/.test(name) ? "codex" : /anthropic|claude/.test(name) ? "claude" : /gemini/.test(name) ? "gemini" : null;
  if (brand) {
    return <BrandMark id={brand} decorative className={cn("transition", !on && "opacity-70 grayscale")} />;
  }
  const Icon = local ? DriverFilled : /openrouter/.test(name) ? Routing2Filled : /openai/.test(name) ? Code1Filled : null;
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
        <BrandMark id={harness.brand} size={14} decorative />
      ) : (
        <Code1Filled className="size-3.5 shrink-0" aria-hidden="true" />
      )}
      <span className="truncate">{harness.label}</span>
    </span>
  );
}
