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

describe("Providers model labels (#2425)", () => {
  it("wraps the full model identifier instead of truncating the catalog row", async () => {
    const model = "vendor-model-release-with-a-distinguishing-suffix-2026-001";
    const api = {
      listProfiles: async () => ({ profiles: [{ name: "Catalog", provider: "openai-compatible", model }] }),
      listModelChoices: async () => ({ choices: [] }),
      listLoadouts: async () => ({ loadouts: [] }),
      getJobs: async () => ({}),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(<TooltipProvider><Providers api={api} /></TooltipProvider>);
    });
    await act(async () => {});

    const label = host.querySelector<HTMLElement>("[data-model-row] span");
    expect(label?.textContent).toBe(model);
    expect(label?.className).toContain("break-words");
    expect(label?.className).not.toContain("truncate");
  });
});
