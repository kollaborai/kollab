// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const harness = vi.hoisted(() => {
  const state = { text: "" };
  const aui = { composer: { getState: () => state, setText: (text: string) => { state.text = text; } } };
  return { state, aui };
});
vi.mock("@assistant-ui/react", () => ({
  useAui: () => harness.aui,
  useAuiState: (selector: (state: { composer: { text: string } }) => unknown) => selector({ composer: harness.state }),
}));

import { ComposerKeeper, forgetComposerText } from "@/components/assistant-ui/composer-keeper";
import { insertIntoComposer } from "@/composer-insertion";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div"); document.body.append(element); root = createRoot(element);
  harness.state.text = "";
});
afterEach(async () => {
  await act(async () => root.unmount()); element.remove();
  forgetComposerText("same-session", "device-a"); forgetComposerText("same-session", "device-b");
});

it("keeps an inserted draft across remounts without sharing it with another device", async () => {
  harness.state.text = "existing draft";
  await act(async () => root.render(<ComposerKeeper sessionId="same-session" device="device-a" />));
  expect(insertIntoComposer("same-session", "device-a", "reference")).toBe("inserted");
  expect(harness.state.text).toBe("existing draft\n\nreference");
  await act(async () => root.render(null));
  harness.state.text = "";
  await act(async () => root.render(<ComposerKeeper sessionId="same-session" device="device-b" />));
  expect(harness.state.text).toBe("");
  harness.state.text = "device b draft";
  await act(async () => root.render(null));
  harness.state.text = "";
  await act(async () => root.render(<ComposerKeeper sessionId="same-session" device="device-a" />));
  expect(harness.state.text).toBe("existing draft\n\nreference");
});
