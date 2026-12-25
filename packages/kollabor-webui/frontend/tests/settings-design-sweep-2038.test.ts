import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(resolve(__dirname, "../src", path), "utf8");

describe("Settings pages carry the design's surfaces (#2038)", () => {
  it("Prompts uses the design's sidebar, row, search and selection surfaces", () => {
    const prompts = read("components/prompts/PromptsPage.tsx");
    expect(prompts).toContain(
      'relative -ml-2.5 hidden w-full shrink-0 overflow-y-auto pt-1 pb-3 lg:block lg:w-[var(--prompts-roles-width)]',
    );
    expect(prompts).toContain('current && "bg-foreground/[0.1] hover:bg-foreground/[0.1]"');
    expect(prompts).toContain('<label className="text-muted-foreground flex h-8 items-center gap-2 rounded-lg bg-foreground/[0.05] px-2.5 focus-within:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),transparent)]">');
    expect(prompts).toContain("lg:bg-foreground/[0.03] lg:px-5");
    expect(prompts).not.toContain("bg-highlight/15");
  });

  it("Network notices sit on the design's shaded strip", () => {
    const network = read("components/panels/NetworkPanel.tsx");
    expect(network).toContain('className="rounded-xl bg-foreground/[0.035] px-3.5 py-2.5 text-sm break-words"');
    expect(network).not.toContain("bg-muted/40");
  });

  it("the Setup wizard footer uses the design's surface", () => {
    expect(read("components/panels/WizardSteps.tsx")).toContain(
      '<footer className="bg-foreground/[0.025] flex shrink-0 flex-col-reverse gap-2 px-4 py-3 sm:flex-row sm:justify-end sm:px-6">',
    );
  });
});
