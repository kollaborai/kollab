// @vitest-environment jsdom
// Run: npx vitest run tests/copy-sign-in-code-3298.test.tsx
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
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block,
  };
});

const CODE = "WK7Q-VA31P";
let host: HTMLDivElement;
let root: Root;

/** A button by its visible text or screen-reader name; tiles also carry a subtitle. */
const button = (label: string) =>
  [...host.querySelectorAll("button")].find((item) => item.textContent?.trim() === label)
  ?? [...host.querySelectorAll("button")].find((item) => item.textContent?.trim().startsWith(label));
async function click(label: string) {
  const target = button(label);
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
const alertText = () => host.querySelector('[role="alert"]')?.textContent ?? "";

beforeEach(async () => {
  vi.useFakeTimers();
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const context = { oauth_flow_id: "flow-1", user_code: CODE, oauth_status: "waiting" };
  const api = { panelAction: vi.fn().mockResolvedValue({ ok: true, panel: { context } }) };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
  await click("ChatGPT");
  await click("Next");
  expect(button("Copy Code")).toBeUndefined();
  await click("Sign In With ChatGPT");
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Add Provider copies the ChatGPT sign-in code (#3298)", () => {
  it("copies exactly the code and shows a tick for a moment", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    expect(host.querySelector("code")?.textContent).toBe(CODE);
    await click("Copy Code");
    expect(writeText.mock.calls).toEqual([[CODE]]);
    expect(button("Copied")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(button("Copied")).toBeUndefined();
    expect(button("Copy Code")).toBeTruthy();
  });

  it("says so when the browser has no clipboard, and clears that once a copy works", async () => {
    vi.stubGlobal("navigator", {});
    await click("Copy Code");
    expect(button("Copied")).toBeUndefined();
    expect(alertText()).toBe("Could not copy the code. Select it to copy it.");
    vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
    await click("Copy Code");
    expect(button("Copied")).toBeTruthy();
    expect(alertText()).toBe("");
  });
});
