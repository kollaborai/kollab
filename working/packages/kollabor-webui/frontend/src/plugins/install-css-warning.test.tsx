// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PluginInstallDialog } from "./install";

afterEach(() => vi.unstubAllGlobals());

describe("plugin CSS scope warning", () => {
  it("shows the unscoped selectors from the staged install job before confirmation", async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    const warning = 'Plugin CSS has selectors outside [data-plugin="hello"]: button';
    const api = {
      json: async () => ({
        job_id: "css-review",
        action: "install",
        status: "ready",
        plugin_id: "hello",
        commit: "a".repeat(40),
        files_sha256: "b".repeat(64),
        source: "https://example.invalid/plugin",
        css_warning: warning,
        manifest: { id: "hello", name: "Hello", uses: [] },
      }),
    };
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);

    try {
      await act(async () => {
        root.render(<PluginInstallDialog
          api={api as never}
          action="install"
          onClose={() => {}}
          onApplied={async () => {}}
          onRestoreFocus={() => {}}
        />);
      });
      const input = document.querySelector<HTMLInputElement>("input");
      await act(async () => {
        if (input) {
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(
            input,
            "https://example.invalid/plugin",
          );
          input.dispatchEvent(new Event("input", { bubbles: true }));
        }
        [...document.querySelectorAll<HTMLButtonElement>("button")]
          .find((button) => button.textContent?.trim() === "Review")?.click();
        await new Promise((resolve) => setTimeout(resolve, 0));
      });

      expect(document.body.textContent).toContain(warning);
      expect([...document.querySelectorAll("button")].some((button) => button.textContent?.trim() === "Add Plugin")).toBe(true);
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  });
});
