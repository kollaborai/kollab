// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("New Profile with a model-less harness (#2712)", () => {
  it("explains why the Model list is empty", async () => {
    const api = {
      listProfiles: async () => ({ profiles: [{ name: "Claude Code", provider: "acp", model: "" }] }),
      listModelChoices: async () => ({ choices: [] }),
      listLoadouts: async () => ({ loadouts: [] }),
      getJobs: async () => ({}),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(<TooltipProvider><Providers api={api} /></TooltipProvider>);
    });
    await act(async () => {});

    const newProfile = [...document.body.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent?.includes("New Profile"));
    if (!newProfile) throw new Error("Missing New Profile button");
    await act(async () => newProfile.click());

    const modelLabel = [...document.body.querySelectorAll("label")]
      .find((label) => label.textContent?.startsWith("Model"));
    const explanation = modelLabel?.parentElement?.querySelector("p");
    expect(explanation?.textContent).toBe("This harness may need sign-in before it lists models.");
    expect(explanation?.className).toContain("text-muted-foreground");
  });
});
