// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";


vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", props, children),
    DialogDescription: block,
    DialogFooter: block,
    DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});

import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

let host: HTMLDivElement;
let root: Root;

beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(
    <AddProviderDialog api={{} as never} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Add Provider neutral glyphs (#2723)", () => {
  it.each([
    ["Local ACP Command", "SquareTerminal"],
    ["Custom Endpoint", "Server"],
  ])("shows the %s glyph at brand-mark size in muted foreground", (label, glyph) => {
    const card = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes(label));
    expect(card).toBeTruthy();
    const icon = card?.querySelector("svg");
    expect(icon).toBeTruthy();
    expect(icon?.getAttribute("data-icon")).toBe(glyph);
    expect(icon?.getAttribute("class")).toContain("size-4");
    expect(icon?.getAttribute("class")).toContain("text-muted-foreground");
  });
});
