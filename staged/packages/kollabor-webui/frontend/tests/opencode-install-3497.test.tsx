// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AdapterInstall } from "@/components/panels/AdapterInstall";

it("shows OpenCode installation progress and retries the connection", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let finish!: (value: { success: boolean }) => void;
  const installAcpAdapter = vi.fn(() => new Promise<{ success: boolean }>((resolve) => { finish = resolve; }));
  const retry = vi.fn();
  await act(async () => root.render(<AdapterInstall api={{ installAcpAdapter } as unknown as EngineApi} adapter="opencode" onInstalled={retry} />));
  expect(host.textContent).toContain("install the OpenCode adapter");
  await act(async () => host.querySelector("button")!.click());
  expect(host.textContent).toContain("Installing…");
  expect(installAcpAdapter).toHaveBeenCalledWith("opencode");
  await act(async () => finish({ success: true }));
  expect(retry).toHaveBeenCalledOnce();
  await act(async () => root.unmount());
  host.remove();
});
