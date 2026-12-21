// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { PluginsSettings } from "@/plugins/settings";
import { createPluginLoader } from "@/plugins/loader";
import { pluginRegistry } from "@/plugins/registry";
import type { EngineApi } from "@/api";
import type { PluginInventoryResponse } from "@/plugins/sdk";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("empty Installed list (#3060)", () => {
  it("renders no empty shaded strip under the empty note", async () => {
    const loader = createPluginLoader(pluginRegistry, {
      list: async () => ({ plugins: [] as PluginInventoryResponse["plugins"] }),
      importModule: async () => ({}),
      fetchText: async () => "",
      loadCode: false,
      api: { request: async () => new Response(), stream: async () => {} },
    });
    await loader.refresh();
    await act(async () => root.render(<PluginsSettings api={{} as EngineApi} />));

    const note = [...host.querySelectorAll("p")].find((node) => node.textContent === "No plugins yet.");
    expect(note).toBeDefined();
    const emptyBoxes = [...host.querySelectorAll("nav section div")].filter(
      (node) => node.children.length === 0 && node.className.includes("bg-foreground/[0.035]"),
    );
    expect(emptyBoxes).toHaveLength(0);
  });
});
