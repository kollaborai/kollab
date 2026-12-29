// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { GemStudio } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { EngineApi } from "@/api";

const sizes = vi.hoisted(() => [] as number[]);
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: ({ size }: { size: number }) => { sizes.push(size); return <span />; } }));

it("renders a full phone sheet with a compact preview and a single editor scroll region", async () => {
  vi.stubGlobal("matchMedia", (media: string) => ({ matches: true, media, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  const api = { getGemAppearance: vi.fn().mockResolvedValue({ gems: {} }), getMascotCatalog: vi.fn().mockResolvedValue({ items: [], problems: [] }) } as unknown as EngineApi;
  try {
    await act(async () => root.render(<TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}><GemStudio open onOpenChange={() => {}} agents={[{ name: "lapis" }]} /></GemAppearanceProvider></AvatarImageProvider></TooltipProvider>));
    await act(async () => {});
    const dialog = document.querySelector('[role="dialog"]')!;
    expect(dialog.className).toContain("max-sm:h-[100dvh]");
    expect(dialog.className).toContain("max-sm:max-w-none");
    expect(sizes).toContain(96);
    const stage = dialog.querySelector("section")!;
    const editor = stage.parentElement!;
    expect(editor.className).toContain("overflow-y-auto");
    expect(editor.className).toContain("flex-col");
    expect(stage.nextElementSibling?.tagName).toBe("ASIDE");
  } finally {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  }
});
