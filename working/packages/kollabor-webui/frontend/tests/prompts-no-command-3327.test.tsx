// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PromptsView } from "@/components/prompts/PromptsPage";
import { roleGroups, variantOf } from "@/components/prompts/prompts-model";
import { FIXTURE_COMPOSITION, FIXTURE_LIBRARIES, FIXTURE_ROLE_SECTIONS, FIXTURE_ROLES } from "./fixtures/prompts";

vi.setConfig({ testTimeout: 60_000, hookTimeout: 60_000 }); // they only end a hang
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("tells what a role is for without a terminal command (#3327)", async () => {
  const noop = () => {};
  for (const role of FIXTURE_ROLES) {
    await act(async () => root.render(
      <PromptsView
        libraries={FIXTURE_LIBRARIES} roles={FIXTURE_ROLES} loadError={null} target={{ kind: "role", name: role.name }}
        groups={roleGroups(FIXTURE_ROLE_SECTIONS, FIXTURE_LIBRARIES, variantOf(FIXTURE_COMPOSITION, "all"))}
        composition={FIXTURE_COMPOSITION} variant="all" selected={null} stored={null} draft="" tab="edit" preview={null}
        busy={false} message={null} editorOpen={false} onOpenTarget={noop} onSelectRow={noop} onToggleRow={noop} onVariant={noop}
        onAddVariant={noop} onAddLibrary={noop} onAddSection={noop} onDraftChange={noop} onTab={noop} onSave={noop} onReset={noop}
        onEditInLibrary={noop} onCloseEditor={noop}
      />,
    ));
    expect(host.textContent).toContain("Pick the sections this role sends.");
    expect(host.textContent).not.toMatch(/kollab --|persona/);
    expect(host.querySelector("code")).toBeNull();
  }
});
