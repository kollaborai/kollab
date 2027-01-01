// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "../src/api";
import { ModelPicker } from "../src/components/shell/ModelPicker";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("opens provider settings without picking a model", async () => {
  window.matchMedia = (() => ({ matches: false, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  const onManageProviders = vi.fn();
  const onPick = vi.fn();
  const api = { listModelChoices: async () => ({ choices: [] }) } as unknown as EngineApi;
  try {
    await act(async () => root.render(<ModelPicker api={api} profiles={[]} value={{ profile: "", model: "", effort: "" }} onPick={onPick} {...{ onManageProviders }} />));
    await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click());
    const shortcut = document.body.querySelector<HTMLButtonElement>('button[aria-label="Add or manage providers"]');
    expect(shortcut).not.toBeNull();
    await act(async () => shortcut!.click());
    expect(onManageProviders).toHaveBeenCalledOnce();
    expect(onPick).not.toHaveBeenCalled();
    expect(document.body.querySelector('nav[aria-label="Model sources"]')).toBeNull();
  } finally {
    act(() => root.unmount());
    host.remove();
  }
});

it("routes session and room picker callers directly to Providers settings", () => {
  const app = readFileSync("src/App.tsx", "utf8");
  expect(app).toContain('onManageProviders={() => onOpenSettings({ tab: "providers" })}');
  expect(app).toContain('onManageProviders={() => openSettings({ tab: "providers" })}');

  const openSettings = app.slice(app.indexOf("const openSettings = useCallback("), app.indexOf("const voiceScreen = useRef"));
  expect(openSettings).toContain('setSettingsTab(request?.tab ?? "configuration")');
  expect(openSettings).toContain("setSettingsOpen(true)");
  expect(app).toContain("open={settingsOpen}");
  expect(app).toContain("tab={settingsTab}");
});
