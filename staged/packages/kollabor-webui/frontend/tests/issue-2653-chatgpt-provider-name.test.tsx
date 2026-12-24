// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});

let host: HTMLDivElement;
let root: Root;

async function click(label: string) {
  const target = [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim().startsWith(label));
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}

describe("ChatGPT Add Provider naming (#2653)", () => {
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

  it("skips the ignored Name step and identifies the sign-in as ChatGPT", async () => {
    await act(async () => root.render(
      <AddProviderDialog
        api={{} as EngineApi}
        profiles={[]}
        open
        onOpenChange={() => {}}
        onSaved={() => {}}
      />,
    ));
    await click("ChatGPT");
    await click("Next");

    expect(host.querySelector("input[aria-label='Name']")).toBeFalsy();
    expect(host.textContent).toContain("Sign in with the ChatGPT account");
    expect(host.querySelector("[aria-label='Add Provider steps']")?.textContent).not.toContain("Name");
  });
});
