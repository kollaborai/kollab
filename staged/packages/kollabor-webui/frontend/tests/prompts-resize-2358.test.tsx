// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { PromptsView } from "@/components/prompts/PromptsPage";
import { roleGroups, variantOf } from "@/components/prompts/prompts-model";
import {
  FIXTURE_COMPOSITION,
  FIXTURE_LIBRARIES,
  FIXTURE_ROLE_SECTIONS,
  FIXTURE_ROLES,
} from "./fixtures/prompts";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

function renderPrompts() {
  const noop = () => {};
  root.render(
    <PromptsView
      libraries={FIXTURE_LIBRARIES}
      roles={FIXTURE_ROLES}
      loadError={null}
      target={{ kind: "role", name: "coder" }}
      groups={roleGroups(FIXTURE_ROLE_SECTIONS, FIXTURE_LIBRARIES, variantOf(FIXTURE_COMPOSITION, "all"))}
      composition={FIXTURE_COMPOSITION}
      variant="all"
      selected={null}
      stored={null}
      draft=""
      tab="edit"
      preview={null}
      busy={false}
      message={null}
      editorOpen={false}
      onOpenTarget={noop}
      onSelectRow={noop}
      onToggleRow={noop}
      onVariant={noop}
      onAddVariant={noop}
      onAddLibrary={noop}
      onAddSection={noop}
      onDraftChange={noop}
      onTab={noop}
      onSave={noop}
      onReset={noop}
      onEditInLibrary={noop}
      onCloseEditor={noop}
    />,
  );
}

beforeEach(() => {
  localStorage.clear();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  localStorage.clear();
});

describe("Prompts column resizing (#2358)", () => {
  it("clamps persisted widths and remembers keyboard resizing", () => {
    localStorage.setItem("kollab:prompts-roles-width:v1", "999");
    localStorage.setItem("kollab:prompts-sections-width:v1", "1");
    act(renderPrompts);

    const roles = host.querySelector<HTMLElement>('[aria-label="Resize roles and sections"]');
    const sections = host.querySelector<HTMLElement>('[aria-label="Resize sections and editor"]');
    expect(roles?.getAttribute("aria-valuenow")).toBe("320");
    expect(sections?.getAttribute("aria-valuenow")).toBe("260");

    act(() => roles?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true })));
    expect(roles?.getAttribute("aria-valuenow")).toBe("312");
    expect(localStorage.getItem("kollab:prompts-roles-width:v1")).toBe("312");
    act(() => roles?.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })));
    expect(roles?.getAttribute("aria-valuenow")).toBe("180");
    expect(localStorage.getItem("kollab:prompts-roles-width:v1")).toBe("180");
  });

  it("offers resettable, keyboard-operable dividers and Expand that Escape restores", () => {
    act(renderPrompts);
    const roles = host.querySelector<HTMLElement>('[aria-label="Resize roles and sections"]');
    const expand = host.querySelector<HTMLButtonElement>('button[aria-label="Expand editor"]');
    expect(roles?.getAttribute("aria-valuemin")).toBe("160");
    expect(roles?.getAttribute("aria-valuemax")).toBe("320");
    expect(host.querySelector('[aria-label="Resize sections and editor"]')?.getAttribute("aria-valuemin")).toBe("260");
    expect(host.querySelector('[aria-label="Resize sections and editor"]')?.getAttribute("aria-valuemax")).toBe("520");
    expect(expand).toBeTruthy();

    act(() => expand?.click());
    expect(host.querySelector('[data-testid="prompts-sections"]')?.className).toContain("lg:hidden");
    expect(host.querySelector('[data-testid="prompts-sidebar"]')?.className).toContain("lg:hidden");
    act(() => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
    expect(host.querySelector('[data-testid="prompts-sections"]')?.className).not.toContain("lg:hidden");
    expect(host.querySelector('[data-testid="prompts-sidebar"]')?.className).not.toContain("lg:hidden");
  });
});
