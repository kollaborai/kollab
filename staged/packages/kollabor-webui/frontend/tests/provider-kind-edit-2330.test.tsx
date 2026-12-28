// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return { Dialog: block, DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block };
});

it("persists a provider-kind change made while editing", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const api = { updateProfile: vi.fn().mockResolvedValue({}), listModelChoices: vi.fn().mockResolvedValue({ choices: [] }) } as any;
  await act(async () => root.render(<AddProviderDialog api={api} profiles={[]} open profile={{ name: "P", provider: "anthropic", model: "m" }} onOpenChange={() => {}} onSaved={() => {}} initialStep="name" />));
  const click = async (label: string) => act(async () => [...host.querySelectorAll("button")].find((button) => button.textContent?.includes(label))!.click());
  await click("Change");
  await click("OpenAI API");
  await click("Next");
  await click("Next");
  await click("Save Provider");
  expect(api.updateProfile).toHaveBeenCalledWith("P", expect.objectContaining({ provider: "openai" }));
  await act(async () => root.unmount());
  host.remove();
});
