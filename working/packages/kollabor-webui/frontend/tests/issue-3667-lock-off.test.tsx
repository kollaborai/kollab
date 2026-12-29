// @vitest-environment jsdom
/** Whoever holds the open phone cannot take its protections away (#3667). */
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, Session } from "@/api";
import { BiometricSettingsPanel } from "@/components/panels/BiometricSettings";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { readBiometricSettings, setAuthenticatorForTests } from "@/phonelink/biometric";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The store build asks. These tests run as the web build, so the switch for it is played here.
const store = vi.hoisted(() => ({ asks: true }));
vi.mock("@/phonelink/biometric", async (load) => {
  const real = await load<typeof import("@/phonelink/biometric")>();
  return {
    ...real,
    requireApprovalAuthentication: (_enabled: unknown, reason?: string) =>
      real.requireApprovalAuthentication(store.asks, reason),
  };
});

let host: HTMLDivElement;
let root: Root;
let answer: () => Promise<void>;
let reasons: string[];

beforeEach(() => {
  localStorage.clear();
  store.asks = true;
  reasons = [];
  answer = async () => {};
  setAuthenticatorForTests({
    checkStatus: async () => ({ isAvailable: true, biometryType: 2 }),
    authenticate: (reason: string) => {
      reasons.push(reason);
      return answer();
    },
  });
  window.matchMedia = (() => ({
    matches: false, media: "", onchange: null, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {}, dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  setAuthenticatorForTests(null);
  document.body.replaceChildren();
});

const show = (page: ReactNode) => act(async () => root.render(page));
const press = (element: HTMLElement) => act(async () => element.click());
const cancelled = () => Promise.reject(new Error("userCancel"));

describe("Settings > Security", () => {
  const toggle = (name: string) => host.querySelector<HTMLButtonElement>(`[role="switch"][aria-label="${name}"]`)!;

  it.each([
    ["Require Face ID", "requireAppUnlock"],
    ["Require Face ID to Approve Commands", "requireCommandApproval"],
  ] as const)("%s goes off only with Face ID, and on without it", async (name, key) => {
    await show(<BiometricSettingsPanel />);
    answer = cancelled;
    await press(toggle(name));
    expect(toggle(name).getAttribute("aria-checked")).toBe("true");
    expect(readBiometricSettings(true)[key]).toBe(true);
    expect(host.querySelector('[role="status"]')?.textContent).toBe("Face ID is needed to turn this off.");

    answer = async () => {};
    await press(toggle(name));
    expect(toggle(name).getAttribute("aria-checked")).toBe("false");
    expect(readBiometricSettings(true)[key]).toBe(false);
    expect(host.querySelector('[role="status"]')).toBeNull();
    expect(reasons).toEqual(["Turn off this protection", "Turn off this protection"]);

    await press(toggle(name));
    expect(readBiometricSettings(true)[key]).toBe(true);
    expect(reasons).toHaveLength(2);
  });

  it("stays usable on a phone without a passcode", async () => {
    await show(<BiometricSettingsPanel />);
    answer = () => Promise.reject(Object.assign(new Error("no passcode"), { code: "passcodeNotSet" }));
    await press(toggle("Require Face ID"));
    expect(readBiometricSettings(true).requireAppUnlock).toBe(false);
  });
});

describe("Session > Approval Mode", () => {
  const sent = vi.fn(async (_id: string, mode: string) => ({ mode }));
  const said = vi.fn();
  const button = (name: string) => [...host.querySelectorAll<HTMLButtonElement>("button")]
    .find((item) => item.getAttribute("aria-label") === name || item.textContent?.trim() === name)!;

  async function choose(from: string, to: string) {
    sent.mockClear();
    said.mockClear();
    const api = {
      setApprovalMode: sent,
      getSessionContext: async () => ({ used: 1, window: 2, hard_cap: 2, threshold: 2, status: "idle" }),
      getSessionMcp: async () => ({ servers: {} }),
      listMcpServers: async () => ({ servers: {} }),
    } as unknown as EngineApi;
    const session = { session_id: "s1", name: "chat", identity: "lapis", workspace: "/work", approval_mode: from } as Session;
    await show(
      <TooltipProvider>
        <SessionPanel
          key={from} api={api} session={session} profiles={[]} pool={[]} onStatus={said} onSessionUpdated={() => {}}
          onOpenSettings={() => {}} onHistoryCleared={async () => {}} view="chat" onViewChange={() => {}}
          sheetOpen={false} onSheetOpenChange={() => {}}
        />
      </TooltipProvider>,
    );
    await press(host.querySelector<HTMLButtonElement>('button[aria-label^="Approval mode:"]')!);
    await press(button(to));
  }

  it.each([["default", "Trust All"], ["default", "Auto-Approve Edits"], ["confirm_all", "Default"]])(
    "from %s to %s asks for Face ID first", async (from, to) => {
      answer = cancelled;
      await choose(from, to);
      expect(reasons).toEqual(["Change the approval mode"]);
      expect(sent).not.toHaveBeenCalled();
      expect(host.querySelector(`button[aria-label="Approval mode: ${to}"]`)).toBeNull();

      answer = async () => {};
      await choose(from, to);
      expect(sent).toHaveBeenCalledOnce();
      expect(host.querySelector(`button[aria-label="Approval mode: ${to}"]`)).not.toBeNull();
    });

  it("a stricter mode asks nothing", async () => {
    await choose("trust_all", "Default");
    expect(sent).toHaveBeenCalledWith("s1", "default");
    expect(reasons).toEqual([]);
  });

  it("asks nothing in the web UI or with the switch off", async () => {
    store.asks = false;
    await choose("default", "Trust All");
    expect(sent).toHaveBeenCalledWith("s1", "trust_all");
    expect(reasons).toEqual([]);
  });
});
