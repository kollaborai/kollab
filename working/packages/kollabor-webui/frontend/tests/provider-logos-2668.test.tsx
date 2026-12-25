// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";
import { Providers } from "@/components/panels/Providers";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => (open ? React.createElement("div", null, children) : null),
    DialogContent: block,
    DialogDescription: block,
    DialogFooter: block,
    DialogHeader: block,
    DialogTitle: block,
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

const settle = async () => {
  await act(async () => {});
  await act(async () => {});
};
const tile = (label: string) => {
  const match = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes(label));
  if (!match) throw new Error(`Missing tile: ${label}`);
  return match;
};
const markName = (element: Element) => element.querySelector("img")?.getAttribute("alt") ?? null;
const renderAddProvider = async () => {
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
  await settle();
};

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue({
      default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" },
    }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Provider logos (#2668)", () => {
  it("shows the brand mark on the Add Provider tiles that have one", async () => {
    await renderAddProvider();
    expect(markName(tile("Claude Code"))).toBe("Claude");
    expect(markName(tile("Codex"))).toBe("Codex");
    expect(markName(tile("Anthropic API"))).toBe("Claude");
    expect(markName(tile("Gemini API"))).toBe("Gemini");
    expect(markName(tile("Antigravity CLI"))).toBe("Gemini");
  });

  it("renders no mark on a tile that has none", async () => {
    await renderAddProvider();
    // ChatGPT and OpenRouter gained marks in #2689; Local ACP Command and Custom Endpoint stay without one.
    expect(tile("Local ACP Command").querySelector("img")).toBeNull();
    expect(tile("Custom Endpoint").querySelector("img")).toBeNull();
  });

  it("shows the brand mark beside each Providers row that has one", async () => {
    api.listProfiles.mockResolvedValue({
      profiles: [
        { name: "Claude Code", provider: "acp", acp_adapter: "claude-agent-acp", model: "" },
        { name: "Gemini API", provider: "gemini", model: "gemini-2.5-pro" },
        { name: "OpenAI API", provider: "openai", model: "gpt-5" },
      ],
      providers: [],
    });
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await settle();
    const row = (name: string) => host.querySelector(`button[aria-label="${name}"]`);
    expect(markName(row("Claude Code")!)).toBe("Claude");
    expect(markName(row("Gemini API")!)).toBe("Gemini");
    expect(markName(row("OpenAI API")!)).toBe("OpenAI");
  });
});
