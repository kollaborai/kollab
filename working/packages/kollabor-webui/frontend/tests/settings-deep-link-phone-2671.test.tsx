// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SettingsShell } from "@/components/shell/SettingsShell";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => true }));

const areas = [{ id: "configuration", label: "Configuration" }, { id: "providers", label: "Providers" }] as const;

let host: HTMLDivElement;
let root: Root;

async function render(jump: number) {
  await act(async () => root.render(
    <SettingsShell areas={areas} selected="providers" onSelect={() => {}} title={<span>Settings</span>} scope={null} jump={jump}>
      <p>Providers page</p>
    </SettingsShell>,
  ));
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("On a phone, a link to a Settings screen opens that screen (#2671)", () => {
  it("opens the menu when Settings is opened plainly", async () => {
    await render(0);
    expect(host.querySelector('nav[aria-label="Settings areas"]')).not.toBeNull();
    expect(host.textContent).not.toContain("Providers page");
  });

  it("opens the named screen when a command or button links to it", async () => {
    await render(1);
    expect(host.textContent).toContain("Providers page");
    expect(host.querySelector('[aria-label="Back to settings areas"]')).not.toBeNull();
  });
});
