// @vitest-environment jsdom
import * as React from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { Providers } from "@/components/panels/Providers";

vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));
vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return { Dialog: block, DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block };
});

it("applies consecutive job states when the same cell is tapped rapidly", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const writes: Array<Record<string, unknown>> = [];
  const emptyJobs = { default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } };
  const api = {
    listProfiles: async () => ({ profiles: [{ name: "P", provider: "openai", model: "m" }] }),
    listLoadouts: async () => ({ loadouts: [{ name: "L", provider_profile: "P", model: "m" }] }),
    listModelChoices: async () => ({ choices: [] }),
    getJobs: async () => structuredClone(emptyJobs),
    putJobs: async (body: Record<string, unknown>) => { writes.push(body); },
  } as any;
  await act(async () => root.render(React.createElement(Providers, { api })));
  const button = [...host.querySelectorAll("button")].find((item) => item.getAttribute("aria-label") === "L Default off")!;
  await act(async () => { button.click(); button.click(); });
  expect(writes[1]).toEqual({ default: { use: "", fallback: "L" } });
  await act(async () => root.unmount());
  host.remove();
});
