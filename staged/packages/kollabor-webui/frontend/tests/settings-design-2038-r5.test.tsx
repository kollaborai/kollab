// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { EngineApi } from "@/api";
import { PhoneLinkPanel } from "@/components/panels/PhoneLinkPanel";
import { PromptsPage } from "@/components/prompts/PromptsPage";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { PromptsApi } from "@/prompts-api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("Prompts and PhoneLink match the settings design (#2038, round 5)", () => {
  it("uses neutral roles, segmented variants, a card empty state, and the searchable narrow target list", async () => {
    const libraries = Array.from({ length: 2 }, (_, index) => ({
      name: `library-${index}`,
      builtin: index === 0,
      sections: [],
    }));
    const roles = ["default", ...Array.from({ length: 12 }, (_, index) => `role-${index}`)];
    const api = {
      listLibraries: async () => ({ libraries, roles }),
      listPrompts: async () => ({ prompts: [] }),
      listSections: async () => ({ sections: [] }),
      getComposition: async () => ({ variants: { all: { exclude: [], add: [] } } }),
    } as unknown as PromptsApi;

    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    await act(async () => root.render(<PromptsPage api={api} />));

    const selectedRole = host.querySelector<HTMLButtonElement>('[data-testid="role-row"][aria-current="true"]');
    expect(selectedRole).toBeTruthy();
    expect(selectedRole?.className).not.toContain("bg-highlight/15");
    expect(selectedRole?.className).toContain("text-foreground");

    const variantTabs = host.querySelector('[role="tablist"][aria-label="Model variant"]');
    expect(variantTabs?.className).toContain("bg-black/[0.06]");
    expect(variantTabs?.className).toContain("rounded-lg");
    expect(variantTabs?.querySelector('[role="tab"][aria-selected="true"]')?.className).toContain("bg-background");

    expect(host.querySelector('[data-testid="editor-title"]')?.textContent).toBe("No Section Selected");
    expect(host.querySelector<HTMLTextAreaElement>('[data-testid="section-content"]')?.placeholder).toBe(
      "Pick a section to read or edit it.",
    );
    expect(host.querySelector('[data-testid="prompts-editor"]')?.className).toContain("lg:bg-foreground/[0.03]");

    expect(host.querySelector('[data-testid="prompts-target-select"]')).toBeNull();
    expect(host.querySelector<HTMLInputElement>('input[placeholder="Search libraries and roles…"]')).toBeTruthy();
    expect(host.querySelector('[role="listbox"][aria-label="Library or Role"]')?.querySelectorAll('[role="option"]')).toHaveLength(15);
  });

  it("uses the design's PhoneLink name placeholder", async () => {
    const api = {
      phoneLinkState: async () => ({ state: "ready", message: "", phones: [] }),
    } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <PhoneLinkPanel api={api} onOpenNetwork={() => {}} />
        </TooltipProvider>,
      );
    });

    expect(host.querySelector<HTMLInputElement>('input[aria-label="Phone name"]')?.placeholder).toBe(
      "Phone Name (Optional)",
    );
  });
});
