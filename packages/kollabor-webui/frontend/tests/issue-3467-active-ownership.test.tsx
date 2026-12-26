// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { useMcpAuthorization } from "@/components/panels/useMcpAuthorization";

it("shows storage recovery when sign-in fails after the browser opens", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const api = {
    beginMcpAuthorization: vi.fn().mockResolvedValue({
      status: "authorization_required", attempt_id: "fixture-attempt", authorization_url: "https://issuer.invalid/authorize",
    }),
    mcpAuthorizationStatus: vi.fn().mockResolvedValue({ status: "connection_guard_changed" }),
    cancelMcpAuthorization: vi.fn().mockResolvedValue({ status: "cancelled" }),
  } as unknown as EngineApi;
  function Fixture() {
    const [error, setError] = useState("");
    const auth = useMcpAuthorization(api, "agent", async () => {}, setError);
    return <><button onClick={() => void auth.begin("fixture", "agent")}>Connect</button><p>{error}</p></>;
  }
  try {
    await act(async () => root.render(<Fixture />));
    await act(async () => element.querySelector("button")!.click());
    expect(element.textContent).toContain("Stop all Kollab processes on the agent computer");
    expect(element.textContent).toContain("Keep the current files");
  } finally {
    await act(async () => root.unmount());
    open.mockRestore();
    element.remove();
  }
});
