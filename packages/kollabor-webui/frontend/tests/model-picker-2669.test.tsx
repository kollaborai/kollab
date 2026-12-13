// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, ModelChoice, Profile, Session } from "../src/api";
import { ModelPicker } from "../src/components/shell/ModelPicker";
import { SessionPanel } from "../src/components/shell/SessionPanel";
import { TooltipProvider } from "../src/components/ui/tooltip";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
const scrolled: Element[] = [];

beforeEach(() => {
  window.matchMedia = (() => ({
    matches: false,
    media: "",
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  scrolled.length = 0;
  Element.prototype.scrollIntoView = function scrollIntoView(this: Element) {
    scrolled.push(this);
  };
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.body.innerHTML = "";
});

const acp = (name: string, extra: Partial<Profile> = {}): Profile => ({
  name,
  provider: "acp",
  acp_command: [name === "codex-cli" || name === "Codex" ? "codex-acp" : "claude-agent-acp"],
  ...extra,
});
const row = (profile: string, model: string, effort = "", provider = "acp"): ModelChoice => ({ profile, provider, model, effort });

const profiles: Profile[] = [
  acp("Claude Code"),
  acp("Codex"),
  acp("claude-code", { is_builtin: true }),
  acp("codex-cli", { is_builtin: true }),
  { name: "OpenAI", provider: "openai", model: "gpt-6" },
];
const choices: ModelChoice[] = [
  row("Claude Code", "", ""),
  row("Claude Code", "haiku", "low"),
  row("Claude Code", "sonnet", "high"),
  row("Codex", "gpt-6-luna", "max"),
  row("claude-code", "", ""),
  row("claude-code", "haiku", "low"),
  row("claude-code", "sonnet", "high"),
  row("codex-cli", "gpt-6-luna", "max"),
  row("OpenAI", "gpt-6", "", "openai"),
];

async function open(value: Pick<ModelChoice, "profile" | "model" | "effort">, withProfiles = profiles) {
  const api = { listModelChoices: vi.fn(async () => ({ choices })) } as unknown as EngineApi;
  await act(async () => {
    root.render(<ModelPicker api={api} profiles={withProfiles} value={value} onPick={() => {}} />);
  });
  await act(async () => {
    host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click();
  });
}
const options = () => [...document.body.querySelectorAll<HTMLElement>('[role="option"]')];
const rail = () => [...document.body.querySelectorAll("nav button")].map((button) => button.getAttribute("aria-label"));
const groups = () => [...document.body.querySelectorAll('[role="group"]')].map((group) => group.getAttribute("aria-label"));

describe("model picker (#2669)", () => {
  it("marks the running row selected, scrolls it into view and opens its rail section", async () => {
    await open({ profile: "Claude Code", model: "haiku", effort: "low" });
    const selected = options().filter((option) => option.getAttribute("aria-selected") === "true");
    expect(selected).toHaveLength(1);
    expect(selected[0]!.getAttribute("aria-label")).toBe("haiku");
    expect(selected[0]!.closest('[role="group"]')?.getAttribute("aria-label")).toBe("Claude Code");
    expect(scrolled).toContain(selected[0]);
    expect(document.body.querySelector('nav button[aria-label="Claude Code"]')?.getAttribute("aria-pressed")).toBe("true");
  }, 15_000);

  it("keeps the running row selected while the pointer hovers another row", async () => {
    await open({ profile: "Claude Code", model: "haiku", effort: "low" });
    const other = options().find((option) => option.getAttribute("aria-label") === "sonnet")!;
    await act(async () => {
      other.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    });
    const selected = options().filter((option) => option.getAttribute("aria-selected") === "true");
    expect(selected.map((option) => option.getAttribute("aria-label"))).toEqual(["haiku"]);
  });

  it("shows the harness brand mark on the trigger chip, the same one the rows use", async () => {
    await open({ profile: "claude-code", model: "haiku", effort: "low" });
    const chipMark = host.querySelector<HTMLImageElement>('button[aria-label="Model"] img');
    const rowMark = options()[0]!.querySelector<HTMLImageElement>("img");
    expect(chipMark).toBeTruthy();
    expect(chipMark!.getAttribute("src")).toBe(rowMark!.getAttribute("src"));
  });

  it("has no brand mark on the chip for a provider without one", async () => {
    // OpenAI has a mark since #2689; a custom endpoint still has none.
    await open({ profile: "Local", model: "qwen", effort: "" }, [
      ...profiles,
      { name: "Local", provider: "openai_compatible", base_url: "http://localhost:1234/v1" },
    ]);
    expect(host.querySelector('button[aria-label="Model"] img')).toBeNull();
  });

  it("leaves out built-in profiles that a user's provider already covers", async () => {
    await open({ profile: "Claude Code", model: "haiku", effort: "low" });
    expect(rail()).not.toContain("claude-code");
    expect(rail()).not.toContain("codex-cli");
    expect(rail()).toEqual(expect.arrayContaining(["Claude Code", "Codex"]));
    expect(options().filter((option) => option.getAttribute("aria-label") === "haiku")).toHaveLength(1);
  });

  it("still lists a built-in profile the session runs on", async () => {
    await open({ profile: "claude-code", model: "haiku", effort: "low" });
    expect(groups()).toContain("claude-code");
    const selected = options().filter((option) => option.getAttribute("aria-selected") === "true");
    expect(selected).toHaveLength(1);
    expect(selected[0]!.closest('[role="group"]')?.getAttribute("aria-label")).toBe("claude-code");
  });

  it("lists built-ins when the user has added no provider with the same command", async () => {
    await open({ profile: "claude-code", model: "haiku", effort: "low" }, [
      acp("claude-code", { is_builtin: true }),
      acp("codex-cli", { is_builtin: true }),
    ]);
    expect(rail()).toEqual(expect.arrayContaining(["claude-code", "codex-cli"]));
  });

  it("hides covered built-ins in the profile fallback while model choices load", async () => {
    const api = { listModelChoices: vi.fn(async () => { throw new Error("offline"); }) } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <ModelPicker
          api={api}
          profiles={profiles}
          value={{ profile: "Claude Code", model: "haiku", effort: "low" }}
          onPick={() => {}}
        />,
      );
    });
    await act(async () => {
      host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click();
    });
    expect(rail()).not.toContain("claude-code");
    expect(rail()).not.toContain("codex-cli");
  });
});

describe("session panel header (#2669)", () => {
  const session = {
    session_id: "s1",
    name: "chat",
    identity: "lapis",
    workspace: "/work",
    approval_mode: "default",
    provider: "acp",
    harness: "Codex",
    profile: "codex-cli",
    model: "gpt-6-luna",
    effort: "low",
  } as Session;

  it("shows no harness, Model or Tokens line and writes no Model status after a pick", async () => {
    const onStatus = vi.fn();
    const api = {
      listModelChoices: vi.fn(async () => ({ choices: [row("codex-cli", "gpt-6-luna", "low"), row("codex-cli", "gpt-6-luna", "max")] })),
      setSessionProfile: vi.fn(async () => ({ ...session })),
      panelAction: vi.fn(async () => ({ ok: true })),
      getSession: vi.fn(async () => ({ ...session, effort: "max" })),
      getSessionContext: vi.fn(async () => ({ used: 1000, window: 100000, hard_cap: 100000, threshold: 75000, threshold_source: "automatic", estimated: true, status: "idle", source: "daemon" })),
      getSessionMcp: vi.fn(async () => ({ servers: {} })),
      listMcpServers: vi.fn(async () => ({ servers: {} })),
    } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <SessionPanel
            api={api}
            session={session}
            profiles={[acp("codex-cli", { is_builtin: true })]}
            pool={[]}
            usage="28.5k/475k Tokens"
            onStatus={onStatus}
            onSessionUpdated={() => {}}
            onOpenSettings={() => {}}
            onHistoryCleared={async () => {}}
            view="chat"
            onViewChange={() => {}}
            sheetOpen={false}
            onSheetOpenChange={() => {}}
          />
        </TooltipProvider>,
      );
    });
    await act(async () => {});
    expect(host.querySelector('[aria-label="Codex CLI"]')).toBeNull();
    expect(host.textContent).not.toContain("Codex CLI");
    expect(host.textContent).not.toContain("Tokens");

    await act(async () => {
      host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click();
    });
    const max = options().find((option) => option.textContent?.includes("max"))!;
    await act(async () => {
      max.click();
    });
    expect(onStatus.mock.calls.map((call) => String(call[0]))).not.toContainEqual(expect.stringMatching(/^Model:/));
  }, 15_000);
});
