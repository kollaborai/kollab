// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type EngineApi, type ModelChoice, type Session } from "@/api";
import { SessionSettings } from "@/components/panels/SessionSettings";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { TooltipProvider } from "@/components/ui/tooltip";

const choice: ModelChoice = { profile: "Codex", provider: "acp", model: "test-model", effort: "high" };
vi.mock("@/components/shell/ModelPicker", () => ({ ModelPicker: ({ onPick }: { onPick: (choice: ModelChoice) => void }) => <button onClick={() => onPick({ profile: "Codex", provider: "acp", model: "test-model", effort: "high" })}>Pick Codex</button> }));
vi.mock("@/hooks/use-role-bundles", () => ({ useRoleBundles: () => [] }));
vi.mock("@/components/panels/VersionsSection", () => ({ VersionsSection: () => null }));
vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false, SIDEBAR_BREAKPOINT: 768 }));
const session = { session_id: "s1", profile: "old", workspace: "/work" } as Session;
let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  window.matchMedia = (() => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
async function click(text: string) {
  const button = [...host.querySelectorAll("button")].find((b) => b.textContent?.trim() === text);
  expect(button, text).toBeTruthy(); await act(async () => button!.click());
}
describe.each(["panel", "settings"])("%s model picker", (location) => {
  it("offers installation, reports failure, then retries the same pick", async () => {
    let installed = false;
    const api = {
      setSessionProfile: vi.fn(async () => { if (!installed) throw new ApiError("Missing adapter", 503, { code: "adapter_not_found", adapter: "codex-cli" }); return { ...session, profile: choice.profile }; }),
      getSession: vi.fn(async () => installed ? { ...session, profile: choice.profile, model: choice.model, effort: choice.effort } : session),
      panelAction: vi.fn(async () => ({ ok: true })),
      installAcpAdapter: vi.fn().mockResolvedValueOnce({ success: false, message: "Download failed" }).mockImplementationOnce(async () => { installed = true; return { success: true }; }),
      getSessionState: vi.fn(async () => ({})), getSessionMcp: vi.fn(async () => ({ servers: {} })), listMcpServers: vi.fn(async () => ({ servers: {} })), getSessionContext: vi.fn(async () => ({})),
    } as unknown as EngineApi;
    await act(async () => root.render(<TooltipProvider>{location === "settings" ? <SessionSettings api={api} session={session} profiles={[]} onSessionUpdated={() => {}} /> : <SessionPanel api={api} session={session} profiles={[]} pool={[]} onStatus={() => {}} onSessionUpdated={() => {}} onOpenSettings={() => {}} view="chat" onViewChange={() => {}} sheetOpen={false} onSheetOpenChange={() => {}} />}</TooltipProvider>));
    await click("Pick Codex");
    expect(host.querySelector('[aria-label="Install Adapter"]')).toBeTruthy(); expect(api.installAcpAdapter).not.toHaveBeenCalled();
    await click("Install"); expect(host.textContent).toContain("Download failed");
    await click("Install"); expect(api.installAcpAdapter).toHaveBeenCalledTimes(2);
    expect(api.panelAction).toHaveBeenCalledWith("s1", "model", "pick", { model: choice.model, level: choice.effort, profile: choice.profile });
    expect(host.querySelector('[aria-label="Install Adapter"]')).toBeNull();
  });
  it("does not offer installation to a remote agent", async () => {
    const api = { setSessionProfile: vi.fn().mockRejectedValue(new ApiError("Missing adapter", 503, { code: "adapter_not_found", adapter: "codex-cli" })), getSession: vi.fn(async () => session), getSessionState: vi.fn(async () => ({})), getSessionMcp: vi.fn(async () => ({ servers: {} })), listMcpServers: vi.fn(async () => ({ servers: {} })), getSessionContext: vi.fn(async () => ({})) } as unknown as EngineApi;
    const status = vi.fn(); const remote = { ...session, device: "remote" };
    await act(async () => root.render(<TooltipProvider>{location === "settings" ? <SessionSettings api={api} session={remote} profiles={[]} onSessionUpdated={() => {}} /> : <SessionPanel api={api} session={remote} profiles={[]} pool={[]} onStatus={status} onSessionUpdated={() => {}} onOpenSettings={() => {}} view="chat" onViewChange={() => {}} sheetOpen={false} onSheetOpenChange={() => {}} />}</TooltipProvider>));
    await click("Pick Codex"); expect(host.querySelector('[aria-label="Install Adapter"]')).toBeNull();
    expect(location === "settings" ? host.textContent : status.mock.calls.flat().join(" ")).toContain("Missing adapter");
  });
});
