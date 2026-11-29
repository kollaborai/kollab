import { createElement, forwardRef, memo, type ComponentType } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { paletteItemClassName } from "@/components/assistant-ui/composer-palette";
import { PluginFailure, pluginIcon } from "./mount";
import { EMPTY_CONTRIBUTIONS, type PluginRecord } from "./registry";
import type { PluginApi, PluginRendererProps, RendererSpec } from "./sdk";
import {
  findToolRenderer,
  rendererConflicts,
  warnRendererConflicts,
} from "./renderer-select";

const MemoIcon = memo(({ className }: { className?: string }) =>
  createElement("svg", { className, "data-icon": "memo" }),
);
const ForwardIcon = forwardRef<SVGSVGElement, { className?: string }>(
  ({ className }, ref) => createElement("svg", { className, ref, "data-icon": "forward" }),
);
const Render = (() => null) as ComponentType<PluginRendererProps>;
const k = {} as PluginApi;

function plugin(id: string, renderer: RendererSpec, order: number): PluginRecord {
  return {
    id,
    name: id,
    entry: {
      web: { entry: "web/dist/index.js", style: null, hash: "test" },
      enable_order: order,
      contributes: { renderers: [{ tool: "shell" }] },
    } as PluginRecord["entry"],
    status: "ready",
    error: null,
    retries: 0,
    k,
    contributions: { ...EMPTY_CONTRIBUTIONS, renderers: [renderer] },
  };
}

describe("issue 1444 renderer follow-ups", () => {
  it.each([MemoIcon, ForwardIcon])("keeps wrapped React icons", (icon) => {
    expect(pluginIcon(icon)).toBe(icon);
  });

  it("keeps long palette command names within a shrinkable row", () => {
    expect(paletteItemClassName(0)).toContain("min-w-0");
    expect(paletteItemClassName(0)).toContain("overflow-hidden");
  });

  it("wraps an unbroken plugin name in the render failure title", () => {
    const html = renderToStaticMarkup(
      createElement(PluginFailure, {
        title: `${"plugin".repeat(40)} Failed to Render`,
        error: "Render failed",
        onRetry: () => {},
      }),
    );
    expect(html).toContain("break-words");
  });

  it("warns which plugin loses a duplicate renderer claim", () => {
    const first = plugin("first", { tool: "shell", render: Render as RendererSpec["render"] }, 1);
    const second = plugin("second", { tool: "shell", render: Render as RendererSpec["render"] }, 2);
    const conflicts = rendererConflicts([first, second]);
    const warning = vi.spyOn(console, "warn").mockImplementation(() => {});

    expect(findToolRenderer([first, second], "shell")?.record.id).toBe("first");
    warnRendererConflicts(conflicts);

    expect(warning).toHaveBeenCalledOnce();
    expect(warning.mock.calls[0]?.[0]).toContain("second");
    expect(warning.mock.calls[0]?.[0]).toContain("first");
  });
});
