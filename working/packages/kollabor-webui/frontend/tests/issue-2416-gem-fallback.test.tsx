// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { GemAvatar } from "../src/components/gems/GemAvatar";
import { gemEngine } from "../src/components/gems/gem-engine";

const state = vi.hoisted(() => ({ api: { getGemHeadshot: vi.fn() } }));
vi.mock("../src/components/gems/gem-appearance", () => ({
  useGemAppearance: () => ({ api: state.api, appearance: {}, preview: false }),
  useGemLook: () => ({}),
  useLookKey: () => "lapis",
}));
vi.mock("@/components/agents/mascot-catalog", () => ({ useMascotCatalog: () => null }));

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("shows the saved portrait when the renderer cannot mount", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.spyOn(gemEngine, "mount").mockReturnValue(false);
  state.api.getGemHeadshot.mockResolvedValue(new Blob(["portrait"]));
  vi.stubGlobal("URL", { createObjectURL: () => "blob:portrait", revokeObjectURL: () => {} });
  const element = document.createElement("div");
  const root = createRoot(element);
  try {
    await act(async () => { root.render(<GemAvatar gem="lapis" label="Lapis" />); });
    expect(state.api.getGemHeadshot).toHaveBeenCalledOnce();
    expect(element.querySelector("img")?.getAttribute("src")).toBe("blob:portrait");
  } finally {
    await act(async () => root.unmount());
  }
});
