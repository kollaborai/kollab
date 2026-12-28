// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Session } from "@/api";
import { DeviceSettings } from "@/components/panels/DeviceSettings";

let host: HTMLDivElement;
let root: Root;

function makeApi() {
  return {
    listSessions: vi.fn().mockResolvedValue({
      network: {
        device: "This Device",
        live: true,
        remote: [{ device: "Travel Laptop", name: "Reviewer", handle: "reviewer@travel", workspace: "/work/reviewer", state: "running" }],
      },
    }),
    localRemoteEdits: vi.fn().mockResolvedValue({ remote_edits: true }),
    getSession: vi.fn().mockResolvedValue({
      session_id: "remote-session",
      device: "Travel Laptop",
      workspace: "/work/reviewer",
    } satisfies Partial<Session>),
    remoteAgentSettingsAccess: vi.fn().mockResolvedValue({ remote_edits: false }),
  };
}

async function render(api: ReturnType<typeof makeApi>, onOpenAgent = vi.fn(), onOpenApp = vi.fn()) {
  await act(async () => {
    root.render(
      <DeviceSettings
        api={api as unknown as EngineApi}
        onOpenAgent={onOpenAgent}
        onOpenApp={onOpenApp}
      />,
    );
  });
  await act(async () => {});
  return { onOpenAgent, onOpenApp };
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Network → Devices settings targets (#2833)", () => {
  it("shows the selected destination and opens its App and Agent Settings read-only", async () => {
    const api = makeApi();
    const { onOpenAgent, onOpenApp } = await render(api);
    const select = host.querySelector("select");
    expect(select).toBeTruthy();
    await act(async () => {
      select!.value = "reviewer@travel";
      select!.dispatchEvent(new Event("change", { bubbles: true }));
    });

    expect(api.getSession).toHaveBeenCalledWith("reviewer@travel");
    expect(api.remoteAgentSettingsAccess).toHaveBeenCalledWith("remote-session");
    expect(host.textContent).toContain("Travel Laptop");
    expect(host.textContent).toContain("/work/reviewer");
    expect(host.textContent).toContain("Read-only from this device");

    const appButton = [...host.querySelectorAll("button")].find((button) => button.textContent === "Open App Settings");
    const agentButton = [...host.querySelectorAll("button")].find((button) => button.textContent === "Open Agent Settings");
    expect(appButton).toBeTruthy();
    expect(agentButton).toBeTruthy();
    await act(async () => {
      appButton!.click();
      agentButton!.click();
    });
    expect(onOpenApp).toHaveBeenCalledWith(expect.objectContaining({ session_id: "remote-session", device: "Travel Laptop" }));
    expect(onOpenAgent).toHaveBeenCalledWith(expect.objectContaining({ session_id: "remote-session", device: "Travel Laptop" }));
  });

  it("reports an offline device without trying to open a session", async () => {
    const api = makeApi();
    api.listSessions.mockResolvedValueOnce({
      network: {
        device: "This Device",
        live: true,
        remote: [{ device: "Offline Laptop", name: "Reviewer", handle: "reviewer@offline", state: "offline" }],
      },
    });
    await render(api);
    const select = host.querySelector("select")!;
    await act(async () => {
      select.value = "reviewer@offline";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(host.textContent).toContain("Offline Laptop is offline.");
    expect(api.getSession).not.toHaveBeenCalled();
  });
});
